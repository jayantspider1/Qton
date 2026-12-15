"""What would this click or key press? The rules in security/permissions.py decide about a TARGET: its window, its kind and its name.
They get the same facts, whatever way leads there: a number from read_window, a position in a picture, recognised text or a key.

When Windows does not say what the target is, the facts say so ("unclear"), and then KIRO asks you every time.
"""
import re

from . import shown, uia, windows

PRESSABLE = {"Button", "SplitButton", "MenuItem", "Hyperlink", "ListItem", "TabItem", "CheckBox", "RadioButton", "ComboBox", "TreeItem",
             "DataItem", "HeaderItem", "Header", "Spinner", "Slider", "Thumb"}
FIELDS = {"Edit", "Document"}
WRITTEN_ON = ("Button", "SplitButton", "Hyperlink", "ListItem", "MenuItem", "Custom", "TreeItem", "DataItem")
# "OK" says nothing about what happens. Then the text of the window counts as well.
GENERAL = {"ok", "okay", "yes", "y", "ja", "oui", "si", "sí", "continue", "next", "go", "go on", "proceed", "finish", "done", "weiter", "fertig",
           "start", "run", "execute", "enter", "return", "do it", "i understand", "got it", "default"}
WAY_OUT = {"cancel", "no", "close", "back", "help", "abbrechen", "nein", "schließen", "zurück", "hilfe", "annuler", "non", "fermer", "retour", "cancelar", "cerrar", "annulla", "chiudi", "indietro", "annuleren", "nee",
           "sluiten", "terug", "fechar", "voltar"}
# Keys that only move, mark or edit. Every other key has a meaning that is checked like the name on a button, or is unclear.
HARMLESS = {"tab", "shift+tab", "left", "right", "up", "down", "home", "end", "pageup", "pagedown", "pgup", "pgdn", "esc", "escape", "f2",
            "f4", "f10", "alt", "ctrl+a", "ctrl+c", "ctrl+z", "ctrl+y", "ctrl+f", "ctrl+home", "ctrl+end", "ctrl+left", "ctrl+right", "ctrl+up", "ctrl+down",
            "ctrl+tab", "ctrl+shift+tab", "ctrl+pageup", "ctrl+pagedown", "ctrl+pgup", "ctrl+pgdn", "alt+down", "alt+up", "f6",
            "ctrl+b", "ctrl+i", "ctrl+u", "ctrl+plus", "ctrl+minus", "ctrl+0", "shift", "ctrl",
            *(f"{a}shift+{k}" for a in ("", "ctrl+") for k in ("left", "right", "up", "down", "home", "end", "pageup", "pagedown"))}
EDITING = {"backspace", "delete", "del", "ctrl+x", "ctrl+v", "ctrl+backspace", "ctrl+delete", "shift+insert", "shift+delete", "shift+enter"}      # harmless inside a text field
MEANING = {"ctrl+s": "Save", "ctrl+shift+s": "Save as", "ctrl+n": "New", "ctrl+o": "Open", "ctrl+p": "Print", "ctrl+w": "Close",
           "ctrl+f4": "Close", "alt+f4": "Close the window", "ctrl+enter": "Send", "alt+enter": "Properties", "alt+s": "Send",
           "delete": "Delete", "del": "Delete", "shift+delete": "Delete for good", "ctrl+d": "Delete", "f5": "Refresh", "ctrl+r": "Refresh",
           "backspace": "Back", "ctrl+x": "Cut", "ctrl+v": "Paste", "shift+insert": "Paste", "ctrl+backspace": "Delete", "ctrl+delete": "Delete",
           "shift+enter": "Enter", "f1": "Help", "ctrl+h": "Replace"}
ALIASES = {"return": "enter", "escape": "esc", "control": "ctrl", "ctrlleft": "ctrl", "ctrlright": "ctrl", "shiftleft": "shift",
           "shiftright": "shift", "altleft": "alt", "altright": "alt", "option": "alt", "spacebar": "space", "del": "delete", "numenter": "enter"}
ROWS = ("DataItem", "Custom")             # a row of a table: its name is often only 'Row 0', the cells say what it is
NO_NAME = "Windows does not say what is at this spot"


def bare(name: str) -> str:
    """'&OK >' -> 'ok'"""
    return str(name or "").replace("&", "").strip(" .!>»→").casefold()


def says_something(name: str) -> bool:
    return any(c.isalnum() for c in name or "")


def names_of(node: uia.Node, *more) -> list[str]:
    """Every text that belongs to the element: its name, its hint, and what is written on it."""
    return _texts([node.name, node.kind_name, node.help, node.written, *(getattr(m, "name", "") for m in more), *written_on(node)])


def _texts(texts) -> list[str]:
    return list(dict.fromkeys(t[:300] for t in texts if t and t.strip()))[:20]


def written_on(node: uia.Node) -> list[str]:
    """The writing inside the element, like the text block on a button or the cells of a row."""
    texts = []
    if node.kind in WRITTEN_ON:
        kids = node.children or uia.children(node)
        if node.kind == "TreeItem":                         # the entries below it are entries of their own
            kids = [c for c in kids if c.kind != "TreeItem"]
        texts += [k.name for c in kids[:12] for k in list(c.walk())[:12] if k.kind in ("Text", "Edit", "Image", "Button")]
        if node.kind in ROWS:
            texts += [k.value[:200] for c in kids[:20] for k in list(c.walk())[:12] if not k.password]
        texts += [node.value[:200]]
    return _texts(texts)


def texts_of(hwnd: int, limit: int = 1500) -> str:
    """The text of a small window, for a button that only says 'OK'."""
    try:
        seen = [n.name for n in uia.tree(hwnd).walk() if n.kind in ("Text", "Window", "Document", "Edit", "Custom") and n.name and not n.password]
    except uia.Gone:
        return ""
    return " | ".join(dict.fromkeys(seen))[:limit]


def is_row(node: uia.Node) -> bool:
    """A row of a table, and not a tile or a cell that does something when it is pressed."""
    if node.kind not in ROWS or node.can_invoke and (node.kind == "Custom" or not node.can_select):
        return False
    above = node.parent or uia.parent(node)
    return above is not None and above.kind in (("Table", "DataGrid") if node.kind == "Custom" else ("Table", "DataGrid", "List", "Tree", "Group"))


def facts(node: uia.Node, *inside) -> dict:
    """The target as the permission rules need it. 'inside' are elements of it that were hit first."""
    label = node.name.strip()
    out = {"label": label, "kind": node.kind, "names": names_of(node, *inside), "password": node.password}
    cells = written_on(node) if is_row(node) else []
    if len(cells) > 1:                          # what stands in a table is not what a click on the row does. The question shows it, a double click counts it
        out["row"], out["names"] = " | ".join(cells), _texts([node.name, node.kind_name, node.help, *(getattr(m, "name", "") for m in inside)])
        if not says_something(label):
            out["label"] = label = "a row without a name"
    if not says_something(label):
        said = next((t for t in out["names"] if says_something(t)), "")
        if said:
            out["label"] = said                 # the text on a button without a name
        else:
            out["unclear"] = f"this {node.kind.lower()} has no name"
    if node.drawn and node.kind not in FIELDS:
        out["found_by"] = "picture"
    if node.kind in ("ListItem", "TreeItem") and shown.mute(node):
        out["unclear"] = "the program draws this entry itself, and KIRO could not read its words"
    if node.kind in FIELDS:
        out.pop("unclear", None)                # a click only puts the keyboard there; typing into it is checked on its own
    plain = bare(out["label"])
    if plain not in GENERAL and plain not in WAY_OUT and node.kind in ("Button", "SplitButton", "Hyperlink"):
        hwnd = windows.root_of(uia.window_of(node))
        if hwnd and (windows.owner_of(hwnd) != hwnd or windows.loose(hwnd)):        # a question window: its warning counts for 'Save' or 'Replace' too
            out["around"] = texts_of(hwnd)
    if plain in GENERAL:
        hwnd = uia.window_of(node)
        out["context"] = texts_of(windows.root_of(hwnd)) if hwnd else ""
        if not out["context"]:
            out["unclear"] = "the button does not say what it does"
    return out


def at_point(x: int, y: int) -> tuple[dict, uia.Node | None]:
    """What a click at this spot would press."""
    hit = uia.at(x, y)
    if hit is None:
        return {"unclear": NO_NAME}, None
    node, inside = hit, []
    for _ in range(6):                          # a text or picture on a button belongs to the button
        if node is None or node.kind in PRESSABLE or node.kind in FIELDS or node.kind in ("Window", "Pane", "ToolBar", "MenuBar", "Menu", "List", "Tree"):
            break
        if node.can_invoke or node.can_select or node.can_toggle:
            break
        inside.append(node)
        node = uia.parent(node)
    if node is None or node.kind not in PRESSABLE | FIELDS and not (node.can_invoke or node.can_select or node.can_toggle):
        said = next((n.name for n in (hit, *inside) if says_something(n.name) and n.kind not in ("Window", "Pane")), "")
        return {"unclear": NO_NAME if not said else "Windows does not say that something can be pressed here",
                "names": [said] if said else [], "label": said, "kind": hit.kind}, hit
    found = facts(node, *inside)
    if found["kind"] == "Document":             # a page or a drawing surface: the click can hit anything on it
        found["unclear"] = "this is one big surface, and Windows does not say what is at this spot"
    return found, node


def normal_keys(keys: str) -> str:
    """'Return' -> 'enter', 'Shift + Ctrl + s' -> 'ctrl+shift+s'"""
    parts = [ALIASES.get(p, p) for p in (k.strip().lower() for k in str(keys).replace(" ", "").split("+")) if p]
    first = [m for m in ("ctrl", "alt", "shift") if m in parts]
    return "+".join(first + [p for p in parts if p not in first])


def keys(pressed: str, node: uia.Node | None, menu_open: bool) -> dict:
    """What a key does depends on where the keyboard is."""
    k = normal_keys(pressed)
    field = node is not None and node.kind in FIELDS and not menu_open
    if menu_open and k not in HARMLESS | {"enter", "space"}:
        return {"unclear": "a menu is open, and there a key can start an entry"}
    if k in ("enter", "space"):
        if field and (k == "space" or _many_lines(node)):
            return {"label": "", "kind": node.kind, "types": True, "password": node.password, "field": field_of(node)}
        if field:
            return {"label": "", "kind": node.kind, "unclear": "Enter in a one-line field can press the window's main button"}
        if node is None or not (node.kind in ("Button", "SplitButton", "MenuItem", "Hyperlink") if k == "enter" else
                                node.kind in PRESSABLE or node.can_invoke or node.can_toggle or node.can_select):
            return {"unclear": "Windows does not say what this key would press"}      # often the window's main button
        return facts(node)
    if k in HARMLESS:
        return {"label": "", "kind": node.kind if node else "Key"}
    if field and (k in EDITING or len(k) == 1 or re.fullmatch(r"shift\+.", k)):
        return {"label": "", "kind": node.kind, "types": True, "password": node.password, "field": field_of(node)}
    if k in MEANING:
        name = MEANING[k]
        on = f": {node.name}" if name.startswith(("Delete", "Enter")) and node is not None and node.name else ""
        return {"label": name + on, "kind": "Key", "names": [name]}
    return {"unclear": f"KIRO does not know what {pressed} does in this program"}


def typing(text: str, node: uia.Node | None, menu_open: bool) -> dict:
    """Typed text can press buttons too: a space or an Enter on a button, a letter in an open menu."""
    if menu_open:
        return {"unclear": "a menu is open, and there a letter can start an entry"}
    if node is None or node.kind not in FIELDS | {"ComboBox", "Spinner"}:
        return {"unclear": "the keyboard is not in a text field that Windows knows", "names": names_of(node) if node else []}
    out = {"label": "", "kind": node.kind, "types": True, "field": field_of(node), "password": node.password}
    if "\t" in text:
        out["unclear"] = "the text has a tab, which jumps to another field or button"
    elif re.search(r"[\r\n]", text) and not _many_lines(node):
        out["unclear"] = "the text has an Enter, which can press the window's main button"
    return out


def field_of(node: uia.Node) -> str:
    """What the field is for, in the words of the program."""
    near = node.near or ("" if node.looked else uia.words_near(node))
    name = node.name or near
    return " | ".join(x for x in (name, node.hint, node.over, node.help, node.auto_id, node.beside) if x)


def _many_lines(node: uia.Node) -> bool:
    """Does Enter only make a new line here? Known for the text fields of Windows and Word. In others, for example in a chat
    program, Enter may send the text, so they do not count."""
    cls = node.cls.upper()
    if "RICHEDIT" in cls or "_WWG" in cls or "SCINTILLA" in cls:
        return True
    if node.hwnd and "EDIT" in cls:
        try:
            import win32gui
            return bool(win32gui.GetWindowLong(node.hwnd, -16) & 0x4)          # ES_MULTILINE
        except Exception:
            return False
    return False


def menu_is_open(hwnd: int) -> bool:
    """Is a menu of this window open?"""
    from . import old_controls
    return old_controls.in_menu(hwnd)
