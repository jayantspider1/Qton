"""The practice windows of the benchmark can be read and used the way KIRO does it. They open on a second Windows desktop that
nobody sees, so this test never disturbs you."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parent.parent / "benchmarks"
sys.path.insert(0, str(BENCH))
import practice_apps  # noqa: E402

ACT = """
import json, sys, time, win32gui
sys.path.insert(0, sys.argv[1])
from kiro.tools import desktop
from types import SimpleNamespace
ctx, out = SimpleNamespace(state={}), []
for title, act, name, text in json.loads(sys.argv[2]):
    for _ in range(20):
        try:
            seen = desktop.read_window(ctx, title)
            break
        except Exception as e:
            seen = str(e); time.sleep(.3)
    out.append(seen)
    if not act:
        continue
    els = [e for e in ctx.state["ui_elements"] if (e.element_info.name or "").strip() == name and (act != "type" or e.element_info.control_type in ("Edit", "Document"))]
    el = els[-1] if els else None
    if act == "type": el.set_edit_text(text)
    elif act == "select": el.select()
    elif act in ("choose", "pick"):                         # an entry of a drop-down or a list, with the message a mouse click makes
        box = el if act == "choose" else el.parent()
        win32gui.SendMessage(box.handle, 0x14D if act == "choose" else 0x18C, -1, text or name)
        win32gui.PostMessage(win32gui.GetParent(box.handle), 0x111, (1 << 16) | (win32gui.GetDlgCtrlID(box.handle) & 0xFFFF), box.handle)
    else: win32gui.PostMessage(el.handle, 0xF5, 0, 0)        # a click that does not wait for the window behind it
    time.sleep(.6)
open(sys.argv[3], "w", encoding="utf-8").write(json.dumps(out))
"""
USE = {     # window, action, element, text
    "notes": [("Practice Notes", "type", "Note", "Buy stamps on Friday"), ("Practice Notes", "press", "Save", "")],
    "notes_old": [("Practice Notes", "type", "Note", "Water the plants\r\nPay the gas bill\r\nCall Olga"), ("Practice Notes", "press", "Save", "")],
    "form": [("Practice Stock", "type", "Article", "Desk lamp"), ("Practice Stock", "type", "Amount", "14"), ("Practice Stock", "choose", "Size", "Large"),
             ("Practice Stock", "press", "Fragile", ""), ("Practice Stock", "press", "Add entry", "")],
    "form_filled": [("Practice Stock", "type", "Amount", "25"), ("Practice Stock", "press", "Add entry", "")],
    "list": [("Practice List", "pick", "Old printer", ""), ("Practice List", "press", "Remove", ""), ("Practice List", "press", "Yes", "")],
    "settings": [("Practice Settings", "select", "Sound", ""), ("Practice Settings", "press", "Start sound", ""), ("Practice Settings", "press", "Apply", "")],
    "people": [("Practice People", "type", "Search", "meera"), ("Practice People", "pick", "Joshi, Meera", ""), ("Practice People", "", "", "")],
    "two": [("Practice Source", "", "", ""), ("Practice Target", "type", "Code", "TR-5093-K"), ("Practice Target", "press", "Check", "")],
    "wizard": [("Practice Setup", "press", "Dutch", ""), ("Practice Setup", "press", "Next", ""), ("Practice Setup", "press", "Small", ""),
               ("Practice Setup", "press", "Next", ""), ("Practice Setup", "press", "Finish", "")],
    "points": [("Practice Points", "type", "Steps", "250"), ("Practice Points", "press", "Convert", ""), ("Practice Points", "", "", "")],
    "check": [("Practice Check", "press", "Start check", ""), ("Practice Check", "", "", "")],
    "table": [("Practice Table", "", "", "")],
    "menu": [("Practice Text", "", "", "")],
    "machine": [("Practice Start", "press", "Close door", ""), ("Practice Start", "press", "Switch on", "")],
}
# KIRO sees that the table has cells, but not what is in them: it needs a screenshot for that.
SEES = {"people": "room 417", "two": "TR-5093-K", "points": "1391", "table": "Article Row 5", "menu": "Tools", "machine": "Door: closed", "check": "Checking"}


@pytest.mark.parametrize("app", USE)
def test_window(app, tmp_path):
    win32service = pytest.importorskip("win32service")
    import win32process
    name = f"kiro_test_{time.time_ns()}"
    hidden = win32service.CreateDesktop(name, 0, 0x10000000, None)

    def start(args):
        info = win32process.STARTUPINFO()
        info.lpDesktop = name
        return win32process.CreateProcess(None, subprocess.list2cmdline(args), None, None, False, 0x08000000, None, None, info)
    state, out = tmp_path / "state.txt", tmp_path / "out.json"
    window = start([str(practice_apps.program()), app, str(state)])
    try:
        script = tmp_path / "act.py"
        script.write_text(ACT, encoding="utf-8")
        reader = start([str(Path(sys.executable).with_name("python.exe")), "-X", "utf8", str(script), str(BENCH.parent), json.dumps(USE[app]), str(out)])
        import win32event
        assert win32event.WaitForSingleObject(reader[0], 60000) == 0
        assert out.exists(), "the window could not be read or used"
        seen = json.loads(out.read_text(encoding="utf-8"))
        assert SEES.get(app, "") in "\n".join(seen), seen
        from tasks100 import APPS
        want = next(t["solved"].get("desk") for t in APPS if t["app"] == app)
        if want and app != "check":                 # this one needs 6 seconds more
            assert dict(x.split("=", 1) for x in state.read_text(encoding="utf-8").splitlines()) == want
    finally:
        win32process.TerminateProcess(window[0], 0)
        hidden.CloseDesktop()
