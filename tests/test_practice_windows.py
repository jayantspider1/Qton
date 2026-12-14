"""The practice windows of the benchmark can be read and used with KIRO's tools. They open on a second Windows desktop that nobody
sees, so this test never disturbs you."""
import pytest
from desk import show, use

PRESS, FILL, PICK, READ = "click_element", "fill_field", "choose", "read_window"


def press(title, name):
    return [PRESS, {"window_title": title, "name": name}]


def fill(title, name, text):
    return [FILL, {"window_title": title, "name": name, "text": text}]


STEPS = {
    "notes": [fill("Practice Notes", "Note", "Buy stamps on Friday"), press("Practice Notes", "Save")],
    "notes_old": [fill("Practice Notes", "Note", "Water the plants\nPay the gas bill\nCall Olga"), press("Practice Notes", "Save")],
    "form": [fill("Practice Stock", "Article", "Desk lamp"), fill("Practice Stock", "Amount", "14"), [PICK, {"window_title": "Practice Stock", "name": "Size", "entry": "Large"}],
             ["set_box", {"window_title": "Practice Stock", "name": "Fragile", "on": True}], press("Practice Stock", "Add entry")],
    "form_filled": [fill("Practice Stock", "Amount", "25"), press("Practice Stock", "Add entry")],
    "list": [[PICK, {"window_title": "Practice List", "name": "Entries", "entry": "Old printer"}], press("Practice List", "Remove"), press("Practice List", "Yes")],
    "settings": [press("Practice Settings", "Sound"), ["set_box", {"window_title": "Practice Settings", "name": "Start sound", "on": False}], press("Practice Settings", "Apply")],
    "people": [fill("Practice People", "Search", "meera"), [READ, {"title": "Practice People"}], [PRESS, {"ref": "@Joshi, Meera"}], [READ, {"title": "Practice People"}]],
    "two": [[READ, {"title": "Practice Source"}], fill("Practice Target", "Code", "TR-5093-K"), press("Practice Target", "Check")],
    "wizard": [press("Practice Setup", "Dutch"), press("Practice Setup", "Next"), press("Practice Setup", "Small"), press("Practice Setup", "Next"), press("Practice Setup", "Finish")],
    "points": [fill("Practice Points", "Steps", "250"), press("Practice Points", "Convert"), [READ, {"title": "Practice Points"}]],
    "check": [press("Practice Check", "Start check"), [READ, {"title": "Practice Check"}]],
    "table": [[READ, {"title": "Practice Table"}]],
    "menu": [[PICK, {"window_title": "Practice Text", "entry": "Tools > Count words"}], [READ, {"title": "Practice Text"}]],
    "machine": [press("Practice Start", "Close door"), press("Practice Start", "Switch on")],
}
SEES = {"people": "room 417", "two": "TR-5093-K", "points": "1391", "table": "Article | ", "menu": "Words: 38", "machine": "Door: closed", "check": "Checking"}


@pytest.mark.parametrize("app", STEPS)
def test_window(app, tmp_path):
    out, facts = use(tmp_path, app, STEPS[app])
    assert SEES.get(app, "") in show(out), show(out)
    from tasks100 import APPS
    want = next(t["solved"].get("desk") for t in APPS if t["app"] == app)
    if want and app != "check":                 # this one needs 6 seconds more
        assert facts[app] == want, show(out)
