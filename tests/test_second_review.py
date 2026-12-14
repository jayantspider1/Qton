"""What a second, independent reviewer found in the desktop tools of 2.1 (12 December 2026). Each test is one way to make KIRO press something
that the rules did not judge, to read something private, or to say "done" without proof. Practice windows: benchmarks/practice/Practice4.cs, Practice5.cs."""
import time

import pytest
from desk import show, use

from kiro.privacy.redact import redact
from kiro.security.permissions import ASK, AUTO, BLOCK, PermissionEngine
from kiro.tools import desktop, ocr, pictures, targets, ui_actions, ui_state, ui_tree, uia, windows
from kiro.tools.base import Answer, NotSure, ToolContext, ToolError
from kiro.tools.uia import Node

READ = lambda t: ["read_window", {"title": t}]                                          # noqa: E731
PRESS = lambda ref, **k: ["click_element", {"ref": ref, **k}]                           # noqa: E731
NAMED = lambda t, n: ["click_element", {"window_title": t, "name": n}]                  # noqa: E731


def run(tmp_path, app, steps):
    out, facts = use(tmp_path, app, steps)
    return out, facts[app]


# ---------- 1: never what lies in front ----------
def test_a_dialog_over_a_button_is_not_pressed(tmp_path):
    out, facts = run(tmp_path, "overlap", [["sleep", 1], READ("Review Overlap"), PRESS("@Next page:Button")])
    assert "deleted" not in facts and "next" not in facts, show(out)
    assert "dialog is closed" in (out[-1].get("text") or "")


# ---------- 2 and 4: what is written there now ----------
def test_writing_that_changed_is_noticed(tmp_path):
    out, facts = run(tmp_path, "wizard_wpf", [READ("Review Wizard"), NAMED("Review Wizard", "Change"), PRESS("w1-0")])
    assert "paid" not in facts and "Pay now" in out[-1]["text"], show(out)


def test_a_question_that_changed_while_you_read(tmp_path):
    t = "Review Context"
    out, facts = run(tmp_path, "context", [READ(t), PRESS("@OK:Button", between=[NAMED(t, "Change")])])
    assert "deleted" not in facts and out[-1]["status"] == "failed", show(out)


def test_a_clock_in_a_question_is_no_change():
    a = {"label": "OK", "kind": "Button", "context": "Show the next picture? | 10:31:05 | closes in 9 seconds"}
    b = {**a, "context": "Show the next picture? | 10:31:40 | closes in 2 seconds"}
    then = time.mktime((2026, 12, 12, 10, 31, 5, 0, 0, -1))

    def unchanged(x, y, waited=35):
        return all(ui_state.went_on(p, q, then, then + waited) for p, q in zip(desktop._core(x), desktop._core(y)))
    assert unchanged(a, b)
    assert not unchanged(a, {**a, "context": "Show the next picture? | 10:31:40 | closes in 12 seconds"})           # a countdown never goes up
    assert not unchanged({**a, "context": "The operation is at 08:30"}, {**a, "context": "The operation is at 20:45"})
    assert not unchanged({**a, "context": "at | 08:30"}, {**a, "context": "at | 08:31"})
    for old, new in (("Pay 12.50 now?", "Pay 99.99 now?"), ("Total 1.20", "Total 1.90"), ("Move 12:75 items", "Move 12:99 items")):
        assert desktop._core({**a, "context": old}) != desktop._core({**a, "context": new}), old
    assert desktop._core(a) != desktop._core({**a, "context": "Delete 3 pictures?"}) != desktop._core({**a, "context": "Delete 30 pictures?"})


# ---------- 3: choose ----------
def test_choose_is_judged_by_the_button_it_presses(tmp_path):
    t = "Review Buttons"
    steps = [READ(t)] + [["choose", {"ref": r, "entry": "x"}] for r in ("w1-0", "@OK:Button", "@Extra:Button")]
    out, _ = run(tmp_path, "buttons", steps)
    assert [x["level"] for x in out[1:]] == ["ask", "ask", "explicit"] and not any(x["grant"] for x in out[1:]), show(out)
    assert all(x["status"] == "unknown" and "was pressed" in x["text"] for x in out[1:]), show(out)


def test_letters_for_the_alt_key_hide_no_word(settings, policy):
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "tool.exe|7")
    place = {"hwnd": 7, "exe": "tool.exe", "window": "Tool"}
    for entry in ("File > De&lete", "Order > P&ay now", "Mail > S&end"):
        facts = desktop._choose_facts(ToolContext(1, settings, None, None, lambda *a: None), [p.strip() for p in entry.split(">")], entry, None, 0)
        assert e.check("choose", {"entry": entry}, {**place, **facts}).needs_user, entry
    assert e.check("click_element", {}, {**place, "label": "S&end", "kind": "Button"}).level == ASK
    assert e.check("click_element", {}, {**place, "label": "Save & close window list", "kind": "Button", "names": []}).level in (ASK, AUTO)


# ---------- 5: keys only go where the rules looked ----------
class Screen:
    """Windows without real windows: 1 is the program, 2 its dialog."""
    def __init__(self, monkeypatch, exe=("myapp.exe", "myapp.exe"), front=1, field=None):
        self.front, self.typed, self.field = front, [], field
        names = {1: "My app", 2: "Question"}
        put = lambda where, name, value: monkeypatch.setattr(where, name, value)      # noqa: E731
        put(windows, "find", lambda t: [(1, "My app")])
        for name in ("is_open", "belongs"):
            put(windows, name, lambda *a: True)
        put(windows, "root_of", lambda h: h)
        put(windows, "owner_of", lambda h: 1)
        put(windows, "is_own", lambda h: False)
        put(windows, "process_of", lambda h: (h, exe[h - 1]))
        put(windows, "foreground", lambda: self.front)
        put(windows, "describe", lambda h: {"hwnd": 1, "window": names[h], "exe": exe[h - 1], "own": False, "run_box": False})
        put(windows, "screen_locked", lambda: False)
        put(windows, "focused_is_password", lambda: False)
        put(targets, "menu_is_open", lambda h: False)
        put(uia, "window_of", lambda n: self.front)
        put(uia, "children", lambda n: [])
        put(uia, "with_focus", lambda: self.field)
        put(ui_state, "start", lambda *a: None)
        put(ui_state, "report", lambda ctx, main, b, did, proved="", **k: Answer("Done: " + did))
        put(__import__("pywinauto.keyboard").keyboard, "send_keys", self.send)
        put(__import__("pyautogui"), "hotkey", lambda *k: self.send("+".join(k)))

    def send(self, text, **_):
        self.typed.append((self.front, text))


def field(name="User name", **k):
    return Node(None, runtime_id=(5,), kind=k.pop("kind", "Edit"), name=name, hwnd=1, cls="TextBox", **k)


def test_a_password_window_of_windows_gets_no_keys(settings, policy, monkeypatch):
    s = Screen(monkeypatch, exe=("myapp.exe", "credentialuibroker.exe"), front=2, field=field())
    ctx = ToolContext(1, settings, None, None, lambda *a: None)
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "myapp.exe|1")
    info = desktop._preview_type(ctx, text="anna", window_title="My app")
    assert info["exe"] == "credentialuibroker.exe" and e.check("type_text", {"text": "anna"}, info).level == BLOCK
    assert not s.typed


def test_the_front_window_changes_while_kiro_looks(settings, monkeypatch):
    for tool, args in ((desktop.type_text, {"text": "hello"}), (desktop.press_keys, {"keys": "enter"})):
        s = Screen(monkeypatch, field=field(kind="Edit" if "text" in args else "Button", name="Next page"))
        ctx = ToolContext(1, settings, None, None, lambda *a: None)
        (desktop._preview_type if "text" in args else desktop._preview_keys)(ctx, **({**args, "window_title": "My app"} if "text" in args else args))
        monkeypatch.setattr(ui_state, "start", lambda *a: setattr(s, "front", 2))
        with pytest.raises(ToolError, match="Another window is in front"):
            tool(ctx, **args)
        assert not s.typed


def test_typing_stops_when_a_question_comes_up(settings, monkeypatch):
    s = Screen(monkeypatch, field=field())
    ctx = ToolContext(1, settings, None, None, lambda *a: None)
    text = "Dear all, the meeting is on Monday. Yes, we will need the long list."
    desktop._preview_type(ctx, text=text, window_title="My app")
    send = s.send

    def first_part_opens_a_question(t, **k):
        send(t)
        s.front = 2
    monkeypatch.setattr("pywinauto.keyboard.send_keys", first_part_opens_a_question)
    with pytest.raises(NotSure, match="stopped after 12 of"):
        desktop.type_text(ctx, text)
    assert [w for w, _ in s.typed] == [1]


def test_typing_stops_when_the_keyboard_moves_to_a_button(settings, monkeypatch):
    s = Screen(monkeypatch, field=field())
    ctx = ToolContext(1, settings, None, None, lambda *a: None)
    desktop._preview_type(ctx, text="one two three four five", window_title="My app")
    send = s.send

    def then_a_button(t, **k):
        send(t)
        s.field = Node(None, runtime_id=(9,), kind="Button", name="Send", hwnd=1)
    monkeypatch.setattr("pywinauto.keyboard.send_keys", then_a_button)
    with pytest.raises(NotSure):
        desktop.type_text(ctx, "one two three four five")
    assert len(s.typed) == 1


# ---------- 6: entries that act at once ----------
def test_double_clicks_and_entries_that_act(settings, policy):
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "tool.exe|7")

    def level(name, double=False, kind="ListItem"):
        facts = targets.facts(Node(None, kind=kind, name=name, children=[Node(None, kind="Image")]))
        return e.check("click_element", {"ref": "w1-1"}, {"hwnd": 7, "window": "Tool", "exe": "tool.exe", **facts, "double": double}).level
    for name in ("Uninstall Scanner", "Restart server", "Reset", "Empty recycle bin"):
        assert level(name) == ASK, name
    assert level("Fax") == level("Print layout") == level("Blue folder") == AUTO       # choosing it in a list does nothing yet
    assert level("Fax", double=True) == ASK and level("Blue folder", double=True) == AUTO


# ---------- 7: one press, and read back ----------
def test_a_slow_box_is_asked_once(tmp_path):
    t = "Review Boxes"
    out, facts = run(tmp_path, "boxes", [READ(t), ["set_box", {"window_title": t, "name": "Share with ward", "on": True}], ["sleep", 3]])
    assert facts.get("asked") == "1", show(out)
    assert out[-1]["status"] in ("done", "unknown"), show(out)


def test_an_option_that_stays_off_is_not_called_done(tmp_path):
    t = "Review Boxes"
    out, facts = run(tmp_path, "boxes", [READ(t), ["set_box", {"window_title": t, "name": "Strong dose", "on": True}]])
    assert out[-1]["status"] == "unknown" and facts.get("radio") == "1", show(out) + str(facts)


def test_an_option_and_a_box_with_three_states(tmp_path):
    out, facts = run(tmp_path, "radio", [["set_box", {"window_title": "Review Radio", "name": "Send by post", "on": True}]])
    assert out[-1]["status"] == "done" and facts.get("radio") == "1", show(out) + str(facts)
    (tmp_path / "b").mkdir()
    out, facts = run(tmp_path / "b", "three", [["set_box", {"window_title": "Review Three", "name": "All rooms", "on": True}]])
    assert out[-1]["status"] == "unknown" and facts["presses"] == "1", show(out) + str(facts)            # one step is one press, also with three states


# ---------- 8: an error is no proof that nothing happened ----------
class Err(Exception):
    def __init__(self, code):
        self.hresult = code - (1 << 32)
        super().__init__(hex(code))


@pytest.mark.parametrize("code,sent", [(0x80040201, True), (0x800706BE, True), (0x80010108, True), (0x80004005, True), (0x8000FFFF, True), (0x80131509, True),
                                       (0x80040204, False), (0x80131515, False)])
def test_only_not_supported_allows_the_mouse(code, sent):
    def command():
        raise Err(code)
    if sent:
        assert ui_actions.send(command) in ("gone", "error")
    else:
        with pytest.raises(ui_actions.NoCommand):
            ui_actions.send(command)


def test_a_program_that_ends_after_the_press(tmp_path):
    t = "Review Sync"
    out, facts = run(tmp_path, "sync", [READ(t), PRESS("@Restart server:ListItem")])
    assert facts.get("restart") == "1" and out[-1]["status"] == "done" and "closed" in out[-1]["text"], show(out)


# ---------- 9: Stop ----------
@pytest.mark.parametrize("step,fact", [(["choose", {"window_title": "Review Pick", "name": "Dose", "entry": "High"}], "dose"),
                                       (NAMED("Review Pick", "Next page"), "next")])
def test_stop_right_before_the_press(tmp_path, step, fact):
    out, facts = run(tmp_path, "pick", [["prepare", "stop while looking"], READ("Review Pick"), step])
    assert out[-1]["status"] == "cancelled" and fact not in facts, show(out)


def test_stop_right_after_the_press_does_not_say_that_nothing_was_done(tmp_path):
    t = "Review Menu"
    out, facts = run(tmp_path, "menu1", [["prepare", "stop after the press"], READ(t), ["choose", {"window_title": t, "entry": "Edit > Delete"}]])
    assert facts.get("deleted") == "1" and out[-1]["status"] in ("unknown", "done") and "Nothing was chosen" not in out[-1]["text"], show(out)


# ---------- 10: private things ----------
def test_codes_and_account_numbers_are_not_read_out():
    for name, value in (("CVV", "123"), ("One-time code", "482913"), ("OTP", "482913"), ("PIN", "4711"), ("Passcode", "blue77x"), ("Kennwort", "tiger-42"),
                        ("Account number", "00123456789"), ("IBAN", "DE89370400440532013000"), ("Passport number", "K1234567")):
        n = ui_tree.hide_private(Node(None, kind="Edit", name=name, value=value))
        assert value not in redact(ui_tree.describe(n))[0] and value not in ui_tree._cell(n), name
    for name in ("Room", "Shopping list", "Pinned notes", "Comment"):
        assert "Hall 3" in ui_tree.describe(ui_tree.hide_private(Node(None, kind="Edit", name=name, value="Hall 3"))), name


def test_codes_in_a_window_and_in_its_picture(tmp_path):
    t = "Review Codes"
    out, _ = run(tmp_path, "codes", [READ(t), ["take_screenshot", {"window_title": t}], ["fill_field", {"window_title": t, "name": "PIN", "text": "1"}]])
    assert "4711" not in out[0]["text"] and "482913" not in out[0]["text"] and "Hall 3" in out[0]["text"], show(out)
    assert "2 x private field" in out[1]["text"], show(out)
    assert out[2]["level"] == "block"


def test_nothing_of_a_protected_window_comes_out_before_the_rules(tmp_path):
    t = "Review Vault"
    out, _ = run(tmp_path, "vault", [["prepare", "protect"], READ(t), NAMED(t, "Notes"), ["choose", {"window_title": t, "entry": "File > x"}], ["fill_field", {"window_title": t, "name": "Notes", "text": "x"}]])
    assert [x["level"] for x in out] == ["block"] * 4 and "river" not in show(out) and "4711" not in show(out), show(out)


def test_a_password_text_is_not_written_down(tmp_path, settings, policy):
    from kiro.tools.base import Tool, schema
    from test_learning_loop import FakeBrain, Harness, say
    h = Harness(tmp_path, settings, policy, FakeBrain([[("tool", "fill_field", {"text": "tiger-42-river", "name": "Password"}), say("ok")]]))
    h.orch.registry.tools["fill_field"] = Tool("fill_field", "x", schema({"text": {"type": "string"}, "name": {"type": "string"}}, []), lambda ctx, **k: "x",
                                               lambda ctx, **k: {"exe": "a.exe", "hwnd": 7, "label": "", "kind": "Edit", "types": True, "field": "Password", "password": True})
    h.orch.run_task("fill in")
    assert "fill_field" in str(h.orch.audit.all()) and "tiger-42" not in str(h.orch.audit.all())
    assert "tiger-42" not in str([h.store.task_steps(t["id"]) for t in h.store.list_tasks()])


# ---------- 11: what is proof ----------
def test_a_running_counter_is_no_proof(tmp_path):
    t = "Review Clock"
    out, facts = run(tmp_path, "clock2", [READ(t), ["sleep", 1], NAMED(t, "Send letter")])
    assert facts.get("sent") == "1" and out[-1]["status"] == "unknown" and "by itself" in out[-1]["text"], show(out)


# ---------- 12: recognised text ----------
@pytest.mark.parametrize("approved,now,same", [("Unmute", "Mute", False), ("Do not send", "Send", False), ("Keep or delete later", "Delete", False), ("Send", "Do not send", False),
                                               ("Enable automatic updates", "Disable automatic updates", False), ("Illness list", "IIIness iist", True), ("Page 10", "Page 1O", True), ("Pay 1.50", "Pay 150", False), ("-5 mg", "5 mg", False)])
def test_recognised_text_has_to_be_the_same(settings, monkeypatch, approved, now, same):
    clicked = []
    monkeypatch.setattr(desktop, "_to_front", lambda c: 1)
    monkeypatch.setattr(pictures, "grab", lambda b: None)
    monkeypatch.setattr(windows, "frame", lambda h: (0, 0, 9, 9))
    monkeypatch.setattr(ocr, "read", lambda img: [ocr.Line(now, (0, 0, 50, 10), [])])
    monkeypatch.setattr(ui_state, "start", lambda *a: None)
    monkeypatch.setattr(ui_state, "report", lambda ctx, main, b, did, proved="", **k: Answer("Done: " + did))
    monkeypatch.setattr(desktop, "_click_at", lambda *a, **k: clicked.append(now))
    ctx = ToolContext(1, settings, None, None, lambda *a: None)
    item = ui_tree.Item(1, "", approved, "Picture", None, (0, 0, 50, 10))
    ctx.state["approved_facts"] = (desktop._core({"label": approved, "kind": "Text"}), None, time.time())
    if same:
        desktop._click_picture_text(ctx, item, 1, "left", False)
    else:
        with pytest.raises(ToolError, match="not at this place any more"):
            desktop._click_picture_text(ctx, item, 1, "left", False)
    assert bool(clicked) == same
