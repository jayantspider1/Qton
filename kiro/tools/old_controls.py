"""Controls of Windows' older kinds that tell UI Automation too little or something wrong: sliders, date fields, and buttons whose
name for screen readers is not what is written on them. They are asked with Windows' own messages."""
import ctypes
import datetime
import time
from ctypes import wintypes

TRACK_POS, TRACK_MIN, TRACK_MAX, TRACK_SET = 0x400, 0x401, 0x402, 0x405


def ask(hwnd: int, message: int, w: int = 0, l: int = 0, ms: int = 300) -> int | None:
    """One message with a time limit. None = no answer."""
    out = ctypes.c_size_t()
    ok = ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(hwnd), message, ctypes.c_size_t(w), ctypes.c_ssize_t(l), 2, ms, ctypes.byref(out))
    return ctypes.c_int(out.value & 0xFFFFFFFF).value if ok else None


def text(hwnd: int, ms: int = 300) -> str:
    buf, out = ctypes.create_unicode_buffer(500), ctypes.c_size_t()
    ok = ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(hwnd), 0xD, 500, buf, 2, ms, ctypes.byref(out))
    return buf.value if ok else ""


def look(n):
    """Correct what Windows said about this element."""
    cls = n.cls.lower()
    if "trackbar" in cls:
        at, low, high = ask(n.hwnd, TRACK_POS), ask(n.hwnd, TRACK_MIN), ask(n.hwnd, TRACK_MAX)
        if None not in (at, low, high):
            n.number, n.lowest, n.highest, n.value = at, low, high, f"{at}"
    elif "sysdatetimepick" in cls:
        n.kind, n.value, n.focusable = "Date", text(n.hwnd), True
    elif n.kind in ("Button", "CheckBox", "RadioButton"):
        said = " ".join(text(n.hwnd, 100).replace("&", "").split())
        if said and said.casefold() != n.name.casefold():
            n.written = said[:200]


def set_slider(hwnd: int, number: int):
    """Move it, and tell the program, as it happens when you move it with the mouse."""
    import win32gui
    ask(hwnd, TRACK_SET, 1, int(number))
    upright = win32gui.GetWindowLong(hwnd, -16) & 2
    for code in (5 | (int(number) & 0xFFFF) << 16, 8):                  # moved, end
        win32gui.PostMessage(win32gui.GetParent(hwnd), 0x115 if upright else 0x114, code, hwnd)


def date_of(text_: str) -> datetime.date | None:
    t = str(text_).strip()
    for pattern in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%B %d %Y"):
        try:
            return datetime.datetime.strptime(t, pattern).date()
        except ValueError:
            pass
    return None


def set_date(hwnd: int, day: datetime.date) -> bool:
    """A date field: the new value has to be written into the memory of the other program, Windows has no simpler way."""
    import win32gui
    from pywinauto.controls.common_controls import DateTimePickerWrapper
    box = DateTimePickerWrapper(hwnd)
    now = box.get_time()
    box.set_time(year=day.year, month=day.month, day_of_week=(day.weekday() + 1) % 7, day=day.day, hour=now.wHour, minute=now.wMinute, second=now.wSecond, milliseconds=0)
    # The program does not hear about this. One step up and one step down with the keyboard brings the same day back, and it hears both.
    want = f"{day:%Y-%m-%d}"
    have_keyboard(hwnd)
    for first, second in ((0x26, 0x28), (0x28, 0x26)):                  # up and down, then the other way round
        for key in (first, second):
            win32gui.PostMessage(hwnd, 0x100, key, 1)
            win32gui.PostMessage(hwnd, 0x101, key, 0xC0000001 - (1 << 32))
        time.sleep(0.15)
        if get_date(hwnd) == want:
            return True
        box.set_time(year=day.year, month=day.month, day_of_week=(day.weekday() + 1) % 7, day=day.day, hour=now.wHour, minute=now.wMinute, second=now.wSecond, milliseconds=0)
    return False


def get_date(hwnd: int) -> str:
    from pywinauto.controls.common_controls import DateTimePickerWrapper
    try:
        t = DateTimePickerWrapper(hwnd).get_time()
        return f"{t.wYear:04}-{t.wMonth:02}-{t.wDay:02}"
    except Exception:
        return ""


# ---------- drop-downs and lists: choose, and tell the program ----------
def choose_at(hwnd: int, x: int, y: int, name: str, drawn: bool = False) -> bool:
    """The entry of a list at this spot of the screen, if it really has this name. drawn: the name is only in the picture, and the place was read
    again right before this."""
    import win32gui
    texts, want = entries(hwnd, False), " ".join(name.split())
    if texts is None or not drawn and want not in texts:
        return False
    i = -1 if drawn else texts.index(want)
    if drawn or texts.count(want) > 1:
        size = _own_size(hwnd)
        cx, cy = (round(v * size) for v in win32gui.ScreenToClient(hwnd, (x, y)))
        i = ask(hwnd, 0x1A9, 0, (cy & 0xFFFF) << 16 | cx & 0xFFFF)  # LB_ITEMFROMPOINT
        if i is None or not 0 <= i < len(texts) or texts[i] != want and not drawn:
            return False
    return choose_in_list(hwnd, i, False)


def _own_size(hwnd: int) -> float:
    """A program that knows nothing of scaling counts in its own, smaller points: at 150% its 20 are 30 on the screen."""
    user, dpi = ctypes.windll.user32, ctypes.c_uint(96)
    screen = user.MonitorFromWindow(wintypes.HWND(hwnd), 2)
    if ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(screen), 0, ctypes.byref(dpi), ctypes.byref(ctypes.c_uint())):
        return 1.0
    return (user.GetDpiForWindow(wintypes.HWND(hwnd)) or dpi.value) / (dpi.value or 96)


def _tell(hwnd: int, code: int):
    """The program hears about a choice only through this message. Without it the field shows the new entry, but the program does not know."""
    import win32gui
    number = win32gui.GetDlgCtrlID(hwnd) & 0xFFFF
    win32gui.PostMessage(win32gui.GetParent(hwnd), 0x111, code << 16 | number, hwnd)


def entries(hwnd: int, drop: bool, most: int = 2000) -> list[str] | None:
    """All entries of a drop-down or a list, without opening it. None when the program draws them itself and keeps the texts."""
    import win32gui
    style = win32gui.GetWindowLong(hwnd, -16)
    drawn, has_text = (0x30, 0x200) if drop else (0x30, 0x40)       # CBS_OWNERDRAW..., CBS_HASSTRINGS / LBS_...
    if style & drawn and not style & has_text:
        return None
    count, length, read = (0x146, 0x149, 0x148) if drop else (0x18B, 0x18A, 0x189)
    n, out = ask(hwnd, count), []
    if n is None or n < 0:
        return None
    for i in range(min(n, most)):
        size = ask(hwnd, length, i)
        if size is None or not 0 <= size <= 4000:
            return None
        buf, got = ctypes.create_unicode_buffer(size + 2), ctypes.c_size_t()
        if not ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(hwnd), read, ctypes.c_size_t(i), buf, 2, 300, ctypes.byref(got)):
            return None
        out.append(" ".join(buf.value.split()))
    return out


class _DropDown(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("item", wintypes.RECT), ("button", wintypes.RECT), ("state", wintypes.DWORD), ("combo", wintypes.HWND), ("field", wintypes.HWND), ("list", wintypes.HWND)]


def list_of(hwnd: int) -> int:
    """The window with the list of this drop-down. 0 = Windows does not know one."""
    info = _DropDown(size=ctypes.sizeof(_DropDown))
    return int(info.list or 0) if ctypes.windll.user32.GetComboBoxInfo(wintypes.HWND(hwnd), ctypes.byref(info)) else 0


def choose_in_drop_down(hwnd: int, i: int) -> bool:
    if ask(hwnd, 0x14E, i) != i:                                    # CB_SETCURSEL
        return False
    _tell(hwnd, 9)                                                  # CBN_SELENDOK
    _tell(hwnd, 1)                                                  # CBN_SELCHANGE
    return True


def choose_in_list(hwnd: int, i: int, also: bool) -> bool:
    import win32gui
    several = win32gui.GetWindowLong(hwnd, -16) & (0x8 | 0x800)     # LBS_MULTIPLESEL, LBS_EXTENDEDSEL
    if several:
        if not also:
            ask(hwnd, 0x185, 0, -1)                                 # LB_SETSEL: nothing
        ask(hwnd, 0x185, 1, i)
        done = (ask(hwnd, 0x187, i) or 0) > 0
    else:
        done = ask(hwnd, 0x186, i) == i                             # LB_SETCURSEL
    if done:
        _tell(hwnd, 1)                                              # LBN_SELCHANGE
    return done


def text_changed(hwnd: int):
    """Tells the program that other words are in its drop-down now, in the same way as after typing."""
    _tell(hwnd, 6)                                                  # CBN_EDITUPDATE
    _tell(hwnd, 5)                                                  # CBN_EDITCHANGE


def is_chosen(hwnd: int, i: int) -> bool | None:
    """Of an older list: is this entry marked now?"""
    got = ask(hwnd, 0x187, i)                                       # LB_GETSEL
    return None if got is None or got < 0 else got > 0


# ---------- Windows' own menus ----------
class Entry:
    def __init__(self, name, number, grey, ticked, inside):
        self.name, self.number, self.grey, self.ticked, self.inside = name, number, grey, ticked, inside

    def short(self) -> str:
        if not self.name:
            return "(drawn by the program)" + (" (grey)" if self.grey else "")
        marks = [m for m, yes in (("grey", self.grey), ("ticked", self.ticked), ("opens more", bool(self.inside))) if yes]
        return f"'{self.name}'" + (f" ({', '.join(marks)})" if marks else "")


def has_bar(hwnd: int) -> bool:
    """Does the window have a menu bar of Windows' own kind? Also when the program draws it itself."""
    import win32gui
    try:
        return bool(win32gui.GetMenu(hwnd))
    except Exception:
        return False


def menu_of(hwnd: int) -> list[Entry]:
    """The menu bar of a window with everything in it, without opening it. Empty when the program draws its menu itself."""
    import win32gui
    user = ctypes.windll.user32
    user.GetMenu.restype = user.GetSubMenu.restype = wintypes.HMENU

    def read(menu, depth=0) -> list[Entry]:
        out = []
        for i in range(max(0, min(user.GetMenuItemCount(wintypes.HMENU(menu)), 200))):
            buf = ctypes.create_unicode_buffer(300)
            user.GetMenuStringW(wintypes.HMENU(menu), i, buf, 300, 0x400)
            name = buf.value.split("\t")[0].replace("&&", "\0").replace("&", "").replace("\0", "&").strip()
            state = user.GetMenuState(wintypes.HMENU(menu), i, 0x400)
            if state == 0xFFFFFFFF or not name and (state & 0x800 or not state & 0x100):     # a line between entries
                continue
            sub = user.GetSubMenu(wintypes.HMENU(menu), i)
            if sub and depth < 5:
                ask(hwnd, 0x117, sub, i)                            # WM_INITMENUPOPUP: now the program decides what is grey
                state = user.GetMenuState(wintypes.HMENU(menu), i, 0x400)
            grey, ticked = bool(state & 3), bool(state & 8) if not sub else False
            out.append(Entry(name, 0 if sub else user.GetMenuItemID(wintypes.HMENU(menu), i), grey, ticked, read(sub, depth + 1) if sub and depth < 5 else []))
        return out
    try:
        menu = user.GetMenu(wintypes.HWND(hwnd)) if win32gui.IsWindow(hwnd) else 0
        return read(menu) if menu else []
    except Exception:
        return []


def start_entry(hwnd: int, entry: Entry):
    import win32gui
    win32gui.PostMessage(hwnd, 0x111, entry.number & 0xFFFF, 0)


# ---------- menus that the program draws itself ----------
def key(hwnd: int, code: int):
    """A key only for this window, not for whatever has the keyboard."""
    import win32gui
    win32gui.PostMessage(hwnd, 0x100, code, 1)


def open_bar(hwnd: int, first: int):
    import win32gui
    win32gui.PostMessage(hwnd, 0x112, 0xF100, 0)                # WM_SYSCOMMAND, SC_KEYMENU: the first entry of the menu bar is marked
    for _ in range(first):
        key(hwnd, 0x27)
    key(hwnd, 0x28)


class _ThreadInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("active", wintypes.HWND), ("focus", wintypes.HWND), ("capture", wintypes.HWND),
                ("menu_owner", wintypes.HWND), ("move_size", wintypes.HWND), ("caret", wintypes.HWND), ("caret_place", wintypes.RECT)]


def _thread_info(hwnd: int) -> _ThreadInfo:
    """What the part of the program that owns this window does at the moment: where its keyboard is, whether a menu waits."""
    info = _ThreadInfo(size=ctypes.sizeof(_ThreadInfo))
    ctypes.windll.user32.GetGUIThreadInfo(ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None), ctypes.byref(info))
    return info


def has_keyboard(hwnd: int) -> bool:
    """Inside its program, also when that program is in the background."""
    return (_thread_info(hwnd).focus or 0) == hwnd


def give_keyboard(hwnd: int) -> bool:
    """Like the tab key inside that program. Its window does not have to be in front. Called with a time limit: the program may open a dialog."""
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    mine, its = kernel.GetCurrentThreadId(), user.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)
    if not user.AttachThreadInput(mine, its, True):
        return False                                                # nothing was sent
    try:
        user.SetFocus(wintypes.HWND(hwnd))
    finally:
        user.AttachThreadInput(mine, its, False)
    return True


def have_keyboard(hwnd: int):
    """Some controls only take keys when they think that they have the keyboard, and their window may be in the background now."""
    import win32gui
    if not has_keyboard(hwnd):
        win32gui.PostMessage(hwnd, 0x7, 0, 0)


def space(hwnd: int):
    """The space bar, only for this control: ticks the entry that is chosen."""
    import win32gui
    have_keyboard(hwnd)
    for message, code, more in ((0x100, 0x20, 1), (0x102, 0x20, 1), (0x101, 0x20, 0xC0000001 - (1 << 32))):
        win32gui.PostMessage(hwnd, message, code, more)


def in_menu(hwnd: int) -> bool:
    """Does a menu of this program wait for a key? Then, and only then, Esc closes the menu and nothing else."""
    return bool(_thread_info(hwnd).flags & (4 | 8 | 16))


def menu_owner(hwnd: int) -> int:
    """The window that gets the keys while a menu is open: for a right-click menu often a list inside the window."""
    return _thread_info(hwnd).menu_owner or hwnd


def open_menus(hwnd: int) -> list[tuple[int, int]]:
    """[(window, menu)] of the open menus of this program, of Windows' own kind."""
    from . import windows
    thread, out = ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None), []
    for h in windows.visible():
        if windows.cls_of(h) == "#32768" and ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(h), None) == thread:
            menu = ask(h, 0x1E1)                                # MN_GETHMENU
            if menu:
                out.append((h, menu & 0xFFFFFFFF))
    return out


def first_menu(hwnd: int) -> tuple[int, int] | None:
    """An open right-click menu: the open menu that no other open menu leads to."""
    menus = open_menus(hwnd)
    below = {inside(m, i) & 0xFFFFFFFF for _, m in menus for i in range(count_of(m))}
    return next(((h, m) for h, m in menus if m not in below), None)


def bar_menu(hwnd: int, i: int) -> int:
    ctypes.windll.user32.GetMenu.restype = wintypes.HMENU
    return inside(ctypes.windll.user32.GetMenu(wintypes.HWND(hwnd)) or 0, i) & 0xFFFFFFFF


def count_of(menu: int) -> int:
    return max(0, ctypes.windll.user32.GetMenuItemCount(wintypes.HMENU(menu)))


def names_in(popup: int, menu: int) -> tuple[list[str], bool]:
    """(the names of all entries, were they read from a picture)"""
    out = []
    for i in range(count_of(menu)):
        buf = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetMenuStringW(wintypes.HMENU(menu), i, buf, 300, 0x400)
        out.append(buf.value.split("\t")[0].replace("&&", "\0").replace("&", "").replace("\0", "&").strip())
    if any(not n and not state_of(menu, i) & 0x800 for i, n in enumerate(out)):
        from . import pictures
        return pictures.texts_at(popup, places(popup, menu)), True
    return out, False


def places(popup: int, menu: int) -> list[tuple]:
    """The rectangle of every entry on the screen. (GetMenuItemRect answers in the scaling of the other program, so UI Automation is asked.)"""
    from . import uia
    count = count_of(menu)
    lines = {i for i in range(count) if state_of(menu, i) & 0x800 and not inside(menu, i)}
    try:
        items = [n.rect for n in uia.tree(popup).walk() if n.kind == "MenuItem"]
    except uia.Gone:
        return []
    if len(items) != count - len(lines):
        return []
    return [(0, 0, 0, 0) if i in lines else items.pop(0) for i in range(count)]


def state_of(menu: int, i: int) -> int:
    return ctypes.windll.user32.GetMenuState(wintypes.HMENU(menu), i, 0x400)


def inside(menu: int, i: int) -> int:
    ctypes.windll.user32.GetSubMenu.restype = wintypes.HMENU
    return ctypes.windll.user32.GetSubMenu(wintypes.HMENU(menu), i) or 0


def mark(ctx, popup: int, menu: int, i: int) -> bool:
    """Go down with the keyboard until exactly this entry is marked. The keys go to the window of the menu itself: the program behind it
    only hears them for a moment after the menu was opened."""
    def marked() -> int:
        return next((n for n in range(count_of(menu)) if state_of(menu, n) & 0x80), -1)        # MF_HILITE
    at = marked()
    for _ in range(count_of(menu) + 2):
        if at == i:
            return True
        if ctx:
            ctx.check_stop()
        key(popup, 0x28)
        end = time.monotonic() + 0.7
        while time.monotonic() < end:                           # a busy program needs a moment
            time.sleep(0.03)
            now = marked()
            if now not in (at, -1):
                at = now
                break
    return marked() == i
