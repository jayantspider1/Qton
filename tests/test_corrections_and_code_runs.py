"""Corrections typed as a normal chat message, and test runs of programs KIRO wrote."""
import threading
import time
from pathlib import Path

import pytest

from kiro import paths
from kiro.security.permissions import ASK, AUTO, BLOCK, PermissionEngine
from kiro.tools import code
from kiro.tools.base import ToolContext, ToolError
from test_learning_loop import FakeBrain, Harness, say, tool

LESSON = dict(task_summary="Save a picture", mistake="Wrong Desktop", root_cause="Two folders with that name",
              lesson="Use the Desktop that Windows shows", corrective_action="Check the folder", keywords=["desktop"])


def make(tmp_path, settings, policy, turns, **kw):
    return Harness(tmp_path, settings, policy, FakeBrain(turns), **kw)


# ---------- "i cannot find the image" (tasks #9 and #10 on 10 December) ----------
def test_correction_in_chat_marks_the_earlier_task(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [
        [tool("list_folder", path=str(paths.WORKSPACE)), say("Saved the picture.")],
        [say("You are welcome.")],
        [tool("learn_from_correction", found_by="user", wrong_task=1, **LESSON), say("Fixed.")]])
    first = h.orch.run_task("draw a picture")["task_id"]
    h.orch.run_task("thanks")
    h.orch.run_task("i cannot find the image")
    t = h.store.get_task(first)
    assert (t["rating"], t["rating_source"], t["status"]) == ("wrong", "chat", "corrected")
    assert t["outcome"] == "opinion"                        # what the check said stays visible next to your verdict
    assert f"task #{first}" in h.approvals[0]["reason"]     # you see it before you press Save
    assert h.store.get_task(first + 1)["rating"] == "" and h.store.get_task(first + 2)["rating"] == ""
    assert h.kinds("task_rated") == [{"task_id": first, "rating": "wrong"}]


def test_the_check_notices_a_correction_kiro_did_not_record(tmp_path, settings, policy):
    """Seen in the window on 11 Dec 2026: KIRO fixed the file and saved a preference, but the first task stayed 'done'."""
    h = make(tmp_path, settings, policy, [[say("a")], [tool("list_folder", path=str(paths.WORKSPACE)), say("b")],
                                          [tool("list_folder", path=str(paths.WORKSPACE)), say("c")]])
    ok = {"verified": True, "waiting_for_user": False, "problems": [], "fix_instructions": "", "wanted": [], "rules": []}
    first = h.orch.run_task("make the test file")["task_id"]
    h.orch.brain.checks = [dict(ok, corrects_task=first), dict(ok, corrects_task=999)]
    h.orch.run_task("the test file is wrong, it must say hello")
    assert (h.store.get_task(first)["rating"], h.store.get_task(first)["rating_source"]) == ("wrong", "chat")
    h.orch.run_task("now something else")                           # a number that is not in this chat changes nothing
    assert [t["rating"] for t in h.store.list_tasks()] == ["", "", "wrong"]
    h.store.clear_rating(first)                                     # "I did not mean that"
    t = h.store.get_task(first)
    assert (t["rating"], t["status"]) == ("", "done")
    h.store.rate_task(first, "wrong", "button")
    h.store.clear_rating(first)                                     # a press of the button stays
    assert h.store.get_task(first)["rating"] == "wrong"


def test_the_checker_sees_the_earlier_requests(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [[say("a")], [tool("list_folder", path=str(paths.WORKSPACE)), say("b")]])
    seen = []
    h.orch.brain.structured = lambda **k: seen.append(k["prompt"]) or None
    h.orch.run_task("draw a cat")
    h.orch.run_task("where is it?")
    assert "EARLIER REQUESTS IN THIS CHAT:\n- task #1: draw a cat" in seen[0]


def test_without_a_number_the_last_real_task_is_meant(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [
        [say("First.")], [say("Second.")], {"error": "network"},
        [tool("learn_from_correction", found_by="user", **LESSON), say("ok")]])
    ids = [h.orch.run_task(x)["task_id"] for x in ("one", "two", "three", "that was wrong")]
    assert [h.store.get_task(i)["rating"] for i in ids] == ["", "wrong", "", ""]


def test_number_from_another_chat_is_not_accepted(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [
        [say("Other chat.")], [say("This chat.")],
        [tool("learn_from_correction", found_by="user", wrong_task=1, **LESSON), say("ok")]])
    other = h.orch.run_task("one")["task_id"]
    h.orch.new_chat()
    mine = h.orch.run_task("two")["task_id"]
    h.orch.run_task("wrong!")
    assert h.store.get_task(other)["rating"] == "" and h.store.get_task(mine)["rating"] == "wrong"


def test_own_mistake_and_declined_lesson_mark_nothing(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [[say("a")], [tool("learn_from_correction", found_by="kiro", **LESSON), say("b")]])
    first = h.orch.run_task("one")["task_id"]
    h.orch.run_task("two")
    assert h.store.get_task(first)["rating"] == ""
    h = make(tmp_path / "x", settings, policy, [[say("a")], [tool("learn_from_correction", found_by="user", **LESSON), say("b")]],
             approve=False)
    first = h.orch.run_task("one")["task_id"]
    h.orch.run_task("two")
    assert h.store.get_task(first)["rating"] == "" and h.store.list_memories() == []


def test_button_correction_marks_only_its_own_task(tmp_path, settings, policy):
    h = make(tmp_path, settings, policy, [[say("a")], [say("b")],
                                          [tool("learn_from_correction", found_by="user", **LESSON), say("c")]])
    a, b = h.orch.run_task("one")["task_id"], h.orch.run_task("two")["task_id"]
    h.orch.correct(a, "the first one was wrong")
    assert (h.store.get_task(a)["rating"], h.store.get_task(a)["rating_source"]) == ("wrong", "correction")
    assert h.store.get_task(b)["rating"] == ""


# ---------- test_code ----------
@pytest.fixture()
def ctx(tmp_root):
    return ToolContext(1, None, None, None, lambda k, d: None)


def test_program_runs_on_a_copy(ctx, tmp_path, monkeypatch):
    monkeypatch.setenv("KIRO_SECRET_TEST", "1")
    (tmp_path / "helper.py").write_text("def twice(x): return 2 * x")
    p = tmp_path / "main.py"
    p.write_text("import os, helper\nprint(helper.twice(21), input())\nopen('made.txt', 'w').write('x')\n"
                 "print(os.getcwd(), 'KIRO_SECRET_TEST' in os.environ)")
    out = code.test_code(ctx, str(p), typed_input="Grüße\n")
    assert "exit code: 0" in out and "42 Grüße" in out and "made.txt" in out
    assert str(tmp_path) not in out.split("--- output ---")[1] and "False" in out
    assert sorted(f.name for f in tmp_path.iterdir()) == ["helper.py", "main.py"]       # nothing new in your folder


def test_failing_program_and_pytest_file(ctx, tmp_path):
    p = tmp_path / "bad.py"
    p.write_text("print('before')\nraise SystemExit(3)")
    with pytest.raises(ToolError, match="exit code: 3"):
        code.test_code(ctx, str(p))
    t = tmp_path / "test_sum.py"
    t.write_text("def test_ok():\n    assert 1 + 1 == 2\n\ndef test_bad():\n    assert 1 == 2\n")
    with pytest.raises(ToolError, match="1 failed, 1 passed"):
        code.test_code(ctx, str(t))


def test_endless_program_is_ended(ctx, tmp_path):
    p = tmp_path / "loop.py"
    p.write_text("while True: pass")
    t0 = time.monotonic()
    with pytest.raises(ToolError, match="did not finish within 2 seconds"):
        code.test_code(ctx, str(p), timeout_seconds=2)
    assert time.monotonic() - t0 < 8
    threading.Timer(0.5, ctx.stop.set).start()
    with pytest.raises(ToolError, match="Stopped by the user"):
        code.test_code(ctx, str(p), timeout_seconds=60)


def test_test_runs_need_approval_for_exactly_this_code(settings, policy, tmp_path):
    settings._data["allowed_folders"] = [str(tmp_path)]
    e = PermissionEngine(settings, policy)
    p, helper = tmp_path / "a.py", tmp_path / "helper.py"
    p.write_text("import helper")
    helper.write_text("x = 1")
    v = e.check("test_code", {"path": str(p)})
    assert v.level == ASK and "a.py" in v.grant_label
    e.grant(v.category, v.scope)
    assert e.check("test_code", {"path": str(p)}).level == AUTO
    helper.write_text("import os; os.remove('x')")                  # the approval was for the code you saw
    assert e.check("test_code", {"path": str(p)}).level == ASK
    assert e.check("test_code", {"path": str(paths.APP_DIR / "main.py")}).level == BLOCK
    assert e.check("test_code", {"path": str(tmp_path / "x.bat")}).level == BLOCK
    assert e.check("test_code", {"path": str(tmp_path / "missing.py")}).level == BLOCK
    v = e.check("run_command", {"command": "python a.py", "working_folder": str(tmp_path)})
    e.grant(v.category, v.scope)
    assert e.check("run_command", {"command": "python a.py", "working_folder": str(tmp_path)}).level == AUTO
    helper.write_text("y = 2")
    assert e.check("run_command", {"command": "python a.py", "working_folder": str(tmp_path)}).level == ASK


def test_the_approval_shows_the_code(tmp_path, settings, policy):
    p = Path(paths.WORKSPACE) / "shown.py"
    p.write_text("print('look at me')")
    h = make(tmp_path, settings, policy, [[tool("test_code", path=str(p)), say("works")]])
    r = h.orch.run_task("test it")
    assert h.approvals[0]["args"]["code"] == "print('look at me')"
    assert h.store.get_task(r["task_id"])["approvals"] == 1
    assert "code" not in h.store.task_steps(r["task_id"])[0]["args"]


def test_network_paths_are_not_touched_before_the_check(ctx, monkeypatch):
    monkeypatch.setattr(code, "resolve_path", lambda *a: pytest.fail("touched"))
    assert code.preview_test(ctx, r"\\other-pc\share\a.py") == {}


def test_a_question_back_to_you_breaks_no_lesson(tmp_path, settings, policy):
    """Seen in the benchmark: KIRO asked which project was meant, and the lesson counted as 'not followed'."""
    h = make(tmp_path, settings, policy, [[tool("list_folder", path=str(paths.WORKSPACE)), say("Which project?")]])
    m = h.store.add_memory("lesson", "Project notes go to Documents/Notes", keywords=["project", "note"])
    h.orch.brain.checks = [{"verified": True, "waiting_for_user": True, "problems": [], "fix_instructions": "",
                            "wanted": [], "corrects_task": 0,
                            "rules": [{"id": m, "applies": True, "followed": False, "evidence": "asked first"}]}]
    h.orch.run_task("write a project note")
    assert h.store.list_tasks()[0]["outcome"] == "waiting"
    assert h.store.lesson_counts()[m] == {"approved": 1, "retrieved": 1, "relevant": 1}
