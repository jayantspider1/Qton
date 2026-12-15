"""Which open program does the user mean? People write "Show me the weather for Sandby" and do not say that the weather program is open.
KIRO compares the words of the request with the title and the labels of the open windows, only on this PC. What comes out are words that the
user wrote, never a title or a label: those could hold private things, or text for Claude."""
import re
import threading
import time
from dataclasses import dataclass

from . import old_controls, uia, windows

SECONDS, MOST_WINDOWS, MOST_LABELS = 1.5, 10, 1500
WEB = "Chrome_WidgetWin_1"                                  # pages and chats: only their title counts, they can have any word in them

# Words that say nothing about the program.
EMPTY = set("""a an the and or but not no nor of in on at to from for with without by as is are am be been was were do does did done have has had
this that these those there here it its i me my mine we us our you your he him his she her they them their one two three four five six seven eight nine ten
please can could would should will shall may might must want wants need needs like show tell give make put set get let take turn use open close find look
check change choose pick select add remove move keep leave go see say know now then just only also too very more most less least some any all every each other
another same own what which who whose when where why how much many if so than into onto out off up down over under about after before again still yet already
thanks thank hello kiro program app application window windows computer screen everything anything something nothing else as-is right left back way thing things
""".split())
# Words that stand in the menus of most programs. They count half.
GENERAL = set("""file files folder folders name names size sort list lists new save saved date day time text page pages copy print view edit help search type word
words document documents picture pictures photo start stop number numbers first last biggest smallest big small large settings options tools order colour color
home today tomorrow week month year high low top bottom on yes ok cancel delete item items total note notes message mail email write read create""".split())
A_FILE = re.compile(r"(?i)\b[a-z]:[\\/]|https?://|\bwww\.|\w\.(?:txt|csv|docx?|xlsx?|pptx?|pdf|png|jpe?g|svg|html?|py|js|json|zip|mp[34]|md|com|org|net|in)\b")
ENDINGS = {"s", "es", "d", "ed", "r", "er", "n", "ing", "ly", "'s"}


@dataclass
class Meant:
    words: list[str]                                        # as the user wrote them
    sure: bool


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:'s)?|\d+", text)


def _weights(request: str) -> dict[str, tuple[str, float]]:
    """{word in small letters: (as the user wrote it, weight)}"""
    out = {}
    for w in _words(request):
        low = w.casefold().removesuffix("'s")
        if (len(low) > 2 or low.isdigit() and len(low) > 1) and low not in EMPTY:
            out.setdefault(low, (w, 0.5 if low in GENERAL or low.isdigit() else 1.0))
    return out


def same(a: str, b: str) -> bool:
    """'office' and 'offices', 'sort' and 'sorted'."""
    a, b = sorted((a, b), key=len)
    return a == b or len(a) > 3 and (b.startswith(a) and b[len(a):] in ENDINGS or a[-1] in "ey" and b.startswith(a[:-1]) and b[len(a) - 1:] in {"ies", "ied", "ing"})


def compare(weights: dict, title: str, labels: list[str]) -> tuple[float, list[str], bool]:
    """(points, the words of the request that are there, is one of them in the title?)"""
    head = {w.casefold() for w in _words(title)}
    rest = {w.casefold() for t in labels for w in _words(t)}
    points, found, named = 0.0, [], False
    for low, (written, weight) in weights.items():
        in_title = any(same(low, h) for h in head)
        if in_title or any(same(low, r) for r in rest):
            found.append(written)
            points += weight * (2 if in_title else 1)
            named = named or in_title and weight == 1
    return points, found, named


def _labels(h: int) -> list[str]:
    """Names of buttons, columns, lists and fields. Long texts are no labels, and what stands in a field is not looked at."""
    texts = uia.labels(h) + _entries(h)
    return [t for t in texts if 1 < len(t) <= 80] if len(texts) <= MOST_LABELS else []


def _entries(h: int) -> list[str]:
    """The entries of closed drop-downs and lists of an older kind: Windows only tells them when it is asked. 'Stonemouth' in a ferry program."""
    import win32gui
    inside, out = [], []
    try:
        win32gui.EnumChildWindows(h, lambda c, _: inside.append(c) or True, None)
    except Exception:
        return []
    for c in inside[:300]:
        kind = windows.cls_of(c).upper()
        if ("COMBOBOX" in kind and "EX" not in kind or "LISTBOX" in kind) and win32gui.IsWindowVisible(c):
            out += (old_controls.entries(c, "COMBOBOX" in kind, 200) or [])[:200]
    return out[:600]


def about(request: str, seconds: float = SECONDS) -> Meant | None:
    """The words that show that an open program window is meant. None: no window fits, or the request names a file or a website."""
    weights = _weights(request)
    whole = sum(w for _, w in weights.values())
    if not weights or A_FILE.search(request):
        return None
    found: dict[int, list[str]] = {}
    asked = [(h, " ".join(t.split())[:200]) for h, t in windows.titled() if not windows.closed_to_kiro(h) and windows.process_of(h)[1] not in windows.NOT_MEANT][:MOST_WINDOWS]

    def look(h):
        try:
            found[h] = _labels(h)
        except Exception:
            found[h] = []
    workers = [threading.Thread(target=look, args=(h,), daemon=True) for h, _ in asked if windows.cls_of(h) != WEB and not windows.hangs(h)]
    for w in workers:
        w.start()
    end = time.monotonic() + seconds                        # a slow program must not hold up the task
    for w in workers:
        w.join(max(0.0, end - time.monotonic()))
    best = None
    for h, title in asked:
        points, words, named = compare(weights, title, found.get(h) or [])
        share = sum(weights[w.casefold().removesuffix("'s")][1] for w in words) / whole
        if points >= 2 and share >= (0.24 if named else 0.5) and (best is None or points > best[0]):
            best = points, words, points >= 3 and share >= 0.5
    return Meant(best[1], best[2]) if best else None
