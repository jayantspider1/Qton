"""Database upgrades. Tasks, chats and approved lessons are always kept.

Before an existing database is changed, a full copy goes to data\\db_backups. The change itself is all or nothing:
if one step fails, the database stays exactly as it was.

Version 2 (KIRO 1.2): what really happened in a task (time, tool calls, fix rounds), what Python found out
(verifications), Claude's token use (ai_usage), and what became of a lesson (lesson_events). For older tasks the new
numbers stay empty: KIRO did not measure them, so it does not invent them.
"""
import json
import sqlite3
import time
from pathlib import Path

VERSION = 2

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
        columns = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        for name, kind in TASK_COLUMNS.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {kind}")
        for sql in TABLES:
            conn.execute(sql)
        if existed:
            _fill_from_history(conn)
        conn.execute(f"PRAGMA user_version = {VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return copy

