"""Apps: is the program really open, and is the typed text really in its window?"""
import difflib

from ..tools import windows
from .evidence import Evidence
from .facts import Fact

# What people call an app -> words in its program name or window title
ALIASES = {"calc": ["calculator"], "winword": ["word"], "word": ["winword"], "msedge": ["edge"], "edge": ["msedge"],
           "mspaint": ["paint"], "paint": ["mspaint"], "powerpnt": ["powerpoint"], "powerpoint": ["powerpnt"],
           "vs code": ["visual studio code"], "vscode": ["visual studio code"], "explorer": ["file explorer"],
           "file explorer": ["explorer"], "snippingtool": ["snipping tool"]}


def open_windows() -> dict[int, str]:
    """Visible windows with a title: {window: title}."""
    import win32gui
    out: dict[int, str] = {}

    def add(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and title != "Program Manager":
                out[hwnd] = title
        return True
    try:
        win32gui.EnumWindows(add, None)
    except Exception:
        pass
    return out


def _words(name: str) -> list[str]:
    low = name.lower().strip().removesuffix(".exe")
    return [low, *ALIASES.get(low, [])]


def check_apps(ev: Evidence) -> list[Fact]:
    out = []
    now = open_windows() if ev.apps else {}
    for app in ev.apps:
        words = _words(app["name"])
        match, other = None, None
        for hwnd, title in now.items():
            exe = windows.describe(hwnd)["exe"]
            new = hwnd not in app["before"]
            if any(w in title.lower() or w == exe.removesuffix(".exe") for w in words):
                if match is None or new:
                    match = (title, exe, new)
            elif new:
                other = (title, exe)
        subject, expected = f"App {app['name']}", f"a window of '{app['name']}'"
        if match:
            title, exe, new = match
            out.append(Fact("app", subject, expected,
                            f"'{title[:80]}' ({exe}), {'new' if new else 'it was already open before'}", True))
        elif other:
            out.append(Fact("app", subject, expected, f"a new window '{other[0][:80]}' ({other[1]})", None))
        else:       # closed again, or an app without a window: this proves nothing
            out.append(Fact("app", subject, expected, "no such window is open now", None))
    return out


def _window_text(hwnd: int, limit: int = 200_000) -> str:
    """The text in the fields of a window. Password fields are skipped."""
    from pywinauto import Desktop
    parts = []
    for el in Desktop(backend="uia").window(handle=hwnd).descendants():
        info = el.element_info
        if info.control_type not in ("Edit", "Document") or info.element.CurrentIsPassword:
            continue
        for read in (lambda: el.iface_text.DocumentRange.GetText(limit), lambda: el.iface_value.CurrentValue):
            try:
                text = read()
            except Exception:
                continue
            if text:
                parts.append(text)
                break
    return "\n".join(parts)


def check_typed(ev: Evidence) -> list[Fact]:
    texts: dict[int, str] = {}
    for t in ev.typed:
        if t["hwnd"]:
            texts[t["hwnd"]] = texts.get(t["hwnd"], "") + t["text"]
    out = []
    for hwnd, text in texts.items():
        if not windows.is_open(hwnd):
            continue
        want, found = " ".join(text.split()), ""
        try:
            found = " ".join(_window_text(hwnd).split())
        except Exception:
            pass
        answer, passed = "it could not be read back from this window", None
        if want and want in found:
            answer, passed = f"all {len(text)} characters are there", True
        elif want and found:
            part = difflib.SequenceMatcher(None, want[:2000], found[:4000], autojunk=False).ratio()
            if part > 0.8:
                answer = "nearly the same text (the app may have corrected it)"
        out.append(Fact("text", f"Text in '{windows.describe(hwnd)['window'][:60]}'", "the text KIRO typed", answer, passed))
    return out


def check_filled(ev: Evidence) -> list[Fact]:
    """The fields KIRO filled in: do they still show that text? A closed window or a text that was changed later proves nothing."""
    from ..tools import ui_actions, uia
    last = {f["node"].runtime_id: f for f in ev.filled if f.get("node") is not None and f["node"].runtime_id}
    out = []
    for f in last.values():
        try:
            uia.refresh(f["node"])
        except uia.Gone:
            continue
        now, want = " ".join(ui_actions.current(f["node"]).split()), " ".join(str(f["text"]).split())
        near = now == want or difflib.SequenceMatcher(None, want[:500], now[:500], autojunk=False).ratio() > 0.8
        found = "this text" if now == want else f"'{now[:120]}'" if near else "another text"        # perhaps the program uses the field for something private now
        out.append(Fact("text", f"Field '{f['name'][:60]}'", f"'{want[:120]}'", found, True if now == want else None))
    return out
