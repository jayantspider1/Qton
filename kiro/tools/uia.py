"""Reads what Windows knows about programs' windows (UI Automation): buttons, fields, menus, their names and states.

Everything about a window is fetched in one request, with a time limit, so that a program that hangs cannot hang KIRO. Nothing
in here presses or changes anything. The content of password fields is never kept.
"""
import re
import threading
from dataclasses import dataclass, field

from . import old_controls, windows
from ..privacy import known
from ..security.words import BANK, PERSONAL, SECRET, plain, private

SECONDS = 4                 # a program that does not answer in this time is treated as not readable
KINDS = {50000: "Button", 50001: "Calendar", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit", 50005: "Hyperlink", 50006: "Image",
         50007: "ListItem", 50008: "List", 50009: "Menu", 50010: "MenuBar", 50011: "MenuItem", 50012: "ProgressBar", 50013: "RadioButton",
         50014: "ScrollBar", 50015: "Slider", 50016: "Spinner", 50017: "StatusBar", 50018: "Tab", 50019: "TabItem", 50020: "Text",
         50021: "ToolBar", 50022: "ToolTip", 50023: "Tree", 50024: "TreeItem", 50025: "Custom", 50026: "Group", 50027: "Thumb",
         50028: "DataGrid", 50029: "DataItem", 50030: "Document", 50031: "SplitButton", 50032: "Window", 50033: "Pane", 50034: "Header",
         50035: "HeaderItem", 50036: "Table", 50037: "TitleBar", 50038: "Separator", 50039: "SemanticZoom", 50040: "AppBar"}
_P = {"runtime_id": 30000, "rect": 30001, "pid": 30002, "kind": 30003, "name": 30005, "focused": 30008, "focusable": 30009, "enabled": 30010,
      "auto_id": 30011, "cls": 30012, "help": 30013, "password": 30019, "hwnd": 30020, "offscreen": 30022,
      "can_expand": 30028, "can_invoke": 30031, "can_range": 30033, "can_select": 30036, "can_toggle": 30041, "can_text": 30040, "can_value": 30043,
      "value": 30045, "readonly": 30046, "number": 30047, "lowest": 30049, "highest": 30050, "row": 30064, "column": 30065,
      "can_look_up": 30108, "scrolls": 30058, "expand": 30070, "selected": 30079, "toggle": 30086, "state": 30096}
PATTERNS = {"invoke": (10000, "IUIAutomationInvokePattern"), "value": (10002, "IUIAutomationValuePattern"),
            "range": (10003, "IUIAutomationRangeValuePattern"), "expand": (10005, "IUIAutomationExpandCollapsePattern"),
            "select": (10010, "IUIAutomationSelectionItemPattern"), "toggle": (10015, "IUIAutomationTogglePattern"),
            "scroll": (10004, "IUIAutomationScrollPattern"), "into_view": (10017, "IUIAutomationScrollItemPattern"),
            "realize": (10020, "IUIAutomationVirtualizedItemPattern"), "container": (10019, "IUIAutomationItemContainerPattern"),
            "selection": (10001, "IUIAutomationSelectionPattern"),
            "text": (10014, "IUIAutomationTextPattern"), "older": (10018, "IUIAutomationLegacyIAccessiblePattern")}
_lock = threading.Lock()
_made: dict = {}


class Gone(Exception):
    """The element or its window is not there any more, or its program does not answer."""


def _client():
    windows.real_pixels()
    with _lock:
        if not _made:
            import pywinauto  # noqa: F401  (sets up COM and the screen scaling for this process)
            import comtypes.client
            from pywinauto.uia_defines import IUIA
            dll = IUIA().UIA_dll
            api = comtypes.client.CreateObject(dll.CUIAutomation8, interface=dll.IUIAutomation2)
            api.ConnectionTimeout, api.TransactionTimeout = SECONDS * 500, SECONDS * 1000
            api.AutoSetFocus = 0                    # else every command waits until the keyboard has moved; KIRO does that on its own
            _made.update(api=api, dll=dll)
            for scope in (1, 7):                    # only the element; the element with everything in it
                _made[scope] = api.CreateCacheRequest()
                _made[scope].TreeScope = scope
                _made[scope].TreeFilter = api.ControlViewCondition
                for p in _P.values():
                    _made[scope].AddProperty(p)
    return _made["api"], _made["dll"]


@dataclass(eq=False)
class Node:
    """One element as it was when it was read. 'el' is Windows' handle to the living one."""
    el: object
    runtime_id: tuple = ()
    rect: tuple = (0, 0, 0, 0)          # left, top, right, bottom on the screen
    pid: int = 0
    kind: str = ""
    name: str = ""
    focused: bool = False
    focusable: bool = False
    enabled: bool = True
    auto_id: str = ""
    cls: str = ""
    help: str = ""
    password: bool = False
    hwnd: int = 0
    offscreen: bool = False
    can_expand: bool = False
    can_invoke: bool = False
    can_range: bool = False
    can_select: bool = False
    can_toggle: bool = False
    can_text: bool = False
    can_value: bool = False
    value: str = ""
    readonly: bool = False
    number: float = 0
    lowest: float = 0
    highest: float = 0
    row: int = -1
    column: int = -1
    expand: int = 3                     # 0 closed, 1 open, 2 partly open, 3 nothing to open
    selected: bool = False
    toggle: int = 2                     # 0 off, 1 on, 2 neither
    state: int = 0                      # the same from the older interface: menus of Windows Forms only tell their ticks there
    children: list = field(default_factory=list)
    parent: "Node | None" = None
    can_look_up: bool = False           # a long list that only holds what can be seen, but finds others by name
    scrolls: bool = False
    near: str = ""                      # for a field without a name: the words next to it
    written: str = ""                   # what is written on it, when that is not its name
    hint: str = ""                      # the grey words inside an empty field, like 'Card number'
    inside: bool = False                # this text is such a hint, so it is no text of its own
    secret: str = ""                    # a field or cell for a code or an account number: its value was taken out
    quiet: str = ""                     # its name can hold private data (a row with a PIN). Then this is said to Claude instead of the name
    before: list | None = None          # what was written on the row before private cells were taken out: only to notice a change
    looked: bool = False                # the words next to it and in it were looked for already
    real: str = ""                      # the name as the program gives it. Only to compare and to show it to the user: 'name' can be without a private part
    over: str = ""                      # for a field inside a table: the names of its columns
    kind_name: str = ""                 # what all entries of its list are called, when 'name' is the words inside this one
    drawn: bool = False                 # its name was read in the picture, because Windows only knows a technical one
    risky: str = ""                     # what was read there looks like private data (a long number)
    beside: str = ""                    # for a field without a name: other words that could mean it. Only to find out that it is private

    @property
    def size(self) -> tuple[int, int]:
        return self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]

    @property
    def middle(self) -> tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def same(self, other: "Node") -> bool:
        if self.pid != other.pid or self.runtime_id != other.runtime_id:
            return False
        if self.runtime_id:
            return True
        try:                                        # entries of older controls have no number of their own: Windows compares them
            return bool(_client()[0].CompareElements(self.el, other.el))
        except Exception:
            return False


HINTED = {"Edit", "ComboBox"}
_hints: dict[tuple, str] = {}           # {(program, number of the field): the grey words that were in it when it was empty}
_called: dict[tuple, str] = {}          # the same field: its name at that time


def _keep_hint(f: Node):
    """The grey words are gone when something is in the field, but they still say what the field is for, for example that it is a PIN."""
    if f.runtime_id:
        _hints.pop((f.pid, f.runtime_id), None)
        _hints[(f.pid, f.runtime_id)] = f.hint
        _called.pop((f.pid, f.runtime_id), None)
        while len(_hints) > 5000:
            _called.pop(old := next(iter(_hints)), None)
            _hints.pop(old)


def _other_use(f: Node):
    """Grey words go away in many ways, for example when you only click into the field. So they count until the program gives the field another
    name. Other words next to it are not enough: they can be a message like 'Please enter 4 digits'."""
    key = (f.pid, f.runtime_id)
    if not f.hint or f.hint != _hints.get(key):
        return
    if _called.setdefault(key, f.name) != f.name and not f.value:
        f.hint = ""
        _hints.pop(key), _called.pop(key)


def _node(el, parent=None) -> Node:
    n = Node(el, parent=parent)
    for key, pid in _P.items():
        try:
            v = el.GetCachedPropertyValue(pid)
        except Exception:
            continue
        if key == "rect":
            v = tuple(round(x) for x in v) if v and len(v) == 4 else (0, 0, 0, 0)
            v = (v[0], v[1], v[0] + v[2], v[1] + v[3])
        elif key == "runtime_id":
            v = tuple(v) if isinstance(v, (tuple, list)) else ()
        elif key == "kind":
            v = KINDS.get(v, "Custom")
        elif isinstance(getattr(Node, key), str):
            v = v if isinstance(v, str) else ""
        elif isinstance(getattr(Node, key), bool):
            v = v is True or v == 1 and isinstance(v, int)
        elif not isinstance(v, (int, float)):       # "not supported" is an object
            continue
        setattr(n, key, v)
    if n.password:
        n.value = ""
    if n.kind == "MenuItem" and not n.can_toggle and n.state & 0x10:
        n.toggle = 1
    n.real = " ".join(n.name.replace("\u200b", "").split())
    n.name = known.without_pairs(n.real)
    n.help = known.without_pairs(n.help)
    n.value = n.value.replace("\r\n", "\n").replace("\r", "\n")
    if n.hwnd and not n.password:
        old_controls.look(n)
    if n.kind in HINTED and n.runtime_id and not n.hint:
        n.hint = _hints.get((n.pid, n.runtime_id), "")
    return n


def _tree(el, parent=None, depth=0) -> Node:
    n = _node(el, parent)
    if depth < 60:
        try:
            kids = el.GetCachedChildren()
            kids = [kids.GetElement(i) for i in range(kids.Length)] if kids else []
        except Exception:
            kids = []
        n.children = [_tree(k, n, depth + 1) for k in kids]
        _finish(n)
    return n


def _finish(n: Node):
    _visible_name(n)
    _one_name_for_all(n)
    if n.kind == "ComboBox" and any(c.kind == "Spinner" for c in n.children):
        n.kind = "Spinner"                  # the number field of Windows Forms calls itself a drop-down


def open_drop_downs(hwnd: int) -> set[int]:
    """The older drop-downs in this window (or this one itself) whose list is open now."""
    import win32gui
    found = [hwnd]
    try:
        win32gui.EnumChildWindows(hwnd, lambda h, _: found.append(h) or True, None)
    except Exception:
        pass
    return {h for h in found if "COMBOBOX" in windows.cls_of(h).upper() and win32gui.IsWindowVisible(h) and old_controls.ask(h, 0x157) == 1}        # CB_GETDROPPEDSTATE


def _beside_open_lists(el, open_: set[int], parent=None, depth=0) -> Node:
    """Like _tree, for a window with an open drop-down of an older kind. Windows says that all windows of the PC are parts of such a drop-down, also the
    one that it is in and open lists of other programs. So reading everything at once would never come to an end, and only its own list is a part of it."""
    import win32gui
    n = _node(el, parent)
    if n.hwnd not in open_ and not any(n.hwnd and win32gui.IsChild(n.hwnd, h) for h in open_):
        try:
            return _tree(el.BuildUpdatedCache(_made[7]), parent, depth)
        except Exception:
            if n.hwnd:
                raise
    if depth < 60:
        found = el.FindAllBuildCache(2, _made["api"].ControlViewCondition, _made[1])
        its_list = old_controls.list_of(n.hwnd) if n.hwnd in open_ else 0
        for i in range(found.Length):
            k = found.GetElement(i)
            try:
                h, process = int(k.CachedNativeWindowHandle or 0), k.CurrentProcessId
            except Exception:
                continue                                    # it is gone
            if n.hwnd not in open_:
                mine = not h or windows.root_of(h) != h
            elif h:
                mine = h == its_list and not windows.closed_to_kiro(h) or bool(win32gui.IsChild(n.hwnd, h))
            else:
                mine = process == windows.process_of(n.hwnd)[0]
            if mine:
                n.children.append(_beside_open_lists(k, open_, n, depth + 1))
        _finish(n)
    return n


TECHNICAL = re.compile(r"[{(\[][^{}()\[\]]*=[^{}()\[\]]*[})\]]|^[A-Za-z_]\w*(?:[.+][A-Za-z_]\w*)+$")


def _visible_name(n: Node):
    """Some programs call an entry 'Shop.Country' or 'Country { Code = IN, Name = India }', and on the screen stands 'India'. Then that is its name.
    But 'plan.docx' stays 'plan.docx' when that stands on the screen."""
    if n.kind in ("ListItem", "TreeItem") and TECHNICAL.search(n.name):
        seen = _words_inside(n)
        if seen and n.name not in seen:
            n.name, n.kind_name = seen, n.name


def _words_inside(n: Node) -> str:
    return " ".join(c.name for k in n.children if k.kind != n.kind for c in k.walk() if c.kind == "Text" and c.name)[:400]


A_CLASS = re.compile(r"[A-Z]\w*")


def _one_name_for_all(of: Node):
    """All entries are called 'Helper', and on the screen stands 'Ida Holm', 'Per Dahl'? Then 'Helper' is only the kind of thing that they are.
    Windows' own older lists always tell the real text, so there the name stays."""
    entries = [c for c in of.children if c.kind in ("ListItem", "TreeItem")]
    if len(entries) < 2 or of.hwnd or len({c.name for c in entries}) > 1 or not A_CLASS.fullmatch(entries[0].name):
        return
    seen = [_words_inside(c) for c in entries]
    told, kind = [s for s in seen if s], entries[0].name        # a long list does not have the words of the entries that nobody sees yet
    if len(set(told)) > 1 and not any(kind in s for s in told):
        for c, s in zip(entries, seen):
            if s:
                c.name, c.kind_name = s, kind


NEEDS_WORDS = {"Edit", "ComboBox", "Spinner", "Slider", "Date", "Document"}
TABLES = {"Table", "DataGrid", "List", "Tree"}


def _needs_words(n: Node) -> bool:
    return n.kind in NEEDS_WORDS or (n.kind == "List" or n.kind == "Button" and n.can_toggle) and not n.name


def name_fields(root: Node):
    everything = list(root.walk())
    _name_fields(root, everything)
    for f in everything:
        if f.kind in HINTED:
            _other_use(f)


def _name_fields(root: Node, everything: list):
    """Many fields have no name of their own, only words in front of them or above them. Then these words are noted in 'near'."""
    words = [n for n in everything if n.kind == "Text" and any(c.isalnum() for c in n.name) and n.size[0] > 0 and not n.offscreen]
    fields = [n for n in everything if _needs_words(n) and n.size[0] > 0]
    every_word, home = words, {id(w): _entry_of(w) for w in words}

    def for_field(f: Node) -> list[Node]:
        """Writing on another button or in another entry is no label of this field. But the heading that a part of the window is opened with is."""
        above = list(_above(f))
        return [w for w in every_word if (h := home[id(w)]) is None or any(h is a for a in above) or h.kind == "Button" and h.can_toggle and any(h.parent is a for a in above)]
    for f in fields:
        words = for_field(f)
        f.looked = True
        if f.kind in HINTED and not f.value and f.size[1] < 200:
            mine = [w for w in words if not w.inside and w.parent is not f and w.rect[0] >= f.rect[0] - 2 and w.rect[1] >= f.rect[1] - 2 and
                    w.rect[2] <= f.rect[2] + 2 and w.rect[3] <= f.rect[3] + 2]
            for w in mine[:1]:
                f.hint, w.inside = w.name[:200], True
                _keep_hint(f)
    for t in [n for n in everything if n.kind in TABLES]:
        heads = [h for h in t.walk() if h.name and (h.kind == "HeaderItem" or h.kind == "Header" and not h.children)]
        for f in t.walk() if heads else ():
            if f.kind in NEEDS_WORDS:
                f.over = " | ".join(h.name for h in heads if over(h, f))[:200]
    every_word = [w for w in every_word if not w.inside]
    for f in fields:
        words = for_field(f)
        # Windows Forms names a drop-down after the label that comes before it in the program, also when that is a message somewhere else ("Saved.").
        # A private name stays: it can only make KIRO more careful
        same = [w for w in words if w.name == f.name] if f.kind == "ComboBox" and f.hwnd else []
        lent = same and not any(_next_to(w, f, fields) for w in same) and not private(plain(f.name), f.name)
        if f.name and not lent or f.kind == "Document" and len(fields) > 1:
            continue
        above = f.parent
        while above is not None and above.kind in NEEDS_WORDS | {"Custom"} and not f.near:
            if above.name and (above.kind != "Custom" or sum(1 for x in above.walk() if x.kind in NEEDS_WORDS) == 1):
                f.near = above.name[:120]
            above = above.parent
        if f.near:
            continue
        best = _nearest(f, words, fields)
        if best and lent:
            f.name = best
        elif best:
            f.near = best
        if not lent:
            around = [_nearest(f, every_word, fields)]
            for a in _above(f):                             # the name of the part of the window that holds only this field, or says 'PIN' for all of them
                if a.kind in ("Group", "Pane", "Custom", "TabItem") and a.name and (_only_private(a.name) or a.kind != "TabItem" and sum(1 for x in a.walk() if x.kind in NEEDS_WORDS and x.parent.kind not in NEEDS_WORDS) == 1):
                    around.append(a.name[:120])
            f.beside = " | ".join(dict.fromkeys(x for x in around if x and x != f.near))


FILLING = {"", "s", "code", "codes", "number", "numbers", "your", "my", "new", "old", "all", "the"}


def _only_private(name: str) -> bool:
    """'PIN', 'PIN codes', 'Your passwords', but not 'Password options'."""
    text = plain(name)
    left = re.sub("|".join(rf"(?<!\w){re.escape(w)}s?(?!\w)" for w in sorted((*SECRET, *BANK, *PERSONAL), key=len, reverse=True)), " ", text)
    return left != text and {w.strip(".:*()") for w in left.split()} <= FILLING


def _nearest(f: Node, words: list[Node], fields: list[Node]) -> str:
    """The words in front of a field, or above it."""
    left, top, right, bottom = f.rect
    best = None
    for w in words:
        a, b, c, d = w.rect
        together = min(d, bottom) - max(b, top)
        if together >= 0.5 * min(d - b, bottom - top) and a < left and c <= left + 8:                    # in front of it
            between = any(g is not f and g.rect[0] >= c - 8 and g.rect[2] <= left + 8 and min(g.rect[3], bottom) - max(g.rect[1], top) > 0 for g in fields)
            score = left - c if not between else None
        elif 0 <= top - d + 4 <= 1.2 * (bottom - top) + 8 and a < right and c > left and abs(a - left) < 60:      # above it
            score = 400 + top - d
        else:
            score = None
        if score is not None and (best is None or score < best[0]):
            best = score, w.name
    return best[1].strip(" :*")[:120] if best else ""


def _next_to(w: Node, f: Node, fields: list[Node]) -> bool:
    """Do these words stand right beside the field, on any side? Then they can really be its label."""
    (a, b, c, d), (left, top, right, bottom) = w.rect, f.rect
    high = bottom - top
    if min(d, bottom) - max(b, top) >= 0.5 * min(d - b, high):
        low, end = (c, left) if c <= left + 8 else (right, a)
        between = any(g is not f and g.rect[0] >= low - 8 and g.rect[2] <= end + 8 and min(g.rect[3], bottom) - max(g.rect[1], top) > 0 for g in fields)
        return not between and (c <= left + 8 or a - right <= 3 * high)
    return min(c, right) > max(a, left) and -4 <= max(top - d, b - bottom) <= 0.8 * high


def _above(n: Node):
    """Everything that this is inside of."""
    while n.parent is not None:
        n = n.parent
        yield n


def _entry_of(n: Node) -> Node | None:
    """The entry or button that this is a part of."""
    return next((a for a in _above(n) if a.kind in ("ListItem", "TreeItem", "Button", "MenuItem", "TabItem")), None)


def over(heading: Node, cell: Node) -> bool:
    """Does the heading stand over this cell? Also when the cell lies under several headings."""
    (a, _, b, _), (c, _, d, _) = heading.rect, cell.rect
    return b > a and d > c and min(b, d) - max(a, c) >= 0.3 * min(b - a, d - c)


def words_near(node: Node) -> str:
    """The same for one element that was not read together with its window (the field with the keyboard). Its hint is noted too, also when the
    field has a name: a field 'Entry' with the hint 'PIN' is for a PIN."""
    hwnd = window_of(node)
    if not _needs_words(node) or not hwnd:
        return ""
    try:
        root = tree(windows.root_of(hwnd))
    except Gone:
        return ""
    node.looked = True
    same = next((n for n in root.walk() if n.kind == node.kind and n.rect == node.rect and (n.name == node.name or n.runtime_id and n.runtime_id == node.runtime_id)), None)
    if same is None:
        return ""
    node.hint, node.over, node.beside = same.hint or node.hint, same.over, same.beside
    if same.name != node.name:
        return same.name
    return same.near


def refresh(node_or_el) -> Node:
    """The same element as it is now. Raises Gone when it does not exist any more."""
    _client()
    el = getattr(node_or_el, "el", node_or_el)
    try:
        n = _node(el.BuildUpdatedCache(_made[1]))
    except Exception as e:
        raise Gone(str(e)) from None
    if n.kind in ("ListItem", "TreeItem") and (TECHNICAL.search(n.name) or getattr(node_or_el, "kind_name", "") == n.name != ""):
        n.children = children(n)
        _visible_name(n)
        if not TECHNICAL.search(n.name) and (seen := _words_inside(n)) and n.name not in seen:
            n.kind_name, n.name = n.name, seen
    return n


def chosen_in(n: Node) -> list[Node]:
    """The entries that are chosen in a closed list."""
    p = pattern(n, "selection")
    try:
        found = p.GetCurrentSelection()
        chosen = [refresh(found.GetElement(i)) for i in range(min(found.Length, 5))]
    except Exception:
        return []
    for c in chosen:
        if A_CLASS.fullmatch(c.name) and not n.hwnd and c.name.casefold() in (n.name or n.near).casefold():        # 'Helper' = 'Helper'?
            c.children = children(c)
            seen = _words_inside(c)
            if seen and c.name not in seen:
                c.name, c.kind_name = seen, c.name
    return chosen


def tree(hwnd: int) -> Node:
    """A window with everything in it."""
    api, _ = _client()
    try:
        open_ = open_drop_downs(hwnd)
        root = _beside_open_lists(api.ElementFromHandleBuildCache(hwnd, _made[1]), open_) if open_ else _tree(api.ElementFromHandleBuildCache(hwnd, _made[7]))
    except Exception as e:
        raise Gone(str(e)) from None
    name_fields(root)
    return root


def labels(hwnd: int) -> list[str]:
    """Only the names of the things in a window, quicker than tree(). Never what stands in a field."""
    api, dll = _client()
    if open_drop_downs(hwnd):                               # everything below such a window would be every window of the PC
        return [n.name for n in tree(hwnd).walk() if n.name]
    ask = api.CreateCacheRequest()
    ask.TreeFilter = api.ControlViewCondition
    ask.AddProperty(30005)
    try:
        every = api.ElementFromHandle(hwnd).FindAllBuildCache(4, api.ControlViewCondition, ask)
        return [str(n) for i in range(min(every.Length, 3000)) if (n := every.GetElement(i).CachedName)]
    except Exception as e:
        raise Gone(str(e)) from None


def at(x: int, y: int) -> Node | None:
    api, dll = _client()
    try:
        el = api.ElementFromPointBuildCache(dll.tagPOINT(int(x), int(y)), _made[1])
        return _node(el) if el else None
    except Exception:
        return None


def with_focus() -> Node | None:
    api, _ = _client()
    try:
        el = api.GetFocusedElementBuildCache(_made[1])
        return _node(el) if el else None
    except Exception:
        return None


def parent(node: Node) -> Node | None:
    api, _ = _client()
    try:
        el = api.ControlViewWalker.GetParentElementBuildCache(node.el, _made[1])
        return _node(el) if el else None
    except Exception:
        return None


def children(node: Node) -> list[Node]:
    """What is in the element now."""
    _client()
    try:
        open_ = open_drop_downs(node.hwnd) if node.hwnd else ()
        return (_beside_open_lists(node.el.BuildUpdatedCache(_made[1]), open_) if open_ else _tree(node.el.BuildUpdatedCache(_made[7]))).children
    except Exception:
        return []


def window_of(node: Node) -> int:
    """The window that holds the element."""
    for _ in range(40):
        if node is None:
            return 0
        if node.hwnd:
            return node.hwnd
        node = parent(node)
    return 0


def pattern(node: Node, name: str):
    """Windows' command interface of an element, or None when it has none of this kind."""
    _, dll = _client()
    number, interface = PATTERNS[name]
    try:
        p = node.el.GetCurrentPattern(number)
        return p.QueryInterface(getattr(dll, interface)) if p else None
    except Exception:
        return None


def older_children(hwnd: int) -> list[Node]:
    """What a window only tells through the older interface for screen readers (MSAA), like the menu of a split button in Windows Forms."""
    import ctypes
    api, dll = _client()
    try:
        import comtypes.client
        acc = comtypes.client.GetModule("oleacc.dll").IAccessible
        top = ctypes.POINTER(acc)()
        ctypes.oledll.oleacc.AccessibleObjectFromWindow(hwnd, 0xFFFFFFFC, ctypes.byref(acc._iid_), ctypes.byref(top))
        out = []
        for i in range(1, min(top.accChildCount, 200) + 1):
            el = api.ElementFromIAccessibleBuildCache(top.QueryInterface(dll.IAccessible), i, _made[1])
            n = _node(el) if el else None
            if n is not None and n.kind != "Separator":
                out.append(n)
        return out
    except Exception:
        return []
