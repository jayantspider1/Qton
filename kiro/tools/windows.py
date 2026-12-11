"""Which window will get a click or typed text. The permission engine needs to know this BEFORE it decides, and
the tools check it again right before they act (you may have switched windows while KIRO waited for your approval)."""
import ctypes
import os
import time
from ctypes import wintypes

GA_ROOT, GA_ROOTOWNER = 2, 3


def _gui():
    import win32gui
    return win32gui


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
    """A dialog (Save As...) belongs to its main window."""
    return _gui().GetAncestor(hwnd, GA_ROOTOWNER) or hwnd if hwnd else 0


def foreground() -> int:
    return _gui().GetForegroundWindow()


def at_point(x: int, y: int) -> int:
    return root_of(_gui().WindowFromPoint((int(x), int(y))))


def is_open(hwnd: int) -> bool:
    return bool(hwnd) and bool(_gui().IsWindow(hwnd))


def is_own(hwnd: int) -> bool:
    return bool(hwnd) and process_of(hwnd)[0] == os.getpid()


def describe(hwnd: int) -> dict:
    """Facts for the permission check: title, program, and whether it is KIRO itself or the Run box."""
    gui = _gui()
    hwnd = root_of(hwnd)
    pid, exe = process_of(hwnd)
    cls = gui.GetClassName(hwnd) if hwnd else ""
    if cls == "ApplicationFrameWindow":             # Store apps: the real program is inside the frame
        inner = []
        try:
            gui.EnumChildWindows(hwnd, lambda h, _: inner.append(process_of(h)) or True, None)
        except Exception:
            pass
        exe = next((e for p, e in inner if p and p != pid and e), exe)
    return {"hwnd": owner_of(hwnd), "window": gui.GetWindowText(hwnd) if hwnd else "", "exe": exe,
            "own": pid == os.getpid(), "run_box": exe == "explorer.exe" and cls == "#32770"}


def bring_to_front(hwnd: int, timeout: float = 1.5) -> bool:
    """Put the window in front and make sure it really is in front."""
    gui = _gui()
    want = owner_of(hwnd)
    if owner_of(foreground()) == want:
        return True
    try:
        from pywinauto.controls.hwndwrapper import HwndWrapper
        if gui.IsIconic(want):
            gui.ShowWindow(want, 9)                 # restore
        HwndWrapper(ctypes.windll.user32.GetLastActivePopup(want) or want).set_focus()   # an open dialog first
    except Exception:
        pass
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
