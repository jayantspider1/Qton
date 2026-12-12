"""Where KIRO Pro keeps its code, data and workspace.

Code lives in the project folder (OneDrive Desktop). The database, audit log,
backups and settings live in %LOCALAPPDATA%\\KIRO_Pro\\data so OneDrive never
locks or syncs a half-written SQLite file.
"""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
LOCAL_BASE = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "KIRO_Pro"
DATA_DIR = Path(os.environ.get("KIRO_DATA_DIR") or (LOCAL_BASE / "data"))
WORKSPACE = Path(os.environ.get("KIRO_WORKSPACE") or (APP_DIR / "workspace"))

DB_PATH = DATA_DIR / "kiro.db"
AUDIT_LOG = DATA_DIR / "audit.jsonl"
BACKUP_DIR = DATA_DIR / "backups"
MODELS_DIR = Path(os.environ.get("KIRO_MODELS_DIR") or (LOCAL_BASE / "models"))   # small language models (search)
SETTINGS_PATH = DATA_DIR / "settings.json"

CONFIG_DIR = APP_DIR / "config"
DEFAULT_SETTINGS_PATH = CONFIG_DIR / "default_settings.json"
POLICY_PATH = CONFIG_DIR / "security_policy.json"
UI_DIR = APP_DIR / "ui"

ANT_EXE = LOCAL_BASE / "bin" / "ant.exe"   # old API sign-in tool (no longer used)

# KIRO's own Claude Code settings folder: holds KIRO's Claude subscription sign-in and chat sessions,
# separate from any other Claude Code on this PC.
CLAUDE_CONFIG_DIR = LOCAL_BASE / "claude_config"


# Windows "known folder" ids. Windows itself says where these folders are (they can be moved to OneDrive,
# another drive, ...), so KIRO asks Windows instead of guessing.
KNOWN_FOLDERS = {
    "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
}


def _shell_folder(guid_text: str) -> str:
    """SHGetKnownFolderPath: the folder's real location as Windows (and File Explorer) uses it."""
    import ctypes
    import uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    u = uuid.UUID(guid_text)
    g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_void_p()
    fn = ctypes.windll.shell32.SHGetKnownFolderPath
    fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    fn.restype = ctypes.c_long
    hr = fn(ctypes.byref(g), 0, None, ctypes.byref(out))
    try:
        if hr != 0 or not out.value:
            raise OSError(f"SHGetKnownFolderPath failed (0x{hr & 0xFFFFFFFF:08X})")
        return ctypes.wstring_at(out.value)
    finally:
        if out.value:
            ctypes.windll.ole32.CoTaskMemFree(out)


# Only the benchmark sets this: a stand-in user folder, so test tasks never touch the real Desktop and Documents.
# Nothing KIRO's tools do can change it, because they cannot change KIRO's own environment.
STAND_IN = os.environ.get("KIRO_FOLDERS_DIR")


def home() -> Path:
    return Path(STAND_IN) if STAND_IN else Path.home()


def user_folder(name: str) -> Path:
    """The real Desktop / Documents / Downloads / Pictures / Videos / Music folder of this user."""
    if STAND_IN:
        return Path(STAND_IN) / name
    try:
        return Path(_shell_folder(KNOWN_FOLDERS[name]))
    except Exception:
        return Path.home() / name


def endings_hidden() -> bool:
    """True when File Explorer hides known file endings ('goku.svg' is shown as 'goku')."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced") as k:
            return bool(winreg.QueryValueEx(k, "HideFileExt")[0])
    except OSError:
        return True             # Windows' own default


def shown_name(p: Path) -> str:
    """The name you see in File Explorer."""
    return p.stem if p.suffix and endings_hidden() else p.name


def ensure_dirs() -> None:
    for d in (DATA_DIR, WORKSPACE, BACKUP_DIR):
        d.mkdir(parents=True, exist_ok=True)
