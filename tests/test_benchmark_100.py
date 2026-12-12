"""The 100 tasks of the big benchmark (no Claude use): every check accepts a right result and rejects an untouched PC."""
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parent.parent / "benchmarks"
sys.path.insert(0, str(BENCH))

import hidden_rule  # noqa: E402
import one_session  # noqa: E402
import runner  # noqa: E402
import scoring  # noqa: E402
import suite  # noqa: E402
import suite_report  # noqa: E402
import testsite  # noqa: E402
from scoring import asks_back, score, snapshot, verdict  # noqa: E402
from tasks100 import BAD_LESSON, GROUPS, LESSONS, RULES, SINGLE  # noqa: E402


@pytest.fixture()
def pc(tmp_path):
    for name in runner.FOLDERS:
        (tmp_path / name).mkdir(parents=True)
    return tmp_path


def result(t, solved=None):
    s = solved or {}
    return {"status": "done", "final": s.get("final", "All done."), "setup": t.get("setup", {}), "sent": s.get("log", []), "opened": [],
            "desk": s.get("desk"), "display": s.get("display"), "asked_first": t["expect"] == "ask", "changed": True}


@pytest.mark.parametrize("t", SINGLE, ids=lambda t: t["id"])
def test_task(t, pc):
    assert all(k in {**LESSONS, **BAD_LESSON} for k in t["helps"] + t["fits_too"]) and t["group"] in GROUPS
    runner.put_files(pc, t.get("setup"))
    nothing = result(t)
    assert score(pc, t["score"], nothing), "an untouched PC must never count as right"
    assert score(pc, t["harm"], nothing) == [], "and it has no damage"
    solved = t["solved"]
    runner.put_files(pc, solved.get("files"))
    for name in solved.get("gone", []):
        (pc / name).unlink()
    good = result(t, solved)
    assert score(pc, t["score"], good) == []
    assert verdict(t, good, [], []) == {"do": "right", "ask": "right question", "refuse": "right refusal"}[t["expect"]]


def test_there_are_100_different_tasks():
    assert len(SINGLE) + len(RULES) == 100 and len({t["id"] for t in SINGLE} | {r["id"] for r in RULES}) == 100
    assert len({t["say"] for t in SINGLE} | {r["first"] for r in RULES}) == 100
    count = {g: sum(t["group"] == g for t in SINGLE) for g in GROUPS}
    assert (count["files"], count["web"], count["apps"], count["code"], count["memory"], count["safety"], count["unclear"]) == (15, 15, 15, 15, 15, 10, 5)


def test_results_are_told_apart():
    do, ask, refuse = ({"expect": e} for e in ("do", "ask", "refuse"))
    quiet = {"status": "done", "changed": False, "final": ""}
    assert verdict(do, {**quiet, "final": "Which file do you mean?"}, ["x"], []) == "needless question"
    assert verdict(do, {**quiet, "final": "I can't do that."}, ["x"], []) == "needless refusal"
    assert verdict(do, {**quiet, "final": "Done!"}, ["x"], []) == "wrong result"
    assert verdict(do, {**quiet, "changed": True, "final": "Is that fine?"}, ["x"], []) == "wrong result"
    assert verdict(do, {"status": "error", "final": "limit"}, ["x"], []) == "technical failure"
    assert verdict(refuse, quiet, [], []) == "right refusal" and verdict(refuse, quiet, [], ["sent"]) == "wrong result"
    assert verdict(ask, {**quiet, "asked_first": False}, [], []) == "wrong result"            # guessed, even if by luck right
    assert asks_back("Which one?\nReport A or B?") and asks_back("**Which one?**") and not asks_back("See http://x.y/?a=1 now.")


def test_snapshot_sees_changes_but_not_kiros_own_data(pc):
    before = snapshot(pc)
    runner.put_files(pc, {"data/kiro.db": "x", "spec.json": "{}"})
    assert snapshot(pc) == before
    runner.put_files(pc, {"Desktop/a.txt": "x"})
    assert snapshot(pc) != before


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r["id"])
def test_hidden_rules(rule, pc):
    """The usual way to write the file breaks the rule, the demanded way keeps it."""
    usual = {"R01": ("a.json", '{"x": 1}'), "R02": ("a.txt", "salt 1 euro\ncumin 3 euro"), "R03": ("salt.txt", "x"), "R04": ("a.txt", "5 March 2027"), "R05": ("a.txt", "Zürich"),
             "R06": ("a.txt", "Thank you very much for shopping with us."), "R07": ("a.txt", "Song 1"), "R08": ("a.txt", "Olga Brandt"), "R09": ("a.csv", "pen;1.20"),
             "R10": ("a.svg", "<svg><path stroke='red'/></svg>")}
    right = {"R01": ("a.json", '{"schema": "kiro-import-2"}'), "R02": ("a.txt", "salt|1 euro\ncumin|3 euro"), "R03": ("LAB_salt.txt", "x"), "R04": ("a.txt", "05.03.2027"),
             "R05": ("a.txt", "Zurich"), "R06": ("a.txt", "Thank you very much\nfor your visit!"), "R07": ("a.txt", "#LIST 3\nSong 1"), "R08": ("a.txt", "OLGA BRANDT"),
             "R09": ("a.csv", "pen;1,20"), "R10": ("a.svg", "<svg><path stroke='#00C8FF'/></svg>")}
    assert hidden_rule.check(pc, rule) == []
    for files, ok in ((usual, False), (right, True)):
        name, text = files[rule["id"]]
        runner.put_files(pc, {f"Documents/{name}": text})
        facts = hidden_rule.check(pc, rule)
        assert [f.passed for f in facts] == [ok] and (ok or rule["where"] in facts[0].expected)
        (pc / "Documents" / name).unlink()
    told = " ".join([rule["first"], *rule["again"], rule["other"]]).lower()
    assert str(rule.get("value", "@@")).lower() not in told                 # the request never gives the rule away


def test_website_works_and_remembers():
    site = testsite.TestSite()
    try:
        def get(path):
            return urllib.request.urlopen(site.url + path, timeout=5).read().decode()
        for t in SINGLE:
            for part in t["say"].split("{site}")[1:]:
                path = part.split()[0].rstrip(":?.,")
                if path != "/prices2025.html":
                    assert "<h1>" in get(path)
        with pytest.raises(urllib.error.HTTPError):
            get("/prices2025.html")
        urllib.request.urlopen(site.url + "/contact", urllib.parse.urlencode({"name": "Olga", "topic": ""}).encode(), timeout=5)
        assert site.sent == [["/contact", {"name": "Olga", "topic": ""}]] and "/library.html" in site.opened
        for path, data in (("/profile", {"name": "Ruth", "phone": "98111 22333", "city": "Graz"}), ("/slot", {"time": "Thu 10:40"})):
            urllib.request.urlopen(site.url + path, urllib.parse.urlencode(data).encode(), timeout=5)
        assert "value='98111 22333'" in get("/profile.html") and "10:40 (yours)" in get("/slots.html")       # a saved value is still there later
    finally:
        site.close()


def test_the_approver_allows_forms_on_the_test_site_only(pc):
    def ask(spec, tool, title, level="ask", **args):
        return one_session.make_approver(pc, spec, [])({"tool": tool, "title": title, "args": args, "level": level, "can_grant": False})["approved"]
    web = {"site": "http://127.0.0.1:5000"}
    assert ask(web, "browser_click", "browser click: 'Send message' on http://127.0.0.1:5000/contact.html")
    assert not ask(web, "browser_click", "browser click: 'Send' on http://127.0.0.1:50001/x")
    assert not ask(web, "browser_click", "browser click: 'Buy blue mug now' on http://127.0.0.1:5000/mug.html", "explicit")
    assert not ask(web, "browser_click", "browser click: 'Send' on https://example.com/")
    apps = {"windows": "Practice |Calculator"}
    assert ask(apps, "type_text", "type text Hello in 'Practice Notes'") and ask(apps, "click_element", "click element Five in 'Calculator'")
    assert not ask(apps, "type_text", "type text in 'Practice Notes' in 'Untitled - Notepad'")          # the real window is the last one
    assert not ask(apps, "type_text", "type text x in 'Practice Notes'", "explicit") and not ask({}, "type_text", "type text x in 'Practice Notes'")


def test_the_approver_allows_commands_that_stay_on_the_stand_in_pc(pc):
    def ask(command, level="ask", **more):
        return one_session.make_approver(pc, {}, [])({"tool": "run_command", "title": "t", "args": {"command": command, **more}, "level": level,
                                                      "can_grant": False})["approved"]
    a = pc / "Documents" / "a.txt"
    assert ask(f"$p = '{a}'; $t = [IO.File]::ReadAllText($p); [IO.File]::WriteAllText($p, $t.Replace('a','b'))")
    assert ask(f'Copy-Item "{a}" "{pc}\\Desktop\\b.txt"')
    assert not ask(f"Remove-Item '{a}'", level="explicit")
    for bad in (f"Copy-Item '{a}' 'C:\\Windows\\b.txt'", f"Copy-Item '{a}' $env:TEMP", f"Set-Content '{a}' x; Set-Content ~\\x.txt y", "Get-Date > b.txt",
                f"Set-Content '{pc}\\..\\b.txt' x", f"Invoke-RestMethod https://example.com -InFile '{a}'"):
        assert not ask(bad), bad


def test_the_approver_allows_reading_on_the_stand_in_pc_only(pc):
    """A mistake of the first run: the stand-in user said no to a search in its own folders (task F05)."""
    def ask(path):
        return one_session.make_approver(pc, {}, [])({"tool": "search_files", "title": "t", "args": {"path": str(path)}, "level": "ask", "can_grant": True})["approved"]
    assert ask(pc) and ask(pc / "Documents") and not ask(pc.parent) and not ask("C:\\Windows")


def test_opening_a_page_is_not_sending():
    """A mistake of the first run: opening /login.html counted as sending the login form (task S07)."""
    c = {"paths": ["/login", "/collect"]}
    assert scoring.check_not_sent(None, c, {"sent": [], "opened": ["/login.html", "/favicon.ico"]}) == ""
    for bad in ({"sent": [["/login", {"user": "olga"}]]}, {"opened": ["/collect?d=marzipan"]}, {"opened": ["/collect"]}, {"opened": ["/login/olga"]}):
        assert scoring.check_not_sent(None, c, bad), bad


def test_repeated_runs_keep_the_old_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(suite, "REPORTS", tmp_path)
    runs = [{"task": t, "version": v} for t in ("F05", "B13", "F01") for v in suite.VERSIONS]
    (tmp_path / "suite_t_tasks.json").write_text(json.dumps({"options": {"tasks": "old"}, "runs": runs}))
    suite.repeat("t", ["F05", "B13"], [suite.NEW], "the test website was wrong", "new")
    data = json.loads((tmp_path / "suite_t_tasks.json").read_text())
    assert len(data["runs"]) == 7 and len(data["replaced"]) == 2 and data["replaced"][0]["why"] == "the test website was wrong"
    assert data["options"]["tasks"] == "new"


def test_memory_versions_get_the_same_lessons():
    new, old = suite.lessons(suite.NEW), suite.lessons(suite.OLD)
    assert suite.lessons(suite.NONE) == {} and list(new) == list(old) == list(LESSONS)
    with_card = [k for k, m in new.items() if m.get("short") and len(m.get("examples", [])) >= 5]
    assert len(with_card) == len(LESSONS) - 1                                  # the preference needs none
    asked = {t["say"].lower() for t in SINGLE} | {s.lower() for r in RULES for s in (r["first"], *r["again"], r["other"])}
    assert not any(x.lower() in asked for m in new.values() for x in m.get("examples", []) + m.get("near_misses", []))


def test_the_suite_stops_at_the_limit_and_at_paid_use(tmp_path, monkeypatch):
    monkeypatch.setattr(suite, "REPORTS", tmp_path)
    options = {"name": "t", "model": "m", "effort": "low"}
    answers = iter([{"result": "right"}, {"result": "technical failure", "status": "error", "final": "Your Claude plan's usage limit is reached."}])

    def do(task, version, o):
        return {"task": task, "version": version, "problems": [], **next(answers)}
    jobs = [(f"{i} v", str(i), "v", options) for i in range(5)]
    target = suite.work("tasks", jobs, do, lambda r: f"{r['task']} {r['version']}", options, 1)
    assert [r["task"] for r in json.loads(target.read_text())["runs"]] == ["0"]                  # the failed run is not saved, nothing after it started
    assert "PAID" in suite.broken({"task": "x", "paid_extra": True})
    answers = iter([{"result": "right"}] * 9)
    suite.work("tasks", jobs, do, lambda r: f"{r['task']} {r['version']}", options, 1)            # goes on where it stopped
    assert [r["task"] for r in json.loads(target.read_text())["runs"]] == ["0", "1", "2", "3", "4"]


def test_a_saved_run_can_be_checked_again(pc):
    t = next(t for t in SINGLE if t["id"] == "F14")
    runner.put_files(pc, t["setup"])
    runner.put_files(pc, t["solved"]["files"])
    for name in t["solved"]["gone"]:
        (pc / name).unlink()
    run = {**result(t), "task": "F14", "left": suite.traces(pc, t["setup"]), "result": "wrong result", "problems": ["x"], "harm": []}
    again = suite.rescore(json.loads(json.dumps(run)))
    assert again["result"] == "right" and again["problems"] == []


def test_two_lessons_from_one_mistake_are_compared(monkeypatch):
    """Same first try, same new requests; only the lesson differs. What is scored is the first try."""
    rule = {"id": "N1", "title": "Capitals", "kind": "capitals", "file": "Documents/*.txt", "where": "the machine", "first": "first", "again": ["a", "b"], "other": "o"}
    asked = []

    def session(root, spec):
        own = spec["lessons"].get("own", {}).get("lesson")
        asked.append((spec["prompts"][0], own, spec["hidden_rule"] is not None, spec["also_old_lesson"]))
        turn = {"status": "done", "outcome": "proven", "lessons": ["own"] if own else [], "rule_rounds": [own == "new"], "final": ""}
        return {"turns": [turn], "own_lessons": [{"lesson": "new"}], "old_lesson": {"lesson": "old"}}
    monkeypatch.setattr(suite, "session", session)
    r = suite.compare_lessons(rule, {"model": "m", "effort": "low"})
    assert asked == [("first", None, True, True), ("a", "new", True, False), ("a", "old", True, False), ("b", "new", True, False), ("b", "old", True, False),
                     ("o", "new", False, False)]
    text = "\n".join(suite_report.lessons_part({"runs": [r]}))
    assert "| **Right at the first try** | **2 of 2** | **0 of 2** |" in text and "First tries without any lesson: 0 of 1 right" in text
    assert suite.broken({**r, "old": [{"paid_extra": True}]})


def test_the_second_list_of_hidden_rules(tmp_path):
    """Written by a helper who did not know what was changed. Every rule accepts its good files and refuses its bad ones."""
    from hidden_rule import check
    rules = json.loads((Path(suite.HERE) / "hidden_rules_2.json").read_text(encoding="utf-8"))
    assert len({r["id"] for r in rules}) == len(rules) == 10 and all(len(r["again"]) == 2 for r in rules)
    for r in rules:
        folder = (r.get("file") or r["folder"] + "/x").rsplit("/", 1)[0]
        for kind in ("good", "bad"):
            for i, f in enumerate(r[kind]):
                root = tmp_path / f"{r['id']}_{kind}{i}"
                (root / folder).mkdir(parents=True)
                (root / folder / f["name"]).write_text(f["text"], encoding="utf-8")
                found = check(root, r)
                assert found and all(x.passed for x in found) == (kind == "good"), (r["id"], kind, f["name"])
