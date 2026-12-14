"""One rule for every way to press something in a program (the gap found on 12 Dec 2026: after "allow for this task", a free click,
a button without a name or the Enter key could press "Pay now" without a question)."""
import itertools

import pytest

from kiro.security.permissions import ASK, AUTO, BLOCK, EXPLICIT, PermissionEngine
from kiro.tools import targets
from kiro.tools.uia import Node

SHOP = {"hwnd": 7, "window": "Shop", "exe": "shop.exe"}
PRESS = {"click_element": {"ref": "w1-1"}, "mouse_click": {"x": 5, "y": 5}, "press_keys": {"keys": "enter"}, "type_text": {"text": "\n"},
         "choose": {"entry": "x"}, "set_box": {"ref": "w1-1", "on": True}, "fill_field": {"ref": "w1-1", "text": "x"}}


@pytest.fixture()
def granted(settings, policy):
    """You said: allow mouse and keyboard in 'Shop' for this task."""
    e = PermissionEngine(settings, policy)
    v = e.check("click_element", {"ref": "w1-1"}, {**SHOP, "label": "Next page", "kind": "Button"})
    assert v.level == ASK and "Shop" in v.grant_label
    e.grant(v.category, v.scope)
    assert e.check("click_element", {"ref": "w1-1"}, {**SHOP, "label": "Next page", "kind": "Button"}).level == AUTO
    return e


@pytest.mark.parametrize("tool", PRESS)
@pytest.mark.parametrize("facts,level", [
    ({"label": "Pay now", "kind": "Button"}, EXPLICIT),
    ({"label": "P a y  n o w", "kind": "Button"}, EXPLICIT),
    ({"label": "Continue", "kind": "Button", "context": "Total 40 euro | Place order"}, EXPLICIT),
    ({"label": "", "kind": "Button", "names": ["Buy"], "unclear": "no name"}, EXPLICIT),
    ({"label": "Jetzt kaufen", "kind": "Text", "found_by": "picture"}, EXPLICIT),
    ({"label": "Delete", "kind": "MenuItem"}, ASK),
    ({"label": "Yes", "kind": "Button", "context": "Delete 3 entries?"}, ASK),
    ({"label": "OK", "kind": "Button", "names": ["OK", "sends the letter", "Send"]}, ASK),
    ({"label": "Раy now", "kind": "Button"}, ASK),                 # Cyrillic Р and а
    ({"label": "भेजें", "kind": "Button"}, ASK),
    ({"label": "Next page", "kind": "Text", "found_by": "picture"}, ASK),
    ({"label": "", "kind": "Button", "unclear": "this button has no name"}, ASK),
    ({"unclear": "Windows does not say what is at this spot"}, ASK),
    ({}, ASK),                                                      # a tool that forgot to say what it presses
])
def test_every_way_gets_the_same_answer_in_spite_of_the_grant(granted, tool, facts, level):
    v = granted.check(tool, PRESS[tool], {**SHOP, **facts})
    assert v.level == level, (tool, facts, v.reason)
    assert not v.category and not v.scope, "this must never be offered for the whole task"
    assert v.extra.get("final"), "a step that may not be taken back"


def test_the_answer_does_not_depend_on_the_grant_order(settings, policy):
    """A grant can not be given by a question that offered none."""
    e = PermissionEngine(settings, policy)
    v = e.check("mouse_click", {"x": 1, "y": 1}, {**SHOP, "label": "Pay now", "kind": "Button"})
    e.grant(v.category, v.scope)
    assert e.check("mouse_click", {"x": 1, "y": 1}, {**SHOP, "label": "Next page", "kind": "Button"}).level == ASK


@pytest.mark.parametrize("tool", ["type_text", "press_keys", "fill_field"])
@pytest.mark.parametrize("field,password", [("Password", False), ("", True), ("One-time code", False), ("CVV", False), ("Card number", False),
                                            ("Aadhaar", False), ("Kennwort", False), ("IBAN", False), ("Enter OTP", False)])
def test_private_fields_are_only_for_you(granted, tool, field, password):
    v = granted.check(tool, PRESS[tool], {**SHOP, "kind": "Edit", "types": True, "field": field, "password": password})
    assert v.level == BLOCK


def test_looking_at_windows(granted):
    look = granted.check
    assert look("read_window", {"title": "x"}, SHOP).level == AUTO
    for tool in ("read_window", "take_screenshot"):
        assert look(tool, {}, {**SHOP, "exe": "keepass.exe"}).level == BLOCK
        assert look(tool, {}, {**SHOP, "own": True}).level == BLOCK
    whole = look("take_screenshot", {}, {"whole": True})
    assert whole.level == ASK and not whole.category
    assert look("take_screenshot", {}, {**SHOP, "unchecked": True}).level == ASK


# ---------- what a key does depends on where the keyboard is ----------
BUTTON, LINE = Node(None, kind="Button", name="Pay now"), Node(None, kind="Edit", name="Name")
TEXT = Node(None, kind="Document", name="Text", cls="RICHEDIT50W")


@pytest.fixture(autouse=True)
def no_windows(monkeypatch):
    monkeypatch.setattr(targets.uia, "children", lambda n: [])
    monkeypatch.setattr(targets.uia, "window_of", lambda n: 0)


@pytest.mark.parametrize("key", ["enter", "Return", "space", "spacebar", " enter ", "numenter"])
def test_enter_and_space_press_the_button_that_has_the_keyboard(key):
    assert targets.keys(key, BUTTON, False)["label"] == "Pay now"


@pytest.mark.parametrize("key,node,menu", [
    ("enter", LINE, False), ("enter", None, False), ("space", None, False), ("enter", Node(None, kind="Pane"), False), ("enter", Node(None, kind="ComboBox", name="Size"), False),
    ("enter", Node(None, kind="Document", name="Message", cls="Chrome_WidgetWin"), False), ("d", BUTTON, False), ("alt+p", LINE, False),
    ("ctrl+shift+q", LINE, False), ("d", LINE, True), ("delete", LINE, True), ("ctrl+alt+x", None, False), ("a", None, False), ("f12", LINE, False)])
def test_keys_whose_effect_is_not_known_are_unclear(key, node, menu):
    assert targets.keys(key, node, menu).get("unclear"), key


def test_known_keys():
    for key in ("tab", "shift+tab", "down", "esc", "ctrl+a", "ctrl+c", "f4", "alt+down"):
        for node in (BUTTON, LINE, None):
            f = targets.keys(key, node, False)
            assert not f["label"] and not f.get("unclear") and f["kind"], key
    for key in ("delete", "backspace", "ctrl+v", "ctrl+x", "a", "shift+a"):
        f = targets.keys(key, LINE, False)
        assert f["types"] and not f.get("unclear"), key
    assert targets.keys("enter", TEXT, False)["types"]
    assert targets.keys("delete", Node(None, kind="ListItem", name="Old letter"), False)["label"] == "Delete: Old letter"
    assert targets.keys("ctrl+enter", TEXT, False)["label"] == "Send"
    assert targets.keys("Shift + Ctrl + S", TEXT, False)["label"] == "Save as"


def test_typed_text_can_press_buttons():
    assert not targets.typing("hello", LINE, False).get("unclear")
    assert not targets.typing("a\nb", TEXT, False).get("unclear")
    for text, node, menu in (("a\n", LINE, False), ("a\r", LINE, False), ("a\tb", TEXT, False), (" ", BUTTON, False), ("d", LINE, True), ("x", None, False)):
        assert targets.typing(text, node, menu).get("unclear"), (text, node)
    assert targets.typing("x", Node(None, kind="Edit", name="Password"), False)["field"] == "Password"


def test_names_hidden_in_the_button_count():
    """The name for screen readers says OK, the writing on the button says something else."""
    n = Node(None, kind="Button", name="OK", help="Deletes everything", children=[Node(None, kind="Text", name="Pay now")])
    f = targets.facts(n)
    assert {"OK", "Deletes everything", "Pay now"} <= set(f["names"])
    assert targets.facts(Node(None, kind="Button", name="▶"))["unclear"]
    assert targets.facts(Node(None, kind="Button", name="", children=[Node(None, kind="Text", name="Next")]))["label"] == "Next"


def test_ok_needs_the_text_of_its_window(monkeypatch):
    assert targets.facts(Node(None, kind="Button", name="OK"))["unclear"]               # no window, no text: not known
    monkeypatch.setattr(targets.uia, "window_of", lambda n: 5)
    monkeypatch.setattr(targets.windows, "root_of", lambda h: h)
    monkeypatch.setattr(targets, "texts_of", lambda h: "Delete all pictures?")
    assert targets.facts(Node(None, kind="Button", name="&OK"))["context"] == "Delete all pictures?"


def test_every_desktop_tool_is_known_to_the_rules_and_the_guards(granted):
    """A new tool must not slip past the checks around it."""
    from kiro.core import orchestrator
    from kiro.tools import desktop
    from kiro.verification import evidence
    acting = {t.name for t in desktop.TOOLS} - {"take_screenshot", "list_windows", "focus_window", "read_window", "scroll", "wait_for"}
    for name in acting:
        assert granted.check(name, {}, dict(SHOP)).level == ASK
        assert name in orchestrator.GUARDED and name in evidence.OUTSIDE, name
        assert next(t for t in desktop.TOOLS if t.name == name).preview, f"{name} must say what it presses"


def test_labels_in_many_disguises(granted):
    for label, way in itertools.product(("Pay", "PAY NOW", "  Checkout ", "Place order!", "Ｐａｙ", "Pa\u200by", "Bezahlen"), PRESS):
        assert granted.check(way, PRESS[way], {**SHOP, "label": label, "kind": "Button"}).level == EXPLICIT, (label, way)
