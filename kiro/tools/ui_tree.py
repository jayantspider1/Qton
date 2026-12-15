"""What KIRO reads in a window, and the numbers it uses for it.

A number like w3-12 means: entry 12 of reading 3. It stays good as long as the element is still the same one. Before an action the
element is read again: when it is gone, has another name or another place in the program, the number is refused.
"""
import difflib
import re
from dataclasses import dataclass, field

from . import old_controls, uia, windows
from .base import ToolContext, ToolError, clip
from ..privacy import known
from ..security import words
from . import shown, targets
from .targets import says_something

KEEP = 8                        # readings
MOST_ROWS, MOST_ENTRIES = 30, 60
WORDS = {"Edit": "field", "Document": "text", "Text": "text", "Button": "button", "SplitButton": "button with arrow", "MenuItem": "menu",
         "ComboBox": "drop-down", "CheckBox": "checkbox", "RadioButton": "option", "ListItem": "entry", "TreeItem": "entry", "TabItem": "tab",
         "Hyperlink": "link", "Spinner": "number field", "Slider": "slider", "DataItem": "cell", "HeaderItem": "column", "Header": "column",
         "ProgressBar": "progress", "Calendar": "calendar", "Date": "date field"}
CONTROLS = {"Button", "SplitButton", "MenuItem", "ComboBox", "CheckBox", "RadioButton", "ListItem", "TreeItem", "TabItem", "Hyperlink", "Spinner",
            "Slider", "Edit", "Document", "DataItem", "Date"}
SKIP = {"ScrollBar", "Thumb", "Separator", "ToolTip", "Image"}
FRAME_LINE = -2                 # this line has its numbers in it already
FRAME = {"minimise", "minimize", "maximise", "maximize", "restore", "close", "system"}


@dataclass
class Item:
    """One thing KIRO read. 'node' is None for text that was recognised in a picture."""
    hwnd: int
    text: str                       # as it is shown, without the number
    name: str = ""
    kind: str = ""
    node: uia.Node | None = None
    rect: tuple = (0, 0, 0, 0)
    twins: int = 1                  # how many things of this kind had this name when it was read

    @property
    def called(self) -> str:
        """How KIRO speaks about it. Never with a name that can hold private data."""
        return f"'{self.name}'" if self.name else f"this {WORDS.get(self.kind, self.kind.lower() or 'element')}"

    @property
    def key(self):
        return self.node.runtime_id if self.node is not None and self.node.runtime_id else (self.kind, self.name, self.rect)


@dataclass
class Reading:
    number: int
    hwnd: int
    title: str
    items: list[Item] = field(default_factory=list)
    lines: list[tuple[str, int]] = field(default_factory=list)       # (text, number of its item or -1)
    windows: dict = field(default_factory=dict)                      # {window: title} of everything that belongs to it
    thin: bool = False                                               # Windows knows next to nothing about this window
    cut: int = 0

    def ref(self, i: int) -> str:
        return f"w{self.number}-{i}"

    def show(self, most: int = 400, find: str = "") -> str:
        want = find.casefold()
        rows, table = [], None
        for t, i in self.lines:
            if t.lstrip().startswith("table '"):
                table = t, i
            if want in t.casefold():
                if want and table and t.lstrip().startswith("row: "):          # a row says little without the names of the columns
                    rows.append(table)
                    table = None
                elif table == (t, i):
                    table = None
                rows.append((t, i))
        rows = [(f"{self.ref(i)} {t}" if i >= 0 else t) for t, i in rows]
        more = [f"... {len(rows) - most} more lines. Use 'find' to look for a word."] if len(rows) > most else []
        return "\n".join(rows[:most] + more)


class _Writer:
    """Turns the tree of a window into short lines."""
    def __init__(self, reading: Reading):
        self.menus: dict = {}
        self.r, self.seen, self.own = reading, set(), set()     # own: windows that are read on their own

    def line(self, text: str):
        self.r.lines.append((text, -1))

    def item(self, node: uia.Node, hwnd: int, text: str, indent: str = ""):
        key = node.runtime_id or id(node)
        if key in self.seen:
            return
        self.seen.add(key)
        last = self.r.items[-1] if self.r.items else None
        if last and last.kind == "Text" and last.hwnd == hwnd and node.kind in ("Edit", "ComboBox", "Spinner", "Slider") and \
                plain_name(last.name) == plain_name(node.name or node.near) and self.r.lines[-1][1] == len(self.r.items) - 1:
            self.r.items.pop()                          # the word in front of a field is the field's name
            self.r.lines.pop()
        self.r.items.append(Item(hwnd, text, "" if node.quiet else node.name or node.near, node.kind, node, node.rect))
        self.r.lines.append((indent + text, len(self.r.items) - 1))

    def window(self, root: uia.Node, hwnd: int):
        self.hwnd, self.box = hwnd, root.rect
        frame = []
        for c in root.children:
            if c.kind == "TitleBar" or c.kind == "MenuBar" and c.name.lower() == "system":
                frame += [b for b in c.walk() if b.kind == "Button" and b.name.lower() in FRAME]
            else:
                self.node(c, "")
        names = []
        for b in (b for b in frame if b.enabled):
            self.r.items.append(Item(hwnd, f"window button '{b.name}'", b.name, b.kind, b, b.rect))
            names.append(f"{self.r.ref(len(self.r.items) - 1)} '{b.name}'")
        if names:
            self.r.lines.append(("window buttons: " + ", ".join(names), FRAME_LINE))

    # ---------- is it really there? ----------
    def there(self, n: uia.Node) -> bool:
        """Windows' mark 'off the screen' is sometimes wrong (open menus). Then look what is at that spot."""
        w, h = n.size
        if w <= 0 or h <= 0:
            return False
        if not n.offscreen:
            return True
        if n.kind not in ("MenuItem", "ListItem"):
            return False
        hit = uia.at(*n.middle)
        for _ in range(4):
            if hit is None:
                return False
            if hit.same(n) or (hit.kind, hit.name, hit.rect) == (n.kind, n.name, n.rect):
                return True
            hit = uia.parent(hit)
        return False

    # ---------- one element ----------
    def node(self, n: uia.Node, indent: str):
        if n.kind in SKIP and (not n.can_invoke or n.kind != "Image") or n.kind == "TitleBar" or n.hwnd and n.hwnd in self.own and n.hwnd != self.hwnd:
            return
        if n.secret and n.kind not in FIELD_KINDS and not n.quiet:           # a button or a link in a private column: its name is the private number
            return
        if is_table(n):
            return self.table(n, indent)
        if n.kind in ("Menu", "MenuBar"):
            return self.menu(n, indent)
        if n.kind == "MenuItem":
            return self.menu_entry(n, indent)
        if n.kind == "ComboBox":
            return self.drop_down(n, indent)
        if n.kind in ("List", "Tree"):
            self.entries(n, indent)
            if n.kind == "Tree" and (shut := next((c for c in n.walk() if c.kind == "TreeItem" and c.expand == 0 and self.there(c)), None)):
                self.line(f"{indent}(to open a closed entry, choose what is in it, with the number of the tree: '{clip(shut.name, 60)} > ...'. A wrong name there tells you what it has)")
            return
        if n.kind == "Tab":
            for c in n.children:
                self.node(c, indent)
            return
        if not self.there(n) and n.kind in CONTROLS | {"Text"}:
            return
        if n.kind in CONTROLS or n.kind in ("ProgressBar", "HeaderItem") or (n.can_invoke or n.can_toggle) and n.kind not in ("Pane", "Window"):
            self.item(n, self.hwnd, describe(n), indent)
            inner = [c for c in n.children if c.kind not in ("Text", "Image")]          # the writing on a button is its name
            if n.kind in ("Spinner", "Slider", "Date"):
                inner = []
            if n.kind in ("ListItem", "Button", "Hyperlink", "CheckBox", "RadioButton") and not says_something(n.name):
                inner = n.children
            for c in inner:
                self.node(c, indent + "  ")
            return
        if n.kind == "Text":
            if says_something(n.name) and not n.inside:
                self.item(n, self.hwnd, n.quiet or f"text '{clip(n.name, 300)}'", indent)
            return
        if n.kind == "Group" and says_something(n.name) and n.children:
            self.line(f"{indent}group '{clip(n.name, 80)}':")
            indent += "  "
        for c in n.children:
            self.node(c, indent)
        if n.kind == "ToolBar" and any(c.kind == "Button" and self.there(c) for c in n.children) and windows.cls_of(self.hwnd).startswith("WindowsForms10"):
            self.line(f"{indent}(a button here can have an arrow with more choices, which Windows does not tell: 'choose' with its number opens the arrow, a click presses the button)")

    def menu(self, n: uia.Node, indent: str):
        for c in n.children:
            self.node(c, indent)

    def menu_entry(self, n: uia.Node, indent: str):
        inner = [c for c in n.children if c.kind == "MenuItem"]
        there = [c for c in inner if self.there(c)]
        if not self.there(n) and not (n.parent and n.parent.kind in ("Menu", "MenuBar") and n.size[0] > 0 and not n.offscreen):
            return
        marks = [m for m in ("grey" if not n.enabled else "", {0: "not ticked", 1: "ticked"}.get(n.toggle, "") if n.can_toggle or n.toggle == 1 else "",
                             "open" if there or n.expand == 1 else "opens more" if inner or n.expand == 0 else "") if m]
        self.item(n, self.hwnd, f"menu '{n.name}'" + (f" ({', '.join(marks)})" if marks else ""), indent)
        if there:
            for c in there:
                self.menu_entry(c, indent + "  ")
        elif not inner and n.parent is not None and n.parent.kind == "MenuBar" and self.old_menu(n.name):
            self.line(f"{indent}  in it: " + ", ".join(e.short() for e in self.old_menu(n.name)[:40]))
        elif inner:                                     # closed, but the program already tells what is in it
            self.line(f"{indent}  in it: " + ", ".join(f"'{c.name}'" + _small_marks(c) for c in inner[:40] if c.name))
        for c in n.children:
            if c.kind in ("Menu", "List", "Group"):
                self.node(c, indent + "  ")

    def old_menu(self, name: str) -> list:
        if self.hwnd not in self.menus:
            self.menus[self.hwnd] = old_controls.menu_of(self.hwnd)
        return next((e.inside for e in self.menus[self.hwnd] if e.name == name), [])

    def drop_down(self, n: uia.Node, indent: str):
        if not self.there(n):
            return
        entries = [c for c in n.walk() if c.kind == "ListItem"]
        self.item(n, self.hwnd, describe(n), indent)
        if n.secret:
            return
        seen = [c for c in entries if self.there(c)]
        for c in seen[:MOST_ENTRIES]:
            self.item(c, self.hwnd, describe(c), indent + "  ")
        if len(entries) > len(seen) and seen:
            self.line(f"{indent}  ... {len(entries) - len(seen)} more entries in this list; 'choose' finds them by name")
        texts = [] if seen or not n.hwnd or "COMBOBOX" not in n.cls.upper() else old_controls.entries(n.hwnd, True, 200) or []
        if shown.by_the_program(texts):
            self.line(f"{indent}  in it: {len(texts)} entries that the program draws itself. Open it to see their names; 'choose' finds them by the name on the screen")
        elif texts:
            self.line(f"{indent}  in it: " + ", ".join(f"'{clip(t, 60)}'" for t in texts[:25]) + (f" and {len(texts) - 25} more" if len(texts) > 25 else ""))

    def entries(self, n: uia.Node, indent: str, depth: int = 0):
        kinds = ("TreeItem", "CheckBox") if n.kind in ("Tree", "TreeItem") else ("ListItem", "TreeItem", "CheckBox", "RadioButton", "DataItem", "Button", "Hyperlink")
        every = [c for c in n.children if c.kind in kinds]
        there = [c for c in every if self.there(c)]
        if depth == 0:
            self.item(n, self.hwnd, f"{n.kind.lower()} '{clip(n.name or n.near, 80)}'" + 
                      (f" with {len(every)} entries" if every else " (empty)") + (" loaded, more when you scroll ('choose' finds them by name)" if n.can_look_up and n.scrolls else ""), indent)
            indent += "  "
        for c in there[:MOST_ENTRIES]:
            self.item(c, self.hwnd, describe(c), indent)
            if n.kind in ("Tree", "TreeItem") or c.kind == "TreeItem" or depth:
                self.entries(c, indent + "  ", depth + 1)
            elif not c.quiet and not says_something(c.name):
                for k in c.children:
                    self.node(k, indent + "  ")
        hidden = len(every) - min(len(there), MOST_ENTRIES)
        if hidden > 0 and not (n.can_look_up and n.scrolls):
            self.line(f"{indent}... {hidden} more entries that are not on the screen; 'choose' finds them by name")
        for c in n.children if n.kind in ("List", "Tree") else []:
            if c.kind in ("Header", "Group", "Pane", "List", "Table", "DataGrid"):
                self.node(c, indent)

    def table(self, n: uia.Node, indent: str):
        body = rows_of(n)
        names = column_names(n, len(cells(body[0])) if body else 0)
        self.item(n, self.hwnd, f"table '{clip(n.name, 80)}' with {len(body)} rows" + (f": {' | '.join(names)}" if names else ""), indent)
        for r in body[:MOST_ROWS]:
            parts = parts_of(r)
            text = " | ".join(clip(_cell(c), 80) for c in parts)
            mark = " (chosen)" if r.selected or any(c.selected for c in parts) else ""
            self.item(r, self.hwnd, f"row: {text or ('' if r.quiet else clip(r.name, 200))}{mark}", indent + "  ")
            for c in parts:                             # what can be changed or pressed in the row gets its own number
                for k in c.walk():
                    if k.kind in ("CheckBox", "ComboBox", "Button", "Hyperlink") and not k.secret and self.there(k):
                        self.item(k, self.hwnd, describe(k), indent + "    ")
        for c in n.children:
            if _editor(c) and self.there(c):
                self.line(f"{indent}  being changed now:")
                for k in c.children:
                    self.node(k, indent + "    ")
        free = [name for r in body[:1] for name, c in zip(names, parts_of(r)) if name and can_change(c) and not c.secret]
        if free:
            self.line(f"{indent}  (to change a cell: fill_field or choose with the number of its row and column, for example column='{clip(free[-1], 60)}')")
        if len(body) > MOST_ROWS:
            self.line(f"{indent}  ... {len(body) - MOST_ROWS} more rows; scroll, or use 'find'")


def _small_marks(c: uia.Node) -> str:
    marks = [m for m, yes in (("grey", not c.enabled), ("ticked", c.toggle == 1), ("opens more", any(k.kind == "MenuItem" for k in c.children))) if yes]
    return f" ({', '.join(marks)})" if marks else ""


def _parents(n: uia.Node):
    while n.parent is not None:
        n = n.parent
        yield n


PRIVATE = "private: KIRO does not read it out"


def hide_private(n: uia.Node, hiding: bool = True) -> uia.Node:
    """Fields that only you fill in (codes, PINs, card and account numbers) are not marked as passwords by Windows. Their name says it."""
    text = n.kind == "Document" and ("RICH" in n.cls.upper() or 0 < n.size[1] < 200)           # a text field, not a whole letter
    if (text or n.kind in ("Edit", "ComboBox", "Spinner")) and not n.password:
        around = "" if n.parent or n.looked else uia.words_near(n)           # also finds its hint
        near = n.name or n.near or around
        name = " | ".join(x for x in (near, n.hint, n.over, n.help, n.auto_id, n.beside) if x)
        kind = words.private(words.plain(name), name)
        if kind == "secret" or kind and hiding:
            for c in n.walk():
                known.remember(c.value, kind)
                for e in _parents(n) if c.value else ():                    # a list entry with this field in it can be called after what stands in the field
                    if e.kind in ("ListItem", "TreeItem", "DataItem") and c.value in e.name:
                        e.quiet = f"{WORDS.get(e.kind, 'entry')} ({PRIVATE})"
                c.secret, c.value = kind, ""
    return n


FIELD_KINDS = ("Edit", "Document", "ComboBox", "Spinner")
HEADS = ("Header", "HeaderItem")
CAN_TELL = ("Button", "SplitButton", "Hyperlink", "MenuItem", "CheckBox", "RadioButton", "TabItem")       # their new name may be told. Rows, entries and texts can hold private data


def is_table(n: uia.Node) -> bool:
    return n.kind in ("Table", "DataGrid") or n.kind == "List" and any(c.kind == "DataItem" for c in n.children)


def rows_of(table: uia.Node) -> list[uia.Node]:
    """The rows that have cells, without the row of the headings."""
    rows = [c for c in table.walk() if c is not table and c.kind in ("DataItem", "Custom", "ListItem", "Pane", "Group") and
            any(k.kind in ("DataItem", "Edit", "Text", "CheckBox", "ComboBox", "Button", "Hyperlink", "Custom") for k in c.children)]
    ids = {id(r) for r in rows}
    rows = [r for r in rows if not (r.kind in ("Group", "Pane") and _holds_rows(r, ids)) and not _editor(r)]
    ids = {id(r) for r in rows}
    rows = [r for r in rows if not any(id(p) in ids for p in _parents(r))]
    return [r for r in rows if not all(k.kind in HEADS for k in r.children)]


def _editor(n: uia.Node) -> bool:
    """The field that lies over a cell while it is being changed. Windows Forms lists it next to the rows."""
    return n.kind == "Pane" and bool(n.hwnd) and n.parent is not None and any(c.kind in ("DataItem", "Custom") for c in n.parent.children) and \
        any(c.hwnd and c.kind in ("ComboBox", "Edit") for c in n.children)


def _holds_rows(group: uia.Node, ids: set) -> bool:
    """A part of a table with rows of its own, like 'Floor 2' with all its guests, and not a row itself."""
    inner = [c for c in group.walk() if c is not group and id(c) in ids]
    return any(c.kind == "DataItem" for c in inner) or any(abs(c.rect[1] - inner[0].rect[1]) > 0.5 * max(1, inner[0].size[1]) for c in inner)


def parts_of(row: uia.Node) -> list[uia.Node]:
    return [c for c in row.children if c.kind not in HEADS]


def _headings(table: uia.Node) -> list[uia.Node]:
    """Also of columns that are not on the screen now."""
    rows = _heading_rows(table)
    return max(rows, key=len) if rows else _every_heading(table)


def _every_heading(table: uia.Node) -> list[uia.Node]:
    return [c for c in table.walk() if (c.kind == "HeaderItem" or c.kind == "Header" and not c.children) and not _of_a_row(c)]


def _of_a_row(heading: uia.Node) -> bool:
    """The grey field in front of a row calls itself a heading too."""
    return heading.parent is not None and heading.parent.kind not in (*uia.TABLES, *HEADS) and any(k.kind in ("DataItem", "Custom", "Edit", "ListItem") for k in heading.parent.children)


def _heading_rows(table: uia.Node) -> list[list[uia.Node]]:
    """Some tables have more than one: a wide heading over several columns, or a part that stays in place with headings of its own."""
    rows = [c for c in table.walk() if c is not table and c.children and any(k.kind in HEADS for k in c.children) and all(k.kind in (*HEADS, "Thumb", "Button") for k in c.children)]
    return [[k for k in r.children if k.kind in HEADS] for r in rows]


def _in_order(every: list[uia.Node], width: int) -> list[list[uia.Node]]:
    """The ways in which the headings can stand for the cells one after the other. Often there is a corner above the numbers of the rows."""
    ways = (every, every[1:], [h for h in every if h.name], [h for h in every if h.name and h.size[0] > 0])
    return [some for some in ways if some and len(some) == width and any(h.name for h in some)]


def column_names(table: uia.Node, width: int) -> list[str]:
    every = _headings(table)
    ways = _in_order(every, width)
    return [h.name for h in ways[0]] if ways else list(dict.fromkeys(h.name for h in every if h.name))


VALUE = re.compile(r"(?i)^(?=(?:.*\w){3})(?=.*\d)(?:(?!.*[^\W\d_]{3}).+|\S{4,})$", re.S)             # '4711', 'AB12-9' or 'Sunshine2024', but not 'Room 204'
SAYS_NUMBER = re.compile(r"(?i)\b(?:numbers?|no|nr|iban|ifsc|code|nummer|numéro|número|संख्या|नंबर)\b|nummer")        # 'Credit card' alone is a way to pay
POSTAL = re.compile(r"(?i)\bpin ?code\b")
DATE = re.compile(r"\b\d{1,4}[-./]\d{1,2}[-./]\d{1,4}\b")


def clean(root: uia.Node, hiding: bool = True) -> list[uia.Node]:
    """Takes everything private out of a window that was read, before anything can show it. Returns places that only a picture shows."""
    for n in root.walk():
        hide_private(n, hiding)
        if n.risky and hiding:                                  # a long number that was read in the picture
            if n.kind == "ComboBox":
                n.secret, n.value = n.risky, ""
            else:
                n.quiet = f"{WORDS.get(n.kind, 'entry')} ({PRIVATE})"
    more = hide_columns(root)
    hide_texts(root, hiding)
    return more


def _fits(label: str, value: str) -> bool:
    """Does this look like the private value of the label? Not a date, an amount of money or, in India, the 'Pin code' of an address (500032)."""
    value = " ".join(value.split())
    return bool(VALUE.match(value)) and not DATE.fullmatch(value) and not re.fullmatch(r"[\d.,' ]*\d[.,]\d\d", value) and \
        not (POSTAL.search(label) and re.fullmatch(r"[1-9]\d\d ?\d{3}", value))


def _label(text: str) -> str:
    """The kind of private data when these words only say what stands next to them: 'PIN:', 'Account number'."""
    text = " ".join(text.split())
    kind = words.private(words.plain(text), text) if 0 < len(text) <= 40 and not any(c.isdigit() for c in text) else ""
    return kind if kind in ("", "secret", "personal") or SAYS_NUMBER.search(text) else ""


def hide_texts(root: uia.Node, hiding: bool = True):
    """A private value can also be plain text: 'PIN: 4711', or 'PIN' with '4711' to the right of it or below it."""
    texts = [n for n in root.walk() if n.kind in ("Text", "ListItem", "TreeItem", "DataItem") and n.name and not n.secret and not n.quiet]
    placed = [n for n in root.walk() if n.kind in ("Text", "HeaderItem", *uia.NEEDS_WORDS) and n.size[0] > 0 and not n.offscreen]
    for n in texts:
        kind = words.private(words.plain(n.name), n.name)
        if not kind or kind != "secret" and not hiding:
            continue
        inside = next((p for p in _parents(n) if p.kind in ("ListItem", "TreeItem", "DataItem")), None) if n.kind == "Text" else n
        how = "text" if inside is None else "all" if inside.kind_name else "entry"
        if kind == "secret" or n.kind_name or n.kind == "Text" and not any(p.kind in CONTROLS for p in _parents(n)):     # 'Account number 1001234' as an entry: without the number nobody could choose it
            if _hide_part(n, kind, how):
                continue
        if any(c.isdigit() for c in n.name) or not (label := _label(n.name)):
            continue
        elif n.kind == "Text" and n.size[0] > 0 and not n.offscreen:
            for way in (_right, _below):
                at = n
                while (at := way(at, placed)) is not None and at.kind == "Text" and _fits(n.name, at.name):
                    if not at.secret:
                        known.remember(at.name, label)
                        at.secret, at.quiet = label, f"text ({PRIVATE})"
                    if way is _right:
                        break
    gone = {n.name.strip(" :*")[:120] for n in texts if n.secret}
    for f in root.walk():
        if f.near and f.near in gone:                               # the words next to a field can be such a value
            f.near = ""
        if f.kind in uia.NEEDS_WORDS and not f.quiet and f.name.strip(" :*")[:120] in gone:         # Windows gives a field the words in front of it as a name
            f.quiet = f"{WORDS.get(f.kind, 'field')} (no name)"


def _hide_part(n: uia.Node, kind: str, how: str) -> bool:
    """'Your PIN is 4711'"""
    new = _masked(n.name, kind, how)
    if new == n.name:
        return False
    n.secret, n.quiet = kind if n.kind == "Text" else "", f"{WORDS[n.kind]} '{clip(new, 300)}'"
    if n.kind != "Text" and how == "all":                   # its name was put together from the texts inside, so these are private too
        for c in n.walk():
            if c.kind == "Text" and c.name and c.name not in new and not c.secret:
                c.secret, c.quiet = kind, f"text ({PRIVATE})"
    return True


A_WORD = re.compile(r"[\w\u0300-\u036f\u0900-\u0dff]+")                     # with the vowel signs of Indian alphabets
SAYS = re.compile(r"\s*(?:[:=\u2013-]|(?:is|ist|lautet|est|es)(?!\w))?\s*")
UNIT = re.compile(r"\d{1,3}[a-zA-Z]{1,5}")                                    # '10min'
MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
HIDDEN = "(private)"
PHRASE = re.compile(r"(?i)(?:phrase|answer|passphrase)\W*$")           # its words are ordinary words
TOLD = re.compile(r"\s*(?::|=|(?:is|ist|lautet|est|es)(?!\w))")
# what a sentence says about a password, not the password itself: 'Your password is wrong', 'Password: required'
STATUS = {"wrong", "incorrect", "invalid", "required", "too", "not", "no", "expired", "expiring", "expires", "missing", "weak", "strong", "empty", "set", "saved", "changed",
          "updated", "reset", "needed", "mandatory", "optional", "due", "valid", "locked", "blocked", "case", "must", "will", "has", "was", "been", "shown", "hidden", "sent",
          "ok", "okay", "falsch", "ungültig", "erforderlich", "abgelaufen", "leer", "incorrecto", "obligatoire", "requis", "invalide", "obligatorio", "errato", "richiesto"}


def _after(text: str) -> int:
    """Where the words for something private end: 'Your PIN| is 4711'. -1 = there are none."""
    ends = [m.end() for m in A_WORD.finditer(text)]
    low, high = 0, len(ends)
    while low < high:
        half = (low + high) // 2
        low, high = (low, half) if words.private(words.plain(text[:ends[half]]), text[:ends[half]]) else (half + 1, high)
    return ends[low] if low < len(ends) else -1


def _odd(text: str, word: str, how: str, first: bool) -> bool:
    """Does this word look like a password or a code? In an entry of a list also without a digit: 'Su!mer', and right behind the word 'Password' also 'Summer!'"""
    word = word.strip(".,;:()[]\"'")
    if UNIT.fullmatch(word) or MAIL.fullmatch(word) or word == HIDDEN:
        return False
    if how != "text" and first and re.fullmatch(r"[A-Z]?[a-z]+(?:[A-Z][a-z]+)+", word):              # 'SommerWind'
        return True
    return _fits(text, word) or how != "text" and len(word) > 3 and bool(re.search(r"\w[!#$%&*^~@=<>\\|+]+\w" + (r"|\w[!#$%&*^~@=<>\\|+]|[!#$%&*^~@=<>\\|+]\w" if first else ""), word))


def _masked(text: str, kind: str, how: str = "text") -> str:
    """The text without what is private in it. how: 'all' = KIRO put the text together or read it in a picture, so everything after a word like 'Password' goes.
    'entry' = an entry that the program wrote itself, 'text' = a sentence on the screen. There only what looks like a code goes: 'Password and security' stays."""
    text = _without_numbers(text, kind)
    at = _after(text)
    if at < 0 or not any(c.isalnum() for c in text[at:].replace(HIDDEN, "")):
        return text
    start = at + SAYS.match(text, at).end() - at
    if how == "all" and kind == "secret":
        known.remember(text[start:], kind)
        return text[:max(start, at)].rstrip() + " " + HIDDEN
    said_so = ":" in text[at:start] or "=" in text[at:start]
    phrase = PHRASE.search(text[:at])
    if TOLD.match(text, at) or how != "text" and (re.match(r"\t| {2,}", text[at:]) or phrase):          # 'Password: correct horse battery staple', 'Your PIN is 4711', 'Seed phrase legal winner'
        stop = re.search(r"[,;\n]|$", text[start:]).start() + start
        part = text[start:stop].strip()
        first = re.match(r"[^\W\d_]+", part.casefold())
        if any(c.isalnum() for c in part.replace(HIDDEN, "")) and not (first and first[0] in STATUS) and not part.startswith(HIDDEN):
            known.remember(part, kind)
            return re.sub(r"\(private\)(?:\s+\(private\))+", HIDDEN, text[:start] + HIDDEN + text[stop:])
    parts = re.split(r"(\s+)", text[start:])
    for i in range(0, len(parts), 2):
        if parts[i] and (i == 0 or how != "text") and (_odd(text, parts[i], how, i == 0) or how == "entry" and said_so and len(parts) == 1 and parts[i].casefold().strip(".!") not in STATUS):
            known.remember(parts[i], kind)
            parts[i] = HIDDEN
    return re.sub(r"\(private\)(?:\s+\(private\))+", HIDDEN, text[:start] + "".join(parts))


def _without_numbers(text: str, kind: str) -> str:
    dates = [m.span() for m in DATE.finditer(text)]

    def take(m):
        if any(a <= m.start() < b for a, b in dates) or not _fits(text, m[0]):
            return m[0]
        known.remember(m[0], kind)
        return "(private)"
    return re.sub(r"(?<!\w)\d(?:[ -]?\d){2,}(?!\w)", take, text)


def may_be_said(text: str, how: str = "all") -> str:
    """The text of an entry without what is private in it: 'Eva Lind, Account number (private)'. An entry that the program wrote itself keeps an account
    number, because nobody could choose it without."""
    kind = words.private(words.plain(text), text)
    return _masked(text, kind, how) if kind and (how == "all" or kind == "secret") else text


def _entry_text(e: uia.Node) -> str:
    """What a closed drop-down says about the entry that is chosen in it."""
    if e.risky:
        return "(private)"
    return may_be_said(e.name, "all" if e.kind_name else "entry")


def _right(n: uia.Node, placed: list[uia.Node]) -> uia.Node | None:
    """What stands next to it in the same line."""
    a, b, c, d = n.rect
    there = [x for x in placed if x is not n and x.rect[0] >= c - 4 and x.rect[0] - c < 1500 and min(d, x.rect[3]) - max(b, x.rect[1]) >= 0.5 * min(d - b, x.size[1])]
    return min(there, key=lambda x: x.rect[0], default=None)


def _below(n: uia.Node, placed: list[uia.Node]) -> uia.Node | None:
    a, b, c, d = n.rect
    there = [x for x in placed if x is not n and -4 <= x.rect[1] - d <= 1.5 * (d - b) + 8 and x.rect[0] < c and x.rect[2] > a and abs(x.rect[0] - a) < 60]
    return min(there, key=lambda x: x.rect[1], default=None)


def hide_columns(root: uia.Node) -> list[uia.Node]:
    """Takes the content out of all cells under a private heading ('PIN', 'Account number'), so that nothing after this can show it: no text, no
    picture, no number of a button in the cell. A cell belongs to every heading over it on the screen, and to the ones with the same place in the
    order. When one of them is private, or when there is none, the cell is private. A cell 'PIN' also makes the cell behind it private. Returns
    places that only a picture shows."""
    more = []
    for table in [n for n in root.walk() if n.kind in uia.TABLES]:
        every, rows = _every_heading(table), rows_of(table)
        lines = _heading_rows(table)
        lines += [every] if len(lines) != 1 else []
        first = parts_of(rows[0]) if rows and not any(h.name for h in every) else []
        first = first if len(first) > 1 else []                     # in a simple list the first entry is no heading
        if any((kind := _label(_cell(c))) and _masked(_cell(c), kind, "entry") == _cell(c) for c in first):     # the headings are normal cells here. 'Password Summer!' is no heading
            every, lines = first, [first]
        said = {id(h): _cell(h) if h in first else h.name for h in every}
        kinds = {i: words.private(words.plain(t), t) for i, t in said.items()}
        own = {}                                                    # 'PIN' | '4711', also with a date behind it
        for p in ([c for c in parts_of(r) if _has_content(c)] for r in rows):
            for c, after in zip(p, p[1:]):
                if (kind := _label(_cell(c))) and _fits(_cell(c), _cell(after) if kind == "secret" or len(p) == 2 else ""):
                    own[id(after)] = kind
        if not any(kinds.values()) and not any(own.values()):
            continue
        worst = next((k for k in sorted(kinds.values(), key=lambda k: k != "secret") if k), "")
        names, values = [t.casefold() for t in said.values() if says_something(t)], set()
        for r in rows:
            parts, hidden, before = parts_of(r), False, targets.written_on(r)
            if parts == first and lines == [first]:
                continue
            ways = [way for line in lines for way in _in_order(line, len(parts))]
            for i, c in enumerate(parts):
                same = [*(h for h in every if uia.over(h, _place(c, parts))), *(some[i] for some in ways)]
                kind = next((kinds[id(h)] for h in same if kinds[id(h)]), "") or ("" if any(says_something(said[id(h)]) for h in same) else worst) or \
                    own.get(id(c), "")
                values |= {t for k in c.walk() for t in (k.name, k.value) if t} if kind else set()
                if kind and _take_out(c, kind, names):
                    hidden = True
            if hidden:                                          # its name can repeat the cells: '{ Name = Bond, PIN = 5822 }'
                r.quiet = "row: " + " | ".join(clip(_cell(c), 80) for c in parts)
                r.before = before
        if not worst:
            continue
        ids = {id(x) for r in rows for x in r.walk()} | {id(x) for h in every for x in h.walk()}
        for c in table.walk():                                  # '4711 (2 guests)' over a group of rows. A closed group does not tell its rows
            if c.kind in ("Text", "Group") and id(c) not in ids and says_something(c.name) and c.name.casefold() not in names and \
                    (any(v in c.name for v in values) or not rows):
                c.name, c.help, c.written, c.secret = "", "", "", worst if c.kind == "Text" else ""
        alone = [c for c in table.walk() if c.kind in ("ListItem", "DataItem", "TreeItem") and id(c) not in ids]      # older lists only tell the first column
        ends = {id(h): h for h in (every[0], min(every, key=lambda h: h.rect[0]))}.values() if every else ()
        private = next((kinds[id(h)] for h in ends if kinds[id(h)]), "")
        for c in alone:
            private_ = private or (worst if c.kind == "DataItem" else "")
            if private_ and _has_content(c):
                known.remember(c.name, private_)
                known.remember(c.value, private_)
                c.quiet = f"{WORDS[c.kind]} ({PRIVATE})"
            more += [uia.Node(None, kind="Cell", secret=kinds[id(h)], rect=(h.rect[0], c.rect[1], h.rect[2], c.rect[3])) for h in every
                     if kinds[id(h)] and h.size[0] > 0 and c.size[1] > 0 and not c.offscreen]
    return more


def _place(c: uia.Node, parts: list[uia.Node]) -> uia.Node:
    """Older lists say that the first cell is as wide as the whole row. It ends where the next one begins."""
    right = min([c.rect[2], *(p.rect[0] for p in parts if p is not c and p.size[0] > 0 and p.rect[0] > c.rect[0] + 2)])
    return uia.Node(None, rect=(c.rect[0], c.rect[1], right, c.rect[3]))


def _has_content(c: uia.Node) -> bool:
    return any(says_something(t) for k in c.walk() for t in (k.value, k.name)) or any(k.kind == "CheckBox" for k in c.walk())


def _take_out(cell: uia.Node, kind: str, headings: list[str]) -> bool:
    """Was there something to hide?"""
    if not _has_content(cell):
        return False
    for k in cell.walk():
        for text in (k.value, k.name):
            if not any(h in text.casefold() for h in headings):             # 'PIN Row 0' is the name of a cell and no PIN
                known.remember(text, kind)
        k.secret, k.value, k.name, k.help, k.written = kind, "", "", "", ""
    return True


def cells(row: uia.Node) -> list[str]:
    """What a row of a table says, column by column."""
    return [_cell(c) for c in parts_of(row)]


def _cell(c: uia.Node) -> str:
    if c.password:
        return ""
    if c.secret:
        return f"({PRIVATE})"
    if c.toggle in (0, 1) and c.kind == "CheckBox":
        return "ticked" if c.toggle else "not ticked"
    inner = [k for k in c.walk() if k is not c and k.kind in ("Text", "Edit", "CheckBox", "ComboBox")]
    return c.value or (" ".join(_cell(k) for k in inner).strip() if inner else "") or c.name


def describe(n: uia.Node) -> str:
    """One line about an element: what it is, its name and its state."""
    out = n.quiet or WORDS.get(n.kind, n.kind.lower()) + (f" '{clip(n.name, 120)}'" if n.name else f" (no name, next to '{clip(n.near, 120)}')" if n.near and n.kind == "Button" else f" '{clip(n.near, 120)}'" if n.near else " (no name)")
    if n.written and not n.quiet:
        out += f" (on it is written: '{clip(n.written, 120)}')"
    if n.password:
        return out.replace("field", "password field", 1) + " (only the user fills this in)"
    if n.secret:
        return out + f" ({PRIVATE}, and only the user fills it in)"
    marks = [f"hint in it: '{clip(n.hint, 120)}'"] if n.hint else []
    if n.kind in ("Edit", "Document", "Spinner", "ComboBox", "Slider", "ProgressBar", "Date"):
        value = value_of(n)
        if marks and value:
            marks = [f"hint when it is empty: '{clip(n.hint, 120)}'"]
        out += f" = '{clip(value, 1500 if n.kind == 'Document' else 400)}'"
        if n.readonly and n.kind == "Edit":
            marks.append("read only")
        if n.kind in ("Slider", "Spinner") and n.highest > n.lowest:
            marks.append(f"from {n.lowest:g} to {n.highest:g}")
    if n.kind == "ComboBox":
        marks.append("open" if n.expand == 1 or any(c.kind == "ListItem" and not c.offscreen and c.size[1] > 0 for c in n.walk()) else "closed")
        if takes_text(n):
            marks.append("takes any text: for words that are not in the list use fill_field")
    elif n.kind in ("TreeItem", "SplitButton", "Group", "Button", "CheckBox") and n.expand in (0, 1):
        marks.append("open" if n.expand else "closed")
    if n.kind in ("CheckBox", "RadioButton", "ListItem", "TreeItem", "MenuItem", "Button") and n.toggle in (0, 1) and (n.kind == "CheckBox" or n.can_toggle or n.toggle):
        marks.append("ticked" if n.toggle else "not ticked")
    elif n.kind == "CheckBox":
        marks.append("partly ticked")
    if n.selected:
        marks.append("chosen")
    elif n.kind == "RadioButton" and n.toggle not in (0, 1):
        marks.append("not chosen")
    if not n.enabled:
        marks.append("grey")
    if n.focused:
        marks.append("has the keyboard")
    return out + (f" ({', '.join(marks)})" if marks else "")


def takes_text(n: uia.Node) -> bool:
    """A drop-down that also takes what is not in its list."""
    return n.kind == "ComboBox" and n.enabled and any(c.kind == "Edit" and c.can_value and not c.readonly for c in n.children)


def value_of(n: uia.Node, picture: bool = True) -> str:
    """picture: a technical value may be replaced by the words that the picture shows. Never when something is written with it afterwards."""
    if n.password or n.secret:
        return ""
    if n.value:
        return may_be_said(n.value, "entry") if picture and n.kind == "ComboBox" and not takes_text(n) else n.value
    if n.kind == "ComboBox":
        inner = next((c for c in n.walk() if c.kind == "Edit" and c.value), None) or next((c for c in n.walk() if c.kind == "ListItem" and c.selected), None)
        return (inner.value or _entry_text(inner)) if inner else _chosen(n, picture)
    if n.kind in ("Slider", "ProgressBar", "Spinner") and (n.highest or n.number):
        return f"{n.number:g}"
    if n.kind == "Spinner":
        inner = next((c for c in n.walk() if c.kind == "Edit"), None)
        return inner.value if inner else ""
    if n.kind in ("Edit", "Document"):
        p = uia.pattern(n, "text")
        if p is not None:
            try:
                return p.DocumentRange.GetText(2000) or ""
            except Exception:
                return ""
    return ""


def _chosen(n: uia.Node, picture: bool = True) -> str:
    """The entry that a closed drop-down shows."""
    said = ", ".join(map(_entry_text, uia.chosen_in(n)))
    if picture and said and (uia.TECHNICAL.fullmatch(said) or said.casefold() in (n.name or n.near).casefold()):      # a drop-down 'Sitter' that shows 'Sitter'? That can be the
        n.value = said                                                          # kind of thing that is in it. The picture shows the real words
        shown.give_names([n], called=True)
        said, n.value = "(private)" if n.risky else may_be_said(n.value), ""
    return said


# ---------- reading ----------
def read(ctx: ToolContext, hwnd: int, keep: bool = True) -> Reading:
    """Read a window with its dialogs, open menus and open lists."""
    number = ctx.state.get("reading_count", 0) + (1 if keep else 0)
    gui = windows._gui()
    r = Reading(number, hwnd, gui.GetWindowText(hwnd))
    w = _Writer(r)
    found = []
    for h in windows.family(hwnd):
        if windows.closed_to_kiro(h) and h != hwnd:                     # a password window of Windows, for example
            w.line(f"--- a window of {windows.process_of(h)[1] or 'a protected program'} is open too. KIRO never looks into it: only the user can do this step ---")
        else:
            found.append(h)
    main = [h for h in found if h == hwnd or h == windows.root_of(hwnd)] or [hwnd]
    trees = {}
    for h in [*main, *(x for x in found if x not in main)]:
        r.windows[h] = gui.GetWindowText(h) if windows.is_open(h) else ""
        try:
            trees[h] = uia.tree(h)
            shown.give_names(list(trees[h].walk()), h)
            open_ = [n for t in trees.values() for n in t.walk() if n.kind == "ComboBox" and n.drawn and n.expand == 1 or n.hwnd and n.drawn and old_controls.ask(n.hwnd, 0x157) == 1]
            if h not in main and len(open_) == 1:
                shown.name_the_chosen([n for n in trees[h].walk() if n.kind == "ListItem"], open_[0])
            clean(trees[h], ctx.hiding())
        except uia.Gone:
            before_ = ""
            for text in windows.plain_texts(h):                         # a message box of a program that waits for an answer
                said_ = text.split("'", 1)[-1].rstrip("'")
                if not (words.private(words.plain(said_), said_) and re.search(r"\d", said_) or _label(before_) and VALUE.match(said_)):
                    w.line(text)
                before_ = said_
    if not any(h in trees for h in main):
        said = "; ".join(t for t, _ in r.lines[:12])
        raise ToolError("This window does not answer now" + (f". Windows can only read this from its open windows: {said}" if said else "") +
                        ". Wait a moment and read it again, or take a screenshot of it.")
    w.own = set(trees)
    for h, t in sorted(trees.items(), key=lambda x: x[0] in main):      # an open dialog or menu first: it is what matters now
        others = len(trees) > 1
        if h not in main:
            kind = "open menu" if t.kind == "Menu" or windows.cls_of(h) == "#32768" else "dialog" if t.kind == "Window" and r.windows[h] else "open list or pop-up"
            w.line(f"--- {kind}" + (f" '{r.windows[h]}'" if r.windows[h] else "") + " ---")
        elif others:
            w.line(f"--- the window '{r.windows[h]}'" + ("" if t.enabled else " (it waits until the dialog is closed)") + " ---")
        before = len(r.lines)
        if t.kind in ("Menu", "List", "MenuItem"):
            w.hwnd = h
            w.node(t, "")
        else:
            w.window(t, h)
        if h not in main and len(r.lines) == before:
            r.lines.pop()                                               # everything in it was listed already
    count: dict = {}
    for i in r.items:
        key = i.kind, _real(i.node) if i.node is not None else i.name
        count[key] = count.get(key, 0) + 1
    for i in r.items:
        i.twins = count[(i.kind, _real(i.node) if i.node is not None else i.name)]
    r.thin = sum(1 for i in r.items if says_something(i.name or i.text) and not i.text.startswith("window button")) < 3
    if keep:
        ctx.state["reading_count"] = number
        kept = ctx.state.setdefault("readings", {})
        kept[number] = r
        for old in sorted(kept)[:-KEEP]:
            del kept[old]
    return r


def lookup(ctx: ToolContext, ref: str) -> Item:
    """The entry that a number means."""
    text = str(ref).strip().lower()
    try:
        number, i = (int(x) for x in text.removeprefix("w").split("-"))
    except ValueError:
        raise ToolError(f"'{ref}' is not a number from read_window. They look like w3-12.") from None
    r = ctx.state.get("readings", {}).get(number)
    if r is None or not 0 <= i < len(r.items):
        raise ToolError(f"'{ref}' is from an old reading or does not exist. Call read_window again.")
    return r.items[i]


TO_EDIT = ("edit", "bearbeiten", "modifier", "modifica", "editar", "modificar", "bewerken", "redigera", "rediger", "muokkaa", "edytuj", "düzenle")


def can_change(cell: uia.Node) -> bool:
    """Windows Forms says about every cell that its value can be set, also when the user cannot change it, and about a button or a link in a cell.
    What a press on the cell does tells them apart: 'Edit' for a text or a drop-down, 'Press' for a button."""
    if not cell.can_value or cell.readonly:
        return False
    if not windows.cls_of(uia.window_of(cell)).startswith("WindowsForms10"):
        return True
    try:
        return cell.can_invoke and str(uia.pattern(cell, "older").CurrentDefaultAction).strip().casefold() in TO_EDIT
    except Exception:
        return False


def cell_of(item: Item, column: str) -> Item:
    """One cell of a row: the row has a number, and the column is called by its heading."""
    row, table = item.node, next((p for p in _parents(item.node) if is_table(p)), None) if item.node is not None else None
    parts = parts_of(row) if table is not None else []
    if not parts:
        raise ToolError(f"{item.text or 'This'} is no row of a table, so it has no column. Use the number of a row.")
    names = column_names(table, len(parts))
    if len(names) != len(parts):
        raise ToolError("KIRO cannot tell which heading belongs to which column here, so nothing was changed.")
    hits = [c for c, name in zip(parts, names) if plain_name(name) == plain_name(column)]
    if len(hits) != 1:
        raise ToolError(f"{'No column is' if not hits else f'{len(hits)} columns are'} called '{column}'. The columns are: {', '.join(map(repr, names)) or 'without names'}.")
    cell = hits[0]
    if cell.secret or cell.password:
        raise ToolError(f"The column '{column}' is private, so only the user fills it in.")
    if cell.kind in ("DataItem", "Custom", "Edit") and not can_change(cell):
        raise ToolError(f"The column '{column}' cannot be changed here (it is read only, or a button, a link or a tick box), so nothing was changed.")
    return Item(item.hwnd, describe(cell), cell.name, cell.kind, cell, cell.rect)


def by_name(ctx: ToolContext, hwnd: int, name: str, kinds=None) -> Item:
    """The one element with exactly this name. KIRO does not guess: not when several have it, and not when only a similar one is there. 'Dose +' and
    'Dose -' are similar too."""
    r = read(ctx, hwnd)
    want = plain_name(name)
    hits = [i for i, x in enumerate(r.items) if plain_name(x.name) == want and x.kind not in ("Text",) and (not kinds or x.kind in kinds)]
    hits = hits or [i for i, x in enumerate(r.items) if plain_name(x.name) == want]
    if not hits:
        near = [i for i, x in enumerate(r.items) if _like(_letters(x.name), _letters(name))][:5]
        raise ToolError(f"Nothing in '{r.title}' is called '{name}'. " + ("Similar: " + "; ".join(f"{r.ref(i)} {clip(r.items[i].text, 80)}" for i in near) + ". Use the number of the right one."
                                                                         if near else "Call read_window to see the names."))
    if len(hits) > 1:
        raise ToolError(f"{len(hits)} things are called '{name}': " + "; ".join(f"{r.ref(i)} {r.items[i].text}" for i in hits[:8]) + ". Use the number of the right one.")
    return r.items[hits[0]]


def _letters(name: str) -> str:
    """The name without arrows, dots and other signs around it. Only to find similar names, never to press something."""
    return re.sub(r"^\W+|\W+$", "", plain_name(name))


def _like(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return len(a) > 2 and len(b) > 2 and (f" {b} " in f" {a} " or f" {a} " in f" {b} ") or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def plain_name(name: str) -> str:
    """Menu names without '&', '...' and the shortcut behind them."""
    t = str(name or "").split("\t")[0].replace("&", "")
    return " ".join(t.replace("…", "").rstrip(" .:").split()).casefold()


def _real(n: uia.Node) -> str:
    return n.real or n.name


def _still_shown(item: Item, now: uia.Node) -> bool:
    """A program can take a button away and still keep it somewhere out of sight."""
    import win32gui
    if now.hwnd:
        return bool(win32gui.IsWindowVisible(now.hwnd)) and (windows.root_of(now.hwnd) == windows.root_of(item.hwnd) or windows.belongs(now.hwnd, item.hwnd))
    return now.size[0] > 0 or item.node.size[0] <= 0 or now.kind == "MenuItem"


def again(item: Item) -> uia.Node:
    """The element as it is now, or a refusal: gone, changed, or not in its window any more."""
    what = item.called
    if not windows.is_open(item.hwnd):
        raise ToolError(f"The window with {what} is closed now. Call read_window again.")
    try:
        now = uia.refresh(item.node)
    except uia.Gone:
        raise ToolError(f"{what} is not there any more. Call read_window again.") from None
    old = item.node
    if old.kind == "Spinner" and now.kind == "ComboBox":
        now.kind = "Spinner"
    if old.drawn:
        shown.give_names([now], windows.root_of(item.hwnd))
    if old.kind == "ComboBox" and now.name != old.name and uia.words_near(now) == (old.name or old.near):
        now.name, now.real = old.name, old.real                     # only a message of the program got in the place of its label
    if now.runtime_id != old.runtime_id or now.pid != old.pid or now.kind != old.kind or now.name != old.name or now.real != old.real or \
            old.kind == "DataItem" and now.value != old.value:
        raise ToolError(f"{what} has changed" + (f" (it is '{now.name}' now)" if now.name != old.name and not old.quiet and now.kind in CAN_TELL else "") + " since it was read. Call read_window again.")
    if not _still_shown(item, now):
        raise ToolError(f"{what} is not in the window any more. Call read_window again.")
    if item.twins > 1 and not old.runtime_id:                   # entries without a number of their own: is it still the same one of them?
        try:
            left = sum(1 for n in uia.tree(item.hwnd).walk() if n.kind == old.kind and _real(n) == _real(old))
        except uia.Gone:
            left = 0
        if left != item.twins:
            raise ToolError(f"There were {item.twins} things called {what}, and the number has changed since they were read. Call read_window again.")
    now.hint, now.quiet, now.over = old.hint or now.hint, old.quiet, old.over       # the hint is gone when something is in the field, but still says what the field is for
    now.near = "" if now.name else uia.words_near(now)
    now.looked, now.beside = True, "" if now.name else now.beside or old.beside
    if old.near and now.near and now.near != old.near:
        raise ToolError(f"The words next to {what} have changed since it was read ('{clip(now.near, 120)}' now). Call read_window again.")
    now.children = uia.children(now) if now.kind in (*targets.WRITTEN_ON, "ComboBox", "Spinner") else []
    if not now.name or now.kind in ("DataItem", "ListItem", "TreeItem", "Custom"):
        was, is_ = targets.written_on(old) if old.before is None else old.before, targets.written_on(now)
        if was != is_:
            now_ = f" (it is '{clip(' | '.join(is_), 120)}' now)" if now.kind in CAN_TELL and not old.quiet else ""
            raise ToolError(f"What is written on {what} has changed since it was read{now_}. Call read_window again.")
    if old.secret:
        now.secret, now.value = old.secret, ""
    return now
