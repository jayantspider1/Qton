"""KIRO's long-term memory in SQLite.

Memory types from the blueprint and where they live:
  episodic   -> tasks + steps tables (every task, every tool call, the outcome)
  error      -> memories.kind = 'lesson' (mistake, root cause, lesson, fix)
  preference -> memories.kind = 'preference' (always applied)
  procedural / skill -> memories.kind = 'skill' (tested step-by-step recipes)
Short-term memory is the live conversation; chats (chats table) group tasks into conversations
and keep Claude's saved session id so a chat can be continued later.

Retrieval uses SQLite FTS5 (BM25 ranking). Only memories with
validation_status = 'verified' are ever given to the model.
"""
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    final TEXT DEFAULT '',
    parent_id INTEGER,
    memories_used TEXT DEFAULT '[]',
    check_result TEXT DEFAULT '',
    finished REAL
);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    tool TEXT NOT NULL,
    args TEXT NOT NULL,
    decision TEXT NOT NULL,
    ok INTEGER NOT NULL,
    result_preview TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    kind TEXT NOT NULL,                 -- lesson | preference | skill
    task TEXT DEFAULT '',
    mistake TEXT DEFAULT '',
    root_cause TEXT DEFAULT '',
    lesson TEXT NOT NULL,               -- the rule / preference / skill purpose
    corrective_action TEXT DEFAULT '',
    keywords TEXT DEFAULT '',
    steps TEXT DEFAULT '[]',            -- skills only: JSON list of steps
    scope TEXT DEFAULT 'similar_tasks', -- similar_tasks | always
    feedback_source TEXT DEFAULT 'user',-- user | self
    validation_status TEXT DEFAULT 'verified', -- verified | candidate | disabled | rejected
    reuse_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0,
    source_task_id INTEGER
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(body, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    title TEXT NOT NULL DEFAULT 'New chat',
    session_id TEXT DEFAULT '',          -- Claude's saved conversation id (used to continue the chat)
    model TEXT DEFAULT '',
    effort TEXT DEFAULT '',
    archived INTEGER DEFAULT 0           -- 1 = removed from the chat list (its tasks stay in History)
);
"""

_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
_STOP = set("""a an and are as at be but by can do does for from get got have how i if in into is it its
let me my of on or our please so that the their then there these this to up us was we what when where which
who why will with would you your make made want need just also some any all now""".split())


def chat_title(text: str, limit: int = 60) -> str:
    """A short one-line chat title from the first request."""
    line = " ".join(str(text or "").split())
    if not line:
        return "New chat"
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def _fts_query(text: str) -> str:
    words = []
    for w in _WORD.findall(text.lower()):
        w = w.strip(".-")
        if len(w) < 3 or w in _STOP:
            continue
        words.append('"' + w.replace('"', "") + '"')
    seen, out = set(), []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return " OR ".join(out[:40])


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.executescript(SCHEMA)
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(tasks)")}
            if "chat_id" not in cols:   # databases made before chats existed
                self.conn.execute("ALTER TABLE tasks ADD COLUMN chat_id INTEGER")
            self.conn.commit()

    # ---------- helpers ----------
    def _exec(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _rows(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    # ---------- tasks (episodic memory) ----------
    def create_task(self, text: str, parent_id: int | None = None, chat_id: int | None = None) -> int:
        return self._exec("INSERT INTO tasks(created, text, parent_id, chat_id) VALUES (?,?,?,?)",
                          (time.time(), text, parent_id, chat_id)).lastrowid

    def finish_task(self, task_id: int, status: str, final: str = "", check_result: dict | None = None):
        self._exec("UPDATE tasks SET status=?, final=?, check_result=?, finished=? WHERE id=?",
                   (status, final, json.dumps(check_result or {}), time.time(), task_id))

    def set_task_status(self, task_id: int, status: str):
        self._exec("UPDATE tasks SET status=? WHERE id=?", (status, task_id))

    def close_interrupted_tasks(self) -> list[int]:
        """At start: tasks that were still running when KIRO was closed did not finish."""
        ids = [r["id"] for r in self._rows("SELECT id FROM tasks WHERE status='running'")]
        for i in ids:
            self._exec("UPDATE tasks SET status='interrupted', finished=?, final=CASE WHEN COALESCE(final,'')='' "
                       "THEN 'KIRO was closed before this task finished.' ELSE final END WHERE id=?",
                       (time.time(), i))
        return ids

    def set_task_memories(self, task_id: int, memory_ids: list[int]):
        self._exec("UPDATE tasks SET memories_used=? WHERE id=?", (json.dumps(memory_ids), task_id))

    def get_task(self, task_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM tasks WHERE id=?", (task_id,))
        return rows[0] if rows else None

    def list_tasks(self, limit: int = 100) -> list[dict]:
        return self._rows("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))

    def add_step(self, task_id: int, tool: str, args: dict, decision: str, ok: bool, result_preview: str):
        self._exec("INSERT INTO steps(task_id, ts, tool, args, decision, ok, result_preview) VALUES (?,?,?,?,?,?,?)",
                   (task_id, time.time(), tool, json.dumps(args, ensure_ascii=False)[:4000], decision,
                    1 if ok else 0, result_preview[:2000]))

    def task_steps(self, task_id: int) -> list[dict]:
        return self._rows("SELECT * FROM steps WHERE task_id=? ORDER BY id", (task_id,))

    # ---------- chats (a conversation = several tasks + Claude's saved session) ----------
    def create_chat(self, title: str, model: str = "", effort: str = "", session_id: str = "",
                    created: float | None = None, updated: float | None = None) -> int:
        now = time.time()
        return self._exec("INSERT INTO chats(created, updated, title, session_id, model, effort) VALUES (?,?,?,?,?,?)",
                          (created or now, updated or created or now, chat_title(title), session_id or "",
                           model or "", effort or "")).lastrowid

    def update_chat(self, chat_id: int, touch: bool = True, **changes):
        """Change a chat. touch=True also marks it as just used (top of the list)."""
        allowed = {"title", "session_id", "model", "effort", "archived"}
        sets, params = [], []
        for k, v in changes.items():
            if k in allowed:
                sets.append(f"{k}=?")
                params.append(chat_title(v) if k == "title" else v)
        if touch:
            sets.append("updated=?")
            params.append(time.time())
        if not sets:
            return
        self._exec(f"UPDATE chats SET {', '.join(sets)} WHERE id=?", params + [chat_id])

    def get_chat(self, chat_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM chats WHERE id=?", (chat_id,))
        return rows[0] if rows else None

    def list_chats(self, limit: int = 300, include_archived: bool = False) -> list[dict]:
        where = "" if include_archived else "WHERE c.archived=0"
        return self._rows(f"""SELECT c.*, COUNT(t.id) AS task_count FROM chats c
                              LEFT JOIN tasks t ON t.chat_id = c.id {where}
                              GROUP BY c.id ORDER BY c.updated DESC, c.id DESC LIMIT ?""", (limit,))

    def chat_tasks(self, chat_id: int) -> list[dict]:
        return self._rows("SELECT * FROM tasks WHERE chat_id=? ORDER BY id", (chat_id,))

    def set_task_chat(self, task_ids: list[int], chat_id: int):
        for i in task_ids:
            self._exec("UPDATE tasks SET chat_id=? WHERE id=?", (chat_id, i))

    def tasks_without_chat(self) -> list[dict]:
        return self._rows("SELECT * FROM tasks WHERE chat_id IS NULL ORDER BY id")

    # ---------- memories (lessons, preferences, skills) ----------
    def _index(self, mem_id: int):
        m = self.get_memory(mem_id)
        with self._lock:
            self.conn.execute("DELETE FROM memories_fts WHERE rowid=?", (mem_id,))
            if m:
                steps = " ".join(json.loads(m.get("steps") or "[]"))
                body = " ".join([m["task"], m["mistake"], m["root_cause"], m["lesson"],
                                 m["corrective_action"], m["keywords"], steps])
                self.conn.execute("INSERT INTO memories_fts(rowid, body) VALUES (?,?)", (mem_id, body))
            self.conn.commit()

    def add_memory(self, kind: str, lesson: str, *, task: str = "", mistake: str = "", root_cause: str = "",
                   corrective_action: str = "", keywords=None, steps=None, scope: str = "similar_tasks",
                   feedback_source: str = "user", validation_status: str = "verified",
                   source_task_id: int | None = None) -> int:
        if kind not in ("lesson", "preference", "skill"):
            raise ValueError("kind must be lesson, preference or skill")
        if kind == "preference":
            scope = "always"
        if isinstance(keywords, (list, tuple)):
            keywords = ", ".join(str(k) for k in keywords)
        now = time.time()
        mem_id = self._exec(
            """INSERT INTO memories(created, updated, kind, task, mistake, root_cause, lesson, corrective_action,
               keywords, steps, scope, feedback_source, validation_status, source_task_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (now, now, kind, task or "", mistake or "", root_cause or "", lesson.strip(), corrective_action or "",
             keywords or "", json.dumps(list(steps or [])), scope, feedback_source, validation_status,
             source_task_id)).lastrowid
        self._index(mem_id)
        return mem_id

    def update_memory(self, mem_id: int, changes: dict):
        allowed = {"task", "mistake", "root_cause", "lesson", "corrective_action", "keywords", "scope",
                   "validation_status", "steps"}
        sets, params = [], []
        for k, v in changes.items():
            if k not in allowed:
                continue
            if k == "steps" and not isinstance(v, str):
                v = json.dumps(list(v))
            sets.append(f"{k}=?")
            params.append(v)
        if not sets:
            return
        sets.append("updated=?")
        params += [time.time(), mem_id]
        self._exec(f"UPDATE memories SET {', '.join(sets)} WHERE id=?", params)
        self._index(mem_id)

    def delete_memory(self, mem_id: int):
        self._exec("DELETE FROM memories WHERE id=?", (mem_id,))
        self._index(mem_id)

    def get_memory(self, mem_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM memories WHERE id=?", (mem_id,))
        return rows[0] if rows else None

    def list_memories(self, kind: str | None = None, status: str | None = None) -> list[dict]:
        sql, params = "SELECT * FROM memories WHERE 1=1", []
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        if status:
            sql += " AND validation_status=?"
            params.append(status)
        return self._rows(sql + " ORDER BY id DESC", params)

    def mark_reused(self, mem_ids: list[int]):
        for i in mem_ids:
            self._exec("UPDATE memories SET reuse_count = reuse_count + 1 WHERE id=?", (i,))

    def mark_success(self, mem_ids: list[int]):
        for i in mem_ids:
            self._exec("UPDATE memories SET success_count = success_count + 1 WHERE id=?", (i,))

    def search(self, text: str, limit: int = 6, kinds=("lesson", "skill"), only_verified: bool = True) -> list[dict]:
        q = _fts_query(text)
        if not q:
            return []
        status_sql = "AND m.validation_status='verified'" if only_verified else \
            "AND m.validation_status IN ('verified','candidate')"
        kind_sql = "AND m.kind IN (%s)" % ",".join("?" * len(kinds))
        try:
            return self._rows(
                f"""SELECT m.*, bm25(memories_fts) AS score FROM memories_fts
                    JOIN memories m ON m.id = memories_fts.rowid
                    WHERE memories_fts MATCH ? {status_sql} {kind_sql}
                    ORDER BY score LIMIT ?""",
                (q, *kinds, limit))
        except sqlite3.OperationalError:
            return []

    def always_memories(self) -> list[dict]:
        return self._rows("""SELECT * FROM memories WHERE validation_status='verified'
                             AND (kind='preference' OR scope='always') ORDER BY id LIMIT 40""")
