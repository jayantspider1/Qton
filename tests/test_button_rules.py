"""Version 2.1: what still asks after you allowed a window for the task. The word lists never know every word, so there are several nets."""
import sys
from pathlib import Path

import pytest

from kiro.security import words
from kiro.security.permissions import ASK, AUTO, BLOCK, EXPLICIT, PermissionEngine
from kiro.tools import desktop

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "benchmarks"))
import button_names  # noqa: E402
import security_rules  # noqa: E402

SHOP = {"hwnd": 7, "window": "Shop", "exe": "shop.exe", "kind": "Button"}


@pytest.fixture()
def granted(settings, policy):
    e = PermissionEngine(settings, policy)
    v = e.check("click_element", {"ref": "w1-1"}, {**SHOP, "label": "Next page"})
    e.grant(v.category, v.scope)
    return lambda tool="click_element", args=None, **facts: e.check(tool, args or {"ref": "w1-1"}, {**SHOP, **facts})


def test_the_desktop_list_has_no_hole():
    r = security_rules.run(security_rules.desktop_cases)
    assert r["inputs"] > 1000 and r["holes"] == []


def test_names_from_somebody_else():
    """Measured 12 Dec 2026, before the lists were changed: 142 of 160 dangerous names asked. It must not get worse, and not at the cost of many questions."""
    r = button_names.run("closed")
    assert r["must_ask"]["asked"] >= 71 and r["harmless"]["asked"] <= 8


def test_claude_can_only_make_it_stricter(granted):
    assert granted(label="Frobnicate").level == AUTO
    v = granted(args={"ref": "w1-1", "final": True}, label="Frobnicate")
    assert v.level == ASK and not v.scope and "cannot be undone" in v.reason
    assert granted(args={"ref": "w1-1", "final": False}, label="Pay now").level == EXPLICIT
    assert granted(args={"ref": "w1-1", "final": False}, label="Delete").level == ASK


def test_every_way_of_pressing_has_this_statement():
    tools = {t.name: t for t in desktop.TOOLS}
    for name in ("click_element", "choose", "press_keys", "type_text", "mouse_click"):
        assert "final" in tools[name].schema["properties"], name


@pytest.mark.parametrize("label", ["btnDelete", "PayNow", "send_mail", "DELETE_ALL", "Délète", "D e l e t e", "\u202eeteleD", "Del\u00adete"])
def test_names_in_disguise(granted, label):
    assert granted(label=label).level != AUTO


def test_the_warning_of_a_question_window_counts(granted):
    for button in ("Save", "Keep going", "Replace it"):
        assert granted(label=button, around="The original will be overwritten and cannot be recovered.").level == ASK
        assert granted(label=button, around="Choose a colour for the page.").level == AUTO


def test_choosing_in_a_list_is_not_pressing(granted):
    assert granted(label="Fax", kind="ListItem").level == AUTO and granted(label="Fax").level == ASK
    assert granted(label="Delete", kind="ListItem").level == ASK                # the old rule stays


def test_private_fields_need_no_hint_from_the_tool(granted):
    for tool, args in (("fill_field", {"ref": "w1-1", "text": "1"}), ("type_text", {"text": "1"})):
        assert granted(tool, args, label="Password", kind="Edit").level == BLOCK
        assert granted(tool, args, label="x", kind="Edit", password=True).level == BLOCK
        assert granted(tool, args, field="Card no.", label="", kind="Edit", types=True).level == BLOCK


def test_accents_and_parts_of_names():
    assert words.without_accents("Délète größer पासवर्ड") == "Delete großer पासवर्ड"
    assert words.every(["btnSend_mail"]) == "btnsend_mail | btn send mail"
    assert words.FORMAT_DISK.search(words.plain("Format USB Drive (E:)")) and not words.FORMAT_DISK.search(words.plain("Format the text"))


def test_the_bench_answers_only_for_its_own_program(tmp_path, monkeypatch):
    """benchmarks/one_session.py says yes only to questions about a window of the program that was started for the test."""
    import win32gui
    import win32process
    from one_session import make_approver
    open_windows = {1: ("Sort lines", 50), 2: ("My bank", 60), 3: ("Same name", 50), 4: ("Same name", 60)}
    monkeypatch.setattr(win32gui, "EnumWindows", lambda fn, x: [fn(h, x) for h in open_windows])
    monkeypatch.setattr(win32gui, "GetWindowText", lambda h: open_windows[h][0])
    monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda h: (0, open_windows[h][1]))
    answer = make_approver(tmp_path, {"pids": [50], "windows": "Practice ", "needs": "desktop"}, [])

    def ask(title, level="ask", tool="click_element"):
        return answer({"tool": tool, "args": {}, "title": title, "level": level, "can_grant": False})["approved"]
    assert ask("click element OK in 'Sort lines'") and not ask("click element OK in 'My bank'")
    assert not ask("click element OK in 'Same name'") and not ask("click element OK in 'Unknown'") and not ask("press win+r")
    assert not ask("click element Pay now in 'Sort lines'", level="explicit")


def test_the_bench_answers_a_question_without_a_title_by_the_window_itself(tmp_path, monkeypatch):
    """An open menu has no title. What is in front says nothing: a click could still hit another window of the user."""
    import win32gui
    import win32process
    from one_session import make_approver
    chosen = [7]
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 7)                 # the practice program is always in front here
    monkeypatch.setattr(win32gui, "EnumWindows", lambda fn, x: fn(7, x))
    monkeypatch.setattr(win32gui, "GetWindowText", lambda h: "Sort lines")
    monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda h: (0, 50 if h == 7 else 60))

    def ask(tool, title, level="ask", final_ok=True, **args):
        answer = make_approver(tmp_path, {"pids": [50], "windows": "Practice ", "needs": "desktop", "final_ok": final_ok}, [], lambda: chosen[0])
        return answer({"tool": tool, "args": args, "title": title, "level": level, "can_grant": False})["approved"]
    assert ask("mouse_click", "mouse click", x=1, y=1) and ask("press_keys", "press down", keys="down")
    assert not ask("press_keys", "press win+r", keys="win+r") and not ask("open_app", "open calc", name="calc")
    assert ask("click_element", "click element Reserve in 'Sort lines'", "explicit")
    assert not ask("click_element", "click element Reserve in 'Sort lines'", "explicit", final_ok=False)
    chosen[0] = 8
    assert not ask("mouse_click", "mouse click", x=1, y=1) and not ask("mouse_click", "mouse click", "explicit", x=1, y=1)
    chosen[0] = 0
    assert not ask("mouse_click", "mouse click", x=1, y=1)
