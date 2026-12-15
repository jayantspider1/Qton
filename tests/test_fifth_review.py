"""What an independent safety review of the repaired lists found on 14 December 2026. Every point has its test here. Windows: Practice18.cs."""
import ctypes
import threading

import pytest
from desk import show, use
from test_lists import Line, Picture

from kiro.settings import load_policy
from kiro.privacy import known
from kiro.security.permissions import ASK, AUTO, PermissionEngine
from kiro.tools import desktop, ocr, pictures, shown, targets, ui_actions, ui_tree, uia, windows
from kiro.tools.base import NotSure, ToolError
from kiro.tools.uia import Node


def run(tmp_path, app, *steps, more=()):
    """(the steps, every line that the program wrote)"""
    title = f"Review {app[4:].capitalize()}"
    out, _ = use(tmp_path, [app, *more], [["sleep", 1.5], ["read_window", {"title": title}], *([t, {"window_title": title, **a} if isinstance(a, dict) and "ref" not in a and "title" not in a else a] for t, a in steps)])
    log = tmp_path / f"{app}.txt"
    return out, log.read_text(encoding="utf-8-sig").splitlines() if log.exists() else []


# ---------- 1: a button or a link in a table ----------
@pytest.mark.parametrize("tool, args", [("fill_field", {"ref": "w1-1", "column": "Action", "text": "Keep"}), ("choose", {"ref": "w1-1", "column": "Action", "entry": "Keep"}),
                                        ("choose", {"ref": "w1-2", "column": "More", "entry": "x"}), ("fill_field", {"ref": "w1-1", "column": "Paid", "text": "True"})])
def test_a_button_in_a_table_is_never_pressed_to_fill_it_in(tmp_path, tool, args):
    out, log = run(tmp_path, "rev_btncell", (tool, args))
    assert out[1]["status"] == "failed" and "cannot be changed here" in out[1]["text"] and not log, show(out)
    assert "column='Guest'" in out[0]["text"]


# ---------- 2: a button that becomes another one while KIRO waits ----------
def test_a_button_that_changed_while_it_was_grey_is_not_pressed(tmp_path):
    out, log = run(tmp_path, "rev_busy", ("click_element", {"name": "Continue", "between": [["click_element", {"window_title": "Review Busy", "name": "Reload"}]]}))
    assert out[1]["status"] == "failed" and "Delete all guests" in out[1]["text"] and not log, show(out)


# ---------- 3: a private field whose label is a heading that opens a part of the window ----------
def test_a_field_under_a_heading_to_open_stays_private(tmp_path):
    out, _ = run(tmp_path, "rev_expander", ("fill_field", {"ref": "w1-2", "text": "9999"}))
    assert "4711" not in show(out) and "77001122" not in out[0]["text"] and "field 'PIN' (private" in out[0]["text"], show(out)
    assert out[1]["level"] == "block"


def test_a_private_label_outside_the_entry_counts(tmp_path):
    out, _ = run(tmp_path, "rev_tabpin")
    assert "4711" not in out[0]["text"] and "entry (private" in out[0]["text"], show(out)


def test_other_words_next_to_a_field_only_make_it_more_private():
    f = Node(None, kind="Edit", value="4711", near="Front door", beside="PIN", looked=True)
    assert "PIN" in targets.field_of(f)
    assert ui_tree.hide_private(f).value == "" and f.secret == "secret" and f.near == "Front door"


# ---------- 4: private numbers in names that KIRO puts together or reads in a picture ----------
def test_an_account_number_in_a_chosen_entry_is_not_told(tmp_path):
    out, _ = run(tmp_path, "rev_pincombo", ("choose", {"ref": "w1-0", "entry": "Eva Lind"}), ("read_window", {"title": "Review Pincombo"}), ("choose", {"ref": "w1-0", "entry": "Nobody"}))
    assert out[1]["status"] == "done" and "Account number (private)" in out[1]["text"], show(out)
    assert not any("77001122" in str(x.get("text")) or "4711" in str(x.get("text")) or "5822" in str(x.get("text")) for x in out), show(out)


def test_card_numbers_in_a_picture_are_not_told(tmp_path):
    out, _ = run(tmp_path, "rev_cardlist")
    text = known.hide(out[0]["text"])[0]
    assert "(private" in text and not any(x in text for x in ("1111 1111", "0000 0000", "8888 8888", "2233", "4455", "6677")), text


def test_a_misread_number_between_card_numbers_is_private_too():
    boxes = [(0, 30 * i, 200, 30 * i + 20) for i in range(4)]
    assert shown._private(["4111 1111 1111 1111", "5500 0000 0000 0004", "4012 gaga gaga 1881", "New card"], boxes) == ["bank", "bank", "bank", ""]
    assert shown._private(["Room 1204", "Dark red"], boxes[:2]) == ["", ""]


@pytest.mark.parametrize("text, said", [("Eva Lind Account number 77001122", "Eva Lind Account number (private)"), ("Ida Holm PIN: 4711", "Ida Holm PIN: (private)"), ("Ida Holm Room 1204", "Ida Holm Room 1204")])
def test_what_may_be_said(text, said):
    assert ui_tree.may_be_said(text) == said


# ---------- 5: words that warn ----------
def test_the_common_name_of_the_entries_still_warns(tmp_path):
    out, log = run(tmp_path, "rev_chips", ("click_element", {"ref": "w1-2"}))
    assert out[1]["level"] == "ask" and not out[1]["grant"] and "Delete" in out[1]["reason"], show(out)


def test_the_text_of_a_pop_up_without_an_owner_warns(tmp_path):
    out, _ = run(tmp_path, "rev_loose", ("click_element", {"ref": "w1-0"}), ("click_element", {"name": "Keep going"}))
    assert not out[2]["grant"] and "deleted permanently" in out[2]["reason"] and "Review Loose" in out[2]["title"], show(out)


# ---------- 6: the name of a drawn entry never comes from another window ----------
def test_a_note_over_the_list_does_not_lend_its_words(tmp_path):
    out, log = run(tmp_path, "rev_cover", ("choose", {"ref": "@Task:List", "entry": "Show guests"}), ("click_element", {"ref": "@Delete guests"}))
    assert "entry 'Delete guests'" in out[0]["text"] and "entry 'Show guests'" not in out[0]["text"], show(out)
    assert out[1]["status"] == "failed" and not out[1]["grant"], show(out)
    assert not out[2]["grant"] and "Delete guests" in out[2]["reason"] and log == ["chosen=Delete guests"], show(out)


def test_when_the_list_cannot_draw_itself_and_something_lies_over_it(monkeypatch):
    monkeypatch.setattr(pictures, "printed", lambda h: None)
    monkeypatch.setattr(pictures, "of_window", lambda h: ("picture", 0, 0))
    monkeypatch.setattr(windows, "family", lambda h: [2, 1])
    monkeypatch.setattr(windows, "frame", lambda h: {1: (0, 0, 400, 400), 2: (100, 100, 200, 200)}[h])
    assert pictures._alone(1, [(0, 0, 90, 20)]) == ("picture", 0, 0)
    with pytest.raises(ValueError):
        pictures._alone(1, [(90, 110, 180, 130)])


def test_a_name_from_the_picture_asks_every_time():
    node = Node(None, kind="ListItem", name="Dark red", drawn=True, can_select=True)
    engine = PermissionEngine(None, load_policy())
    assert targets.facts(node)["found_by"] == "picture"
    verdict = engine._check_target("click_element", targets.facts(node), "")
    assert verdict.level == ASK and verdict.level != AUTO and "picture" in verdict.reason


# ---------- 7: the program has to hear about the choice ----------
def test_a_list_of_file_names_is_an_ordinary_list(tmp_path):
    out, log = run(tmp_path, "rev_files", ("choose", {"ref": "w1-1", "entry": "plan_z.docx"}), ("click_element", {"ref": "@plan_z.docx"}), ("choose", {"ref": "w1-1", "entry": "plan_c.docx"}))
    assert log[0] == "chosen=plan_z.docx" and log[-1] == "chosen=plan_c.docx" and out[3]["status"] == "done", show(out)


def test_a_drop_down_of_file_names_is_an_ordinary_one(tmp_path):
    out, log = run(tmp_path, "rev_fcombo", ("choose", {"name": "File", "entry": "notes.txt"}), ("read_window", {"title": "Review Fcombo"}))
    assert log == ["chosen=notes.txt"] and "= 'notes.txt'" in out[2]["text"] and "'data.csv'" in out[0]["text"], show(out)


def test_a_click_on_a_drawn_entry_reaches_the_program(tmp_path):
    out, log = run(tmp_path, "rev_dlist", ("click_element", {"ref": "@Olive green"}), ("click_element", {"ref": "@White"}))
    assert log == ["chosen=Olive green 2", "chosen=White 0"], show(out)


@pytest.mark.parametrize("texts, drawn", [(["App+Paint"] * 4, True), (["App+Paint"], True), (["App+Circle", "App+Square", "App+Circle"], True), (["plan.docx", "notes.txt"], False), (["plan.docx", "Blue"], False), ([], False)])
def test_which_lists_the_program_draws_itself(texts, drawn):
    assert shown.by_the_program(texts) is drawn


# ---------- 8: nothing is written that was only read in a picture ----------
def test_adding_to_a_field_uses_its_real_text(tmp_path):
    out, log = run(tmp_path, "rev_host", ("fill_field", {"ref": "w1-0", "text": ".b", "add_to_end": True}))
    assert out[1]["status"] == "done" and log == ["text=reports.quarterly.finance.internal.b"], show(out)


# ---------- 9: the whole list, not the first match ----------
def test_the_second_line_of_another_entry_is_not_the_entry(tmp_path):
    out, log = run(tmp_path, "rev_virt", ("choose", {"ref": "w1-1", "entry": "Per Dahl"}), ("choose", {"ref": "w1-1", "entry": "nobody 3"}))
    assert log == ["chosen=Per Dahl"] and out[1]["status"] == "done", show(out)
    assert out[2]["status"] == "failed", show(out)


def entry(*lines, y=0):
    e = Node(None, kind="ListItem", name="Person", rect=(0, y, 200, y + 40))
    e.children = [Node(None, kind="Text", name=t, rect=(0, y + 20 * i, 100, y + 20 * i + 16)) for i, t in enumerate(lines)]
    return e


def test_an_entry_counts_by_its_first_line_only():
    all_of_them = [entry("Ida Holm", "Per Dahl"), entry("Eva Lind", "nurse", y=40)]
    assert ui_actions.named(all_of_them, "Per Dahl", "this list", True) is None
    assert ui_actions.named(all_of_them, "Eva Lind", "this list") is None
    assert ui_actions.named(all_of_them, "Eva Lind", "this list", True) is all_of_them[1]
    assert ui_actions.named(all_of_them, "Eva Lind nurse", "this list") is all_of_them[1]


def go(p, want):
    facts = desktop._picture_facts(p.item, want)
    p.ctx.state["approved_facts"] = (desktop._core(facts), None, 0)
    return desktop._choose_in_picture(p.ctx, p.item, 1, want)


def test_a_second_one_on_another_page_of_the_picture(monkeypatch):
    p = Picture(monkeypatch, ["Alto", "Tenor", "Bass", "Baritone", "Soprano", "Mezzo", "Tenor"])
    with pytest.raises(ToolError, match="2 times"):
        go(p, "Tenor")
    assert p.value == "Alto"


def test_the_wheel_stands_still_when_another_window_is_there(monkeypatch):
    import pyautogui
    p, turned = Picture(monkeypatch, ["Alto", "Tenor", "Bass", "Baritone", "Soprano"]), []
    monkeypatch.setattr(windows, "belongs", lambda a, b: a != 99)
    monkeypatch.setattr(windows, "at_point", lambda *a: 99)
    monkeypatch.setattr(pyautogui, "scroll", turned.append)
    with pytest.raises(ToolError, match="Another window"):
        go(p, "Soprano")
    assert not turned and p.value == "Alto"


def test_pages_are_joined_where_they_overlap():
    join = desktop._joined
    assert join(["a", "b", "c"], ["b", "c", "d"]) == ["a", "b", "c", "d"]
    assert join(["a", "b", "c", "d"], ["b", "x", "d", "e"]) == ["a", "b", "c", "d", "e"]              # one line was read differently the second time
    assert join(["a", "b"], ["c", "d"]) == ["a", "b", "c", "d"]


# ---------- 10: what counts as a proof ----------
def test_an_entry_that_the_program_put_back(tmp_path):
    out, log = run(tmp_path, "rev_putback", ("choose", {"name": "Helper", "entry": "Ida Holm"}), ("choose", {"name": "Flight", "entry": "LH 1202"}))
    assert [x["status"] for x in out[1:]] == ["unknown", "unknown"] and "Ida Holmberg" in out[1]["text"] and "LH 1203" in out[2]["text"], show(out)


@pytest.mark.parametrize("have, drawn, entry_, asked, others, yes", [
    ("Dark red", False, "Dark red", "Dark red", [], True),
    ("Dork red", True, "Dark red", "Dark red", ["White"], True),                       # one letter misread in the picture
    ("Dork red", False, "Dark red", "Dark red", ["White"], False),
    ("Light red", True, "Light rod", "Light rod", ["Light red"], False),                # another entry fits better
    ("Flight LH 1203 to Rome", True, "Flight LH 1202 to Rome", "Flight LH 1202 to Rome", [], False),
    ("Per Dahl", False, "Per Dahl nurse", "Per Dahl", ["Eva Lind nurse"], True),
    ("Per Dahl", False, "Per Dahl nurse", "Per Dahl", ["Per Dahl doctor"], False),
    ("Ida Holmberg", True, "Ida Holm", "Ida Holm", [], False)])
def test_what_proves_a_choice(monkeypatch, have, drawn, entry_, asked, others, yes):
    monkeypatch.setattr(ui_actions, "_now", lambda n, picture: (have, drawn))
    assert ui_actions.shows(None, entry_, asked, others) is yes


@pytest.mark.parametrize("entries", [["Alto", "Bass", "Tenor", "Bass clarinet"], ["Alto", "Bass", "Tenor", "Other"]])
def test_a_longer_name_is_no_proof_in_the_picture(monkeypatch, entries):
    p = Picture(monkeypatch, entries, takes=False)
    click = p.click
    monkeypatch.setattr(desktop, "_click_at", lambda ctx, x, y, *a: (click(ctx, x, y, *a), setattr(p, "value", "Bass clarinet") if y >= 130 else None))
    with pytest.raises(NotSure, match="Bass clarinet"):
        go(p, "Bass")


def test_the_label_in_front_of_a_drop_down_is_not_its_text(monkeypatch):
    item = ui_tree.Item(1, "", "Alto", "Picture", None, (200, 100, 240, 120))
    line = ocr.Line("Voice Tenor v", (0, 12, 300, 32), [("Voice", (0, 12, 10, 32)), ("Tenor", (25, 12, 70, 32)), ("v", (200, 12, 208, 32))])
    monkeypatch.setattr(pictures, "grab", lambda box: box)
    monkeypatch.setattr(ocr, "read", lambda img: [line, Line("Bass", (25, 60, 70, 80))])
    assert desktop._in_the_place_of(item, 40) == "Tenor v"


# ---------- 11: names of drop-downs ----------
def test_labels_behind_their_drop_downs_keep_them_apart(tmp_path):
    out, log = run(tmp_path, "rev_behind", ("choose", {"name": "New room", "entry": "Room B"}))
    assert "drop-down 'Old room'" in out[0]["text"] and "drop-down 'New room'" in out[0]["text"] and log == ["New room=Room B"], show(out)


# ---------- 12: Stop ----------
def test_stop_while_a_drawn_list_is_read(tmp_path):
    out, log = run(tmp_path, "rev_slowdrawn", ("prepare", "stop in the last look at a drawn list"), ("choose", {"ref": "w1-0", "entry": "Dark red"}))
    assert out[-1]["status"] == "cancelled" and not log, show(out)


@pytest.mark.parametrize("a, b, same", [("Dark red", "dark  red", True), ("Dark red", "Dork red", True), ("LH 1202 Rome", "LH 1203 Rome", False), ("Copy guests", "Delete guests", False), ("", "", True), ("Dark red", "", False)])
def test_the_same_text_read_twice(a, b, same):
    assert shown.alike(a, b) is same


# ---------- an open list of an older program: Windows says that every window of the PC is a part of it ----------
def test_an_open_list_of_an_older_program_can_be_read_and_used(tmp_path):
    out, log = run(tmp_path, "rev_behind", ("click_element", {"name": "Old room"}), ("read_window", {"title": "Review Behind"}), ("click_element", {"name": "Room B"}), ("read_window", {"title": "Review Behind"}))
    assert "'Old room' = 'Room A' (open)" in out[2]["text"] and "entry 'Room C'" in out[2]["text"] and "'New room' = 'Room A' (closed)" in out[2]["text"], show(out)
    assert log == ["Old room=Room B"] and "'Old room' = 'Room B' (closed)" in out[4]["text"], show(out)


def test_an_open_drawn_list_is_read_with_its_chosen_entry(tmp_path):
    out, log = run(tmp_path, "rev_slowdrawn", ("click_element", {"ref": "w1-0"}), ("read_window", {"title": "Review Slowdrawn"}), ("click_element", {"ref": "@Light red"}))
    assert all(f"entry '{x}'" in out[2]["text"] for x in ("White", "Dark red", "Light red", "Olive green")) and "Paint" not in out[2]["text"], show(out)
    assert log == ["chosen=Light red"], show(out)


# ---------- smaller notes ----------
def test_every_thread_gets_the_real_positions():
    user, seen = ctypes.windll.user32, []
    user.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p

    def work():
        windows.real_pixels()
        seen.append(user.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(user.GetThreadDpiAwarenessContext())))
    for _ in range(3):
        t = threading.Thread(target=work)
        t.start()
        t.join()
    assert seen == [2, 2, 2]


def test_headings_that_do_not_fit_the_cells(monkeypatch):
    table, row = Node(None, kind="Table"), Node(None, kind="DataItem", name="Row 0")
    row.parent = table
    monkeypatch.setattr(ui_tree, "parts_of", lambda r: [Node(None, kind="DataItem", value=x) for x in ("Ames", "Soup")])
    monkeypatch.setattr(ui_tree, "column_names", lambda t, n: ["Saturday"])
    with pytest.raises(ToolError, match="which heading"):
        ui_tree.cell_of(ui_tree.Item(1, "row: Ames | Soup", "Row 0", "DataItem", row), "Saturday")


@pytest.mark.parametrize("label, kind, asks", [("Book", "Button", True), ("Book now", "Button", True), ("Book 2 seats", "Button", True), ("Book", "ListItem", False), ("Book title", "Button", False), ("Address book", "Button", False),
                                               ("Bookmarks", "Button", False)])
def test_booking_asks_every_time(label, kind, asks):
    verdict = PermissionEngine(None, load_policy())._check_target("click_element", {"label": label, "kind": kind, "names": [label]}, "")
    assert (verdict is not None) is asks


# ========== the second look at these repairs, on the same day ==========
def test_the_open_list_of_another_program_is_not_read_or_pressed(tmp_path):
    out, log = run(tmp_path, "rev_opens", ("click_element", {"name": "Room"}), ("read_window", {"title": "Review Opens"}), ("click_element", {"name": "Secret two"}), ("click_element", {"name": "Room 2"}), more=["rev_bank"])
    other = (tmp_path / "rev_bank.txt").read_text(encoding="utf-8-sig").splitlines()
    assert other == ["open=True"], show(out)                             # it was open the whole time, and nothing was chosen there
    assert "entry 'Room 3'" in out[2]["text"] and "Secret" not in "".join(str(x["text"]) for x in out[:3]), show(out)
    assert out[3]["status"] == "failed" and log == ["Review Opens=Room 2"], show(out)


def test_the_list_of_a_protected_program_is_never_a_part(monkeypatch):
    """Also when Windows says that it belongs to this drop-down."""
    class El:
        CurrentProcessId = 7

        def __init__(self, hwnd, kids=()):
            self.CachedNativeWindowHandle, self.kids = hwnd, kids

        def FindAllBuildCache(self, *a):
            return type("All", (), {"Length": len(self.kids), "GetElement": lambda s, i: self.kids[i]})()
    import win32gui
    from kiro.tools import old_controls
    monkeypatch.setitem(uia._made, "api", type("Api", (), {"ControlViewCondition": None}))
    monkeypatch.setitem(uia._made, 1, None)
    monkeypatch.setattr(uia, "_node", lambda el, parent=None: Node(el, kind="ComboBox", hwnd=el.CachedNativeWindowHandle, parent=parent))
    monkeypatch.setattr(win32gui, "IsChild", lambda a, b: False)
    monkeypatch.setattr(old_controls, "list_of", lambda h: 20)
    monkeypatch.setattr(windows, "process_of", lambda h: (5, "shop.exe"))
    combo = El(10, [El(20), El(30), El(0)])                             # its list, the list of another program, something without a window from another program
    monkeypatch.setattr(windows, "closed_to_kiro", lambda h: False)
    assert [c.hwnd for c in uia._beside_open_lists(combo, {10, 20}).children] == [20]
    monkeypatch.setattr(windows, "closed_to_kiro", lambda h: h == 20)
    assert uia._beside_open_lists(combo, {10, 20}).children == []


PRIVATE_ONES = ("Summer!", "X7K9Q2", "DE89", "3704", "4.7.1.1")


def test_passwords_with_letters_are_not_told(tmp_path):
    out, log = run(tmp_path, "rev_pins", *[("choose", {"name": "Person", "entry": x}) for x in ("Per Dahl", "Ida Holm", "Eva Lind", "Kai Moe", "Bo Ek", "Nobody")])
    assert log == [f"chosen={x}" for x in ("Per Dahl", "Ida Holm", "Eva Lind", "Kai Moe", "Bo Ek")], show(out)
    assert not [x for x in PRIVATE_ONES if any(x in str(y.get("text")) for y in out)], show(out)
    assert "'Per Dahl Password (private)'" in out[1]["text"] and "Bo Ek Room 1204" in out[5]["text"], show(out)


def test_passwords_in_a_list_are_not_told(tmp_path):
    out, _ = run(tmp_path, "rev_pinlist")
    assert not [x for x in PRIVATE_ONES if x in out[0]["text"]] and "entry 'Per Dahl Password (private)'" in out[0]["text"] and "Bo Ek Room 1204" in out[0]["text"], show(out)


@pytest.mark.parametrize("how, text, said", [
    ("all", "Per Dahl Password Summer!", "Per Dahl Password (private)"), ("all", "Per Dahl Password hunter", "Per Dahl Password (private)"), ("all", "Kai पिन: 4711", "Kai पिन: (private)"),
    ("all", "Reset password", "Reset password"), ("all", "Bo Ek Room 1204", "Bo Ek Room 1204"),
    ("entry", "Per Dahl Password Summer!", "Per Dahl Password (private)"), ("entry", "Password: summer", "Password: (private)"), ("entry", "Password and security", "Password and security"),
    ("entry", "Eva Lind Account number 77001122", "Eva Lind Account number 77001122"), ("entry", "Wrong password! Try again!", "Wrong password! Try again!"), ("entry", "PIN code 500032", "PIN code 500032")])
def test_what_is_hidden_in_an_entry(how, text, said):
    assert ui_tree.may_be_said(text, how) == said


@pytest.mark.parametrize("text, said", [
    ("Your PIN is 4711", "Your PIN is (private)"), ("Your password is hunter22.", "Your password is (private)"), ("PIN: 4.7.1.1", "PIN: (private)"), ("Your password is wrong", "Your password is wrong"),
    ("Enter the password for anna1", "Enter the password for anna1"), ("Password changed 12.10.2026", "Password changed 12.10.2026"), ("OTP valid for 10min", "OTP valid for 10min")])
def test_what_is_hidden_in_a_sentence(text, said):
    assert ui_tree._masked(text, "secret") == said


@pytest.mark.parametrize("entries, want", [(["Alto", "A-", "B-", "AB-"], "A+"), (["Alto", "Ward S", "Ward N"], "Ward 5"), (["Alto", ">5 mg", "Bass"], "<5 mg"), (["Alto", "15 mg", "Bass"], "1.5 mg"), (["Alto", "1/2", "Bass"], "12")])
def test_signs_and_numbers_in_a_picture_count(monkeypatch, entries, want):
    p = Picture(monkeypatch, entries)
    with pytest.raises(ToolError):
        go(p, want)
    assert p.value == "Alto"


def test_the_text_that_was_really_read_can_be_chosen(monkeypatch):
    p = Picture(monkeypatch, ["Alto", "Ward S", "Ward N"])
    with pytest.raises(ToolError, match="KIRO reads 'Ward S'"):
        go(p, "Ward 5")
    assert "It shows 'Ward S' now" in str(go(Picture(monkeypatch, ["Alto", "Ward S", "Ward N"]), "Ward S"))


def test_a_label_of_the_same_window_lends_no_words(tmp_path):
    out, log = run(tmp_path, "rev_label", ("choose", {"name": "Task", "entry": "Show guests"}), ("click_element", {"ref": "w1-5"}))
    assert "entry 'Show guests'" not in out[0]["text"] and "entry 'Practice18+Colour'" in out[0]["text"] and out[1]["status"] == "failed", show(out)
    assert not out[2]["grant"] and "could not read its words" in out[2]["reason"], show(out)          # (a busy PC can leave one more entry unread: then it asks too)


def test_what_lies_over_an_entry_without_a_window_of_its_own(monkeypatch):
    monkeypatch.setattr(windows, "root_of", lambda h: 1)
    top = Node(None, kind="Window", hwnd=1, rect=(0, 0, 400, 400))
    entry_, below = (Node(None, kind="ListItem", name="App+Paint", rect=(0, y, 200, y + 20), parent=top) for y in (0, 40))
    note = Node(None, kind="Text", name="Show guests", rect=(0, 5, 100, 18), parent=top)
    top.children = [entry_, below, note]
    assert shown._covered(entry_) and not shown._covered(below)


@pytest.mark.parametrize("a, b", [("Lock all doors", "Unlock all doors"), ("Paid invoices", "Not paid invoices"), ("Delete guests now", "Select guests now"), ("A+", "A-"), ("Ward 5", "Ward S")])
def test_another_text_is_never_the_same_one(a, b):
    assert not shown.same_text(a, b)
    assert a == "Ward 5" or not shown.alike(a, b)


def test_an_entry_that_changed_is_not_chosen(monkeypatch):
    from kiro.tools import old_controls
    here = Node(None, kind="ListItem", name="Unlock all doors", runtime_id=(1,))
    asked = Node(None, kind="ListItem", name="Lock all doors", runtime_id=(1,))
    monkeypatch.setattr(ui_actions, "_entries", lambda *a: [here])
    monkeypatch.setattr(old_controls, "ask", lambda *a: 1)
    monkeypatch.setattr(old_controls, "choose_in_list", lambda *a: pytest.fail("chosen"))
    ctx = type("Ctx", (), {"check_stop": lambda s: None})()
    with pytest.raises(ToolError, match="changed"):
        ui_actions._choose_drawn(ctx, Node(None, kind="List", hwnd=5), asked, None, False, False)


def test_a_heading_that_only_says_pin_counts_for_all_its_fields(tmp_path):
    out, _ = run(tmp_path, "rev_heads")
    assert not any(x in out[0]["text"] for x in ("4711", "5512", "5513")) and "'12'" in out[0]["text"] and "'90'" in out[0]["text"], show(out)


@pytest.mark.parametrize("label", ["Book for 120 EUR", "Book your stay", "Book online", "Book session", "Complete booking", "Finish booking", "Prenota"])
def test_every_way_to_book_asks(label):
    assert PermissionEngine(None, load_policy())._check_target("click_element", {"label": label, "kind": "Button", "names": [label]}, "") is not None


def test_book_behind_a_picture_asks():
    assert PermissionEngine(None, load_policy())._check_target("click_element", {"label": "ticket", "kind": "Button", "names": ["ticket", "Book"]}, "") is not None


# ========== the third look ==========
@pytest.mark.parametrize("how", ["all", "entry", "text"])
@pytest.mark.parametrize("text, said", [("Password: correct horse battery staple", "Password: (private)"), ("Kennwort: Sommer Wind", "Kennwort: (private)"),
                                        ("Password is hunter", "Password is (private)"), ("Door code is 12AB, room 3", "Door code is (private), room 3"),
                                        ("Recovery phrase: apple river stone", "Recovery phrase: (private)")])
def test_secrets_of_several_words(how, text, said):
    assert ui_tree._masked(text, "secret", how) == (said.split(",")[0] if how == "all" else said)         # in a name that KIRO put together, all goes


@pytest.mark.parametrize("text", ["Your one-time code is (private) since 2026-12-14", "Your password is wrong, try again", "Password: required", "Password is case sensitive", "Your PIN has expired", "Password and security"])
def test_what_a_sentence_says_about_a_password_stays(text):
    assert ui_tree._masked(text, "secret", "text") == text


@pytest.mark.parametrize("name", ["Your PINs", "PINs", "Passwords", "Account numbers", "Secret answers", "OTPs"])
def test_plural_names_are_private_too(name):
    from kiro.security import words
    assert words.private(words.plain(name), name)


def test_a_group_of_pins_hides_all_its_fields(tmp_path):
    out, _ = run(tmp_path, "rev_heads")
    assert not any(x in out[0]["text"] for x in ("5512", "5513", "6612", "6613")), show(out)


@pytest.mark.parametrize("label, asks", [("Book value", False), ("Book keeping", False), ("Book reader", False), ("Book Antiqua", False), ("Book 3", False), ("Book 2 of 7", False),
                                         ("Book 2 seats", True), ("Book now", True)])
def test_book_that_binds_and_book_that_does_not(label, asks):
    verdict = PermissionEngine(None, load_policy())._check_target("click_element", {"label": label, "kind": "Button", "names": [label]}, "")
    assert (verdict is not None) is asks
    assert PermissionEngine(None, load_policy())._check_target("click_element", {"label": "Next", "kind": "Button", "names": ["Next", "Book 3 of 7"]}, "") is None


@pytest.mark.parametrize("a, b, same", [("Dark red", "Dork red", True), ("Close account", "Clone account", False), ("Stop alarm", "Step alarm", False), ("Hide all", "Hire all", False),
                                        ("Send all", "Sand all", False)])
def test_only_letters_that_a_picture_mixes_up(a, b, same):
    assert shown.alike(a, b) is same


def test_the_open_list_of_another_window_of_the_same_program(tmp_path):
    out, log = run(tmp_path, "rev_twowin", ("read_window", {"title": "Review Twowin"}), ("click_element", {"name": "Secret two"}), ("click_element", {"name": "Room"}),
                   ("click_element", {"name": "Room 2"}))
    assert "Secret" not in out[0]["text"] + out[1]["text"] and out[2]["status"] == "failed", show(out)
    assert "Review Twowin=Room 2" in log and "Second bank=Secret two" not in log, show(out)            # (its list closes by itself, and then the program writes its old entry again)


# ========== the fourth look ==========
@pytest.mark.parametrize("how, text, said", [("entry", "Password\tSommerWind", "Password\t(private)"), ("entry", "Seed phrase legal winner thank year", "Seed phrase (private)"),
                                             ("entry", "Password SommerWind", "Password (private)"), ("entry", "Password: required", "Password: required"),
                                             ("text", "Password  required", "Password  required")])
def test_secrets_without_a_colon(how, text, said):
    assert ui_tree._masked(text, "secret", how).replace("  (private)", " (private)") == said


@pytest.mark.parametrize("name, private_", [("Map pins", False), ("Dropped pins", False), ("Pins", False), ("Your PINs", True), ("PINs", True), ("Your pins", True)])
def test_pins_on_a_map_are_no_pins(name, private_):
    from kiro.security import words
    assert bool(words.private(words.plain(name), name)) is private_


# ========== the practice programs on the real screen, 15 December ==========
def test_the_entries_of_a_closed_list_show_which_program_is_meant(monkeypatch):
    import win32gui
    from kiro.tools import meant, old_controls
    monkeypatch.setattr(win32gui, "EnumChildWindows", lambda h, f, _: [f(c, None) for c in (11, 12, 13)])
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda h: True)
    monkeypatch.setattr(windows, "cls_of", lambda h: {11: "WindowsForms10.COMBOBOX.app.0.1", 12: "WindowsForms10.BUTTON.app.0.1", 13: "ListBox"}[h])
    monkeypatch.setattr(old_controls, "entries", lambda h, drop, most=2000: {11: ["Stonemouth", "Kestrel Bay"], 13: ["Morning", "Evening"]}[h])
    assert meant._entries(1) == ["Stonemouth", "Kestrel Bay", "Morning", "Evening"]
    weights = meant._weights("I still need the ferry for the way back: Stonemouth to Kestrel Bay, in the morning.")
    points, found, named = meant.compare(weights, "Ferry Planner", ["From", "To", *meant._entries(1)])
    assert named and set(found) == {"ferry", "Stonemouth", "Kestrel", "Bay", "morning"}


def test_small_writing_is_read_once_more_before_not_sure(monkeypatch):
    p = Picture(monkeypatch, ["Soprano", "Alto", "Tenor"])
    monkeypatch.setattr(desktop, "_in_the_place_of", lambda item, wide, bigger=1: "Alto" if bigger > 1 else "Nto")
    assert "It shows 'Alto' now" in str(go(p, "Alto"))
    p = Picture(monkeypatch, ["Soprano", "Alto", "Tenor"])
    monkeypatch.setattr(desktop, "_in_the_place_of", lambda item, wide, bigger=1: "Tenor" if bigger > 1 else "Nto")
    with pytest.raises(NotSure, match="shows 'Nto'"):
        go(p, "Alto")
