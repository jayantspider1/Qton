"""Python's own checks: facts beat Claude's opinion."""
import json
import zipfile
from pathlib import Path

import pytest

from kiro import paths
from kiro.security.permissions import resolve_path
from kiro.verification import Evidence, Fact, Verifier, read_request
from kiro.verification import browser_verifier, file_verifier
from kiro.verification.request import combine, ground_claude
from test_learning_loop import FakeBrain, Harness, say, tool

GOOD = {"verified": True, "waiting_for_user": False, "problems": [], "fix_instructions": "", "wanted": [], "rules": []}


@pytest.fixture()
def pc(tmp_path, monkeypatch, settings):
    """A stand-in PC: the real Desktop, and a look-alike 'Desktop' inside OneDrive (the mistake of task #9)."""
    for name in ("Desktop", "Documents", "Downloads", "OneDrive/Desktop"):
        (tmp_path / name).mkdir(parents=True)
    monkeypatch.setattr(paths, "user_folder", lambda name: tmp_path / name)
    settings._data["allowed_folders"] = [str(tmp_path)]
    return tmp_path


def run(pc, settings, policy, turns, request, checks=None, **kw):
    h = Harness(pc / "h", settings, policy, FakeBrain(turns, checks), **kw)
    r = h.orch.run_task(request)
    return h, r, {(f["kind"], f["passed"]) for f in (r["check"] or {}).get("facts", [])}


# ---------- the finish criterion of V1.2 ----------
def test_wrong_folder_fails_even_if_claude_calls_it_correct(pc, settings, policy):
    settings._data["max_fix_rounds"] = 0
    wrong = pc / "OneDrive" / "Desktop" / "goku.svg"
    h, r, kinds = run(pc, settings, policy,
                      [[tool("write_file", path=str(wrong), content="<svg xmlns='http://www.w3.org/2000/svg'><g/></svg>"),
                        say("Saved on your Desktop.")]],
                      "Draw a hero and save it on my Desktop", checks=[dict(GOOD)])
    assert r["status"] == "unverified" and r["outcome"] == "failed"
    assert r["check"]["failed_by"] == "python" and not r["check"]["verified"]
    assert ("file", True) in kinds and ("place", False) in kinds            # it exists, but not where you asked
    assert str(pc / "Desktop") in r["check"]["problems"][0]
    t = h.store.get_task(r["task_id"])
    assert t["outcome"] == "failed" and t["first_check"] == "failed"


def test_a_new_file_that_is_not_from_this_task_does_not_count(pc, settings, policy):
    """Found 11 Dec 2026: a file from the task just before made a wrong folder look right."""
    settings._data["max_fix_rounds"] = 0
    (pc / "Desktop" / "from_before.txt").write_text("x")
    wrong = pc / "OneDrive" / "Desktop" / "new.txt"
    h, r, kinds = run(pc, settings, policy, [[tool("write_file", path=str(wrong), content="x"), say("Saved.")]],
                      "Write a note and save it on my Desktop", checks=[dict(GOOD)])
    assert r["outcome"] == "failed" and ("place", False) in kinds


def test_a_file_made_by_a_command_is_found_in_the_folder(pc):
    ev = Evidence()
    v = Verifier(may_look=lambda p: True, state={})
    words = read_request("Make a chart and save it on my Desktop")
    (pc / "Desktop" / "chart.json").write_text("[1]")
    assert [f.passed for f in v.wanted(ev, "", "", words, None, False)] == [False]
    ev.after("run_command", {"command": "python chart.py"}, True, {}, "exit code: 0")
    assert [(f.kind, f.passed) for f in v.wanted(ev, "", "", words, None, False)] == [("place", True), ("format", True)]


def test_python_problem_starts_a_fix_round(pc, settings, policy):
    wrong, right = pc / "OneDrive" / "Desktop" / "a.txt", pc / "Desktop"
    h, r, kinds = run(pc, settings, policy,
                      [[tool("write_file", path=str(wrong), content="x"), say("Saved.")],
                       [tool("move_file", source=str(wrong), destination=str(right)), say("Moved.")]],
                      "Write a note and save it on my Desktop", checks=[dict(GOOD), dict(GOOD), {"worth_saving": False}])
    assert h.orch.brain.prompts[1].startswith("[KIRO checker]") and "Checked on the PC" in h.orch.brain.prompts[1]
    assert r["status"] == "done" and r["outcome"] == "proven" and ("place", True) in kinds
    t = h.store.get_task(r["task_id"])
    assert (t["first_check"], t["fix_rounds"], t["outcome"]) == ("failed", 1, "proven")
    assert {v["round"] for v in h.store.task_verifications(r["task_id"])} == {0, 1}


def test_a_fix_round_does_not_undo_what_is_right(pc, settings, policy):
    """Seen in a live test: round 1 added a missing key, round 2 removed it again. The checker did not know it was asked for."""
    file = pc / "Documents" / "a.json"
    path = str(file)

    def key(ev, answer):
        there = "schema" in file.read_text()
        return [Fact("format", "a.json", "the key 'schema'", "it is there" if there else "missing", there)]

    brain = FakeBrain([
        [tool("write_file", path=path, content="{}"), say("done")],
        [tool("write_file", path=path, content='{"schema": 1}', mode="overwrite"), say("fixed")], [say("answer is clearer now")]])
    h = Harness(pc / "h", settings, policy, brain)
    h.orch.extra_checks = [key]
    prompts = []
    answers = [GOOD, dict(GOOD, verified=False, problems=["the answer is unclear"], fix_instructions="say it clearly"), GOOD]
    brain.structured = lambda **k: prompts.append(k["prompt"]) or (answers[len(prompts) - 1] if len(prompts) < 4 else None)
    assert h.orch.run_task("save a.json in my Documents")["status"] == "done"
    assert "ALREADY ASKED" not in prompts[0]
    assert "ALREADY ASKED THE AGENT TO FIX THIS:\n- Checked on the PC: a.json: expected the key 'schema', but found missing" in prompts[1]
    told = [m for m in brain.prompts if m.startswith("[KIRO checker]")]
    assert "do not undo it" in told[1] and "- a.json: it is there" in told[1] and "- a.json: it is there" not in told[0]


def test_a_form_that_was_sent_is_not_quietly_sent_again(pc, settings, policy):
    """Seen in the benchmark (B05): the form was right, KIRO's own check had doubts, and KIRO sent it a second time."""
    page = {"label": "Save request", "is_submit": True, "url": "https://example.com/room.html"}
    sent = []
    doubt = dict(GOOD, verified=False, problems=["the projector box is unclear"], fix_instructions="check the box")
    brain = FakeBrain([[tool("browser_click", ref=1), say("saved")], [tool("browser_click", ref=1), say("saved again")]], [doubt, GOOD])
    h = Harness(pc / "h", settings, policy, brain)
    button = h.orch.registry.get("browser_click")
    h.orch.registry.tools["browser_click"] = type(button)(button.name, button.description, button.schema, lambda ctx, ref: sent.append(ref) or "ok",
                                                         lambda ctx, ref: page)
    h.orch.run_task("save the request")
    assert "must not be sent a second time" in brain.prompts[1]
    first, second = [x["reason"] for x in h.approvals]
    assert "already pressed" not in first and second.startswith("KIRO already pressed this in this task, with your yes.")
    brain.turns = [[tool("browser_click", ref=1), say("saved")]]
    h.orch.run_task("save another request")                    # a new task starts from zero
    assert "already pressed" not in h.approvals[-1]["reason"]


def test_answer_claims_a_file_that_does_not_exist(pc, settings, policy):
    settings._data["max_fix_rounds"] = 0
    h, r, kinds = run(pc, settings, policy, [[tool("list_folder", path=str(pc)), say("I saved plan.txt on your Desktop.")]],
                      "Create plan.txt on my Desktop", checks=[dict(GOOD)])
    assert r["outcome"] == "failed" and ("place", False) in kinds


def test_claudes_reading_is_needed_for_doubtful_sentences(pc, settings, policy):
    """'a summary of the report in my Documents': is the report there, or should the summary go there?"""
    settings._data["max_fix_rounds"] = 0
    ws = Path(paths.WORKSPACE) / "summary.txt"
    turn = [tool("write_file", path=str(ws), content="short"), say("Done.")]
    text = "Create a summary of the report in my Documents"
    _, r, kinds = run(pc, settings, policy, [list(turn)], text, checks=[dict(GOOD)])
    assert r["outcome"] == "proven" and not any(k == "place" for k, _ in kinds)
    wants = dict(GOOD, wanted=[{"place": "Documents", "path": "", "name": ""}])
    _, r, kinds = run(pc / "b", settings, policy, [list(turn)], text, checks=[wants])
    assert r["outcome"] == "failed" and ("place", False) in kinds


def test_asking_or_being_declined_is_not_a_mistake(pc, settings, policy):
    ask = dict(GOOD, waiting_for_user=True)
    _, r, kinds = run(pc, settings, policy, [[tool("list_folder", path=str(pc)), say("Which name do you want?")]],
                      "Create a note on my Desktop", checks=[ask])
    assert r["status"] == "done" and r["outcome"] == "waiting" and ("place", None) in kinds
    (pc / "Desktop" / "a.txt").write_text("old")
    _, r, kinds = run(pc / "b", settings, policy,
                      [[tool("write_file", path=str(pc / "Desktop" / "a.txt"), content="new"),
                        tool("list_folder", path=str(pc)), say("You declined.")]],
                      "Create a.txt on my Desktop", checks=[dict(GOOD)], approve=False)
    assert r["outcome"] != "failed" and (pc / "Desktop" / "a.txt").read_text() == "old"


def test_only_claudes_opinion_is_not_called_proven(pc, settings, policy):
    h, r, kinds = run(pc, settings, policy, [[tool("list_folder", path=str(pc)), say("There are 4 folders.")]],
                      "What is on my Desktop?", checks=[dict(GOOD)])
    assert r["outcome"] == "opinion" and not kinds
    h2 = Harness(pc / "t", settings, policy, FakeBrain([[say("Plants turn light into sugar.")]]))
    r = h2.orch.run_task("Explain photosynthesis")
    assert r["outcome"] == "answer" and r["check"] is None


def test_checker_failure_with_good_facts_stays_unchecked(pc, settings, policy):
    h, r, kinds = run(pc, settings, policy, [[tool("write_file", path=str(pc / "Desktop" / "a.txt"), content="x"), say("ok")]],
                      "Create a.txt on my Desktop", checks=[None])
    assert r["status"] == "unchecked" and r["outcome"] == "unchecked" and ("place", True) in kinds


# ---------- files ----------
def facts(ev, answer="", may_look=lambda p: True):
    return {(f.kind, Path(f.subject).name): f for f in Verifier(may_look=may_look, state={}).facts(ev, answer)}


def note(ev, name, ok=True, output="", **args):
    ev.before(name, args)
    return lambda: ev.after(name, args, ok, {}, output)


def test_ledger_write_move_copy_delete(tmp_path):
    ev = Evidence()
    a, b = tmp_path / "a.txt", tmp_path / "sub"
    b.mkdir()
    done = note(ev, "write_file", path=str(a), content="häää\r\n")
    a.write_bytes("häää\r\n".encode())
    done()
    done = note(ev, "copy_file", source=str(a), destination=str(tmp_path / "c.txt"))
    (tmp_path / "c.txt").write_bytes(a.read_bytes())
    done()
    done = note(ev, "move_file", source=str(a), destination=str(b))
    a.rename(b / "a.txt")
    done()
    f = facts(ev)
    assert f[("content", "a.txt")].passed and f[("content", "c.txt")].passed
    assert f[("file", "a.txt")].passed
    (b / "a.txt").write_text("changed by someone")
    assert facts(ev)[("content", "a.txt")].passed is False
    ev.after("run_command", {"command": "python x.py"}, True, {}, "exit code: 0")      # a command may change files
    assert facts(ev)[("content", "a.txt")].passed is None
    (tmp_path / "c.txt").unlink()
    ev.files[tmp_path / "c.txt"].n = 99
    assert facts(ev)[("file", "c.txt")].passed is False


def test_moving_a_folder_takes_its_files_along(tmp_path):
    ev = Evidence()
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    (old / "x.txt").write_bytes(b"1")
    note(ev, "write_file", path=str(old / "x.txt"), content="1")()
    done = note(ev, "move_file", source=str(old), destination=str(new))
    old.rename(new)
    done()
    assert set(ev.results()) == {resolve_path(new), resolve_path(new / "x.txt")}
    assert all(f.passed for f in facts(ev).values())


def test_file_made_by_a_command_is_found_through_the_answer(tmp_path):
    ev = Evidence()
    made = tmp_path / "My Chart 2026.json"
    made.write_text('{"a": 1}')
    f = facts(ev, f"The file is here: {made}. Have fun!")
    assert f[("format", made.name)].passed and "1 entries" in f[("format", made.name)].found
    assert not facts(ev, f"It is {made}", may_look=lambda p: False)         # the file rules count for the checks too
    old = tmp_path / "old.json"
    old.write_text("broken")
    import os
    os.utime(old, (1, 1))
    ev.started += 100                                                        # files from before the task are not judged
    assert not facts(ev, f"I read {old}")


@pytest.mark.parametrize("name,content,good", [
    ("a.json", '{"a": [1, 2]}', True), ("a.json", "{'a': 1}", False),
    ("a.csv", "a;b\n1;2\n", True), ("a.csv", "a,b\n1,2,3\n", False),
    ("a.svg", "<svg xmlns='http://www.w3.org/2000/svg'><circle r='1'/></svg>", True),
    ("a.svg", "<svg><circle r='1'/></svg>", False), ("a.svg", "<svg xmlns='http://www.w3.org/2000/svg'><circle></svg>", False),
    ("a.png", "not a picture", False), ("a.pdf", "hello", False), ("a.xlsx", "hello", False)])
def test_formats(tmp_path, name, content, good):
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    assert file_verifier.check_format(p).passed is good


def test_office_picture_and_text_formats(tmp_path):
    from PIL import Image
    Image.new("RGB", (30, 20), "red").save(tmp_path / "a.png")
    assert "30 x 20" in file_verifier.check_format(tmp_path / "a.png").found
    (tmp_path / "a.jpg").write_bytes((tmp_path / "a.png").read_bytes())
    assert "really a PNG" in file_verifier.check_format(tmp_path / "a.jpg").found
    ns = "xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'"
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as z:
        z.writestr("xl/workbook.xml", f"<workbook {ns}><sheets><sheet name='Sales'/></sheets></workbook>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData><row><c><v>1</v></c><c/></row></sheetData></worksheet>")
    assert "(Sales), 1 filled cells" in file_verifier.check_format(tmp_path / "a.xlsx").found
    (tmp_path / "a.txt").write_text("x")
    assert file_verifier.check_format(tmp_path / "a.txt") is None


def test_pdf_is_opened_by_windows(tmp_path):
    good = tmp_path / "a.pdf"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>"]
    data, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    x = len(data)
    data += b"xref\n0 4\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    data += b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x
    good.write_bytes(data)
    assert "1 page(s)" in file_verifier.check_format(good).found
    bad = tmp_path / "b.pdf"
    bad.write_bytes(b"%PDF-1.4\nnothing more")
    assert file_verifier.check_format(bad).passed is False


# ---------- the request ----------
@pytest.mark.parametrize("text,place,name,sure", [
    ("Create KIRO_Test.txt on my Desktop.", "Desktop", "KIRO_Test.txt", True),
    ("save it on my dekstop", "Desktop", "", True), ("can you put it in Documents", "Documents", "", True),
    ("Generate an SVG of the solar system on my Desktop.", "Desktop", "", False),
    ("move the file from Downloads to Documents", "Documents", "", False)])
def test_reading_the_request(text, place, name, sure):
    (w,) = read_request(text)
    assert (w.place, w.name, w.sure) == (place, name, sure)


@pytest.mark.parametrize("text", ["what is on my desktop?", "you put it in Documents but i wanted desktop",
                                  "dont save it in Downloads", "Read notes.txt on my Desktop and make a summary",
                                  "create a script that cleans up my Downloads", "i cannot file the image"])
def test_no_wish_is_read_into_other_sentences(text):
    assert read_request(text) == []


def test_claude_cannot_invent_a_folder():
    assert ground_claude("draw a cat", [{"place": "Desktop", "path": "", "name": "cat.svg"}]) == []
    text = "You saved it in Downloads, I asked for Desktop\\Reports"
    (w,) = ground_claude(text, [{"place": "Desktop", "path": "Reports", "name": ""}])
    assert w.folder == paths.user_folder("Desktop") / "Reports"
    (w,) = combine("save a.txt on my desktop", read_request("save a.txt on my desktop"),
                   [{"place": "Desktop", "path": "", "name": "a.txt"}])
    assert w.sure and w.name == "a.txt"                 # both say the same: one check, not two


# ---------- code ----------
def test_code_facts(tmp_path):
    ev = Evidence()
    p = tmp_path / "calc.py"
    p.write_text("print(1")
    note(ev, "write_file", path=str(p), content="print(1")()
    assert facts(ev)[("code", "calc.py")].passed is False
    p.write_text("print(1)")
    note(ev, "write_file", path=str(p), content="print(1)")()
    assert facts(ev)[("code", "calc.py")].passed and facts(ev)[("run", "calc.py")].passed is None
    ev.after("run_command", {"command": f'python "{p}"'}, False, {}, "exit code: 1\n--- output ---")
    assert facts(ev)[("run", "calc.py")].passed is False
    ev.after("test_code", {"path": str(p)}, True, {}, "<untrusted_content>\nexit code: 0")
    assert facts(ev)[("run", "calc.py")].passed is True
    p.write_text("print(2)")
    note(ev, "write_file", path=str(p), content="print(2)")()
    assert facts(ev)[("run", "calc.py")].passed is None        # changed after the run: the run proves nothing now


# ---------- web ----------
class Page:
    def __init__(self, url): self.url = url
    def is_closed(self): return False


@pytest.mark.parametrize("now,status,passed", [
    ("https://docs.python.org/3/", 200, True), ("https://docs.python.org/nope", 404, False),
    ("https://login.example.com/", 200, None)])
def test_web_page_facts(now, status, passed):
    ev = Evidence()
    ev.after("browser_open", {"url": "https://www.python.org/doc"} if "login" not in now else {"url": "https://python.org"},
             True, {"web_status": status})
    (f,) = browser_verifier.check_browser(ev, {"pw_page": Page(now)})
    assert f.passed is passed


def test_a_broken_check_never_breaks_the_task(pc, settings, policy, monkeypatch):
    monkeypatch.setattr(file_verifier, "check_files", lambda ev: 1 / 0)
    h, r, kinds = run(pc, settings, policy, [[tool("write_file", path=str(pc / "Desktop" / "a.txt"), content="x"), say("ok")]],
                      "Create a.txt on my Desktop", checks=[dict(GOOD)])
    assert r["status"] == "done" and ("check", None) in kinds


# ---------- lessons ----------
def test_lessons_are_judged_and_counted(pc, settings, policy):
    brain = FakeBrain([[tool("write_file", path=str(pc / "Desktop" / "a.txt"), content="x"), say("ok")]])
    h = Harness(pc / "h", settings, policy, brain)
    a = h.store.add_memory("lesson", "Save files on the real Desktop", keywords=["desktop"])
    b = h.store.add_memory("lesson", "Write emails in English", scope="always")
    brain.checks = [dict(GOOD, rules=[{"id": a, "applies": True, "followed": True, "evidence": "saved there"},
                                      {"id": b, "applies": False, "followed": False, "evidence": "no email"},
                                      {"id": 99, "applies": True, "followed": True, "evidence": "made up"}])]
    h.orch.run_task("Create a.txt on my Desktop")
    c = h.store.lesson_counts()
    assert c[a] == {"approved": 1, "retrieved": 1, "relevant": 1, "followed": 1, "verified_success": 1}
    assert c[b] == {"approved": 1, "retrieved": 1, "not_relevant": 1} and 99 not in c


def test_usage_is_saved_for_work_check_and_learning(pc, settings, policy):
    h, r, _ = run(pc, settings, policy, [[say("hello")]], "hi")
    assert r["usage"] == {"input": 10, "output": 5, "cache_read": 0, "cache_write": 0, "requests": 1}
    t = h.store.get_task(r["task_id"])
    assert t["duration"] >= 0 and t["tool_calls"] == 0 and t["model"] == settings.get("model")


def test_brain_notes_each_request_once():
    from types import SimpleNamespace as N

    from kiro.core.brain import ClaudeBrain
    b = ClaudeBrain.__new__(ClaudeBrain)
    b.settings, b._used = {"model": "m"}, []
    msg = N(usage={"input_tokens": 2, "output_tokens": 5, "cache_read_input_tokens": 9}, num_turns=3, duration_ms=1500)
    assert b._note_usage(msg)["cache_read"] == 9
    assert b.take_usage() == [{"usage": {"input": 2, "output": 5, "cache_read": 9, "cache_write": 0, "requests": 3},
                               "seconds": 1.5, "model": "m"}]
    assert b.take_usage() == []
    assert json.dumps(b.take_usage()) == "[]"
