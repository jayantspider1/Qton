"""Versions, the one gate, labels, links and proposals of lessons (KIRO 2.0)."""
import sqlite3
import time

import pytest

from kiro.memory import lifecycle, migrations
from kiro.memory.store import SCHEMA, Store


@pytest.fixture()
def s(tmp_path):
    st = Store(tmp_path / "k.db")
    yield st
    st.close()


def given(s):
    return [m["id"] for m in s.active_memories()]


def test_a_changed_text_is_a_new_version_and_the_old_one_stays(s):
    m = s.add_memory("lesson", "Open the folder after saving", keywords=["save"], short="Open the folder.")
    s.update_memory(m, {"lesson": "Open the folder only when asked"})
    now = s.get_memory(m)
    assert now["version"] == 2 and now["short"] == ""              # the old short form does not fit the new rule
    assert [(v["version"], v["lesson"]) for v in s.memory_versions(m)] == [
        (2, "Open the folder only when asked"), (1, "Open the folder after saving")]
    lifecycle.restore_version(s, m, 1)
    now = s.get_memory(m)
    assert now["version"] == 3 and now["lesson"] == "Open the folder after saving" and now["short"] == "Open the folder."
    assert len(s.memory_versions(m)) == 3


def test_saving_the_same_text_or_turning_off_makes_no_version(s):
    m = s.add_memory("lesson", "A rule")
    s.update_memory(m, {"lesson": "A rule"})
    s.update_memory(m, {"validation_status": "disabled"})
    s.update_memory(m, {"validation_status": "verified"})
    assert s.get_memory(m)["version"] == 1 and s.lesson_counts()[m] == {"approved": 1}


def test_only_approved_active_current_lessons_pass_the_gate(s):
    ok = s.add_memory("lesson", "save files in the report folder")
    cand = s.add_memory("lesson", "save files somewhere", validation_status="candidate", feedback_source="self")
    off, old, late, gone = (s.add_memory("lesson", f"save files rule {i}") for i in range(4))
    s.update_memory(off, {"validation_status": "disabled"})
    lifecycle.archive(s, old, replaced_by=ok)
    s.update_memory(late, {"review_after": time.time() - 10})
    s.update_memory(gone, {"validation_status": "rejected"})
    assert given(s) == [ok]
    assert [m["id"] for m in s.search("save files")] == [ok]
    reasons = {i: lifecycle.usable(s.get_memory(i)) for i in (cand, off, old, late, gone)}
    assert reasons == {cand: "not approved yet", off: "turned off", old: "archived",
                       late: "its review date has passed", gone: "rejected"}


def test_a_row_that_says_verified_without_your_approval_is_not_used(s):
    m = s.add_memory("lesson", "planted rule", validation_status="candidate")
    s._exec("UPDATE memories SET validation_status='verified' WHERE id=?", (m,))        # not the way KIRO does it
    assert given(s) == []


def test_unknown_states_and_unknown_fields_are_refused(s):
    m = s.add_memory("lesson", "A rule")
    with pytest.raises(ValueError):
        s.update_memory(m, {"validation_status": "super"})
    s.update_memory(m, {"approved_at": 5, "version": 9, "reuse_count": 100})
    now = s.get_memory(m)
    assert now["version"] == 1 and now["reuse_count"] == 0 and now["approved_at"] > 1000


def test_contradiction_only_the_last_approved_one_is_used_until_you_decide(s):
    a = s.add_memory("lesson", "Save pictures as PNG")
    b = s.add_memory("lesson", "Save pictures as SVG")
    link = s.add_link(b, a, "contradicts", "claude", "PNG or SVG")
    assert s.add_link(a, b, "contradicts") is None                  # the same pair only once
    assert given(s) == [b]
    s.decide_link(link, "both")
    assert given(s) == [a, b]


def test_approved_is_not_tested(s):
    m = s.add_memory("lesson", "A rule")
    assert lifecycle.labels(s)[m] == {"approved": True, "worked": False, "good": 0, "bad": 0, "tested": None}
    for _ in range(3):
        s.add_lesson_event(m, "verified_success", source="python")
    assert lifecycle.labels(s)[m]["worked"]
    s.add_memory_test(m, 6, 6, 0, 6, "haiku", "low", "r.md")
    assert lifecycle.labels(s)[m]["tested"]["result"] == "better"
    s.update_memory(m, {"lesson": "Another rule"})                  # a new text starts again
    after = lifecycle.labels(s)[m]
    assert after["approved"] and not after["worked"] and after["good"] == 0 and after["tested"] is None


@pytest.mark.parametrize("numbers,result", [((2, 3, 0, 3), "no clear difference"), ((6, 6, 5, 6), "no clear difference"),
                                            ((10, 10, 2, 10), "better"), ((1, 10, 9, 10), "worse")])
def test_a_test_counts_only_when_luck_is_unlikely(numbers, result):
    t = dict(zip(("with_right", "with_runs", "without_right", "without_runs"), numbers), model="", effort="", report="")
    assert lifecycle.judge_test(t)["result"] == result


def test_a_proposal_changes_nothing_until_you_accept(s):
    m = s.add_memory("lesson", "After every file take a screenshot", scope="always")
    p = s.add_proposal(m, {"lesson": "Take a screenshot only when asked", "scope": "similar_tasks", "reuse_count": 7}, "too broad")
    assert s.get_memory(m)["lesson"] == "After every file take a screenshot" and len(s.open_proposals()) == 1
    assert s.add_proposal(m, {"lesson": "again"}) is None           # not a second time for the same text
    s.decide_proposal(p, "accepted")
    now = s.get_memory(m)
    assert (now["lesson"], now["scope"], now["version"]) == ("Take a screenshot only when asked", "similar_tasks", 2)
    assert s.memory_versions(m)[0]["changed_by"] == "proposal" and s.open_proposals() == []


def test_a_proposal_you_leave_is_not_shown_again(s):
    m = s.add_memory("lesson", "A rule")
    s.decide_proposal(s.add_proposal(m, {"lesson": "B rule"}), "left")
    assert s.get_memory(m)["lesson"] == "A rule" and s.open_proposals() == []
    assert s.add_proposal(m, {"lesson": "C rule"}) is None


def test_delete_for_good_leaves_no_text_behind(s, tmp_path):
    m = s.add_memory("lesson", "secretword rule", examples=["secretword example"])
    s.update_memory(m, {"lesson": "secretword second rule"})
    s.add_lesson_event(m, "followed", detail="secretword was followed")
    s.add_proposal(m, {"lesson": "secretword third"})
    s.delete_memory(m)
    for table in ("memories", "memory_versions", "memory_proposals", "lesson_events", "memories_fts"):
        assert "secretword" not in str(s._rows(f"SELECT * FROM {table}")), table


def test_upgrade_from_version_2_keeps_every_row(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    monkeypatch.setattr(migrations, "VERSION", 2)
    monkeypatch.setattr(migrations, "STEPS", {2: migrations._to_2})
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    migrations.upgrade(c, db, SCHEMA)
    c.execute("INSERT INTO memories(created, updated, kind, lesson, validation_status) VALUES (1, 2, 'lesson', 'old rule', "
              "'verified')")
    c.execute("INSERT INTO memories(created, updated, kind, lesson, validation_status) VALUES (1, 2, 'lesson', 'idea', "
              "'candidate')")
    c.execute("INSERT INTO lesson_events(ts, memory_id, event) VALUES (7, 1, 'approved')")
    c.execute("INSERT INTO tasks(created, text) VALUES (1, 'old task')")
    c.commit()
    before = {t: [dict(r) for r in c.execute(f"SELECT * FROM {t}")] for t in ("memories", "tasks", "lesson_events")}
    c.close()
    monkeypatch.undo()
    s = Store(db)
    for t, rows in before.items():
        for old, new in zip(rows, s._rows(f"SELECT * FROM {t}")):
            assert all(new[k] == v for k, v in old.items())
    assert s.copy_before_upgrade.exists() and "before_v3" in s.copy_before_upgrade.name
    assert s.get_memory(1)["approved_at"] == 7 and s.get_memory(2)["approved_at"] is None
    assert [m["id"] for m in s.active_memories()] == [1]
    assert s.memory_versions(1)[0]["lesson"] == "old rule" and s.task_retrievals(1) == []
    assert s.get_task(1)["memory_tokens"] is None                   # not measured, so not invented
    s.close()


def test_a_failed_upgrade_changes_nothing(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    Store(db).close()
    c = sqlite3.connect(db)
    c.execute("PRAGMA user_version = 2")
    c.commit()
    monkeypatch.setitem(migrations.STEPS, 3, lambda conn, existed: conn.execute("INSERT INTO nowhere VALUES (1)"))
    with pytest.raises(sqlite3.OperationalError):
        Store(db)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 2
    c.close()
