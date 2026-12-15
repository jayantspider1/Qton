"""Presses, chooses and fills in with Windows' own commands (UI Automation), without moving the mouse. The mouse is only used when a
program does not offer such a command.

A command has a time limit: some programs only answer after the dialog that they opened is closed again.
"""
import difflib
import re
import threading
import time

from . import old_controls, pictures, shown, targets, ui_tree, uia, windows
from .base import Cancelled, NotSure, ToolContext, ToolError, clip

LIMIT = 3.0                     # seconds for one command
APPEAR = 4.0                    # seconds for a menu or a list to open or to be filled


class NoCommand(Exception):
    """This element has no command of this kind."""


NOT_SUPPORTED = {0x80040204, 0x80004001, 0x80004002, 0x80131515}             # only these say for sure that nothing was done


def send(what, limit: float = LIMIT) -> str:
    """Runs one command. '' = it answered. Every other answer means: it was sent, and nobody knows yet what it did. 'slow' = no answer within
    the limit (often because a dialog is open now), 'gone' = the element disappeared, 'error' = the program answered with an error, which
    it can also do after it has done everything. Only NoCommand allows another way."""
    result = {}

    def work():
        try:
            what()
            result["ok"] = True
        except Exception as e:
            result["error"] = e
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(limit)
    if t.is_alive():
        return "slow"
    e = result.get("error")
    if e is None:
        return ""
    code = getattr(e, "hresult", 0)
    code = code & 0xFFFFFFFF if isinstance(code, int) else 0
    if code == 0x80131505:                                  # no answer in time: it was sent
        return "slow"
    if code == 0x80040201:
        return "gone"
    if code == 0x80040200:
        raise ToolError("This element is grey (switched off) now, so nothing was pressed.")
    if code == 0x80070005:
        raise ToolError("Windows does not let KIRO use this program (it probably runs as administrator). The user must do this step.")
    if code and code not in NOT_SUPPORTED:
        return "error"
    raise NoCommand(str(e))


def focus(node: uia.Node, ctx: ToolContext | None = None):
    """Put the keyboard there first, as a click does: some programs only take over a value when you leave the field. With ctx it stands before an
    action: this can take two seconds, so Stop is looked at once more."""
    if node.focusable and not node.focused:
        try:
            if send(node.el.SetFocus, 0.6) == "slow":       # it still comes: not after the next step, where it could undo a choice
                end = time.monotonic() + 1.5
                while time.monotonic() < end and not (ctx and ctx.stop.is_set()) and not uia.refresh(node).focused:
                    time.sleep(0.05)
        except (NoCommand, ToolError, uia.Gone):
            pass
    if ctx:
        ctx.check_stop()


def visible_now(node: uia.Node) -> bool:
    return node.size[0] > 0 and node.size[1] > 0 and not node.offscreen


def into_view(node: uia.Node) -> uia.Node:
    if visible_now(node):                                   # in some older trees this command takes seconds
        return node
    p = uia.pattern(node, "realize")
    if p is not None:
        try:
            p.Realize()
        except Exception:
            pass
    p = uia.pattern(node, "into_view")
    if p is not None:
        try:
            p.ScrollIntoView()
            time.sleep(0.05)
        except Exception:
            pass
    try:
        return uia.refresh(node)
    except uia.Gone:
        return node


def post(node: uia.Node, main: int, arrow: bool = False) -> bool:
    """Buttons and menus of Windows' older kinds (Win32, Windows Forms) get a click as a message. The program handles it when it has time.
    Their direct command would only answer after the dialog that it opens is closed, and until then the program could not be read."""
    import win32gui
    if node.hwnd and "BUTTON" in node.cls.upper():
        win32gui.PostMessage(node.hwnd, 0xF5, 0, 0)                             # BM_CLICK
        return True
    if node.kind == "TabItem" and not node.hwnd and visible_now(node):           # with the direct command the program would not change the page
        row = uia.window_of(node)
        if "SYSTABCONTROL32" in windows.cls_of(row).upper():
            _post_click(row, *node.middle)
            return True
    if node.kind == "ListItem" and not node.hwnd and visible_now(node):          # the same in older lists: the entry looks chosen, but the program does not know
        box = uia.window_of(node)
        cls = windows.cls_of(box).upper()
        if "COMBOLBOX" in cls:
            _post_click(box, *node.middle)
            return True
        if "LISTBOX" in cls:
            return old_controls.choose_at(box, *node.middle, node.name, node.drawn)
    if node.hwnd or node.kind not in ("MenuItem", "Button", "SplitButton", "Hyperlink") or node.size[0] <= 0 or \
            not windows.cls_of(main).startswith("WindowsForms10"):
        return False
    x, y = node.middle
    if arrow:                                                                   # the right end, where a button with a menu has its arrow
        x = node.rect[2] - min(9, node.size[0] // 4)
    h = _holder(node, main, x, y)
    if not h:
        return False
    _post_click(h, x, y)
    return True


def _holder(node: uia.Node, main: int, x: int, y: int) -> int:
    """The window part that holds this element and gets its clicks. Never simply what lies in front at this spot: that can be a dialog, and
    then another button would be pressed."""
    import win32gui
    h = uia.window_of(node)
    left, top, right, bottom = windows.frame(h) if h == windows.root_of(h) else win32gui.GetWindowRect(h) if h else (0, 0, 0, 0)
    if not (left <= x < right and top <= y < bottom):                           # an entry of an open menu says that it belongs to the menu bar
        h = next((w for w in windows.family(main) if w != windows.root_of(main) and _inside(windows.frame(w), x, y)), 0)
        if not h or not _in_open_menu(node, h):
            return 0
        for _ in range(12):
            inner = win32gui.ChildWindowFromPointEx(h, win32gui.ScreenToClient(h, (x, y)), 1)
            if not inner or inner == h:
                break
            h = inner
    awake(h, node.name)
    return h


def _in_open_menu(node: uia.Node, popup: int) -> bool:
    """Is this pop-up window a menu that has this entry at this place?"""
    try:
        t = uia.tree(popup)
    except uia.Gone:
        return False
    if t.kind != "Menu" or node.kind not in ("MenuItem", "Button", "SplitButton"):
        return any(x.same(node) for x in t.walk())
    return any(x.same(node) or x.name == node.name and _inside(x.rect, *node.middle) for x in [*t.walk(), *uia.older_children(popup)])


def awake(hwnd: int, name: str):
    """While a dialog waits for an answer, you cannot press anything in the window behind it. Then KIRO does not do it either."""
    import win32gui
    if hwnd and windows.is_open(hwnd) and not win32gui.IsWindowEnabled(windows.root_of(hwnd)):
        raise ToolError(f"'{name}' cannot be pressed now: its window waits until its dialog is closed. Read the window again.")


def _inside(box: tuple, x: int, y: int) -> bool:
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def _post_click(hwnd: int, x: int, y: int):
    import win32gui
    cx, cy = win32gui.ScreenToClient(hwnd, (x, y))
    place = (cy & 0xFFFF) << 16 | cx & 0xFFFF
    for message, keys in ((0x200, 0), (0x201, 1), (0x202, 0)):                  # move, button down, button up
        win32gui.PostMessage(hwnd, message, keys, place)


def open_entry(node: uia.Node, ctx: ToolContext | None = None) -> str | None:
    """An entry of an open menu of Windows' own kind: Windows says yes to the direct command, but the program may do nothing. So the entry is
    marked with keys that go only to this menu, and Enter is pressed when exactly this one is marked. None: not such an entry."""
    popup = uia.window_of(node) if node.kind == "MenuItem" else 0
    if not popup or windows.cls_of(popup) != "#32768":
        return None
    menu = old_controls.ask(popup, 0x1E1) & 0xFFFFFFFF                      # MN_GETHMENU
    at = [i for i, rect in enumerate(old_controls.places(popup, menu)) if tuple(rect) == tuple(node.rect)] if menu else []
    if len(at) != 1:
        raise ToolError(f"The entry '{node.name}' was not found again in the open menu, so nothing was chosen. Read the window again.")
    if old_controls.state_of(menu, at[0]) & 3:
        raise ToolError(f"'{node.name}' is grey, so it cannot be chosen now.")
    if not old_controls.mark(ctx, popup, menu, at[0]):
        raise ToolError(f"'{node.name}' could not be marked in the open menu, so nothing was chosen.")
    more = old_controls.inside(menu, at[0])
    if ctx:
        ctx.check_stop()
    old_controls.key(popup, 0x27 if more else 0x0D)
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        time.sleep(0.04)
        open_now = old_controls.open_menus(popup)
        if more and any(m == more & 0xFFFFFFFF for _, m in open_now) or not more and not any(h == popup for h, _ in open_now):
            return ""
    if more:
        raise ToolError(f"The menu '{node.name}' did not open.")
    raise NotSure(f"'{node.name}' was marked and Enter was pressed, but the menu is still open. Look at the window.")


def press(node: uia.Node, main: int = 0, ctx: ToolContext | None = None) -> str:
    """The command that a click on this element means. Raises NoCommand when only the mouse can do it."""
    done = open_entry(node, ctx)
    if done is not None:
        return done
    if node.kind == "RadioButton":
        return choose_option(node, main)
    if main and post(node, main):
        return ""
    if node.kind == "MenuItem" and (node.can_expand and node.expand in (0, 2)):
        return send(uia.pattern(node, "expand").Expand)
    if node.kind in ("TabItem", "ListItem", "TreeItem", "DataItem") or node.kind == "Custom" and not node.can_invoke:
        p = uia.pattern(node, "select")
        if p is not None:
            return send(p.Select)
    if node.kind == "CheckBox" or node.kind == "Button" and node.can_toggle and not node.can_invoke:
        p = uia.pattern(node, "toggle")
        if p is not None:
            return send(p.Toggle)
    if node.kind == "ComboBox":
        return open_list(node)
    p = uia.pattern(node, "invoke")
    if p is not None and node.kind not in ("Edit", "Document"):
        return send(p.Invoke)
    if node.kind == "SplitButton" or node.can_expand and node.expand in (0, 1) and node.kind != "Edit":
        p = uia.pattern(node, "expand")
        if p is not None:
            return send(p.Expand if node.expand == 0 else p.Collapse)
    if node.kind in ("Edit", "Document"):
        focus(node, ctx)
        if uia.refresh(node).focused:
            return ""
    raise NoCommand("no command")


def open_list(node: uia.Node) -> str:
    p = uia.pattern(node, "expand")
    if p is not None:
        try:
            return send(p.Expand)
        except NoCommand:
            pass
    button = next((c for c in uia.children(node) if c.kind == "Button" and c.can_invoke), None)
    if button is not None:
        if any(c.kind == "ListItem" and visible_now(c) for c in uia.children(node)):
            return ""                                       # open already
        return send(uia.pattern(button, "invoke").Invoke)
    raise NoCommand("no command")


def close_list(node: uia.Node):
    p = uia.pattern(node, "expand")
    try:
        if p is not None:
            send(p.Collapse)
            return
        button = next((c for c in uia.children(node) if c.kind == "Button" and c.can_invoke and c.name.lower() in ("close", "schließen")), None)
        if button is not None:
            send(uia.pattern(button, "invoke").Invoke)
    except (NoCommand, ToolError):
        pass


# ---------- choosing an entry by its name ----------
def wait_for(ctx: ToolContext, find, seconds: float = APPEAR, after: bool = False):
    """Menus and lists can need a moment. Returns the first thing that is found, or None. after: the action was sent already, so Stop only
    ends the waiting, and nobody may say that nothing was done."""
    end = time.monotonic() + seconds
    while True:
        hit = find()
        if hit:
            return hit
        if ctx.stop.is_set() and after:
            return None
        if ctx.stop.is_set():
            raise Cancelled("Stopped by the user. Nothing was chosen.")
        if time.monotonic() > end:
            return None
        time.sleep(0.1)


def entries_of(node: uia.Node, kinds) -> list[uia.Node]:
    """The entries directly inside (not those of an entry inside it)."""
    out = []
    for c in uia.children(node):
        out += _first(c, kinds)
    return out


def _first(n: uia.Node, kinds) -> list[uia.Node]:
    if n.kind in kinds:
        return [n]
    return [x for c in n.children for x in _first(c, kinds)]


def named(entries: list[uia.Node], name: str, where: str, by_title: bool = False) -> uia.Node | None:
    """The entry with exactly this name. Two of them: KIRO does not guess. by_title: an entry of several lines counts by its first line."""
    want = ui_tree.plain_name(name)
    hits = [e for e in entries if ui_tree.plain_name(e.name) == want or not e.name and ui_tree.plain_name(inner_text(e)) == want]
    hits = hits or [e for e in entries if e.kind in ("ListItem", "TreeItem") and ui_tree.plain_name(inner_text(e)) == want]
    if by_title and not hits and len(want) > 2:
        hits = [e for e in entries if e.kind in ("ListItem", "TreeItem") and lines_of(e)[:1] == [want]]
    if not hits:                                            # a row of a table: by one of its cells
        hits = [e for e in entries if e.kind in ("DataItem", "Custom") and (want in [ui_tree.plain_name(c) for c in ui_tree.cells(e)] or ui_tree.plain_name(" | ".join(ui_tree.cells(e))) == want)]
    unique = list({e.runtime_id or id(e): e for e in hits}.values())
    if len(unique) > 1:
        raise ToolError(f"{len(unique)} entries in {where} are called '{name}', so nothing was chosen. Open it, read it and use the number of the right one.")
    return unique[0] if unique else None


def lines_of(e: uia.Node) -> list[str]:
    """The texts inside an entry, from top to bottom."""
    texts = [c for c in e.walk() if c is not e and c.kind == "Text" and c.name]
    return [ui_tree.plain_name(c.name) for c in sorted(texts, key=lambda c: (c.rect[1] // 8, c.rect[0]))]


def inner_text(e: uia.Node) -> str:
    return " ".join(c.name for c in e.walk() if c.kind == "Text" and c.name)


def names(entries: list[uia.Node], most: int = 40) -> str:
    for top in {id(t): t for t in (_top(e) for e in entries)}.values():
        ui_tree.clean(top)                                  # an entry can be the private first column of a list
    entries = [e for e in entries if not e.quiet or e.kind in targets.ROWS]
    rows = [e for e in entries if e.kind in targets.ROWS]
    if rows:                                                # cells can be private, and only read_window knows the names of the columns
        return f"{len(rows)} rows (read_window shows them)"
    if any(e.drawn for e in entries):
        entries = [e for e in entries if not shown.mute(e)]             # a technical name helps nobody
    seen = {e.name or inner_text(e): e for e in reversed(entries)}
    texts = [t for t in dict.fromkeys(e.name or inner_text(e) for e in entries) if t]
    return ", ".join(f"'{t}'" + (" (opens more)" if _opens_more(seen[t]) else "") for t in texts[:most]) + (f" and {len(texts) - most} more" if len(texts) > most else "")


def _top(n: uia.Node) -> uia.Node:
    while n.parent is not None:
        n = n.parent
    return n


def _opens_more(e: uia.Node) -> bool:
    return e.kind in ("MenuItem", "TreeItem") and (e.can_expand and e.expand in (0, 1, 2) or any(c.kind == e.kind for c in e.children))


def full_way(entries: list[uia.Node], name: str) -> str:
    """Some programs tell what is in their closed menus. Then KIRO can say where the entry is: 'Rolls > Roll 62 mm'."""
    want, ways = ui_tree.plain_name(name), []

    def look(e: uia.Node, way: list[str]):
        for c in _first_inside(e):
            if ui_tree.plain_name(c.name) == want:
                ways.append([*way, c.name])
            look(c, [*way, c.name])
    for e in entries:
        look(e, [e.name])
    return " > ".join(ways[0]) if len(ways) == 1 and all(ways[0]) else ""


def _first_inside(e: uia.Node) -> list[uia.Node]:
    return [x for c in e.children for x in _first(c, {"MenuItem"})]


def menu_path(ctx: ToolContext, hwnd: int, path: list[str], title: str, under: uia.Node | None = None, judge=None) -> tuple[str, str, str]:
    """Goes through a menu step by step and starts its last entry. Returns (what was proved, what was started, answer of the command).
    under: a button or an entry that opens the menu; without it, the menus of the window. judge: gets the entry that was found, right before
    it is started."""
    if under is None or under.can_expand:
        return _menu_path(ctx, hwnd, path, title, under, judge)
    try:
        return _menu_path(ctx, hwnd, path, title, under, judge)
    except NotSure:
        raise
    except (ToolError, uia.Gone) as e:                      # a plain button can do something itself when it is pressed for its menu
        raise NotSure(f"'{under.name or 'the button'}' was pressed to open its menu. After that: {e or 'the menu changed'} Look at the window before you go on.") from None


def _menu_path(ctx: ToolContext, hwnd: int, path: list[str], title: str, under: uia.Node | None, judge) -> tuple[str, str, str]:
    if under is None:
        root = windows.root_of(hwnd)
        if old_controls.first_menu(root):
            return own_menu(ctx, root, path), path[-1], ""
        done = old_menu(ctx, root, path)
        if done:
            return *done, ""

    def tops():
        out = []
        for h in windows.family(hwnd):
            try:
                t = uia.tree(h)
            except uia.Gone:
                continue
            for n in _menus(t):
                out += n
        return out
    opened = []
    try:
        level = (_open(ctx, hwnd, under, opened) if under is not None else wait_for(ctx, tops)) or []
        if not level and under is not None:
            raise NotSure(f"'{under.name or 'the button'}' was pressed to open its menu, but Windows knows no menu that opened. Look at the window before you go on: "
                          "the button may have done something else.")
        if not level:
            raise ToolError(f"Windows knows no menu in '{title}'. Use read_window or a screenshot.")
        for step, name in enumerate(path):
            where = f"the menu '{path[step - 1]}'" if step else "the menu"
            known = level

            def look(step=step, name=name, where=where):
                nonlocal known
                if step:
                    known = _below(hwnd, opened[-1], opened)
                return named(known, name, where)
            hit = named(level, name, where) if not step else wait_for(ctx, look)
            if hit is None:
                raise ToolError(f"There is no '{name}' in {where}, so nothing was chosen{_only(opened)}. It has: {names(known) or 'nothing that Windows knows'}." +
                                (f" Use entry '{' > '.join([*path[:step], way])}'." if (way := full_way(known, name)) else
                                 "" if step or under is not None or not known else f" If it is inside one of these, give the full way, like '{next((n.name for n in known if n.name), 'File')} > {name}'."))
            hit = uia.refresh(hit)
            if not hit.enabled:
                raise ToolError(f"'{name}' in {where} is grey, so it cannot be chosen now.")
            if judge:
                judge(hit)                                  # each one on the way too: opening it is a press
            if step < len(path) - 1 and not _has_more(hit):
                raise ToolError(f"'{name}' in {where} opens no more entries, so nothing was pressed. It is a command of its own: use click_element for it.")
            if step == len(path) - 1:
                if _has_more(hit):
                    raise ToolError(f"'{name}' is not a command, it opens more entries: {names(_open(ctx, hwnd, hit, opened))}. Give the full way, like 'Tools > Count words'.")
                menus = [h for h in windows.family(hwnd) if h != windows.root_of(hwnd)]
                ctx.check_stop()
                slow = _start(hit, hwnd)
                opened.clear()
                gone = menus and wait_for(ctx, lambda: not any(windows.is_open(h) and h in windows.visible() for h in menus), 1.0, after=True)
                return "The menu took it and closed." if gone and not slow else "", hit.name, slow
            _open(ctx, hwnd, hit, opened)
    except (uia.Gone, NoCommand):
        raise ToolError("The menu changed or cannot be used directly, so nothing was chosen. Click it with click_element or look at a screenshot.") from None
    finally:
        _close(opened, hwnd)                                # leave no open menu behind when it did not work
    raise ToolError("Nothing was chosen.")


def _only(opened: list) -> str:
    """Some entries do work of their own when they are clicked to open their menu. KIRO cannot see that, so it says what it clicked."""
    clicked = [n.name for n in opened if uia.pattern(n, "expand") is None]
    return f" (only {' and '.join(map(repr, clicked))} was clicked, to open the menu)" if clicked else ""


def _close(opened: list, hwnd: int):
    for n in reversed(opened):
        p = uia.pattern(n, "expand")
        if p is not None:
            try:
                send(p.Collapse)
            except (NoCommand, ToolError):
                pass
        elif n is opened[0]:
            try:
                for _ in range(len(opened)):                # Esc for each open level. A second click could do the work of the button a second time
                    if not any(c.size[0] > 0 for c in _below(hwnd, uia.refresh(n), [])):
                        break
                    for h in windows.family(hwnd):
                        if h != windows.root_of(hwnd):
                            old_controls.key(h, 0x1B)
                            break
                    time.sleep(0.1)
            except uia.Gone:
                pass


def own_menu(ctx: ToolContext, hwnd: int, path: list[str], first: int = -1) -> str:
    """Goes through an open menu of Windows' own kind with keys that go only to this program. first: the place in the menu bar that has to
    be opened for path[0]; without it, a right-click menu is open. Some programs (Tk) draw the entries themselves, then KIRO reads their
    names in the picture. Enter is only pressed when exactly the right entry is marked."""
    menu = 0
    if first >= 0:
        old_controls.open_bar(hwnd, first)
        menu = old_controls.bar_menu(hwnd, first)
    try:
        for step in range(1 if first >= 0 else 0, len(path)):
            name, where = path[step], f"the menu '{path[step - 1]}'" if step else "the menu"
            popup = wait_for(ctx, lambda menu=menu: next((p for p in old_controls.open_menus(hwnd) if p[1] == menu), None) if menu else old_controls.first_menu(hwnd), 2.0)
            if not popup:
                raise ToolError(f"T{where[1:]} did not open, so nothing was chosen.")
            time.sleep(0.15)
            window, menu = popup
            names_, read = old_controls.names_in(window, menu)
            want = ui_tree.plain_name(name)
            hits = [i for i, t in enumerate(names_) if t and ui_tree.plain_name(t) == want]
            if len(hits) != 1:
                how = f"There is no '{name}' in {where}" if not hits else f"{len(hits)} entries in {where} are called '{name}'"
                raise ToolError(f"{how}, so nothing was chosen. It has{' (read from a picture)' if read else ''}: {_some(names_) or 'nothing readable'}.")
            if old_controls.state_of(menu, hits[0]) & 3:
                raise ToolError(f"'{name}' in {where} is grey, so it cannot be chosen now.")
            if not old_controls.mark(ctx, window, menu, hits[0]):
                raise ToolError(f"'{name}' could not be marked in {where}, so nothing was chosen. Use a screenshot and mouse_click.")
            more = old_controls.inside(menu, hits[0]) & 0xFFFFFFFF
            if step == len(path) - 1:
                if more:
                    raise ToolError(f"'{name}' is not a command, it opens more entries. Give the full way.")
                ctx.check_stop()
                old_controls.key(window, 0x0D)
                if not wait_for(ctx, lambda: not any(p[0] == window for p in old_controls.open_menus(hwnd)), 2.0, after=True):
                    raise NotSure(f"'{name}' was marked and Enter was pressed, but the menu is still open. Look at the window.")
                return "The menu took it and closed."
            if not more:
                raise ToolError(f"'{name}' does not open more entries.")
            old_controls.key(window, 0x27)
            menu = more
    finally:
        for _ in range(8):                                  # leave no open menu behind
            if not old_controls.in_menu(hwnd):
                break
            front = old_controls.open_menus(hwnd)
            old_controls.key(front[0][0] if front else old_controls.menu_owner(hwnd), 0x1B)
            time.sleep(0.08)
    return ""


def old_menu(ctx: ToolContext, hwnd: int, path: list[str]) -> tuple[str, str] | None:
    """Windows' own kind of menu: its entries can be started without opening it. None when the window has none."""
    level = old_controls.menu_of(hwnd)
    if not level:
        return None
    top = level
    for step, name in enumerate(path):
        where = f"the menu '{path[step - 1]}'" if step else "the menu"
        hits = [e for e in level if ui_tree.plain_name(e.name) == ui_tree.plain_name(name)]
        if len(hits) > 1:
            raise ToolError(f"{len(hits)} entries in {where} are called '{name}', so nothing was chosen.")
        if not hits:
            if step == 0:
                return None                                 # an open right-click menu, perhaps
            if any(not e.name for e in level):
                return own_menu(ctx, hwnd, path, next(i for i, e in enumerate(top) if ui_tree.plain_name(e.name) == ui_tree.plain_name(path[0]))), path[-1]
            raise ToolError(f"There is no '{name}' in {where}, so nothing was chosen. It has: {', '.join(e.short() for e in level)}.")
        entry = hits[0]
        if entry.grey:
            raise ToolError(f"'{name}' in {where} is grey, so it cannot be chosen now.")
        level = entry.inside
    if entry.inside:
        raise ToolError(f"'{path[-1]}' is not a command, it opens more entries: {', '.join(e.short() for e in entry.inside)}. Give the full way, like 'Tools > Count words'.")
    awake(hwnd, entry.name)
    ctx.check_stop()
    old_controls.start_entry(hwnd, entry)
    return "", entry.name


def _start(entry: uia.Node, hwnd: int) -> str:
    awake(uia.window_of(entry), entry.name)
    if post(entry, hwnd):
        return ""
    for name, command in (("invoke", "Invoke"), ("toggle", "Toggle"), ("select", "Select")):
        p = uia.pattern(entry, name)
        if p is not None:
            return send(getattr(p, command))
    raise NoCommand("this entry has no command")


def _menus(t: uia.Node) -> list[list[uia.Node]]:
    """The entries on the top level of each menu, tool bar and open pop-up menu in a window."""
    out = []
    for n in t.walk():
        if n.kind == "TitleBar" or n.kind == "MenuBar" and n.name.lower() == "system":
            continue
        if n.kind in ("MenuBar", "Menu", "ToolBar") or n is t and n.kind == "MenuItem":
            above = n.parent
            while above is not None and above.kind not in ("MenuItem", "SplitButton", "MenuBar", "TitleBar"):
                above = above.parent
            if above is None:
                out.append([x for c in n.children for x in _first(c, {"MenuItem", "SplitButton", "CheckBox"} | ({"Button"} if n.kind == "ToolBar" else set()))
                            if x.size[0] > 0])
    return out


def _has_more(n: uia.Node) -> bool:
    return n.can_expand and n.expand in (0, 1, 2) or any(c.kind == "MenuItem" for c in uia.children(n))


def _open(ctx: ToolContext, hwnd: int, n: uia.Node, opened: list) -> list[uia.Node]:
    opened.append(n)
    now = [c for c in _below(hwnd, n, opened) if c.size[0] > 0 and not c.offscreen]
    if not now:
        if windows.cls_of(windows.root_of(hwnd)).startswith("HwndWrapper"):         # WPF: its menus only open when their window is in front
            windows.bring_to_front(windows.root_of(hwnd), 1.0)
        p = uia.pattern(n, "expand")
        if post(n, hwnd, arrow=n.kind in ("Button", "SplitButton")):
            pass
        elif p is not None and n.expand != 1:
            send(p.Expand)
        else:
            p = uia.pattern(n, "invoke")
            if p is None:
                raise NoCommand("this menu cannot be opened directly")
            send(p.Invoke)
    def entries():
        return [c for c in _below(hwnd, n, opened) if c.size[0] > 0]
    return wait_for(ctx, entries) or []                                             # never a second press: a slow menu would open and close, or open twice


def _below(hwnd: int, n: uia.Node, opened: list) -> list[uia.Node]:
    """The entries of an opened menu: inside the entry, or in a pop-up window of this program."""
    out = entries_of(n, {"MenuItem", "CheckBox", "RadioButton"})
    if not out:
        for h in windows.family(hwnd):
            if h == windows.root_of(hwnd):
                continue
            try:
                t = uia.tree(h)
            except uia.Gone:
                continue
            if t.kind in ("Menu", "Pane", "Window", "Custom", "MenuItem") and not any(c.kind == "TitleBar" for c in t.children):
                got = [x for c in t.children for x in _first(c, {"MenuItem"})] or (uia.older_children(h) if t.kind == "Menu" else [])
                if got and not any(x.same(o) for x in got for o in opened):
                    return got
    return out


OTHER_TEXT = " This field also takes text that is not in its list: when the user gave these exact words, put them in with fill_field."


def list_entry(ctx: ToolContext, node: uia.Node, path: list[str], also: bool, judge=None) -> tuple[str, str, bool | None]:
    """Chooses an entry of a list, a drop-down, a tree, a row of tabs. Returns (answer of the command, entry, is it chosen now?). None = Windows
    does not say it."""
    where = f"'{node.name}'" if node.name else "this list"
    kinds = {"ComboBox": {"ListItem"}, "Tree": {"TreeItem", "CheckBox"}, "TreeItem": {"TreeItem", "CheckBox"}, "Tab": {"TabItem"}, "List": {"ListItem", "CheckBox", "RadioButton", "DataItem"},
             "Table": {"DataItem", "Custom"}, "DataGrid": {"DataItem"}, "Menu": {"MenuItem"}, "Group": {"RadioButton"}, "SplitButton": {"MenuItem"},
             "MenuItem": {"MenuItem"}}.get(node.kind, {"ListItem", "TabItem", "TreeItem", "RadioButton", "MenuItem"})
    drop = node.kind == "ComboBox"
    if len(path) == 1 and node.hwnd:
        chosen = _older_list(ctx, node, path[0], also, where)
        if chosen:
            return "", chosen[0], chosen[1]
    was_open = drop and any(c.kind == "ListItem" and visible_now(c) for c in uia.children(node))
    hit, seen = None, []
    for step, name in enumerate(path):
        parent_, last = hit or node, step == len(path) - 1

        def look(parent_=parent_, name=name, by_title=False):
            seen[:] = _entries(parent_, kinds, drop)
            return named(seen, name, where, by_title)
        found = look()
        if found is None and drop and not was_open:
            open_list(node)                                 # some lists are only filled when they are opened
            was_open = True
        inside_tree = node.kind == "TreeItem" or node.kind == "Tree" and step > 0
        if found is None and inside_tree and parent_.can_expand and parent_.expand != 1:
            send(uia.pattern(parent_, "expand").Expand)
        if found is None:
            found = by_property(parent_, name, where) or wait_for(ctx, lambda: look() or look(by_title=True), APPEAR if drop or inside_tree else 1.0)
            if found is None or named([found], name, where) is None:            # only its first line: the whole list has to be seen first
                first = found
                found = scroll_to(ctx, parent_, kinds, name, where)
                if found is None and any(len(lines_of(e)) > 1 for e in seen):
                    found = scroll_to(ctx, parent_, kinds, name, where, True) or first and look(by_title=True)
        if found is None:
            have = _entries(parent_, kinds, drop)
            said_in = [e for e in have if ui_tree.plain_name(name) in lines_of(e)]
            if drop:
                close_list(node)
            raise ToolError(f"There is no '{name}' in {where}, so nothing was chosen. It has: {names(have) or 'nothing that Windows knows'}." +
                            (f" '{name}' is only a line further down in: {names(said_in) or 'a private entry'}. Give the whole name when that one is meant." if said_in else "") +
                            (OTHER_TEXT if drop and _types_too(node) else " Give the full way when it is inside one of these." if any(map(_opens_more, have)) else ""))
        elif last:
            by_property(parent_, name, where)               # a second one of the same name can be further down
        hit = found if last else uia.refresh(found)
        if not last and hit.can_expand and hit.expand != 1:
            send(uia.pattern(hit, "expand").Expand)
    hit = into_view(hit)
    if not hit.enabled:
        raise ToolError(f"'{path[-1]}' is grey, so it cannot be chosen now.")
    if drop:
        ctx.state["other_entries"] = [e.name or inner_text(e) for e in seen if not e.same(hit)]
    if judge:
        judge(hit)
    ctx.check_stop()
    p = uia.pattern(hit, "select")
    if hit.drawn and len(path) == 1 and is_older(node) is not None:     # the older kinds do not tell their program about a direct command
        answer = _choose_drawn(ctx, node, hit, kinds, drop, also)
    elif p is None and drop:
        p = uia.pattern(hit, "invoke")
        answer = send(p.Invoke) if p is not None else _no_command()
    elif p is None and hit.can_invoke:
        answer = send(uia.pattern(hit, "invoke").Invoke)
    elif p is None:
        _no_command()
    else:
        answer = send(p.AddToSelection if also else p.Select)
    if drop:
        close_list(node)
    elif node.kind == "TreeItem":                           # not before: with the keyboard on it, 'node' itself would be chosen
        focus(hit)
    ctx.state["chosen_entry"] = hit
    return answer, path[-1] if hit.kind in targets.ROWS else hit.name or inner_text(hit), None if drop or p is None else _stays_chosen(ctx, hit)


def _stays_chosen(ctx: ToolContext, hit: uia.Node) -> bool | None:
    """A program can put the old choice back. None = the entry is not there any more, or Windows does not say it."""
    def chosen():
        try:
            return uia.refresh(hit).selected
        except uia.Gone:
            return None
    wait_for(ctx, chosen, 0.8, after=True)
    time.sleep(0.2)
    return chosen()


def _older_list(ctx: ToolContext, node: uia.Node, name: str, also: bool, where: str) -> tuple[str, bool | None] | None:
    """Lists and drop-downs of Windows' older kinds do not tell their program about a choice made with a direct command, so they
    are asked and set with Windows' messages. Returns (entry, is it chosen now?). None = this is another kind of list."""
    drop = is_older(node)
    if drop is None:
        return None
    texts, want, opened = old_controls.entries(node.hwnd, drop), ui_tree.plain_name(name), False
    if texts is None:
        return None
    hits = [i for i, t in enumerate(texts) if ui_tree.plain_name(t) == want]
    if not hits and shown.by_the_program(texts):
        return None                                         # their names are read in the picture
    if not hits and drop:                                   # some lists are only filled when they are opened
        opened = True
        old_controls.ask(node.hwnd, 0x14F, 1)               # CB_SHOWDROPDOWN
        wait_for(ctx, lambda: any(ui_tree.plain_name(t) == want for t in old_controls.entries(node.hwnd, drop) or []), 2.0)
        texts = old_controls.entries(node.hwnd, drop) or []
        hits = [i for i, t in enumerate(texts) if ui_tree.plain_name(t) == want]
    try:
        if len(hits) > 1:
            raise ToolError(f"{len(hits)} entries in {where} are called '{name}', so nothing was chosen. Open it, read it and use the number of the right one.")
        if not hits:
            raise ToolError(f"There is no '{name}' in {where}, so nothing was chosen. It has: {_some(texts) or 'no entries'}." +
                            (OTHER_TEXT if drop and _types_too(node) else ""))
        ctx.check_stop()
        chosen = (old_controls.choose_in_drop_down(node.hwnd, hits[0]) if drop else old_controls.choose_in_list(node.hwnd, hits[0], also))
        time.sleep(0 if drop else 0.2)
        return (texts[hits[0]], None if drop else old_controls.is_chosen(node.hwnd, hits[0])) if chosen else None
    finally:
        if opened:
            old_controls.ask(node.hwnd, 0x14F, 0)


def _choose_drawn(ctx: ToolContext, node: uia.Node, hit: uia.Node, kinds, drop: bool, also: bool) -> str:
    """By its place in the list, because its name only exists in the picture."""
    place, there = next(((i, e) for i, e in enumerate(_entries(node, kinds, drop)) if e.same(hit)), (None, None))
    count = old_controls.ask(node.hwnd, 0x146 if drop else 0x18B)
    ctx.check_stop()                                        # reading the picture took a moment
    if place is None or not count or place >= count or not shown.same_text(there.name, hit.name):
        raise ToolError("The list changed while KIRO looked at it, so nothing was chosen. Read the window again.")
    if drop:
        old_controls.ask(node.hwnd, 0x14F, 0)               # CB_SHOWDROPDOWN: closed first, or the old choice comes back when it closes
    if not (old_controls.choose_in_drop_down(node.hwnd, place) if drop else old_controls.choose_in_list(node.hwnd, place, also)):
        raise NotSure("The program did not answer clearly when the entry was chosen. Look at the window.")
    return ""


def _types_too(node: uia.Node) -> bool:
    node.children = node.children or uia.children(node)
    return ui_tree.takes_text(node)


def is_older(node: uia.Node) -> bool | None:
    """True = an older drop-down, False = an older list, None = neither."""
    cls = node.cls.upper()
    if not node.hwnd:
        return None
    if "COMBOBOX" in cls and "EX" not in cls:
        return True
    return False if "LISTBOX" in cls else None


def _some(texts: list[str], most: int = 40) -> str:
    seen = [t for t in dict.fromkeys(texts) if t]
    return ", ".join(f"'{ui_tree.may_be_said(t, 'entry')}'" for t in seen[:most]) + (f" and {len(seen) - most} more" if len(seen) > most else "")


def _no_command():
    raise NoCommand("this entry has no command")


def _entries(node: uia.Node, kinds, drop: bool) -> list[uia.Node]:
    out = entries_of(node, kinds)
    if not out and drop:                                    # an open list can be a window of its own
        win = uia.window_of(node)
        for h in windows.family(win):
            if h != windows.root_of(win):
                try:
                    out += [x for x in _first(uia.tree(h), kinds)]
                except uia.Gone:
                    pass
    shown.give_names(out)
    if drop and any(e.drawn for e in out):
        shown.name_the_chosen(out, node)
    return out


def by_property(node: uia.Node, name: str, where: str = "this list") -> uia.Node | None:
    """Long lists that only hold what you see can look up an entry by its name, also a second one of the same name."""
    p = uia.pattern(node, "container")
    if p is None:
        return None
    try:
        el = p.FindItemByProperty(None, 30005, name)
        second = p.FindItemByProperty(el, 30005, name) if el else None
        hit = into_view(uia.refresh(el)) if el and not second else None
    except Exception:
        return None
    if second:
        raise ToolError(f"There is more than one '{name}' in {where}, so nothing was chosen. Scroll to the right one, read the window and use its number.")
    return hit if hit is not None and ui_tree.plain_name(hit.name) == ui_tree.plain_name(name) else None


def scroll_to(ctx: ToolContext, node: uia.Node, kinds, name: str, where: str, by_title: bool = False) -> uia.Node | None:
    """Page by page to the end, because there can be a second one of the same name. Then back to the place where it was."""
    p = uia.pattern(node, "scroll")
    if p is None:
        return None
    try:
        if not p.CurrentVerticallyScrollable:
            return None
        p.SetScrollPercent(-1, 0)
        last, places = -1.0, []
        for _ in range(400):
            if ctx.stop.is_set():
                raise Cancelled("Stopped by the user. Nothing was chosen.")
            time.sleep(0.04)
            at, hit = p.CurrentVerticalScrollPercent, named(_entries(node, kinds, False), name, where, by_title)
            if hit is not None:
                view, height = p.CurrentVerticalViewSize or 100, node.size[1] or 1
                whole = height * 100 / view                 # how far down it is in the whole list, so that the same one on two pages counts once
                down = at / 100 * max(0, whole - height) + hit.rect[1] - node.rect[1]
                if not any(abs(down - d) < max(8, hit.size[1] * 0.7) for d, _ in places):
                    places.append((down, at))
                if len(places) > 1:
                    raise ToolError(f"There is more than one '{name}' in {where}, so nothing was chosen. Scroll to the right one, read the window and use its number.")
            if at == last or at >= 100:
                break
            last = at
            p.Scroll(2, 3)                                  # a big step down
        else:
            raise ToolError(f"{where[0].upper() + where[1:]} is too long to look through, so nothing was chosen. Use the search of the program, or scroll and use the number of the entry.")
        if not places:
            return None
        p.SetScrollPercent(-1, places[0][1])
        time.sleep(0.1)
        return named(_entries(node, kinds, False), name, where, by_title)
    except ToolError:
        raise
    except Exception:
        return None


def date_field(node: uia.Node) -> uia.Node | None:
    """The date field that this is, or that this text field is a part of. A newer program only takes over a date that is given to the whole field."""
    if node.kind == "Date" or node.cls == "DatePicker" and node.can_value:
        return node
    above = uia.parent(node) if node.kind == "Edit" else None
    return above if above is not None and above.cls == "DatePicker" and above.can_value else None


def day_for(node: uia.Node, text: str):
    """The date for a date field, None for other fields."""
    if date_field(node) is None:
        return None
    day = old_controls.date_of(text)
    if day is None:
        raise ToolError(f"'{node.name or node.near}' takes a date like 2026-12-24, not '{text}'.")
    return day


def same_day(shown: str, day) -> bool:
    """The PC's region decides whether it shows 31-03-2027 or 3/31/2027."""
    return sorted(int(x) for x in re.findall(r"\d+", shown)[:3]) == sorted((day.year, day.month, day.day))


def fill(node: uia.Node, text: str, ctx: ToolContext | None = None) -> str:
    """Put a text into a field. Raises NoCommand when only the keyboard can do it."""
    day = day_for(node, text)
    if day is not None:
        focus(node, ctx)
        if node.kind == "Date":
            return "" if old_controls.set_date(node.hwnd, day) else "slow"
        p = uia.pattern(date_field(node), "value")
        return send(lambda: p.SetValue(day.isoformat()))
    if node.hwnd and "trackbar" in node.cls.lower():
        number = _number(node, text)
        focus(node, ctx)
        old_controls.set_slider(node.hwnd, round(number))
        return ""
    if node.kind == "ComboBox" or node.kind == "Spinner" and not node.can_range:
        inner = next((c for c in uia.children(node) if c.kind == "Edit"), None)
        if inner is not None:
            answer = fill(inner, text, ctx)
            if node.kind == "ComboBox" and is_older(node):      # Windows only tells the program about letters from the keyboard
                old_controls.text_changed(node.hwnd)
            return answer
    focus(node, ctx)
    if node.can_range and node.kind in ("Slider", "Spinner"):
        number = _number(node, text)
        p = uia.pattern(node, "range")
        return send(lambda: p.SetValue(number))
    p = uia.pattern(node, "value")
    if p is None:
        raise NoCommand("no command")
    try:
        if p.CurrentIsReadOnly:
            raise ToolError(f"'{node.name}' is read only, so nothing was changed.")
    except ToolError:
        raise
    except Exception:
        pass
    return send(lambda: p.SetValue(text))


def _number(node: uia.Node, text: str) -> float:
    try:
        number = float(str(text).replace(",", ".").strip(" %"))
    except ValueError:
        raise ToolError(f"'{node.name}' takes a number, not '{text}'.") from None
    if not node.lowest <= number <= node.highest:
        raise ToolError(f"'{node.name}' only takes {node.lowest:g} to {node.highest:g}, so nothing was changed.")
    return number


def cell_entry(cell: uia.Node, text: str) -> str:
    """The entry of a drop-down inside a table. A table of Windows Forms takes every text, and only complains later with an error message. So the
    cell is opened for a moment to see which entries it has. Any other cell takes the text as it is."""
    if not windows.cls_of(uia.window_of(cell)).startswith("WindowsForms10"):
        return text
    if not ui_tree.can_change(cell):                        # a button or a link in a cell: opening it would press it
        raise ToolError("This cell is nothing to write in, so nothing was changed.")
    import win32gui
    table, found = uia.window_of(cell), []

    def drop_downs() -> list[int]:
        inside = []
        win32gui.EnumChildWindows(table, lambda h, _: inside.append(h) or True, None)
        return [h for h in inside if "COMBOBOX" in windows.cls_of(h).upper() and win32gui.IsWindowVisible(h)]
    for _ in range(2):                                      # the first time can also end what was open before
        send(uia.pattern(cell, "invoke").Invoke)
        time.sleep(0.15)
        if found := drop_downs():
            break
    if not found:
        return text
    every = old_controls.entries(found[0], True) or []
    want = ui_tree.plain_name(text)
    hits = [e for e in every if ui_tree.plain_name(e) == want]
    send(uia.pattern(cell, "invoke").Invoke)                # closes it again, as it was
    if every and len(hits) != 1:
        raise ToolError(f"There is no '{text}' in this cell, so nothing was chosen. It has: {', '.join(repr(clip(e, 60)) for e in every[:40])}.")
    return hits[0] if hits else text


def current(node: uia.Node, picture: bool = False) -> str:
    """What is in the field now. picture: also when only the picture shows it, so a letter can be wrong. Good enough to compare, never to write."""
    return _now(node, picture)[0]


def _now(node: uia.Node, picture: bool) -> tuple[str, bool]:
    """(what is in the field, was it read in the picture?)"""
    try:
        now = uia.refresh(node)
    except uia.Gone:
        return "", False
    if now.kind == "Date":
        return old_controls.get_date(now.hwnd) or now.value, False
    whole = date_field(now)
    if whole is not None:
        return whole.value.split(" ")[0], False
    now.children = uia.children(now) if now.kind in ("ComboBox", "Spinner") else []
    now.near = node.near
    if picture:
        shown.give_names([now])
    return ui_tree.value_of(now, picture), now.drawn


def told(node: uia.Node) -> str:
    """The value as the program says it, also when that is only a technical name."""
    try:
        return uia.refresh(node).value.strip()
    except uia.Gone:
        return ""


def shows(node: uia.Node, entry: str, asked: str, others: list[str] = ()) -> bool:
    """Does the drop-down show the entry that was chosen? entry: its whole text, asked: the words that it was chosen by, others: the other entries."""
    have, drawn = _now(node, True)
    have, plain = ui_tree.plain_name(have), ui_tree.plain_name
    if not have:
        return not entry
    if have in (plain(entry), plain(ui_tree.may_be_said(entry)), plain(ui_tree.may_be_said(entry, "entry"))):
        return True
    others = [plain(o) for o in others]
    if have == plain(asked):                                # a closed drop-down often shows only the first line of its entry
        return not any(o == have or o.startswith(have + " ") for o in others)

    def near(text: str) -> float:
        return difflib.SequenceMatcher(None, have, text, False).ratio()
    return drawn and shown.alike(have, plain(entry)) and all(near(o) < near(plain(entry)) for o in others)      # a letter can be wrong in a picture


def is_on(node: uia.Node) -> bool | None:
    """Is this option or box on now? None = it is not there any more."""
    try:
        now = uia.refresh(node)
    except uia.Gone:
        return None
    return now.selected or now.toggle == 1


def choose_option(node: uia.Node, main: int = 0) -> str:
    """One press on an option. An option of Windows Forms counts it as a press when the keyboard comes to it, and the click behind it as a
    second one. So there KIRO only gives it the keyboard, and a click follows when it had the keyboard already."""
    if is_on(node):
        return ""
    p = uia.pattern(node, "select")
    if node.hwnd and node.cls.startswith("WindowsForms10") and not old_controls.has_keyboard(node.hwnd):
        sent = []
        answer = send(lambda: sent.append(old_controls.give_keyboard(node.hwnd)), 1.0)
        if answer or sent != [False]:                       # it counted as the press, also when the keyboard is somewhere else already
            return answer
    if main and post(node, main):
        return ""
    if p is not None:
        return send(p.Select)
    raise NoCommand("no command")


def set_state(ctx: ToolContext, node: uia.Node, on: bool, main: int = 0) -> bool:
    """Was it changed? Every change is read back. When that does not show the wanted state, it is not certain, and KIRO never presses again
    by itself: a box that asks a server first would get the question twice."""
    now, word = uia.refresh(node), "ticked" if on else "not ticked"

    def wait(what) -> bool:
        end = time.monotonic() + 3
        while not what():
            if time.monotonic() > end or ctx.stop.is_set():
                return False
            time.sleep(0.05)
        return True
    unsure = NotSure(f"'{now.name}' was pressed once, but it does not show '{word}'. Some programs need longer. Look at the window, and do not simply repeat it.")
    if now.kind == "RadioButton":
        if now.selected or now.toggle == 1:
            if on:
                return False
            raise ToolError("An option cannot be switched off. Choose another option of the group instead.")
        if not on:
            return False
        choose_option(now, main)
        if not wait(lambda: is_on(now)):
            raise unsure
        return True
    p = uia.pattern(now, "toggle")
    if p is None:
        raise NoCommand("no command")
    want, start = 1 if on else 0, p.CurrentToggleState
    if start == want:
        return False
    tree = uia.window_of(now) if not now.hwnd else 0
    older_tree = bool(tree) and "TREEVIEW" in windows.cls_of(tree).upper()
    if older_tree:                                          # older trees do not listen to the direct command
        send(uia.pattern(now, "select").Select)

    def press_once():
        if older_tree:
            old_controls.space(tree)
        elif not (main and post(now, main)):
            send(p.Toggle)

    def state() -> int:
        try:
            return p.CurrentToggleState
        except Exception:
            return -1
    focus(now, ctx)
    if state() == start:
        press_once()
    if not wait(lambda: state() == want):
        if state() == 2:
            raise NotSure(f"'{now.name}' was pressed once and shows 'partly ticked' now. Either the program is still working on it, or the box has three states. Look again in "
                          "a moment. When it stays like this, use set_box again.")
        raise unsure
    return True
