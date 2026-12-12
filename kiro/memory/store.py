"""KIRO's long-term memory in SQLite.

Memory types from the blueprint and where they live:
  episodic   -> tasks + steps tables (every task, every tool call, the outcome)
  error      -> memories.kind = 'lesson' (mistake, root cause, lesson, fix)
  preference -> memories.kind = 'preference' (always applied)
  procedural / skill -> memories.kind = 'skill' (tested step-by-step recipes)
Short-term memory is the live conversation; chats (chats table) group tasks into conversations
and keep Claude's saved session id so a chat can be continued later.

Retrieval: see memory/hybrid.py (SQLite FTS5 word search plus a local meaning search). Which memories may be given to
Claude at all is decided in ONE place, memory/lifecycle.py usable(). Every change of a text is a new version; the old
one stays in memory_versions.
"""
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..privacy.redact import clean
from . import lifecycle, migrations
from .migrations import TEXT_FIELDS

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
    validation_status TEXT DEFAULT 'verified', -- verified (= approved by you and switched on) | candidate | disabled
                                               -- | archived | rejected. "Tested" is something else: memory_tests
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

# What can happen to a lesson. "You approved it" and "it was shown to work" are different things.
LESSON_EVENTS = (
    "approved",             # you saved or approved it
    "retrieved",            # it was given to Claude with a task
    "relevant", "not_relevant",         # did it fit the task? (judged by Claude after the task)
    "followed", "not_followed",         # only when it fitted: did KIRO do what it says? (judged by Claude)
    "verified_success", "verified_failure",     # followed, and Python proved the result right or wrong
    "missed",               # it would have fitted, but the search did not give it
    "regression_passed", "regression_failed",   # its own test case in the benchmark, scored by Python
)

_WORD = re.compile(r"\w[\w.\-]*")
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
        self.hide_private = lambda: True        # keys, passwords, card numbers are not written down (privacy/redact.py)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.copy_before_upgrade = migrations.upgrade(self.conn, self.db_path, SCHEMA)

    def close(self):
        with self._lock:
            self.conn.close()

    # ---------- helpers ----------
    def _exec(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _rows(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def _hide(self, value):
        return clean(value) if self.hide_private() else value

    # ---------- tasks (episodic memory) ----------
    def create_task(self, text: str, parent_id: int | None = None, chat_id: int | None = None, model: str = "",
                    effort: str = "") -> int:
        return self._exec("INSERT INTO tasks(created, text, parent_id, chat_id, model, effort) VALUES (?,?,?,?,?,?)",
                          (time.time(), self._hide(text), parent_id, chat_id, model or "", effort or "")).lastrowid

    def finish_task(self, task_id: int, status: str, final: str = "", check_result: dict | None = None,
                    measured: dict | None = None):
        """measured: the numbers of this task (outcome, first_check, fix_rounds, tool_calls, ...)."""
        allowed = {"outcome", "first_check", "fix_rounds", "tool_calls", "approvals", "declined", "duration", "waited",
                   "category", "memory_tokens", "memory_ms"}
        extra = {k: v for k, v in (measured or {}).items() if k in allowed}
        sets = "".join(f", {k}=?" for k in extra)
        self._exec(f"UPDATE tasks SET status=?, final=?, check_result=?, finished=?{sets} WHERE id=?",
                   (status, self._hide(final), json.dumps(self._hide(check_result or {}), ensure_ascii=False), time.time(),
                    *extra.values(),
                    task_id))

    def rate_task(self, task_id: int, rating: str, source: str):
        """Your verdict. It is kept apart from what Python and Claude found (tasks.outcome)."""
        if rating not in ("good", "wrong"):
            raise ValueError("rating must be good or wrong")
        self._exec("UPDATE tasks SET rating=?, rating_source=?, status=? WHERE id=?",
                   (rating, source, "confirmed" if rating == "good" else "corrected", task_id))

    def clear_rating(self, task_id: int):
        """KIRO understood a message of yours as 'task N was wrong', but you did not mean it."""
        t = self.get_task(task_id)
        if t and t["rating_source"] == "chat":
            status = {"failed": "unverified", "unchecked": "unchecked"}.get(t["outcome"], "done")
            self._exec("UPDATE tasks SET rating='', rating_source='', status=? WHERE id=?", (status, task_id))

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
                   (task_id, time.time(), tool, json.dumps(self._hide(args), ensure_ascii=False)[:4000], decision,
                    1 if ok else 0, self._hide(result_preview)[:2000]))

    def task_steps(self, task_id: int) -> list[dict]:
        return self._rows("SELECT * FROM steps WHERE task_id=? ORDER BY id", (task_id,))

    def outside_text(self, task_id: int) -> list[str]:
        """Web pages and files that KIRO read in the same chat and did not write itself. Their text could try to plant a lesson."""
        rows = self._rows("SELECT s.tool, s.args FROM steps s JOIN tasks t ON t.id = s.task_id WHERE s.ok = 1 AND s.task_id <= ? AND "
                          "(s.task_id = ? OR t.chat_id = (SELECT chat_id FROM tasks WHERE id = ?)) ORDER BY s.id", (task_id, task_id, task_id))
        own, found = set(), {}
        for r in rows:
            try:
                args = json.loads(r["args"])
            except ValueError:                      # very long arguments are cut off when they are saved
                args = {}
            path = str(args.get("path", ""))
            if r["tool"] == "write_file":
                own.add(path.lower())
            elif r["tool"] == "read_file" and path and path.lower() not in own:
                found[path.replace("/", "\\").rsplit("\\", 1)[-1]] = 1
            elif r["tool"] in ("browser_open", "WebFetch"):
                found[urlsplit(str(args.get("url", ""))).hostname or "a web page"] = 1
            elif r["tool"] == "WebSearch":
                found["a web search"] = 1
        return list(found)

    # ---------- what was measured ----------
    def add_usage(self, task_id: int, purpose: str, usage: dict, model: str = "", seconds: float = 0):
        self._exec("INSERT INTO ai_usage(task_id, ts, purpose, model, input, output, cache_read, cache_write, requests, "
                   "seconds) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (task_id, time.time(), purpose, model or "", *(int(usage.get(k) or 0) for k in (
                       "input", "output", "cache_read", "cache_write", "requests")), float(seconds or 0)))

    def task_usage(self, task_id: int) -> list[dict]:
        return self._rows("SELECT * FROM ai_usage WHERE task_id=? ORDER BY id", (task_id,))

    def add_verifications(self, task_id: int, round_no: int, facts: list[dict]):
        for f in self._hide(facts):
            passed = f.get("passed")
            self._exec("INSERT INTO verifications(task_id, round, ts, kind, subject, expected, found, passed) "
                       "VALUES (?,?,?,?,?,?,?,?)",
                       (task_id, round_no, time.time(), f["kind"], f["subject"][:500], f["expected"][:500],
                        f["found"][:500], None if passed is None else int(passed)))

    def task_verifications(self, task_id: int) -> list[dict]:
        return self._rows("SELECT * FROM verifications WHERE task_id=? ORDER BY id", (task_id,))

    def add_lesson_event(self, memory_id: int, event: str, *, task_id: int | None = None, source: str = "",
                         detail: str = ""):
        if event not in LESSON_EVENTS:
            raise ValueError(f"unknown lesson event '{event}'")
        self._exec("INSERT INTO lesson_events(ts, memory_id, task_id, event, source, detail, version) VALUES (?,?,?,?,?,?, "
                   "COALESCE((SELECT version FROM memories WHERE id=?), 1))",
                   (time.time(), memory_id, task_id, event, source, self._hide(detail)[:500], memory_id))

    def lesson_counts(self, current_version: bool = False) -> dict[int, dict[str, int]]:
        """current_version: only what happened with the text as it is now."""
        out: dict[int, dict[str, int]] = {}
        only = "JOIN memories m ON m.id = e.memory_id AND m.version = e.version" if current_version else ""
        for r in self._rows(f"SELECT e.memory_id, e.event, COUNT(*) AS n FROM lesson_events e {only} "
                            "GROUP BY e.memory_id, e.event"):
            out.setdefault(r["memory_id"], {})[r["event"]] = r["n"]
        return out

    def add_regression_run(self, results: list[dict]):
        now = time.time()
        for r in results:
            self._exec("INSERT INTO regression_runs(ts, case_id, title, about, passed, detail) VALUES (?,?,?,?,?,?)",
                       (now, r["case"], r["title"], r["about"], int(r["passed"]), r["detail"][:500]))

    def last_regression(self) -> list[dict]:
        return self._rows("SELECT * FROM regression_runs WHERE ts = (SELECT MAX(ts) FROM regression_runs) ORDER BY id")

    # ---------- chats (a conversation = several tasks + Claude's saved session) ----------
    def create_chat(self, title: str, model: str = "", effort: str = "", session_id: str = "",
                    created: float | None = None, updated: float | None = None) -> int:
        now = time.time()
        return self._exec("INSERT INTO chats(created, updated, title, session_id, model, effort) VALUES (?,?,?,?,?,?)",
                          (created or now, updated or created or now, chat_title(self._hide(title)), session_id or "",
                           model or "", effort or "")).lastrowid

    def update_chat(self, chat_id: int, touch: bool = True, **changes):
        """Change a chat. touch=True also marks it as just used (top of the list)."""
        allowed = {"title", "session_id", "model", "effort", "archived"}
        sets, params = [], []
        for k, v in changes.items():
            if k in allowed:
                sets.append(f"{k}=?")
                params.append(chat_title(self._hide(v)) if k == "title" else v)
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
                steps, examples = (" ".join(json.loads(m.get(k) or "[]")) for k in ("steps", "examples"))
                body = " ".join([m["task"], m["mistake"], m["root_cause"], m["lesson"],
                                 m["corrective_action"], m["keywords"], steps, examples])
                self.conn.execute("INSERT INTO memories_fts(rowid, body) VALUES (?,?)", (mem_id, body))
            self.conn.commit()

    def add_memory(self, kind: str, lesson: str, *, task: str = "", mistake: str = "", root_cause: str = "",
                   corrective_action: str = "", keywords=None, steps=None, scope: str = "similar_tasks",
                   feedback_source: str = "user", validation_status: str = "verified",
                   source_task_id: int | None = None, short: str = "", categories=None, examples=None,
                   near_misses=None, not_for: str = "", cues=None) -> int:
        """validation_status 'verified' means: you approved it. Only code that runs after your click may use that."""
        if kind not in ("lesson", "preference", "skill"):
            raise ValueError("kind must be lesson, preference or skill")
        if kind == "preference":
            scope = "always"
        if isinstance(keywords, (list, tuple)):
            keywords = ", ".join(str(k) for k in keywords)
        lesson, task, mistake, root_cause, corrective_action, steps, short, examples = self._hide(
            [lesson, task, mistake, root_cause, corrective_action, list(steps or []), short, list(examples or [])])
        now = time.time()
        mem_id = self._exec(
            """INSERT INTO memories(created, updated, kind, task, mistake, root_cause, lesson, corrective_action,
               keywords, steps, scope, feedback_source, validation_status, source_task_id, short, categories, examples,
               near_misses, not_for, cues, approved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (now, now, kind, task or "", mistake or "", root_cause or "", lesson.strip(), corrective_action or "",
             keywords or "", json.dumps(list(steps or [])), scope, feedback_source, validation_status,
             source_task_id, short or "", json.dumps(list(categories or [])),
             json.dumps(list(examples or []), ensure_ascii=False), json.dumps(list(near_misses or []), ensure_ascii=False),
             not_for or "", json.dumps(list(cues or []), ensure_ascii=False),
             now if validation_status == "verified" else None)).lastrowid
        self._index(mem_id)
        self._save_version(mem_id, "user" if feedback_source == "user" else "proposal", "first version")
        if validation_status == "verified":             # every way to get here is a click of yours
            self.add_lesson_event(mem_id, "approved", task_id=source_task_id, source="user")
        return mem_id

    def update_memory(self, mem_id: int, changes: dict, changed_by: str = "user", reason: str = ""):
        """Change a memory. A changed text is a new version; the old one is kept. Called only after a click of yours."""
        before = self.get_memory(mem_id)
        if not before:
            return
        new = {}
        for k, v in self._hide(changes).items():
            if k not in (*TEXT_FIELDS, "validation_status", "review_after", "replaced_by"):
                continue
            if k in ("steps", "categories", "examples", "near_misses", "cues") and not isinstance(v, str):
                v = json.dumps(list(v or []), ensure_ascii=False)
            if v != before[k]:
                new[k] = v
        if new.get("validation_status") not in (None, *lifecycle.STATES):
            raise ValueError("unknown status")
        text_changed = any(k in TEXT_FIELDS for k in new)
        if not new:
            return
        if {"lesson", "steps"} & new.keys() and "short" not in changes:
            new["short"] = ""               # the old short form belongs to the old rule
        status = new.get("validation_status", before["validation_status"])
        newly_approved = status == "verified" and before["validation_status"] == "candidate"
        if status == "verified" and (text_changed or newly_approved or not before["approved_at"]):
            new["approved_at"] = time.time()
        if text_changed:
            new["version"] = before["version"] + 1
        new["updated"] = time.time()
        self._exec(f"UPDATE memories SET {', '.join(f'{k}=?' for k in new)} WHERE id=?", [*new.values(), mem_id])
        if text_changed:
            self._save_version(mem_id, changed_by, reason)
            self._exec("DELETE FROM memory_vectors WHERE memory_id=?", (mem_id,))
        self._index(mem_id)
        if newly_approved or (text_changed and status == "verified"):
            self.add_lesson_event(mem_id, "approved", task_id=before["source_task_id"] if newly_approved else None,
                                  source="user")

    def _save_version(self, mem_id: int, changed_by: str, reason: str):
        fields = ", ".join(TEXT_FIELDS)
        self._exec(f"INSERT OR REPLACE INTO memory_versions(memory_id, version, ts, {fields}, changed_by, reason) "
                   f"SELECT id, version, updated, {fields}, ?, ? FROM memories WHERE id=?", (changed_by, reason, mem_id))

    def memory_versions(self, mem_id: int) -> list[dict]:
        return self._rows("SELECT * FROM memory_versions WHERE memory_id=? ORDER BY version DESC", (mem_id,))

    def delete_memory(self, mem_id: int):
        """For good, with all versions (your click, after a question). What is left are counts without text."""
        for table, where in (("memories", "id=?"), ("memory_versions", "memory_id=?"), ("memory_vectors", "memory_id=?"),
                             ("memory_proposals", "memory_id=?"), ("memory_tests", "memory_id=?"),
                             ("memory_links", "a=? OR b=?")):
            self._exec(f"DELETE FROM {table} WHERE {where}", (mem_id,) * where.count("?"))
        self._exec("UPDATE lesson_events SET detail='' WHERE memory_id=?", (mem_id,))
        self._index(mem_id)

    # ---------- similar lessons, proposals, tests ----------
    def add_link(self, a: int, b: int, kind: str, found_by: str = "", detail: str = "", decision: str = "") -> int | None:
        """a and b belong together. Returns None when this pair is already known."""
        if kind not in ("duplicate", "extends", "contradicts"):
            raise ValueError("unknown kind of link")
        if a == b or self.linked(a, b):
            return None
        return self._exec("INSERT INTO memory_links(ts, a, b, kind, found_by, detail, decision) VALUES (?,?,?,?,?,?,?)",
                          (time.time(), a, b, kind, found_by, detail[:500], decision)).lastrowid

    def linked(self, a: int, b: int) -> bool:
        return bool(self._rows("SELECT 1 FROM memory_links WHERE (a=? AND b=?) OR (a=? AND b=?)", (a, b, b, a)))

    def open_links(self, kind: str | None = None) -> list[dict]:
        sql, p = "SELECT * FROM memory_links WHERE decision=''", []
        if kind:
            sql, p = sql + " AND kind=?", [kind]
        return self._rows(sql + " ORDER BY id", p)

    def decide_link(self, link_id: int, decision: str):
        self._exec("UPDATE memory_links SET decision=? WHERE id=?", (decision, link_id))

    def add_proposal(self, mem_id: int, changes: dict, why: str = "", source: str = "kiro") -> int | None:
        """A better text for an approved lesson. It changes nothing until you accept it."""
        m = self.get_memory(mem_id)
        if not m or self._rows("SELECT 1 FROM memory_proposals WHERE memory_id=? AND version=?", (mem_id, m["version"])):
            return None
        changes = {k: v for k, v in changes.items() if k in TEXT_FIELDS}
        return self._exec("INSERT INTO memory_proposals(ts, memory_id, version, changes, why, source) VALUES (?,?,?,?,?,?)",
                          (time.time(), mem_id, m["version"], json.dumps(changes, ensure_ascii=False), why[:500],
                           source)).lastrowid

    def open_proposals(self) -> list[dict]:
        """Only those that still belong to the current text."""
        rows = self._rows("SELECT p.* FROM memory_proposals p JOIN memories m ON m.id = p.memory_id AND m.version = p.version "
                          "WHERE p.decision='' AND m.validation_status IN ('verified','disabled') ORDER BY p.id")
        return [{**r, "changes": json.loads(r["changes"])} for r in rows]

    def decide_proposal(self, proposal_id: int, decision: str, edited: dict | None = None):
        rows = self._rows("SELECT * FROM memory_proposals WHERE id=? AND decision=''", (proposal_id,))
        if not rows or decision not in ("accepted", "changed", "left"):
            return
        if decision != "left":
            changes = {**json.loads(rows[0]["changes"]), **{k: v for k, v in (edited or {}).items() if k in TEXT_FIELDS}}
            self.update_memory(rows[0]["memory_id"], changes, changed_by="proposal", reason=rows[0]["why"])
        self._exec("UPDATE memory_proposals SET decision=? WHERE id=?", (decision, proposal_id))

    def add_memory_test(self, mem_id: int, with_right: int, with_runs: int, without_right: int, without_runs: int,
                        model: str = "", effort: str = "", report: str = ""):
        m = self.get_memory(mem_id)
        self._exec("INSERT INTO memory_tests(ts, memory_id, version, with_right, with_runs, without_right, without_runs, "
                   "model, effort, report) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (time.time(), mem_id, m["version"], with_right, with_runs, without_right, without_runs, model, effort,
                    report))

    def memory_tests(self) -> list[dict]:
        return self._rows("SELECT * FROM memory_tests ORDER BY id DESC")

    def add_retrievals(self, task_id: int | None, rows: list[dict]):
        """Which lessons were looked at for a task, and why each was given or left out."""
        for r in rows:
            self._exec("INSERT INTO retrievals(ts, task_id, memory_id, version, word_rank, meaning_score, score, given, why, "
                       "tokens) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (time.time(), task_id, r["id"], r["version"], r.get("word_rank"), r.get("meaning"), r.get("score"),
                        int(r["given"]), r.get("why", ""), int(r.get("tokens") or 0)))

    def task_retrievals(self, task_id: int) -> list[dict]:
        return self._rows("SELECT * FROM retrievals WHERE task_id=? ORDER BY id", (task_id,))

    # ---------- numbers for the meaning search (memory/hybrid.py makes them) ----------
    def vectors(self, mem_id: int, version: int, model: str) -> dict[int, bytes]:
        return {r["part"]: r["numbers"] for r in self._rows(
            "SELECT part, numbers FROM memory_vectors WHERE memory_id=? AND version=? AND model=?", (mem_id, version, model))}

    def save_vectors(self, mem_id: int, version: int, model: str, parts: dict[int, bytes]):
        with self._lock:
            self.conn.execute("DELETE FROM memory_vectors WHERE memory_id=?", (mem_id,))
            self.conn.executemany("INSERT INTO memory_vectors(memory_id, version, part, model, numbers) VALUES (?,?,?,?,?)",
                                  [(mem_id, version, p, model, b) for p, b in parts.items()])
            self.conn.commit()

    def active_memories(self, kinds=("lesson", "skill", "preference")) -> list[dict]:
        """Everything that may be given to Claude at all. The only source for the task note and for search_memory."""
        conflicts = lifecycle.held_back_by_conflict(self)
        return [m for m in self._rows("SELECT * FROM memories WHERE validation_status='verified' ORDER BY id")
                if m["kind"] in kinds and not lifecycle.usable(m, conflicts)]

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

    def mark_reused(self, mem_ids: list[int], task_id: int | None = None):
        for i in mem_ids:
            self._exec("UPDATE memories SET reuse_count = reuse_count + 1 WHERE id=?", (i,))
            self.add_lesson_event(i, "retrieved", task_id=task_id, source="python")

    def mark_success(self, mem_ids: list[int]):
        for i in mem_ids:
            self._exec("UPDATE memories SET success_count = success_count + 1 WHERE id=?", (i,))

    def search(self, text: str, limit: int = 6, kinds=("lesson", "skill")) -> list[dict]:
        """The word search alone (FTS5, BM25), best first. Only usable memories."""
        q = _fts_query(text)
        if not q:
            return []
        usable = {m["id"]: m for m in self.active_memories(kinds)}
        try:
            rows = self._rows("SELECT rowid AS id, bm25(memories_fts) AS score FROM memories_fts WHERE memories_fts MATCH ? "
                              "ORDER BY score", (q,))
        except sqlite3.OperationalError:
            return []
        return [{**usable[r["id"]], "score": r["score"]} for r in rows if r["id"] in usable][:limit]

    def always_memories(self) -> list[dict]:
        return [m for m in self.active_memories() if m["kind"] == "preference" or m["scope"] == "always"][:40]
