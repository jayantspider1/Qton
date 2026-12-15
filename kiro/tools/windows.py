"""Which window will get a click or typed text. The permission engine needs to know this BEFORE it decides, and
the tools check it again right before they act (you may have switched windows while KIRO waited for your approval)."""
import ctypes
import os
import re
import threading
import time
from ctypes import wintypes

GA_ROOT = 2


_pixels = threading.local()          # which threads have asked for real positions already


def real_pixels():
    """With a scaled screen (150 %) Windows tells a program made-up positions unless it asks for the real ones. Set for every thread that
    works with windows, so it does not matter which part of KIRO came first."""
    if not getattr(_pixels, "done", False):
        user = ctypes.windll.user32
        try:
            user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))          # per monitor, version 2
        except (AttributeError, OSError):
            pass
        _pixels.done = True


def _gui():
    import win32gui
    real_pixels()
    return win32gui


def cls_of(hwnd: int) -> str:
    """Windows' name for this kind of window, '' when it is gone (menus disappear while KIRO looks)."""
    try:
        return _gui().GetClassName(hwnd)
    except Exception:
        return ""


def process_name(pid: int) -> str:
    """Program file name in lower case, '' when Windows does not tell."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenProcess(0x1000, False, pid)         # only "query limited information"
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        k32.CloseHandle(h)


def process_of(hwnd: int) -> tuple[int, str]:
    """(process id, program name) of a window."""
    import win32process
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    except Exception:
        return 0, ""
    return pid, process_name(pid)


def root_of(hwnd: int) -> int:
    return _gui().GetAncestor(hwnd, GA_ROOT) or hwnd if hwnd else 0


def owner_of(hwnd: int) -> int:
    """A dialog (Save As...) belongs to its main window. (Windows' own function for this overlooks many dialogs of newer programs.)"""
    gui = _gui()
    hwnd = root_of(hwnd)
    for _ in range(20):
        try:
            above = gui.GetWindow(hwnd, 4) if hwnd else 0               # GW_OWNER
        except Exception:
            above = 0
        if not above or not gui.IsWindowVisible(above) or not _has_size(above):        # some programs have an invisible owner for everything
            break
        hwnd = root_of(above)
    return hwnd


def foreground() -> int:
    return _gui().GetForegroundWindow()


def at_point(x: int, y: int) -> int:
    return root_of(_gui().WindowFromPoint((int(x), int(y))))


def is_open(hwnd: int) -> bool:
    return bool(hwnd) and bool(_gui().IsWindow(hwnd))


def is_own(hwnd: int) -> bool:
    return bool(hwnd) and process_of(hwnd)[0] == os.getpid()


def closed_to_kiro(hwnd: int) -> bool:
    """KIRO's own window and password or admin programs: nothing in them is read, shown in a picture or pressed, also when they are a
    dialog of another program."""
    from ..settings import load_policy
    return is_own(hwnd) or process_of(hwnd)[1].lower() in {x.lower() for x in load_policy().get("protected_programs", [])}


def describe(hwnd: int) -> dict:
    """Facts for the permission check: title, program, and whether it is KIRO itself or the Run box."""
    gui = _gui()
    hwnd = root_of(hwnd)
    pid, exe = process_of(hwnd)
    cls = cls_of(hwnd) if hwnd else ""
    if cls == "ApplicationFrameWindow":             # Store apps: the real program is inside the frame
        inner = []
        try:
            gui.EnumChildWindows(hwnd, lambda h, _: inner.append(process_of(h)) or True, None)
        except Exception:
            pass
        exe = next((e for p, e in inner if p and p != pid and e), exe)
    # an open menu of a newer program is a small window without a title: the question names the window that it belongs to
    title = (gui.GetWindowText(hwnd) or gui.GetWindowText(owner_of(hwnd))) if hwnd else ""
    return {"hwnd": owner_of(hwnd), "window": title, "exe": exe,
            "own": pid == os.getpid(), "run_box": exe == "explorer.exe" and cls == "#32770"}


def bring_to_front(hwnd: int, timeout: float = 1.5, push: bool = False) -> bool:
    """Put the window in front and make sure it really is in front. push: also when a helper window that nobody can see holds the front."""
    gui = _gui()
    want, front = owner_of(hwnd), foreground()
    if owner_of(front) == want:
        return True
    try:
        from pywinauto.controls.hwndwrapper import HwndWrapper
        if gui.IsIconic(want):
            gui.ShowWindow(want, 9)                 # restore
        HwndWrapper(ctypes.windll.user32.GetLastActivePopup(want) or want).set_focus()   # an open dialog first
    except Exception:
        pass
    if _is_front(want, timeout):
        return True
    if push and front and front == foreground() and not gui.IsWindowVisible(front) and gui.IsWindowVisible(want) and last_popup(want) == want \
            and not hangs(want) and not screen_locked() and not in_menu(want):
        # GameInputSvc, seen in December 2026. Nobody works there, and Windows gives the front to a window that comes back from the task bar.
        # Never when a window that the user can see is in front, never only to look, and without waiting for a program that does not answer.
        show(want, 6)                               # minimise
        time.sleep(0.15)
        show(want, 9)                               # restore, also to full size
        return _is_front(want, 1.0)
    return False


def last_popup(hwnd: int) -> int:
    return ctypes.windll.user32.GetLastActivePopup(hwnd) or hwnd


def show(hwnd: int, how: int):
    ctypes.windll.user32.ShowWindowAsync(wintypes.HWND(hwnd), how)


def in_menu(hwnd: int) -> bool:
    from . import old_controls
    return old_controls.in_menu(hwnd)


def _is_front(want: int, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if owner_of(foreground()) == want:
            return True
        time.sleep(0.05)
    return False


def focused_is_password() -> bool:
    """True when the keyboard is in a password field (Windows UI Automation knows this for apps and browsers)."""
    try:
        from pywinauto.uia_defines import IUIA
        return bool(IUIA().iuia.GetFocusedElement().CurrentIsPassword)
    except Exception:
        return False


# ---------- all windows of one program, in the order they lie on the screen ----------
POPUPS = {"#32768", "ComboLBox"}                    # Windows' own menus and open lists have no owner; they run in the thread of their window
NOT_A_WINDOW = {"SysShadow", "tooltips_class32", "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "ForegroundStaging", "IME", "MSCTFIME UI"}


def visible() -> list[int]:
    """Windows that you can see, the front one first. Windows that Windows hides (other desktops, sleeping Store apps) are left out."""
    gui, out = _gui(), []

    def add(h, _):
        if gui.IsWindowVisible(h) and not cloaked(h):
            out.append(h)
        return True
    try:
        gui.EnumWindows(add, None)
    except Exception:
        pass
    return out


def cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), 4)
    return bool(value.value)


def frame(hwnd: int) -> tuple[int, int, int, int]:
    """The edge you see. GetWindowRect has a few invisible pixels more, and through them you would see the window behind."""
    r = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) or r.right <= r.left:
        try:
            return tuple(_gui().GetWindowRect(hwnd))
        except Exception:
            return 0, 0, 0, 0
    return r.left, r.top, r.right, r.bottom


def seen_parts(hwnd: int) -> list[tuple]:
    """The parts of a window that no other window covers, as rectangles. Windows that can be half transparent do not count as a cover."""
    gui, parts = _gui(), [frame(hwnd)]
    for h in visible():
        if h == hwnd:
            break
        if see_through(h) or cls_of(h) in NOT_A_WINDOW or gui.GetWindowLong(h, -20) & 0x80000:
            continue
        left, top, right, bottom = frame(h)
        parts = [p for a, b, c, d in parts for p in (
            [(a, b, c, d)] if left >= c or right <= a or top >= d or bottom <= b else
            [(a, b, c, min(d, top)), (a, max(b, bottom), c, d), (a, max(b, top), min(c, left), min(d, bottom)), (max(a, right), max(b, top), c, min(d, bottom))])
            if p[2] > p[0] and p[3] > p[1]]
    return parts


def belongs(hwnd: int, main: int) -> bool:
    """A dialog, a menu or an open list of this window. The same program alone is not enough: it can have other windows."""
    if not hwnd or not main:
        return False
    if owner_of(hwnd) == owner_of(main):
        return True
    if cls_of(hwnd) not in POPUPS:
        return _hangs_on(hwnd, owner_of(main))
    if cls_of(hwnd).upper() == "COMBOLBOX":                 # the open list of a drop-down: only of one in this window, not in another window of the program
        return _list_here(hwnd, main)
    return _thread(hwnd) == _thread(main)


def _list_here(list_: int, main: int) -> bool:
    from . import old_controls
    gui, found = _gui(), []
    for top in [h for h in visible() if h != list_ and _thread(h) == _thread(list_) and owner_of(h) == owner_of(main)] or [main]:
        try:
            gui.EnumChildWindows(top, lambda h, _: found.append(h) or True, None)
        except Exception:
            pass
    return any("COMBOBOX" in cls_of(h).upper() and old_controls.list_of(h) == list_ for h in found)


def _thread(hwnd: int) -> tuple[int, int]:
    import win32process
    return win32process.GetWindowThreadProcessId(hwnd)


def loose(hwnd: int) -> bool:
    """A window without a frame that does not stand on the taskbar and belongs to nobody."""
    gui = _gui()
    return bool(gui.GetWindowLong(hwnd, -20) & 0x80) and gui.GetWindowLong(hwnd, -16) & 0xC00000 != 0xC00000 and not gui.GetWindow(hwnd, 4)


def _hangs_on(hwnd: int, main: int) -> bool:
    """The open list or the small pop-up of a program that did not tell Windows whose it is. It lies on its window or right next to it. With
    several windows of the program, it belongs to the one that is right behind it."""
    hwnd = root_of(hwnd)
    try:
        if not loose(hwnd) or not _gui().IsWindowVisible(hwnd) or _thread(hwnd) != _thread(main):
            return False
        a = frame(hwnd)
        for h in visible():
            b = frame(h)
            if h != hwnd and _thread(h) == _thread(hwnd) and not loose(h) and a[0] < b[2] + 8 and b[0] < a[2] + 8 and a[1] < b[3] + 8 and b[1] < a[3] + 8:
                return owner_of(h) == main
    except Exception:
        pass
    return False


def under_another(hwnd: int, box: tuple) -> bool:
    """Does another control of the same window lie over this place of this one? A frame that stands around it does not count."""
    gui = _gui()
    try:
        a = gui.GetWindowRect(hwnd)
        while hwnd and root_of(hwnd) != hwnd:
            h = gui.GetWindow(hwnd, 3)                      # the next one in front of it
            while h:
                b = gui.GetWindowRect(h)
                if gui.IsWindowVisible(h) and min(b[2], box[2]) - max(b[0], box[0]) > 2 and min(b[3], box[3]) - max(b[1], box[1]) > 2:
                    cls = cls_of(h).upper()
                    frame_ = cls == "SYSTABCONTROL32" or "BUTTON" in cls and gui.GetWindowLong(h, -16) & 0xF == 7 or cls == "STATIC" and not gui.GetWindowText(h)
                    if not frame_ or not (b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2] and b[3] >= a[3]):
                        return True
                h = gui.GetWindow(h, 3)
            hwnd = gui.GetParent(hwnd)
    except Exception:
        return True                                         # it is gone
    return False


def family(main: int) -> list[int]:
    """The window and its dialogs, menus and open lists, the front one first."""
    gui = _gui()
    out = [h for h in visible() if cls_of(h) not in NOT_A_WINDOW and belongs(h, main) and _has_size(h)]
    return out or ([main] if is_open(main) else [])


def _has_size(hwnd: int) -> bool:
    left, top, right, bottom = frame(hwnd)
    return right - left > 1 and bottom - top > 1


def titled() -> list[tuple[int, str]]:
    gui = _gui()
    return [(h, gui.GetWindowText(h)) for h in visible() if gui.GetWindowText(h) and cls_of(h) not in NOT_A_WINDOW and process_of(h)[1] not in LOCK_PROGRAMS]


NOT_MEANT = {"explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"}             # folders and websites have their own tools
GENERAL_TITLES = {"settings", "desktop", "documents", "downloads", "pictures", "videos", "untitled", "document", "new", "home", "start", "file", "program"}


def mentioned(text: str) -> list[str]:
    """Names in the request that are the title of an open program window, or a whole part of it. Only words that the user wrote are
    returned, never the title itself: that could hold private things, or text for Claude."""
    plain = " ".join(str(text).split())
    best: dict[int, str] = {}
    for h, title in titled():
        if closed_to_kiro(h) or process_of(h)[1] in NOT_MEANT:
            continue
        title = " ".join(title[:200].lstrip("*").split())
        marks = re.split(r"( [-–—|] )", title)
        for i in range(0, len(marks), 2):
            for j in range(len(marks), i, -2):
                part = "".join(marks[i:j]).strip()
                if len(part) < 5 or part.casefold() in GENERAL_TITLES or len(part) <= len(best.get(h, "")):
                    continue
                flags = 0 if " " not in part else re.IGNORECASE         # one word alone has to be written like in the title
                hit = re.search(rf"(?<!\w){re.escape(part)}(?!\w)", plain, flags)
                if hit:
                    best[h] = hit.group(0)
    longest = max(map(len, best.values()), default=0)
    return list(dict.fromkeys(p for p in best.values() if len(p) == longest))


def find(title: str) -> list[tuple[int, str]]:
    """Windows with this title: the exact ones, else those that start with it, else those that have it somewhere."""
    want, all_ = " ".join(str(title).split()).casefold(), titled()
    norm = [(h, t, " ".join(t.split()).casefold()) for h, t in all_]
    for fits in (lambda t: t == want, lambda t: t.startswith(want), lambda t: want in t):
        hits = [(h, t) for h, t, low in norm if want and fits(low)]
        if hits:
            return hits
    return []


def hangs(hwnd: int) -> bool:
    return bool(ctypes.windll.user32.IsHungAppWindow(wintypes.HWND(hwnd)))


def see_through(hwnd: int) -> bool:
    """Invisible layers that some programs put over the whole screen: clicks go through them."""
    style = _gui().GetWindowLong(hwnd, -20)
    return style & 0x80020 == 0x80020 or cls_of(hwnd) == "SysShadow"


def plain_texts(hwnd: int, most: int = 20) -> list[str]:
    """What is written in a simple dialog, asked for in the old way. For programs that do not answer UI Automation at the moment."""
    gui, out = _gui(), []

    def add(h, _):
        if len(out) < most and gui.IsWindowVisible(h):
            cls = cls_of(h).upper()
            if any(x in cls for x in ("STATIC", "BUTTON")):     # never what is in a field: nobody can ask now whether the field is private
                buf, size = ctypes.create_unicode_buffer(400), ctypes.c_size_t()
                if ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(h), 0xD, 400, buf, 2, 300, ctypes.byref(size)) and buf.value.strip():
                    out.append(f"{'button' if 'BUTTON' in cls else 'text'} '{buf.value.strip()}'")
        return True
    try:
        gui.EnumChildWindows(hwnd, add, None)
    except Exception:
        pass
    return out


def stretched(hwnd: int) -> float:
    """How much Windows enlarges this window because its program knows nothing about scaled screens. 1 = not at all."""
    real_pixels()
    user, dpi = ctypes.windll.user32, ctypes.c_uint()
    user.MonitorFromWindow.restype = wintypes.HMONITOR
    try:
        own = user.GetDpiForWindow(wintypes.HWND(hwnd))
        ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(user.MonitorFromWindow(wintypes.HWND(hwnd), 2)), 0, ctypes.byref(dpi), ctypes.byref(ctypes.c_uint()))
        return dpi.value / own if own and dpi.value else 1
    except (AttributeError, OSError):
        return 1


LOCK_PROGRAMS = {"lockapp.exe", "logonui.exe", "consent.exe"}


def screen_locked() -> bool:
    """Is the PC locked, or does Windows ask for a password or an administrator's yes? Keys and clicks must never go there."""
    real_pixels()
    user = ctypes.windll.user32
    if process_of(foreground())[1] in LOCK_PROGRAMS:
        return True
    user.GetThreadDesktop.restype = user.OpenInputDesktop.restype = ctypes.c_void_p
    name, needed = ctypes.create_unicode_buffer(100), wintypes.DWORD()
    user.GetUserObjectInformationW(ctypes.c_void_p(user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())), 2, name, 200, ctypes.byref(needed))
    if name.value.lower() != "default":                         # the tests run on a screen of their own that nobody sees
        return False
    seen = user.OpenInputDesktop(0, False, 1)                   # None: Windows shows its protected screen now
    if not seen:
        return True
    user.CloseDesktop(ctypes.c_void_p(seen))
    return False
