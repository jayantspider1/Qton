"""Database upgrades. Tasks, chats and approved lessons are always kept.

Before an existing database is changed, a full copy goes to data\\db_backups. The change itself is all or nothing:
if one step fails, the database stays exactly as it was.

Version 2 (KIRO 1.2): what really happened in a task (time, tool calls, fix rounds), what Python found out
(verifications), Claude's token use (ai_usage), and what became of a lesson (lesson_events). For older tasks the new
numbers stay empty: KIRO did not measure them, so it does not invent them.

Version 3 (KIRO 2.0): versions of each lesson, short forms and "fits when" examples, the numbers of the meaning search,
links between similar lessons, with/without tests, and why a lesson was given or left out. It only adds: every lesson
becomes version 1 of itself, word for word.
"""
import json
import sqlite3
import time
from pathlib import Path

VERSION = 3

# NULL means "not measured" (tasks from before version 2)
TASK_COLUMNS = {
    "chat_id": "INTEGER",
    "model": "TEXT DEFAULT ''",
    "effort": "TEXT DEFAULT ''",
    "outcome": "TEXT DEFAULT ''",           # proven | opinion | failed | unchecked | waiting | answer | ''
    "rating": "TEXT DEFAULT ''",            # good | wrong | ''  (only you give ratings)
    "rating_source": "TEXT DEFAULT ''",     # button | correction | chat | history
    "first_check": "TEXT DEFAULT ''",       # ok | failed: the result before any fix round
    "fix_rounds": "INTEGER",
    "tool_calls": "INTEGER",
    "approvals": "INTEGER",                 # how often KIRO asked you
    "declined": "INTEGER",                  # how often you said no
    "duration": "REAL",                     # seconds, all together
    "waited": "REAL",                       # seconds of it spent waiting for your approval
}

TABLES = [
    """CREATE TABLE IF NOT EXISTS ai_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL,
        ts REAL NOT NULL,
        purpose TEXT NOT NULL,              -- work | check | learn
        model TEXT DEFAULT '',
        input INTEGER DEFAULT 0,
        output INTEGER DEFAULT 0,
        cache_read INTEGER DEFAULT 0,
        cache_write INTEGER DEFAULT 0,
        requests INTEGER DEFAULT 0,
        seconds REAL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS verifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL,
        round INTEGER NOT NULL,             -- 0 = first result, 1.. = after a fix round
        ts REAL NOT NULL,
        kind TEXT NOT NULL,                 -- file | content | place | name | format | code | run | app | text | web | field
        subject TEXT NOT NULL,
        expected TEXT DEFAULT '',
        found TEXT DEFAULT '',
        passed INTEGER                      -- 1 yes | 0 no | NULL could not be checked
    )""",
    """CREATE TABLE IF NOT EXISTS lesson_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        memory_id INTEGER NOT NULL,
        task_id INTEGER,
        event TEXT NOT NULL,                -- see memory/store.py LESSON_EVENTS
        source TEXT DEFAULT '',             -- user | claude | python | history
        detail TEXT DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS regression_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,                   -- the same for all cases of one run
        case_id TEXT NOT NULL,
        title TEXT NOT NULL,
        about TEXT DEFAULT '',
        passed INTEGER NOT NULL,
        detail TEXT DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS ix_usage_task ON ai_usage(task_id)",
    "CREATE INDEX IF NOT EXISTS ix_verif_task ON verifications(task_id)",
    "CREATE INDEX IF NOT EXISTS ix_lesson_events ON lesson_events(memory_id, event)",
]


# ---------- version 3 ----------
MEMORY_COLUMNS_3 = {
    "version": "INTEGER DEFAULT 1",
    "short": "TEXT DEFAULT ''",             # what Claude gets; empty = the full text
    "categories": "TEXT DEFAULT '[]'",      # kinds of task it is for; empty list = all
    "examples": "TEXT DEFAULT '[]'",        # "fits when": example requests (only for the search, Claude does not get them)
    "near_misses": "TEXT DEFAULT '[]'",     # requests that only look similar (only for the search)
    "not_for": "TEXT DEFAULT ''",
    "cues": "TEXT DEFAULT '[]'",            # conditions that Python checks in a request (only for the search)
    "approved_at": "REAL",                  # when YOU approved this version; NULL = never
    "review_after": "REAL",                 # optional date: from then on it is not used until you look at it again
    "replaced_by": "INTEGER",
}
TASK_COLUMNS_3 = {
    "category": "TEXT DEFAULT ''",          # what Python thinks the task is about, e.g. "files, coding"
    "memory_tokens": "INTEGER",             # size of the lesson note (estimated, 4 characters = 1 token)
    "memory_ms": "INTEGER",                 # time for the search
}
TABLES_3 = [
    """CREATE TABLE IF NOT EXISTS memory_versions (
        memory_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        ts REAL NOT NULL,
        task TEXT DEFAULT '', mistake TEXT DEFAULT '', root_cause TEXT DEFAULT '', lesson TEXT NOT NULL,
        corrective_action TEXT DEFAULT '', keywords TEXT DEFAULT '', steps TEXT DEFAULT '[]',
        scope TEXT DEFAULT 'similar_tasks', short TEXT DEFAULT '', categories TEXT DEFAULT '[]',
        examples TEXT DEFAULT '[]', near_misses TEXT DEFAULT '[]', not_for TEXT DEFAULT '', cues TEXT DEFAULT '[]',
        changed_by TEXT DEFAULT 'user',     -- user | proposal (written by KIRO, accepted by you) | history
        reason TEXT DEFAULT '',
        PRIMARY KEY (memory_id, version)
    )""",
    """CREATE TABLE IF NOT EXISTS memory_vectors (
        memory_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        part INTEGER NOT NULL,              -- 0 = the rule, 1.. = examples, 101.. = near misses
        model TEXT NOT NULL,
        numbers BLOB NOT NULL,
        PRIMARY KEY (memory_id, part, model)
    )""",
    """CREATE TABLE IF NOT EXISTS memory_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        a INTEGER NOT NULL,                 -- the newer lesson
        b INTEGER NOT NULL,
        kind TEXT NOT NULL,                 -- duplicate | extends | contradicts
        found_by TEXT DEFAULT '',
        detail TEXT DEFAULT '',
        decision TEXT DEFAULT ''            -- '' until you decide; then both | merged | a | b
    )""",
    """CREATE TABLE IF NOT EXISTS memory_proposals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        memory_id INTEGER NOT NULL,
        version INTEGER NOT NULL,           -- the version it was written for
        changes TEXT NOT NULL,              -- JSON: field -> new text
        why TEXT DEFAULT '',
        source TEXT DEFAULT '',             -- kiro | upgrade
        decision TEXT DEFAULT ''            -- '' | accepted | changed | left
    )""",
    """CREATE TABLE IF NOT EXISTS memory_tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        memory_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        with_right INTEGER NOT NULL, with_runs INTEGER NOT NULL,
        without_right INTEGER NOT NULL, without_runs INTEGER NOT NULL,
        model TEXT DEFAULT '', effort TEXT DEFAULT '', report TEXT DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS retrievals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        task_id INTEGER,
        memory_id INTEGER NOT NULL,
        version INTEGER NOT NULL,
        word_rank INTEGER,                  -- place in the word search, NULL = not found there
        meaning_score REAL,                 -- NULL = the meaning search did not run
        score REAL,
        given INTEGER NOT NULL,
        why TEXT DEFAULT '',                -- always | fits | below the limit | other kind of task | budget used up | ...
        tokens INTEGER DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS ix_retrievals ON retrievals(task_id)",
    "CREATE INDEX IF NOT EXISTS ix_links ON memory_links(decision)",
]
TEXT_FIELDS = ("task", "mistake", "root_cause", "lesson", "corrective_action", "keywords", "steps", "scope", "short",
               "categories", "examples", "near_misses", "not_for", "cues")


class NewerDatabase(RuntimeError):
    pass


def copy_database(conn, db_path: Path, label: str) -> Path:
    """A complete, consistent copy next to the database. Checked before KIRO goes on."""
    folder = Path(db_path).parent / "db_backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"kiro_{label}_{time.strftime('%Y%m%d_%H%M%S')}.db"
    copy = sqlite3.connect(str(target))
    try:
        conn.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("the copy of the database is damaged")
    finally:
        copy.close()
    return target


def _old_outcome(status: str, check_result: str) -> str:
    """Before version 2 only Claude checked, so the best an old task can have is Claude's opinion."""
    try:
        check = json.loads(check_result or "{}") or {}
    except json.JSONDecodeError:
        check = {}
    if "verified" not in check or check.get("checker_error"):
        return ""
    if not check["verified"]:
        return "failed"
    return "waiting" if check.get("waiting_for_user") else "opinion"


def _fill_from_history(conn):
    for tid, status, created, used, check in conn.execute(
            "SELECT id, status, created, memories_used, check_result FROM tasks").fetchall():
        rating = {"confirmed": "good", "corrected": "wrong"}.get(status, "")
        conn.execute("UPDATE tasks SET outcome=?, rating=?, rating_source=? WHERE id=?",
                     (_old_outcome(status, check), rating, "history" if rating else "", tid))
        for mem_id in json.loads(used or "[]"):
            conn.execute("INSERT INTO lesson_events(ts, memory_id, task_id, event, source) VALUES (?,?,?,'retrieved',"
                         "'history')", (created, mem_id, tid))
    conn.execute("INSERT INTO lesson_events(ts, memory_id, task_id, event, source) "
                 "SELECT created, id, source_task_id, 'approved', 'history' FROM memories "
                 "WHERE validation_status IN ('verified', 'disabled')")


def _add_columns(conn, table: str, columns: dict):
    there = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in there:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _to_2(conn, existed: bool):
    _add_columns(conn, "tasks", TASK_COLUMNS)
    for sql in TABLES:
        conn.execute(sql)
    if existed:
        _fill_from_history(conn)


def _to_3(conn, existed: bool):
    _add_columns(conn, "memories", MEMORY_COLUMNS_3)
    _add_columns(conn, "tasks", TASK_COLUMNS_3)
    _add_columns(conn, "lesson_events", {"version": "INTEGER DEFAULT 1"})
    for sql in TABLES_3:
        conn.execute(sql)
    # Every lesson becomes version 1 of itself. "approved" is taken from the saved events, else from its first day.
    fields = ", ".join(TEXT_FIELDS)
    conn.execute(f"INSERT OR IGNORE INTO memory_versions(memory_id, version, ts, {fields}, changed_by, reason) "
                 f"SELECT id, 1, updated, {fields}, 'history', 'as it was in KIRO 1.2' FROM memories")
    conn.execute("UPDATE memories SET approved_at = COALESCE((SELECT MIN(ts) FROM lesson_events e WHERE e.memory_id = "
                 "memories.id AND e.event='approved'), created) WHERE validation_status IN ('verified', 'disabled')")


STEPS = {2: _to_2, 3: _to_3}


def upgrade(conn, db_path: Path, schema: str) -> Path | None:
    """Bring the database to VERSION. Returns the path of the copy made before the change (None = no old data)."""
    existed = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'").fetchone() is not None
    have = conn.execute("PRAGMA user_version").fetchone()[0]
    if have > VERSION:
        raise NewerDatabase(f"This database was made by a newer KIRO (version {have}; this KIRO knows {VERSION}). "
                            "Start the newer KIRO, or restore a copy from the db_backups folder.")
    if have == VERSION:
        return None
    copy = copy_database(conn, db_path, f"before_v{VERSION}") if existed else None
    conn.executescript(schema)          # adds missing tables only; tables that are there stay as they are
    conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for to, step in STEPS.items():
            if have < to:
                step(conn, existed)
        conn.execute(f"PRAGMA user_version = {VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return copy

