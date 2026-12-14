"""KIRO's tools for programs, tried on practice windows of three kinds (Windows Forms, WPF, Tk). The windows are on a second desktop
that nobody sees. After each test the PROGRAM says what arrived, not only what the window shows: some controls show a new value without
telling their program."""
import pytest
from desk import show, use


def read(title, **more):
    return ["read_window", {"title": title, **more}]


def press(title, name, **more):
    return ["click_element", {"window_title": title, "name": name, **more}]


def fill(title, name, text, **more):
    return ["fill_field", {"window_title": title, "name": name, "text": text, **more}]


def pick(title, entry, **more):
    return ["choose", {"window_title": title, "entry": entry, **more}]


def box(title, name, on):
    return ["set_box", {"window_title": title, "name": name, "on": on}]


# ---------- menus ----------
def test_menus_with_menus_in_them(tmp_path):
    out, facts = use(tmp_path, "editor", [
        read("Practice Editor"), pick("Practice Editor", "View > Zoom > 150%"), pick("Practice Editor", "View > Status bar"), pick("Practice Editor", "View > Full page"),
        pick("Practice Editor", "View"), pick("Practice Editor", "View > Zoom > 175%"), pick("Practice Editor", "Edit > Sort..."), box("Practice Editor", "Z to A", True),
        press("Practice Editor", "OK")])
    assert facts["editor"] == {"zoom": "150%", "bar": "off", "sort": "Z to A"}, show(out)
    assert "'Full page' (grey)" in out[0]["text"]
    assert out[3]["status"] == "failed" and "grey" in out[3]["text"]
    assert out[4]["status"] == "failed" and "opens more entries" in out[4]["text"]
    assert out[5]["status"] == "failed" and "'200%'" in out[5]["text"]
    assert "Sort lines" in out[6]["text"] and "Z to A" in out[6]["text"]            # the new dialog comes with the answer


def test_windows_own_menus_and_a_right_click_menu(tmp_path):
    out, facts = use(tmp_path, "native", [
        read("Practice Menu"), pick("Practice Menu", "File > Export as > Plain text"), press("Practice Menu", "Summer plan", button="right"),
        pick("Practice Menu", "Mark as nothing"), press("Practice Menu", "Autumn plan", button="right"), pick("Practice Menu", "Mark as done")])
    assert facts["native"] == {"export": "Plain text", "done": "Autumn plan"}, show(out)
    assert "'Export as' (opens more)" in out[0]["text"] and "'Mark as done'" in out[2]["text"]
    assert out[3]["status"] == "failed"


def test_a_right_click_menu_stays_open_while_you_think(tmp_path):
    """Setting the keyboard to the entry came seconds late and closed the menu (practice run with Claude, 12 December 2026)."""
    out, facts = use(tmp_path, "native", [read("Practice Menu"), press("Practice Menu", "Autumn plan", button="right"), ["sleep", 5],
                                          press("Practice Menu", "Mark as done")])
    assert facts["native"] == {"done": "Autumn plan"}, show(out)


@pytest.mark.parametrize("app,title,ref,entry,want", [
    ("native", "Practice Menu", "@File:MenuItem", "Export as > Page", {"export": "Page"}), ("editor", "Practice Editor", "@View:MenuItem", "View > Zoom > 150%", {"zoom": "150%"}),
    ("counter", "Practice Counter", "w1-2", "Sort > By date", {"sort": "By date"})])
def test_a_menu_of_the_bar_by_its_number(tmp_path, app, title, ref, entry, want):
    out, facts = use(tmp_path, app, [read(title), ["choose", {"ref": ref, "entry": entry}]])
    assert facts[app] == want, show(out)


def test_a_click_on_a_list_entry_tells_the_program(tmp_path):
    """The entry looked chosen, but the program did not know it, and its button stayed grey (practice run with Claude, 12 December 2026, at 150%)."""
    t = "Practice Slow"
    out, facts = use(tmp_path, "slow", [read(t), press(t, "Search"), ["read_window", {"title": t, "wait_for": "Green folder"}], press(t, "Green folder"), press(t, "Take")])
    assert facts["slow"] == {"taken": "Green folder"}, show(out)


@pytest.mark.parametrize("ref,index", [("w1-3", "2"), ("w1-5", "4"), ("w1-6", "5")])
def test_the_right_one_of_several_entries_with_the_same_name(tmp_path, ref, index):
    out, facts = use(tmp_path, "twins", [read("Review Twins"), ["click_element", {"ref": ref}]])
    assert facts["twins"] == {"index": index}, show(out)


def test_buttons_with_a_menu(tmp_path):
    out, facts = use(tmp_path, "bar", [read("Practice Bar"), pick("Practice Bar", "Paper > A5"), ["choose", {"ref": "@Draft:Button", "entry": "Extra fine"}],
                                       press("Practice Bar", "Next page")])
    assert facts["bar"] == {"paper": "A5", "mode": "Extra fine", "page": "2"}, show(out)


def test_menus_that_the_program_draws_itself(tmp_path):
    """Tk: Windows knows no names there. KIRO reads them in the picture of the open menu."""
    pytest.importorskip("winrt.windows.media.ocr")
    out, facts = use(tmp_path, "counter", [pick("Practice Counter", "Tools > Count letters"), pick("Practice Counter", "Tools > Sort > By date"),
                                           pick("Practice Counter", "Tools > Publish"), pick("Practice Counter", "Tools > Count pages")])
    assert facts["counter"] == {"counted": "letters", "sort": "By date"}, show(out)
    assert "grey" in out[2]["text"] and out[3]["status"] == "failed" and "Count words" in out[3]["text"]


# ---------- lists and drop-downs ----------
def test_drop_downs_that_depend_on_each_other(tmp_path):
    out, facts = use(tmp_path, "order", [
        read("Practice Order"), pick("Practice Order", "Rome", name="City"), pick("Practice Order", "italy", name="Country"), read("Practice Order", wait_for="Cities loaded"),
        pick("Practice Order", "Oslo", name="City"), pick("Practice Order", "Turin", name="City"), pick("Practice Order", "Red", name="Colour"),
        fill("Practice Order", "Colour", "Light green"), press("Practice Order", "Keep")])
    assert facts["order"] == {"country": "Italy", "city": "Turin", "colour": "Light green"}, show(out)
    assert out[1]["status"] == "failed" and "grey" in out[1]["text"]
    assert out[4]["status"] == "failed" and "'Milan'" in out[4]["text"]
    assert "is there now" in out[3]["text"]


def test_trees_and_several_choices(tmp_path):
    out, facts = use(tmp_path, ["tree", "photo"], [
        pick("Practice Tree", "Garden > Kitchen", name="Places"), ["set_box", {"ref": "@Kitchen:CheckBox", "on": True}], press("Practice Tree", "Keep"),
        pick("Practice Photo", "Lake", name="Pictures"), pick("Practice Photo", "Tower", name="Pictures", also=True),
        box("Practice Photo", "Large", True), box("Practice Photo", "Medium", False), box("Practice Photo", "Small", False), press("Practice Photo", "Keep")])
    assert facts["tree"] == {"chosen": "Garden\\Kitchen", "ticked": "Garden\\Kitchen"}, show(out)
    assert facts["photo"] == {"pictures": "Lake|Tower", "sizes": "Large"}, show(out)
    assert "already" in out[7]["text"]


def test_numbers_sliders_and_dates(tmp_path):
    out, facts = use(tmp_path, "clock", [read("Practice Clock"), fill("Practice Clock", "Minutes", "42"), fill("Practice Clock", "Volume", "80"), fill("Practice Clock", "Volume", "8"),
                                         fill("Practice Clock", "Day", "soon"), fill("Practice Clock", "Day", "2027-03-31"), press("Practice Clock", "Keep")])
    assert facts["clock"] == {"minutes": "42", "volume": "8", "day": "2027-03-31"}, show(out)
    assert "0 to 10" in out[2]["text"] and out[2]["status"] == "failed" and out[4]["status"] == "failed"


# ---------- the newer kind of program ----------
def test_wpf_lists_and_tables(tmp_path):
    out, facts = use(tmp_path, ["parts", "stock", "folders"], [
        read("Practice Parts"), pick("Practice Parts", "Large", name="Size"), pick("Practice Parts", "Steel", name="Material"), pick("Practice Parts", "Part 377", name="Parts"), press("Practice Parts", "Keep"),
        read("Practice Stockroom"), pick("Practice Stockroom", "Chair", name="Stock"), press("Practice Stockroom", "Keep"),
        pick("Practice Folders", "Invoices > 2026", name="Folders"), press("Practice Folders", "Keep")])
    assert facts["parts"] == {"size": "Large", "material": "Steel", "part": "Part 377"}, show(out)
    assert "Chair | 9" in out[5]["text"] and facts["stock"]["chosen"] == "Chair", show(out)
    assert facts["folders"] == {"folder": "Invoices/2026"}, show(out)


def test_wpf_tabs_passwords_and_fields_without_a_name(tmp_path):
    out, facts = use(tmp_path, "device", [read("Practice Device"), fill("Practice Device", "Device name", "Hall 3"), fill("Practice Device", "Device password", "x"), press("Practice Device", "Service"),
                                          fill("Practice Device", "Brightness", "65"), fill("Practice Device", "Service day", "2027-03-31"), box("Practice Device", "Strong", True),
                                          press("Practice Device", "Keep")])
    assert {k: facts["device"][k] for k in ("name", "brightness", "mode", "day")} == {"name": "Hall 3", "brightness": "65", "mode": "Strong", "day": "2027-03-31"}, show(out)
    assert out[2]["level"] == "block" and "Password" in out[2]["reason"]
    assert "blue-77" not in show(out) and "field 'Service day'" in out[3]["text"]           # this field has no name of its own


# ---------- slow, changing and silent programs ----------
def test_slow_program(tmp_path):
    out, facts = use(tmp_path, "slow", [press("Practice Slow", "Take"), press("Practice Slow", "Search"), read("Practice Slow", wait_for="Green folder"),
                                        pick("Practice Slow", "Green folder", name="Results"), press("Practice Slow", "Take")])
    assert facts["slow"] == {"taken": "Green folder"}, show(out)
    assert out[0]["status"] == "failed" and "grey" in out[0]["text"]


def test_four_results(tmp_path):
    """done: the change was seen. failed: nothing was done. unknown: sent, but nothing could be seen. cancelled: stopped."""
    out, facts = use(tmp_path, ["silent", "bar"], [press("Practice Bar", "Next page"), press("Practice Silent", "Nowhere"), press("Practice Silent", "Send letter"),
                                                   ["stop after", 0], ["sleep", 0.2], press("Practice Silent", "Send letter")])
    assert [x["status"] for x in out] == ["done", "failed", "unknown", "cancelled"], show(out)
    assert "Do not simply repeat it" in out[2]["text"]
    assert facts["silent"] == {"sent": "1"}                                                 # sent once, not twice


def test_a_program_that_does_not_answer(tmp_path):
    out, facts = use(tmp_path, "silent", [press("Practice Silent", "Think"), read("Practice Silent"), read("Practice Silent", wait_for="Ready")])
    assert out[0]["status"] == "unknown" and out[2]["status"] == "done", show(out)
    assert facts["silent"] == {"think": "1"}


def test_stale_and_ambiguous_numbers(tmp_path):
    out, facts = use(tmp_path, "change", [
        read("Practice Change"), press("Practice Change", "Copy"),                                           # two buttons have this name
        ["click_element", {"ref": "@Copy:Button"}],                                                          # with its number it is clear
        ["click_element", {"ref": "@Show list:Button", "between": [press("Practice Change", "Change")]}],    # it changes while you read the question
        ["click_element", {"ref": "w1-0"}], ["click_element", {"ref": "w1-1"}],                              # a number from before: changed, and gone
        ["click_element", {"ref": "w99-1"}]])
    assert [x["status"] for x in out] == ["done", "failed", "unknown", "failed", "failed", "failed", "failed"], show(out)       # unknown: 'Copy' shows nothing
    assert "2 things are called 'Copy'" in out[1]["text"] and "it is 'Delete list' now" in out[3]["text"] + out[4]["text"]
    assert facts["change"] == {"copy2": "1", "changed": "yes"}


# ---------- rules ----------
def test_what_asks_and_what_is_never_done(tmp_path):
    """The same rule for every way: a button with a harmless name can be allowed for the task, the others are asked every single time."""
    shop = "Practice Shop"
    out, facts = use(tmp_path, "shop", [
        read(shop), press(shop, "Next page"), ["click_element", {"ref": "@Pay now:Button"}], press(shop, "Delete cart"), ["click_element", {"ref": "w1-4"}],
        ["click_element", {"ref": "@OK:Button"}], fill(shop, "Name", "Anna"), fill(shop, "Password", "x"), fill(shop, "Card number", "4111 1111 1111 1111"), press(shop, "Yes")])
    levels = [(x.get("level"), bool(x.get("grant"))) for x in out]
    assert levels[1] == ("ask", True) and levels[6] == ("ask", True)
    assert levels[2] == ("explicit", False)                                                 # pay
    assert levels[3] == ("ask", False) and levels[4] == ("ask", False)                      # delete; a button without a name
    assert levels[5] == ("explicit", False)                                                 # its name says OK, but 'Pay now' is written on it
    assert out[8]["level"] == "block" and out[7].get("status") in ("failed", None)          # card number, password
    assert levels[9][1] is False and "tiger-42" not in show(out)
    assert "password field" in out[0]["text"]


def test_stop_ends_waiting_at_once(tmp_path):
    out, _ = use(tmp_path, "slow", [["stop after", 1], read("Practice Slow", wait_for="something that never comes")])
    assert out[0]["status"] == "cancelled" and out[0]["seconds"] < 4, show(out)
