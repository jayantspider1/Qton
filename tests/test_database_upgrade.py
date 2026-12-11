"""Upgrading the database must keep every task, chat and lesson, and must be all or nothing."""
import json
import sqlite3

import pytest

from kiro.memory import migrations
from kiro.memory.store import Store

OLD = """
CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running', final TEXT DEFAULT '', parent_id INTEGER, memories_used TEXT DEFAULT '[]',
  check_result TEXT DEFAULT '', finished REAL);
CREATE TABLE steps (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, ts REAL NOT NULL,
  tool TEXT NOT NULL, args TEXT NOT NULL, decision TEXT NOT NULL, ok INTEGER NOT NULL, result_preview TEXT DEFAULT '');
CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, updated REAL NOT NULL,
  kind TEXT NOT NULL, task TEXT DEFAULT '', mistake TEXT DEFAULT '', root_cause TEXT DEFAULT '', lesson TEXT NOT NULL,
  corrective_action TEXT DEFAULT '', keywords TEXT DEFAULT '', steps TEXT DEFAULT '[]',
  scope TEXT DEFAULT 'similar_tasks', feedback_source TEXT DEFAULT 'user', validation_status TEXT DEFAULT 'verified',
  reuse_count INTEGER DEFAULT 0, success_count INTEGER DEFAULT 0, source_task_id INTEGER);
CREATE VIRTUAL TABLE memories_fts USING fts5(body, tokenize='porter unicode61');
"""


@pytest.fixture()
def old_db(tmp_path):
    """A database as KIRO 1.0 and 1.1 made it."""
    path = tmp_path / "kiro.db"
    c = sqlite3.connect(path)
    c.executescript(OLD)
    ok = json.dumps({"verified": True, "waiting_for_user": False, "problems": [], "fix_instructions": ""})
    rows = [("hi", "error", "{}", "[]"), ("draw a picture", "confirmed", ok, "[]"), ("save it", "corrected", ok, "[1]"),
            ("sort files", "unverified", ok.replace('"verified": true', '"verified": false'), "[1]"),
            ("which one?", "done", ok.replace('"waiting_for_user": false', '"waiting_for_user": true'), "[]")]
    for text, status, check, mem in rows:
        c.execute("INSERT INTO tasks(created,text,status,final,check_result,memories_used,finished) VALUES (5,?,?,'x',?,?,6)",
                  (text, status, check, mem))
    c.execute("INSERT INTO memories(created,updated,kind,lesson,keywords) VALUES (1,1,'lesson','Open the folder','save')")
    c.execute("INSERT INTO memories(created,updated,kind,lesson,validation_status) VALUES (1,1,'lesson','Idea','candidate')")
    c.execute("INSERT INTO memories_fts(rowid, body) VALUES (1,'Open the folder save')")
    c.commit()
    before = {t: c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("tasks", "memories")}
    c.close()
    return path, before


def test_upgrade_keeps_everything_and_makes_a_copy_first(old_db):
    path, before = old_db
    s = Store(path)
    for table, rows in before.items():
        now = [tuple(r[k] for k in r.keys())[:len(rows[0])] for r in s.conn.execute(f"SELECT * FROM {table} ORDER BY id")]
        assert now == rows                                          # old columns unchanged
    assert [m["id"] for m in s.search("save a file")] == [1]        # lesson search still works
    copy = sqlite3.connect(s.copy_before_upgrade)
    assert copy.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 5
    assert "outcome" not in {r[1] for r in copy.execute("PRAGMA table_info(tasks)")}    # the copy is the old version
    assert s.conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION


def test_old_tasks_get_no_invented_numbers(old_db):
    s = Store(old_db[0])
    t = {r["id"]: r for r in s.list_tasks()}
    assert [t[i]["outcome"] for i in range(1, 6)] == ["", "opinion", "opinion", "failed", "waiting"]    # never "proven"
    assert [t[i]["rating"] for i in range(1, 6)] == ["", "good", "wrong", "", ""]
    assert all(r["duration"] is None and r["tool_calls"] is None for r in t.values())
    assert s.task_usage(2) == []
    assert s.lesson_counts() == {1: {"approved": 1, "retrieved": 2}}                    # the candidate was not approved


def test_second_start_changes_nothing(old_db):
    path, _ = old_db
    s = Store(path)
    dump = list(s.conn.iterdump())
    s.close()
    s2 = Store(path)
    assert s2.copy_before_upgrade is None and list(s2.conn.iterdump()) == dump
    assert len(list((path.parent / "db_backups").iterdir())) == 1


def test_failed_upgrade_leaves_the_old_database(old_db, monkeypatch):
    path, before = old_db
    monkeypatch.setattr(migrations, "TABLES", [*migrations.TABLES, "CREATE TABLE broken ("])
    with pytest.raises(sqlite3.OperationalError):
        Store(path)
    c = sqlite3.connect(path)
    assert c.execute("SELECT * FROM tasks ORDER BY id").fetchall() == before["tasks"]
    assert c.execute("PRAGMA user_version").fetchone()[0] == 0
    c.close()
    monkeypatch.undo()
    assert len(Store(path).list_tasks()) == 5                       # the next start works


def test_database_of_a_newer_kiro_is_not_touched(tmp_path):
    path = tmp_path / "kiro.db"
    c = sqlite3.connect(path)
    c.execute("PRAGMA user_version = 99")
    c.commit()
    c.close()
    with pytest.raises(migrations.NewerDatabase):
        Store(path)


def test_your_rating_is_separate_from_the_outcome(tmp_path):
    s = Store(tmp_path / "kiro.db")
    tid = s.create_task("x", model="m", effort="low")
    s.finish_task(tid, "done", "ok", {}, {"outcome": "proven", "tool_calls": 2, "not_a_column": 1})
    s.rate_task(tid, "wrong", "button")
    t = s.get_task(tid)
    assert (t["outcome"], t["rating"], t["status"], t["tool_calls"]) == ("proven", "wrong", "corrected", 2)
