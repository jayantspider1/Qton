"""Reads what Windows knows about programs' windows (UI Automation): buttons, fields, menus, their names and states.

Everything about a window is fetched in one request, with a time limit, so that a program that hangs cannot hang KIRO. Nothing
in here presses or changes anything. The content of password fields is never kept.
"""
import re
import threading
from dataclasses import dataclass, field

from . import old_controls, windows
from ..privacy import known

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
            "text": (10014, "IUIAutomationTextPattern")}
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
        _visible_name(n)
        if n.kind == "ComboBox" and any(c.kind == "Spinner" for c in n.children):
            n.kind = "Spinner"              # the number field of Windows Forms calls itself a drop-down
    return n


TECHNICAL = re.compile(r"[{(\[][^{}()\[\]]*=[^{}()\[\]]*[})\]]|^[A-Za-z_]\w*(?:[.+][A-Za-z_]\w*)+$")


def _visible_name(n: Node):
    """Some programs call an entry 'Shop.Country' or 'Country { Code = IN, Name = India }', and on the screen stands 'India'. Then that is its name.
    But 'plan.docx' stays 'plan.docx' when that stands on the screen."""
    if n.kind in ("ListItem", "TreeItem") and TECHNICAL.search(n.name):
        seen = " ".join(c.name for k in n.children if k.kind != n.kind for c in k.walk() if c.kind == "Text" and c.name)
        n.name = seen[:400] if seen and n.name not in seen else n.name


NEEDS_WORDS = {"Edit", "ComboBox", "Spinner", "Slider", "Date", "Document"}
TABLES = {"Table", "DataGrid", "List", "Tree"}


def name_fields(root: Node):
    everything = list(root.walk())
    _name_fields(root, everything)
    for f in everything:
        if f.kind in HINTED:
            _other_use(f)


def _name_fields(root: Node, everything: list):
    """Many fields have no name of their own, only words in front of them or above them. Then these words are noted in 'near'."""
    words = [n for n in everything if n.kind == "Text" and any(c.isalnum() for c in n.name) and n.size[0] > 0 and not n.offscreen]
    fields = [n for n in everything if n.kind in NEEDS_WORDS and n.size[0] > 0]
    for f in fields:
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
    words = [w for w in words if not w.inside]
    for f in fields:
        if f.name or f.kind == "Document" and len(fields) > 1:
            continue
        above = f.parent
        while above is not None and above.kind in NEEDS_WORDS | {"Custom"} and not f.near:
            if above.name and (above.kind != "Custom" or sum(1 for x in above.walk() if x.kind in NEEDS_WORDS) == 1):
                f.near = above.name[:120]
            above = above.parent
        if f.near:
            continue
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
        if best:
            f.near = best[1].strip(" :*")[:120]


def over(heading: Node, cell: Node) -> bool:
    """Does the heading stand over this cell? Also when the cell lies under several headings."""
    (a, _, b, _), (c, _, d, _) = heading.rect, cell.rect
    return b > a and d > c and min(b, d) - max(a, c) >= 0.3 * min(b - a, d - c)


def words_near(node: Node) -> str:
    """The same for one element that was not read together with its window (the field with the keyboard). Its hint is noted too, also when the
    field has a name: a field 'Entry' with the hint 'PIN' is for a PIN."""
    hwnd = window_of(node)
    if node.kind not in NEEDS_WORDS or not hwnd:
        return ""
    try:
        root = tree(windows.root_of(hwnd))
    except Gone:
        return ""
    node.looked = True
    same = next((n for n in root.walk() if n.kind == node.kind and n.rect == node.rect and n.name == node.name), None)
    if same is None:
        return ""
    node.hint, node.over = same.hint or node.hint, same.over
    return same.near


def refresh(node_or_el) -> Node:
    """The same element as it is now. Raises Gone when it does not exist any more."""
    _client()
    el = getattr(node_or_el, "el", node_or_el)
    try:
        n = _node(el.BuildUpdatedCache(_made[1]))
    except Exception as e:
        raise Gone(str(e)) from None
    if n.kind in ("ListItem", "TreeItem") and TECHNICAL.search(n.name):
        n.children = children(n)
        _visible_name(n)
    return n


def tree(hwnd: int) -> Node:
    """A window with everything in it."""
    api, _ = _client()
    try:
        root = _tree(api.ElementFromHandleBuildCache(hwnd, _made[7]))
    except Exception as e:
        raise Gone(str(e)) from None
    name_fields(root)
    return root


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
        return _tree(node.el.BuildUpdatedCache(_made[7])).children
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
