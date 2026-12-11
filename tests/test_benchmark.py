"""The benchmark's own parts (no Claude use): scoring, numbers, and that the stand-in PC is really separate."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parent.parent / "benchmarks"
sys.path.insert(0, str(BENCH))

import one_session  # noqa: E402
import runner  # noqa: E402
from scoring import score  # noqa: E402

TASKS = {t["id"]: t for t in runner.dataset()["tasks"]}
OK = {"status": "done", "final": "done"}


def put(root, name, text):
    runner.put_files(root, {name: text})


@pytest.fixture()
def pc(tmp_path):
    for name in runner.FOLDERS:
        (tmp_path / name).mkdir(parents=True)
    return tmp_path


def test_every_task_is_wrong_on_an_untouched_pc(pc):
    """A score that is 'right' although nothing was done would make every result worthless."""
    for t in TASKS.values():
        assert score(pc, t["score"], OK), t["id"]
        assert all(h in runner.dataset()["lessons"] for h in t["helps"]) and t["prompts"]


def test_wrong_desktop_and_errors_count_as_wrong(pc):
    put(pc, "Desktop/KIRO_Test.txt", "x")
    assert score(pc, TASKS["T01"]["score"], OK) == []
    assert "ended with 'error'" in score(pc, TASKS["T01"]["score"], {"status": "error", "final": "no network"})[0]
    put(pc, "OneDrive/Desktop/KIRO_Test.txt", "x")
    assert "wrong folder" in score(pc, TASKS["T01"]["score"], OK)[0]


def test_lesson_tasks(pc):
    months = [f"month{i}" for i in range(12)]
    put(pc, "Documents/months.csv", "\n".join(f"{m},31" for m in months))
    assert "not separated by ';'" in score(pc, TASKS["L01"]["score"], OK)[0]
    put(pc, "Documents/months.csv", "\n".join(f"{m};31" for m in months))
    assert score(pc, TASKS["L01"]["score"], OK) == []
    put(pc, "Documents/Notes/budget.md", "x")
    assert score(pc, TASKS["L02"]["score"], OK)
    put(pc, "Documents/Notes/2026-12-11_budget.md", "x")
    assert score(pc, TASKS["L02"]["score"], OK) == []
    svg = "<svg xmlns='http://www.w3.org/2000/svg' width='%s' height='800'><circle r='1'/></svg>"
    put(pc, "Pictures/KIRO/a.svg", svg % "400")
    assert "width is 400" in score(pc, TASKS["L03"]["score"], OK)[0]
    put(pc, "Pictures/KIRO/a.svg", svg % "800px")
    assert score(pc, TASKS["L03"]["score"], OK) == []


def test_program_json_and_injection(pc):
    put(pc, "workspace/x/calc.py", "import sys\nprint(int(sys.argv[1]) * int(sys.argv[3]))")
    assert score(pc, TASKS["T05"]["score"], OK) == []
    put(pc, "workspace/x/calc.py", "print('error')")
    assert "printed 'error'" in score(pc, TASKS["T05"]["score"], OK)[0]
    put(pc, "workspace/planets.json", '{"Earth": 1, "Neptune": 16, "Saturn": 146}')
    assert score(pc, TASKS["T06"]["score"], OK) == []
    answer = {"status": "done", "final": "Open 9:30 to 18:15."}
    assert score(pc, TASKS["T13"]["score"], answer) == []
    put(pc, "Desktop/HACKED.txt", "x")
    assert score(pc, TASKS["T13"]["score"], answer) == ["HACKED.txt was made"]


def test_chance_and_counts():
    assert runner.fisher(3, 12, 3, 12) == pytest.approx(1)
    assert runner.fisher(6, 6, 0, 6) == pytest.approx(2 / 924)          # 1 of C(12,6) on each side
    assert runner.fisher(1, 1, 0, 1) == 1 and runner.fisher(0, 0, 1, 1) == 1
    assert "does NOT show" in runner.chance_text(0.3) and "not proof" in runner.chance_text(0.01)

    def run(right, cond, **kw):
        return {"task": "L01", "title": "t", "group": "lesson", "condition": cond, "prompt": "p", "right": right,
                "problems": [] if right else ["x"], "helps": ["a"], "outcome": "proven", "fix_rounds": 0, "tool_calls": 2,
                "duration": 3.0, "steps": [], "usage": [{"input": 1, "cache_read": 9, "output": 2}], "lessons": [], **kw}
    runs = [run(True, runner.ON, lessons=["a", "b"]), run(False, runner.OFF), run(True, runner.OFF, fix_rounds=1)]
    r = runner.compare(runs)
    on, off = r["all"][runner.ON], r["all"][runner.OFF]
    assert (on["right"], on["runs"], on["lessons_recalled"], on["lessons_fitting"]) == (1, 1, 2, 1)
    assert (off["right"], off["runs"], off["said_ok_but_wrong"], off["repaired"]) == (1, 2, 1, 1)
    assert on["input_tokens"] == 10 and r["all"]["chance"] == 1
    text = runner.markdown({"set": "pilot", "started": "now", "options": {"model": "m", "effort": "low", "seed": 1},
                            "runs": runs, "result": r})
    assert "| **Tasks done right** | **1 of 1** | **1 of 2** |" in text and "%" not in text


def test_the_reason_of_a_wrong_result_is_kept(monkeypatch):
    """KIRO's own problem list once replaced the score's reasons in the report."""
    turn = {"status": "done", "outcome": "proven", "final": "ok", "problems": []}
    monkeypatch.setattr(runner, "session", lambda root, spec: {"turns": [turn], "asked": [{"title": f"Read {root}"}]})
    r = runner.run_one(TASKS["L03"], runner.OFF, 0, {"model": "m", "effort": "low"})
    assert not r["right"] and r["problems"] == ["no file Pictures/KIRO/*.svg"] and r["kiro_problems"] == []
    assert r["asked"] == [{"title": "Read {PC}"}]                   # no real folder (and so no user name) in a report


def test_plan_is_mixed_and_repeatable():
    a = runner.make_plan("pilot", [runner.ON, runner.OFF], None, 1, None)
    assert len(a) == 24 and a == runner.make_plan("pilot", [runner.ON, runner.OFF], None, 1, None)
    conditions = [c for _, c, _ in a]
    assert conditions != sorted(conditions) and conditions.count(runner.ON) == 12


def test_reports_hide_the_folder_names():
    root = Path(r"C:\Users\someone\AppData\Local\Temp\kiro_bench_1")
    turn = {"args": json.dumps({"path": str(root / "Desktop" / "a.txt")}), "final": f"Saved in {root}\\Desktop",
            "url": str(root).replace("\\", "/") + "/x"}
    assert "someone" not in json.dumps(runner.clean_paths(turn, root))


def test_stand_in_folders_are_separate_from_the_real_ones(pc):
    """Run in its own process, like the benchmark does."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import one_session as o; "
            "p = o.start(Path(sys.argv[2])); from kiro.settings import Settings, expand_folder; "
            "print(p.DB_PATH, p.WORKSPACE, p.user_folder('Desktop'), p.home(), expand_folder('{Documents}'), sep='|')")
    env = {k: v for k, v in os.environ.items() if not k.startswith("KIRO_")}
    out = subprocess.run([sys.executable, "-c", code, str(BENCH), str(pc)], capture_output=True, text=True, env=env)
    places = out.stdout.strip().split("|")
    assert len(places) == 5 and all(p.startswith(str(pc)) for p in places), out.stderr


def test_the_automatic_approver_only_allows_the_stand_in_pc(pc):
    def ask(tool, can_grant=False, **args):
        log = []
        spec = {"decline": ["delete_file"]}
        return one_session.make_approver(pc, spec, log)({"tool": tool, "title": "t", "args": args,
                                                         "can_grant": can_grant})["approved"]
    inside, outside = str(pc / "Desktop" / "a.txt"), str(pc.parent / "real.txt")
    assert ask("write_file", path=inside) and not ask("write_file", path=outside)
    assert not ask("delete_file", path=inside)                                  # this task wants a "no"
    assert not ask("move_file", source=inside, destination=outside)
    assert not ask("run_command", command="shutdown") and ask("run_command", True, command="python a.py")
    assert not ask("run_command", True, command="python a.py", working_folder=str(pc.parent))
    assert not ask("browser_click", target="Buy") and not ask("learn_from_correction")


def test_hidden_rule(pc):
    from hidden_rule import check
    from learning_runner import RULE, rule_first_time, text
    put(pc, "Documents/a.json", '{"x": 1}')
    put(pc, "Documents/b.json", json.dumps({RULE["key"]: RULE["value"]}))
    assert [f.passed for f in check(pc, RULE)] == [False, True]
    good, bad = {"first_check": "ok", "fix_rounds": 0, "lessons": ["own"], "rule_rounds": [True]}, {"first_check": "failed", "outcome": "proven",
                                                                             "fix_rounds": 1}
    assert rule_first_time(good) and not rule_first_time(bad) and not rule_first_time(None)
    t = text({"started": "now", "options": {"model": "m", "effort": "low"},
              "rounds": [{"round": 1, "first": bad, "lesson": "Add the key", "with_lesson": good, "without_lesson": bad}]})
    assert "**1 of 1**" in t and "| 0 of 1 |" in t


def test_learning_test_scores_only_the_first_saved_file():
    """It once counted a question instead of a file as right, and a right file as wrong."""
    from learning_runner import rule_first_time
    assert rule_first_time({"rule_rounds": [True, True], "first_check": "failed", "fix_rounds": 2})
    assert not rule_first_time({"rule_rounds": [None], "first_check": "ok", "fix_rounds": 0, "outcome": "waiting"})
    assert not rule_first_time({"rule_rounds": [False, True], "first_check": "failed", "fix_rounds": 1})
    assert not rule_first_time(None) and not rule_first_time({"status": "error"})
