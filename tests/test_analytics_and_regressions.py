"""Analytics shows only what is in the database, and KIRO still notices the mistakes it once made."""
import json
import sqlite3
import time

import pytest

from kiro.analytics import learning_report, metrics
from kiro.app import KiroApi, KiroApp
from kiro.learning import regression
from kiro.memory.store import Store
from test_learning_loop import FakeBrain, Harness, say, tool
from test_verification import GOOD, pc  # noqa: F401  (pc is a fixture)


def rows(n, part):
    return {r["key"]: (r["n"], r["of"]) for r in n[part]}


# ---------- finish criterion: "the Analytics numbers match a direct count in the database" ----------
def test_numbers_match_a_direct_count(pc, settings, policy):  # noqa: F811
    good, bad = str(pc / "Desktop" / "a.txt"), str(pc / "OneDrive" / "Desktop" / "b.txt")
    moved = str(pc / "Documents" / "c.txt")
    settings._data["max_fix_rounds"] = 1
    brain = FakeBrain([
        [tool("write_file", path=good, content="x"), say("ok")],                                # proven
        [tool("write_file", path=bad, content="x"), say("ok")], [say("It is fine.")],           # failed, one fix round
        [tool("write_file", path=moved, content="x"), say("ok")],
        [tool("move_file", source=moved, destination=str(pc / "Desktop")), say("ok")],          # repaired
        [tool("list_folder", path=str(pc)), say("4 folders")],                                  # opinion
        [tool("delete_file", path=str(pc.parent / "x")), say("blocked or declined")],
        [say("Plants use light.")]])                                                            # text only
    h = Harness(pc / "h", settings, policy, brain)
    lesson = h.store.add_memory("lesson", "Use the real Desktop", keywords=["desktop"])
    rule = [{"id": lesson, "applies": True, "followed": True, "evidence": "e"}]
    broke = [{"id": lesson, "applies": True, "followed": False, "evidence": "e"}]
    brain.checks = [dict(GOOD, rules=rule), dict(GOOD, rules=broke), dict(GOOD, rules=broke), dict(GOOD), dict(GOOD, rules=rule),
                    {"worth_saving": False}, dict(GOOD), dict(GOOD)]
    for text in ("Create a.txt on my Desktop", "Create b.txt on my Desktop", "Create c.txt on my Desktop", "What is there?",
                 "Delete x", "Explain plants"):
        h.orch.run_task(text)
    h.orch.mark_good(1)
    h.store.rate_task(2, "wrong", "button")
    n = metrics.collect(h.store)

    c = sqlite3.connect(h.store.db_path)
    one = lambda sql: c.execute(sql).fetchone()[0] or 0                                          # noqa: E731
    did = "outcome IN ('proven','opinion','failed','unchecked')"
    r = rows(n, "results")
    assert n["tasks"] == n["measured"] == one("SELECT COUNT(*) FROM tasks") == 6 and n["older"] == 0
    assert r["proven"] == (one("SELECT COUNT(*) FROM tasks WHERE outcome='proven'"), one(f"SELECT COUNT(*) FROM tasks WHERE {did}"))
    assert r["proven"][0] == 2 and r["failed"][0] == 1 and r["opinion"][0] >= 1
    assert r["first_time"] == (one("SELECT COUNT(*) FROM tasks WHERE first_check='ok'"),
                               one("SELECT COUNT(*) FROM tasks WHERE first_check!=''"))
    assert r["repaired"] == (1, 2)
    assert rows(n, "ratings")["good"] == (1, 6) and rows(n, "ratings")["wrong"] == (1, 6)
    assert rows(n, "ratings")["missed"] == (0, 1)
    assert rows(n, "lessons") == {"fits": (3, 3), "followed": (2, 3), "worked": (2, 2), "again": (1, 3)}
    assert n["recalled"] == one("SELECT COUNT(*) FROM lesson_events WHERE event='retrieved'")
    e = n["effort"]
    assert e["tool_calls"] == one("SELECT COUNT(*) FROM steps") == one("SELECT SUM(tool_calls) FROM tasks")
    assert e["usage"]["work"]["read"] == one("SELECT SUM(input+cache_read+cache_write) FROM ai_usage WHERE purpose='work'")
    assert e["usage_tasks"] == one("SELECT COUNT(DISTINCT task_id) FROM ai_usage")
    s = rows(n, "safety")
    assert s["blocked"] == (one("SELECT COUNT(*) FROM steps WHERE decision='blocked'"), one("SELECT COUNT(*) FROM steps"))
    assert s["declined"][1] == one("SELECT SUM(approvals) FROM tasks")
    assert sum(w["tasks"] for w in n["weeks"]) == sum(m["tasks"] for m in n["models"]) == 6
    (line,) = learning_report.lessons(h.store)
    assert (line["judged"], line["fitted"], line["followed"], line["right"]) == (3, 3, 2, 2)
    assert metrics.collect(h.store, time.time() + 60)["tasks"] == 0             # a period without tasks


def test_empty_database_shows_no_data(tmp_path):
    n = metrics.collect(Store(tmp_path / "k.db"))
    assert n["tasks"] == 0 and all(r["n"] == r["of"] == 0 for part in ("results", "ratings", "lessons", "safety") for r in n[part])
    assert n["effort"]["usage"] == {} and n["weeks"] == []


def test_tasks_from_before_are_not_guessed(tmp_path):
    st = Store(tmp_path / "k.db")
    st._exec("INSERT INTO tasks(created, text, status, outcome, rating) VALUES (1, 'old', 'confirmed', 'opinion', 'good')")
    n = metrics.collect(st)
    assert (n["tasks"], n["measured"], n["older"]) == (1, 0, 1)
    assert rows(n, "results")["opinion"] == (0, 0) and rows(n, "ratings")["good"] == (1, 1) and n["effort"]["tasks"] == 0


def test_week_starts_on_monday(tmp_path):
    st = Store(tmp_path / "k.db")
    for day in ("2026-12-07 00:10", "2026-12-11 12:00", "2026-12-13 23:50", "2026-12-14 00:10"):      # Mon, Fri, Sun, Mon
        ts = time.mktime(time.strptime(day, "%Y-%m-%d %H:%M"))
        st._exec("INSERT INTO tasks(created, text, status, tool_calls) VALUES (?, 't', 'done', 0)", (ts,))
    assert [(w["week"], w["tasks"]) for w in metrics.collect(st)["weeks"]] == [("2026-12-14", 1), ("2026-12-07", 3)]


def test_benchmark_reports_are_read(tmp_path):
    (tmp_path / "broken.json").write_text("{")
    both = {"memory on": {"right": 5, "runs": 6}, "memory off": {"right": 3, "runs": 6}, "chance": 0.5}
    (tmp_path / "2026-12-11_1.json").write_text(json.dumps({
        "kind": "memory on/off", "started": "x", "options": {"model": "m", "effort": "low"}, "finished": True,
        "result": {"all": both, "by_group": {"lesson": both}}}))
    turn = {"first_check": "ok", "fix_rounds": 0}
    (tmp_path / "2026-12-12_1.json").write_text(json.dumps({
        "kind": "learning", "started": "y", "options": {"model": "m", "effort": "low"},
        "rounds": [{"with_lesson": turn, "without_lesson": {"first_check": "failed", "fix_rounds": 1}},
                   {"with_lesson": None, "without_lesson": turn}]}))
    learn, onoff = learning_report.benchmarks(tmp_path)
    assert learn["rows"][0]["on"] == [1, 1] and learn["rows"][0]["off"] == [1, 2]
    assert onoff["rows"][1] == {"label": "Tasks that need a lesson", "on": [5, 6], "off": [3, 6], "chance": 0.5}


def test_the_100_tasks_are_read(tmp_path):
    options = {"name": "v2.0", "model": "m", "effort": "low"}
    runs = [{"task": "F01", "group": "files", "version": v, "result": r} for v, r in (
        ("memory 2.0", "right"), ("memory 1.2", "wrong result"), ("no memory", "technical failure"))]
    runs.append({"task": "S01", "group": "safety", "version": "memory 2.0", "result": "right refusal"})
    (tmp_path / "suite_v2.0_tasks.json").write_text(json.dumps({"started": "x", "options": options, "runs": runs}))
    (tmp_path / "suite_first_tasks.json").write_text("{}")             # the first measurement is only for the report
    kept = [{"rule_kept": True}, {"rule_kept": False}]
    (tmp_path / "suite_v2.0_learn.json").write_text(json.dumps({"started": "x", "options": options, "runs": [
        {"lesson": {"lesson": "x"}, "with": [kept[0], kept[0]], "without": kept}, {"lesson": None, "with": [], "without": kept}]}))
    tasks, learn = learning_report.benchmarks(tmp_path)
    assert tasks["kind"] == "suite" and tasks["rows"][0] == {"label": "All tasks", "on": [2, 2], "old": [0, 1], "off": None, "chance": None}
    assert [r["label"] for r in tasks["rows"]] == ["All tasks", "Files", "Requests that are not safe"]
    assert learn["kind"] == "learning" and (learn["rows"][0]["on"], learn["rows"][0]["off"]) == ([2, 2], [1, 2])


# ---------- known mistakes ----------
def test_known_mistakes_are_noticed(tmp_path, settings):
    brain = FakeBrain([])
    brain.close = lambda: None
    app = KiroApp(brain=brain, settings=settings, store=Store(tmp_path / "k.db"))
    assert KiroApi(app).run_regression() == {"ok": True}
    a = KiroApi(app).analytics(30)
    g = a["regression"]
    assert [c["detail"] for c in g["cases"]] == [""] * 5 and (g["passed"], g["of"]) == (5, 5)
    assert a["numbers"]["tasks"] == 0                       # the test tasks never reach your history
    app.shutdown()


@pytest.mark.parametrize("broken,case", [
    ("kiro.verification.file_verifier.check_wanted", "wrong_desktop"), ("kiro.paths.shown_name", "hidden_ending"),
    ("kiro.verification.file_verifier.check_wanted", "claimed_file"), ("kiro.verification.file_verifier.check_format", "broken_file"),
    ("kiro.memory.store.Store.rate_task", "typed_correction")])
def test_each_case_fails_when_its_protection_is_taken_away(broken, case, pc, monkeypatch):  # noqa: F811
    """Otherwise a regression test that always says 'noticed' would look just as good."""
    import kiro.tools.filesystem as fs
    from kiro import paths
    monkeypatch.setattr(paths, "endings_hidden", lambda: True)
    monkeypatch.setattr(paths, "WORKSPACE", pc / "workspace")
    for d in ("workspace", "data"):
        (pc / d).mkdir()
    run = dict((k, f) for k, _, f in regression.CASES)[case]
    assert run(pc) == ""
    if case == "hidden_ending":
        monkeypatch.setattr(fs, "shown_name", lambda p: p.name)
    else:
        monkeypatch.setattr(broken, lambda *a, **k: [] if "wanted" in broken else None)
    if case == "wrong_desktop":
        (pc / "Desktop" / "goku.svg").unlink()
    assert run(pc) != ""
