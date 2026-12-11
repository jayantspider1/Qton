"""Only one KIRO per data folder. Two KIROs would write to the same database, chat and browser profile.

A second start brings the open window to the front and then ends. Uses a Windows "mutex": Windows itself releases
it when KIRO ends, even after a crash, so it can never stay locked by mistake.
"""
import ctypes
import hashlib
import os
import time
from ctypes import wintypes

OWNED = (0x0, 0x80)             # free, or left behind by a KIRO that crashed


class SingleInstance:
    def __init__(self, data_dir, title: str):
        key = hashlib.sha256(os.path.normcase(os.path.abspath(str(data_dir))).encode()).hexdigest()[:16]
        self.title = title
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.CreateMutexW.restype = wintypes.HANDLE
        self._k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self._k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        self._k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._mutex = self._k32.CreateMutexW(None, False, f"Local\\KIRO_Pro_{key}")
        self.owner = False

    def acquire(self, wait_seconds: float = 0) -> bool:
        if not self.owner:
            self.owner = self._k32.WaitForSingleObject(self._mutex, int(wait_seconds * 1000)) in OWNED
        return self.owner

    def release(self):
        if self.owner:
            self._k32.ReleaseMutex(self._mutex)
            self.owner = False
        if self._mutex:
            self._k32.CloseHandle(self._mutex)
            self._mutex = None

    def find_window(self) -> int:
        import win32gui
        from .tools.windows import process_of
        found = []

        def look(hwnd, _):
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd) == self.title:
                pid, exe = process_of(hwnd)
                if exe in ("python.exe", "pythonw.exe") and pid != os.getpid():
                    found.append(hwnd)
            return True
        win32gui.EnumWindows(look, None)
        return found[0] if found else 0

    def start_or_show(self, patience: float = 15) -> str:
        """'start' = this is the only KIRO. 'shown' = the open window is in front now. 'hidden' = not found."""
        end = time.monotonic() + patience
        while True:
            if self.acquire(0.3):
                return "start"                      # also when the other KIRO was just closing
            hwnd = self.find_window()
            if hwnd:
                show(hwnd)
                return "shown"
            if time.monotonic() > end:
                return "hidden"


def show(hwnd: int):
    import win32gui
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, 9)                # restore
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        win32gui.BringWindowToTop(hwnd)
        win32gui.FlashWindow(hwnd, True)            # Windows refused: at least blink in the taskbar
