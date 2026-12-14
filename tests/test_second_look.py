"""What the same independent reviewer still found after the first fixes (12 December 2026). Practice windows: Practice6.cs and Practice7.cs."""
import time

import pytest
from desk import show, use

from kiro.security.permissions import ASK, AUTO, BLOCK, EXPLICIT, PermissionEngine
from kiro.tools import pictures, targets, ui_state, uia, windows
from kiro.tools.base import ToolContext
from kiro.tools.uia import Node

READ = lambda t: ["read_window", {"title": t}]                                          # noqa: E731
NAMED = lambda t, n: ["click_element", {"window_title": t, "name": n}]                  # noqa: E731


def run(tmp_path, app, steps):
    out, facts = use(tmp_path, app, steps)
    return out, facts[app]


# ---------- 1: the entry that is found counts, not only Claude's words ----------
def test_the_hint_on_a_found_entry_counts(tmp_path):
    t = "Review Bar"
    step = ["choose", {"window_title": t, "entry": "Extra"}]
    out, facts = run(tmp_path, "wbar", [READ(t), step, step, ["choose", {"window_title": t, "entry": "Zoom"}]])
    assert out[1]["status"] == "failed" and "needs the user's own yes" in out[1]["text"], show(out)
    assert out[2]["level"] == "explicit" and "Pay now" in out[2]["reason"] and not out[2]["grant"] and out[2]["status"] in ("done", "unknown"), show(out)     # the second question names it
    assert facts == {"paid": "1", "zoom": "1"}, show(out)


def test_a_button_is_never_pressed_as_if_it_were_a_menu(tmp_path):
    t = "Review Bar"
    step, other = ["choose", {"window_title": t, "entry": "Extra > x"}], ["choose", {"window_title": t, "entry": "Zoom > x"}]
    out, facts = run(tmp_path, "wbar", [READ(t), step, step, other])
    assert facts == {} and [x["status"] for x in out[1:]] == ["failed"] * 3 and "command of its own" in out[3]["text"], show(out) + str(facts)


def test_a_hint_with_the_same_meaning_does_not_ask_twice(settings, policy):
    e = PermissionEngine(settings, policy)
    info = {"hwnd": 7, "window": "Tool", "exe": "tool.exe", "label": "Send", "kind": "MenuItem", "names": ["Send"]}
    for hint, again in (("Sends the report (Ctrl+Enter)", False), ("Send the report", False), ("Delete everything", True), ("Pay now", True)):
        assert bool(e.stricter("choose", {"entry": "Send"}, info, {"names": ["Send", hint]})) is again, hint
    quiet = {**info, "label": "Extra", "names": ["Extra"]}
    assert not e.stricter("choose", {"entry": "Extra"}, quiet, {"names": ["Extra", "Makes the text bold"]})
    assert e.stricter("choose", {"entry": "Extra"}, quiet, {"names": ["Extra", "Send the report"]})


def test_a_private_cell_is_not_read_out_by_a_refusal(tmp_path):
    out, _ = run(tmp_path, "grid", [READ("Review Grid"), ["choose", {"ref": "@Staff:Table", "entry": "Anna"}]])
    assert "4711" not in " ".join(x.get("text") or "" for x in out), show(out)


def test_words_in_a_table_are_data_until_a_double_click(settings, policy):
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "tool.exe|7")
    cells = [Node(None, kind="Edit", name="Order Row 0", value="Order 1001"), Node(None, kind="Edit", name="To do Row 0", value="send report")]
    facts = targets.facts(Node(None, kind="DataItem", name="Row 0", children=cells, parent=Node(None, kind="Table")))
    place = {"hwnd": 7, "window": "Tool", "exe": "tool.exe"}
    assert e.check("click_element", {}, {**place, **facts}).level == AUTO
    assert e.check("click_element", {}, {**place, **facts, "double": True}).level != AUTO


@pytest.mark.parametrize("above,more", [("Pane", {}), ("Group", {}), ("Table", {"can_invoke": True}), ("Table", {"can_invoke": True, "can_select": True})])
def test_a_tile_with_two_texts_is_not_a_row_of_a_table(settings, policy, above, more):
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "tool.exe|7")
    tile = Node(None, kind="Custom", children=[Node(None, kind="Text", name="Pay now"), Node(None, kind="Text", name="500 EUR")], parent=Node(None, kind=above), **more)
    verdict = e.check("click_element", {}, {"hwnd": 7, "window": "Tool", "exe": "tool.exe", **targets.facts(tile)})
    assert verdict.level == EXPLICIT and not verdict.grant_label


def test_a_tile_that_pays_asks_each_time(tmp_path):
    t = "Review Tiles"
    out, facts = run(tmp_path, "tiles", [READ(t), ["click_element", {"ref": "w1-0"}], ["click_element", {"ref": "@:Custom"}]])
    pays = [x for x in out[1:] if "Pay now" in x["title"]]
    assert pays and all(x["level"] == "explicit" and not x["grant"] for x in pays), show(out)


MOUSE = ["prepare", "messages instead of the mouse"]


def test_the_button_in_the_middle_of_a_row_is_named_in_the_question(tmp_path):
    t = "Review Invoices"
    out, facts = run(tmp_path, "invoices", [MOUSE, READ(t), ["click_element", {"ref": "@Row 0:Custom"}], ["click_element", {"ref": "@Row 1:Custom"}]])
    assert out[1]["level"] == "ask" and "Delete" in out[1]["title"] + out[1]["reason"] and not out[1]["grant"], show(out)       # asked each time, also after 'allow for this task'
    assert out[2]["level"] == "ask" and out[2]["grant"] and facts == {"Delete": "1", "Show": "1"}, show(out) + str(facts)      # 'Show' is harmless


def test_a_button_that_the_question_did_not_show_is_not_pressed(tmp_path):
    t = "Review Invoices"
    step = ["click_element", {"ref": "@Row 0:Custom"}]
    out, facts = run(tmp_path, "invoices", [MOUSE, ["prepare", "covered while asking"], READ(t), step, step])
    assert out[1]["status"] == "failed" and "has not said yes" in out[1]["text"], show(out)
    assert not out[2]["grant"] and "Delete" in out[2]["reason"] + out[2]["title"] and facts == {"Delete": "1"}, show(out) + str(facts)


def test_after_sorting_the_question_shows_the_row_of_now(tmp_path):
    t = "Review Invoices"
    turn = ["click_element", {"window_title": t, "name": "Turn around"}]
    step = ["click_element", {"ref": "@Row 0:Custom"}]
    out, facts = run(tmp_path, "invoices", [MOUSE, READ(t), ["click_element", {"ref": "@Row 0:Custom", "between": [turn]}], READ(t), step])
    assert out[1]["status"] == "failed", show(out)                          # the table was turned around while the user read the question
    assert "Delete Ben" in out[3]["title"] and facts == {"Delete Ben": "1"}, show(out) + str(facts)


def test_other_words_at_the_spot_are_a_new_question(settings, policy):
    e = PermissionEngine(settings, policy)
    info = {"hwnd": 7, "window": "Tool", "exe": "tool.exe", "kind": "Button", "label": "Row 0", "names": ["Row 0", "Delete Anna"]}
    names = lambda *n: {"kind": "Button", "exact": True, "names": [*info["names"], *n]}                                         # noqa: E731
    assert e.stricter("click_element", {}, info, names("Delete Ben")) and not e.stricter("click_element", {}, info, names()) and not e.stricter("click_element", {}, info, names("Hall"))


def test_a_word_in_the_middle_of_a_row_can_work_like_a_button(tmp_path):
    t = "Review Lines"
    click = lambda i: ["click_element", {"ref": f"w1-{i}"}]                                                                    # noqa: E731
    out, facts = run(tmp_path, "lines", [MOUSE, READ(t)])
    rows = [int(x.split()[0][3:]) for x in out[0]["text"].splitlines() if "Case 100" in x]
    assert len(rows) == 5, show(out)
    out, facts = run(tmp_path, "lines", [MOUSE, READ(t), *map(click, rows)])
    for x in out[1:3]:                                                      # only the mouse can press these two, and it would hit 'Delete'
        assert x["level"] == "ask" and not x["grant"] and "Delete" in x["reason"], show(out)
    assert out[3]["grant"] and facts == {"selected": "1"}, show(out)        # this one can be chosen without touching its button
    assert out[4]["grant"], show(out)                                       # and this one has only harmless words
    assert not out[5]["grant"] and "every time" in out[5]["reason"], show(out)          # a picture without a name: nobody knows what it does


def test_the_word_that_made_the_rule_ask_is_always_shown(settings, policy):
    e = PermissionEngine(settings, policy)
    info = {"hwnd": 7, "window": "Tool", "exe": "tool.exe", "kind": "Button", "label": "Row 0", "names": ["Row 0", "one", "two", "three", "four", "long text " * 20 + "Delete Ben", "five"]}
    assert "Delete Ben" in e.check("click_element", {}, info).reason
    assert "Pay now" in e.check("click_element", {}, {**info, "names": ["Row 0", "Send", "Remove", "Share", "Pay now"]}).reason


def test_a_button_without_a_name_in_the_middle_of_a_table(tmp_path):
    t = "Review Icons"
    out, facts = run(tmp_path, "icons", [MOUSE, READ(t), ["click_element", {"ref": "w1-0"}]])
    assert out[1]["level"] == "ask" and "every time" in out[1]["reason"] and not out[1]["grant"], show(out)


def test_opening_a_menu_clicks_its_button_once(tmp_path):
    t = "Review Drops"
    out, facts = run(tmp_path, "drops", [READ(t), ["choose", {"window_title": t, "entry": "Reports > x"}]])
    assert facts == {"reports": "1"} and "only 'Reports' was clicked" in out[1]["text"], show(out) + str(facts)
    out, facts = run(tmp_path, "drops", [READ(t), ["choose", {"window_title": t, "entry": "Reports > Week"}], ["choose", {"window_title": t, "entry": "View > Export > As text"}]])
    assert facts.get("week") == "1" and facts.get("astext") == "1" and facts.get("reports") == "1", show(out) + str(facts)


def test_how_much_is_a_new_question(settings, policy):
    e = PermissionEngine(settings, policy)
    place = {"hwnd": 7, "window": "Tool", "exe": "tool.exe", "kind": "MenuItem"}
    for name, hint in (("Delete", "Delete everything"), ("Delete", "Delete the hard disk"), ("Send", "Send 5,000 EUR to Anna"), ("Send", "Send to everyone"), ("Submit", "Submit 900 EUR"),
                       ("Remove", "Remove all users"), ("Execute", "Execute as administrator")):
        info = {**place, "label": name, "names": [name]}
        assert e.stricter("choose", {"entry": name}, info, {"names": [name, hint]}), hint


def test_the_question_names_the_button_that_is_pressed(tmp_path):
    out, _ = run(tmp_path, "buttons", [READ("Review Buttons"), ["choose", {"ref": "@OK:Button", "entry": "x"}]])
    assert "OK > x" in out[1]["reason"] + out[1].get("title", ""), show(out)


# ---------- 2: an appointment is no clock ----------
@pytest.mark.parametrize("app,title", [("visit", "Review Visit"), ("amount", "Review Amount"), ("dose", "Review Dose")])
def test_another_time_amount_or_dose_is_noticed(tmp_path, app, title):
    out, facts = run(tmp_path, app, [READ(title), ["click_element", {"ref": "@OK:Button", "between": [NAMED(title, "Change")]}]])
    assert not facts and out[-1]["status"] == "failed", show(out)


# ---------- 3: private values ----------
def test_private_values_stay_private(tmp_path):
    cases = {"pin": ("Review Pin", ["4711", "8822"], []), "phrase": ("Review Phrase", ["MIIEpAI", "tiger"], []),
             "accounts": ("Review Accounts", ["00123456", "00987654"], [["choose", {"window_title": "Review Accounts", "name": "Account number", "entry": "00987654 Savings"}],
                                                                       ["choose", {"window_title": "Review Accounts", "name": "Account number", "entry": "x"}]]),
             "grid": ("Review Grid", ["4711", "5822"], [["choose", {"ref": "@Staff:Table", "entry": "x"}]]), "staff": ("Review Staff", ["4711", "5822"], [["choose", {"ref": "w1-0", "entry": "x"}]]),
             "plain": ("Review Plain", ["4711"], [])}
    for app, (title, secret, more) in cases.items():
        (tmp_path / app).mkdir()
        out, _ = run(tmp_path / app, app, [READ(title), *more])
        text = " ".join(x.get("text") or "" for x in out)
        assert out[0]["status"] == "done" and not [s for s in secret if s in text], app + show(out)
        if app == "accounts":
            assert [x["level"] for x in out[1:]] == [BLOCK] * 2, show(out)


# ---------- 4: Stop ----------
def test_stop_after_the_button_was_pressed_is_not_cancelled(tmp_path):
    t = "Review Buttons"
    out, facts = run(tmp_path, "buttons", [READ(t), ["stop after", 1.0], ["choose", {"ref": "@OK:Button", "entry": "x"}]])
    assert out[-1]["status"] in (("unknown",) if facts.get("ok") else ("cancelled", "failed")), show(out) + str(facts)


def test_stop_in_a_long_right_click_menu(tmp_path):
    t = "Review Ctx"
    out, facts = run(tmp_path, "ctx", [READ(t), ["click_element", {"ref": "@One file:ListItem", "button": "right"}], READ(t), ["stop after", 0.8], ["click_element", {"ref": "@Entry 27:MenuItem"}]])
    assert "chosen" not in facts and out[-1]["status"] == "cancelled", show(out) + str(facts)


# ---------- 5 and 6: rows and doubles ----------
def test_a_row_that_shows_somebody_else_now(tmp_path):
    t = "Review Roster"
    out, _ = run(tmp_path, "roster", [READ(t), ["click_element", {"ref": "w1-1", "double": True, "between": [NAMED(t, "Sort")]}]])
    assert out[-1]["status"] == "failed" and "changed" in out[-1]["text"] and "Ben" not in out[-1]["text"], show(out)


def test_the_question_says_who_is_in_the_row():
    cells = [Node(None, kind="Edit", name="Name Row 0", value="Anna Meier"), Node(None, kind="Edit", name="Room Row 0", value="12")]
    facts = targets.facts(Node(None, kind="DataItem", name="Row 0", children=cells, parent=Node(None, kind="DataGrid")))
    assert "Anna Meier" in facts["row"] and "12" in facts["row"]


def test_two_of_the_same_name_in_a_long_list(tmp_path):
    t = "Review Long"
    out, facts = run(tmp_path, "long", [READ(t), ["choose", {"window_title": t, "name": "Patients", "entry": "Anna Meier"}],
                                        ["choose", {"window_title": t, "name": "Patients", "entry": "Patient 377"}]])
    assert out[1]["status"] == "failed" and "more than one" in out[1]["text"] and facts == {"index": "377"}, show(out)


# ---------- 7: one press ----------
@pytest.mark.parametrize("app,title,name,key", [("other", "Review Other", "Other reason", "radio"), ("server", "Review Server", "Night shift", "radio"), ("pending", "Review Pending", "Night alarm", "asked")])
def test_one_press_whatever_the_program_does_then(tmp_path, app, title, name, key):
    out, facts = run(tmp_path, app, [READ(title), ["set_box", {"window_title": title, "name": name, "on": True}], ["sleep", 2]])
    assert facts.get(key) == "1" and out[-1]["status"] in ("done", "unknown"), show(out) + str(facts)


def test_a_button_with_a_menu_is_pressed_once(tmp_path):
    t = "Review MenuButton"
    out, facts = run(tmp_path, "menubutton", [READ(t), ["choose", {"ref": "@New letter:Button", "entry": "Mirror"}]])
    assert facts == {"letters": "1"} and out[-1]["status"] == "unknown" and "was pressed" in out[-1]["text"], show(out) + str(facts)
    (tmp_path / "b").mkdir()
    out, facts = run(tmp_path / "b", "menubutton", [READ(t), ["choose", {"ref": "@New letter:Button", "entry": "Zoom"}]])
    assert facts == {"letters": "1", "zoom": "1"}, show(out) + str(facts)


# ---------- 8: what is proof ----------
def test_a_choice_that_the_program_takes_back(tmp_path):
    t = "Review Revert"
    out, facts = run(tmp_path, "revert", [READ(t), ["choose", {"window_title": t, "name": "Dose", "entry": "High"}]])
    assert out[-1]["status"] == "unknown" and "does not show it" in out[-1]["text"], show(out) + str(facts)


@pytest.mark.parametrize("app,title", [("ticker", "Review Ticker"), ("pings", "Review Pings")])
def test_a_counter_that_starts_to_run_is_no_proof(tmp_path, app, title):
    out, facts = run(tmp_path, app, [READ(title), NAMED(title, "Send letter")])
    assert facts == {"sent": "1"} and out[-1]["status"] == "unknown", show(out)


def test_an_error_line_is_no_proof(tmp_path):
    out, facts = run(tmp_path, "lost", [READ("Review Lost"), ["click_element", {"window_title": "Review Lost", "name": "Book room"}]])
    assert out[-1]["status"] == "unknown", show(out)


@pytest.mark.parametrize("answer,status", [("", "done"), ("error", "unknown"), ("gone", "unknown"), ("slow", "unknown")])
def test_a_changed_line_after_an_error(monkeypatch, settings, answer, status):
    look = lambda text: ui_state.Look({1: "x"}, {("a", 1): (text, -1)}, None)           # noqa: E731
    monkeypatch.setattr(ui_state, "settle", lambda *a: look("Connection lost"))
    monkeypatch.setattr(ui_state, "difference", lambda *a: (True, "~ Connection lost"))
    monkeypatch.setattr(windows, "is_open", lambda h: True)
    r = ui_state.report(ToolContext(1, settings, None, None, lambda *a: None), 1, look("Ready"), "pressed 'Send'", answer=answer)
    assert r.status == status


# ---------- 9: text that was meant for a password field ----------
def test_text_is_not_written_down_when_the_field_is_not_usable(tmp_path, settings, policy):
    from test_learning_loop import FakeBrain, Harness, say

    from kiro.tools.base import Tool, ToolError, schema

    def preview(ctx, **k):
        raise ToolError("2 things are called 'Password'.")
    h = Harness(tmp_path, settings, policy, FakeBrain([[("tool", "fill_field", {"text": "tiger-42-river", "name": "Password"}), say("ok")]]))
    h.orch.registry.tools["fill_field"] = Tool("fill_field", "x", schema({"text": {"type": "string"}, "name": {"type": "string"}}, []), lambda ctx, **k: "x", preview)
    h.orch.run_task("fill in")
    assert "fill_field" in str(h.orch.audit.all()) and "tiger-42" not in str(h.orch.audit.all())
    assert "tiger-42" not in str([h.store.task_steps(t["id"]) for t in h.store.list_tasks()])


# ---------- 10: the whole screen ----------
def test_a_field_at_the_edge_of_a_covered_window_is_found(monkeypatch):
    frames = {1: (150, 0, 2000, 900), 2: (0, 0, 1200, 900), 3: (300, 100, 900, 600)}
    monkeypatch.setattr(windows, "visible", lambda: [1, 2, 3])
    monkeypatch.setattr(windows, "frame", frames.get)
    monkeypatch.setattr(windows, "see_through", lambda h: False)
    monkeypatch.setattr(windows, "cls_of", lambda h: "x")
    monkeypatch.setattr(windows, "hangs", lambda h: False)
    monkeypatch.setattr(windows, "closed_to_kiro", lambda h: False)
    monkeypatch.setattr(windows, "_gui", lambda: type("G", (), {"GetWindowLong": staticmethod(lambda h, i: 0)}))
    assert windows.seen_parts(2) == [(0, 0, 150, 900)] and windows.seen_parts(3) == []
    field = Node(None, kind="Edit", name="CVV", value="123", rect=(20, 300, 120, 330))
    monkeypatch.setattr(uia, "tree", lambda h: Node(None, kind="Window", children=[field]))
    fields, silent = pictures._fields_on_screen([1, 2, 3])
    assert [f.secret for f in fields] == ["secret"] and not silent             # not for window 1: nothing of this field is in its part


def test_more_words_for_rows_that_act(settings, policy):
    e = PermissionEngine(settings, policy)
    e.grant("desktop_input", "tool.exe|7")
    for name, level in (("Refund", ASK), ("Withdraw", ASK), ("Cancel appointment", ASK), ("Discharge patient", ASK), ("Anna Meier", AUTO), ("Room 12", AUTO)):
        facts = targets.facts(Node(None, kind="ListItem", name=name, children=[Node(None, kind="Image")]))
        assert e.check("click_element", {}, {"hwnd": 7, "window": "Tool", "exe": "tool.exe", **facts}).level == level, name


def test_the_clock_of_a_window():
    now = time.mktime((2026, 12, 12, 8, 30, 10, 0, 0, -1))
    for old, new, same in (("08:30:10", "08:30:40", True), ("8:30 am", "8:31 am", True), ("08:30", "20:45", False), ("08:30", "08:40", False), ("8:30 am", "8:30 pm", False),
                           ("Time left 04:58", "Time left 04:28", True), ("Time left 04:58", "Time left 09:58", False), ("Visit at 04:58", "Visit at 04:28", False),
                           ("in 9 seconds", "in 2 seconds", True), ("in 9 minutes", "in 2 minutes", False), ("Page 1", "Page 2", False)):
        assert ui_state.went_on(old, new, now, now + 30) is same, (old, new)


# ---------- found in the first comparison on the real screen (14 December 2026) ----------
def test_a_small_window_without_a_title_is_called_by_its_program(monkeypatch):
    """The menus of newer programs are windows of their own without a title. The question did not say which program it was about."""
    texts = {7: "Practice Pages", 8: ""}
    gui = type("Gui", (), {"GetWindowText": staticmethod(texts.get)})
    monkeypatch.setattr(windows, "_gui", lambda: gui)
    monkeypatch.setattr(windows, "root_of", lambda h: h)
    monkeypatch.setattr(windows, "owner_of", lambda h: 7)
    monkeypatch.setattr(windows, "process_of", lambda h: (1, "pages.exe"))
    monkeypatch.setattr(windows, "cls_of", lambda h: "HwndWrapper[x]")
    assert windows.describe(8)["window"] == "Practice Pages" and windows.describe(8)["hwnd"] == 7


def test_half_a_way_in_a_menu_gets_a_useful_answer(tmp_path):
    t = "Practice Menu"
    out, facts = run(tmp_path, "native", [READ(t), ["choose", {"window_title": t, "entry": "Page"}]])
    assert out[1]["status"] == "failed" and "full way" in out[1]["text"] and facts == {}, show(out)
