"""Some programs draw the entries of a list themselves. Windows then only knows a technical name for all of them, like 'Forms+Swatch', and on the
screen stands 'Dark red'. KIRO reads such names in the picture of the window, on this PC. From then on this is the name of the entry: for Claude,
for the question to the user, and for the check whether a word like 'Delete' is in it. Right before an action the place is read again."""
import difflib
import re
import time

from ..privacy import known
from . import ocr, pictures, uia, windows

ENTRIES = ("ListItem", "TreeItem", "ComboBox")
MOST = 80


def mute(n: uia.Node) -> bool:
    """Only a technical name, and no text of its own inside?"""
    said = (n.value if n.kind == "ComboBox" else n.name).strip()
    if n.kind not in ENTRIES or n.password or not said:
        return False
    if not uia.TECHNICAL.fullmatch(said):
        return False
    if n.kind == "ComboBox" and any(c.kind == "Edit" and c.can_value and not c.readonly for c in n.walk()):
        return False                                        # a text that somebody typed there, like the name of a server
    return not any(c.kind == "Text" and c.name and c.name != n.name for c in n.walk())


def _same(seen: str, told: str) -> bool:
    """'plan.docx' only looks like a technical name. When it stands on the screen too, the name that Windows tells is the better one: a picture
    can be misread."""
    a, b = ("".join(c for c in t.casefold() if c.isalnum()) for t in (seen, told))
    return bool(b) and sum(m.size for m in difflib.SequenceMatcher(None, a, b, False).get_matching_blocks() if m.size > 1) >= 0.7 * len(b)


def _in_sight(nodes: list[uia.Node], hwnd: int) -> list[uia.Node]:
    left, top, right, bottom = windows.frame(hwnd)
    return [n for n in nodes if n.size[0] > 4 and n.size[1] > 4 and not n.offscreen and left <= n.middle[0] < right and top <= n.middle[1] < bottom]


def by_the_program(texts: list[str]) -> bool:
    """Are these only the technical names of entries that the program draws itself? Not a list of file names: they are all different."""
    return bool(texts) and all(uia.TECHNICAL.fullmatch(t) for t in texts) and (len(texts) == 1 or len(set(texts)) < len(texts))


LOOK_ALIKE = str.maketrans("0158", "oisb")
DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"} | {"|": "i"})


def letters(text: str) -> str:
    """Letters that a picture can mix up count as the same, but every letter and every sign that means something has to be there: 'Unmute' is not 'Mute',
    'Pay 1.50' is not 'Pay 150', 'A+' is not 'A-', and '<5 mg' is not '>5 mg'."""
    parts = re.findall(r"[^\W_]|[.,:](?=\d)|(?<=\d)/(?=\d)|[+<>≤≥±#%€$£¥]|(?<![^\W\d_])-|-(?![^\W\d_])", text.casefold().translate(DASHES))
    return "".join(parts).translate(LOOK_ALIKE).replace("l", "i")


def digits(text: str) -> list[str]:
    """'Ward 5' and 'Ward S' look the same to a computer that reads a picture, so this tells them apart."""
    return re.findall(r"\d", text)


def same_text(seen: str, again: str) -> bool:
    """The same text, read at the same place twice? Right before an action, so nothing may be different except for letters that look the same."""
    return letters(seen) == letters(again) and digits(seen) == digits(again)


def alike(seen: str, again: str) -> bool:
    """The same text, read at two places? One letter in one longer word can be wrong, but not a number, and no word can be missing: 'Lock all doors' is
    not 'Unlock all doors', and 'Paid' is not 'Not paid'."""
    a, b = seen.split(), again.split()
    if len(a) != len(b) or digits(seen) != digits(again):
        return False
    other = [(letters(x), letters(y)) for x, y in zip(a, b) if letters(x) != letters(y)]
    if not other:
        return True
    if len(other) > 1 or len(other[0][0]) != len(other[0][1]) or len(other[0][0]) < 4:
        return False
    wrong = [frozenset(p) for p in zip(*other[0]) if p[0] != p[1]]
    return len(wrong) == 1 and wrong[0] in MIXED_UP


MIXED_UP = {frozenset(p) for p in ("ao", "ec", "co", "ij", "uv", "gq", "tf", "hb", "nu", "rn")}          # letters that a picture can mix up: 'Dork red' is 'Dark red', 'Clone' is not 'Close'


COVERING = ("Text", "Button", "SplitButton", "Edit", "Document", "ComboBox", "Hyperlink", "CheckBox", "RadioButton", "StatusBar", "ToolTip")


def _covered(n: uia.Node) -> bool:
    """Does another part of the same window lie over this entry? Then the picture shows the words of that one."""
    top = n
    while top.parent is not None and not top.hwnd:          # the part of the window that is a window for Windows too, like an older list
        top = top.parent
    near = top.hwnd or uia.window_of(n)
    if near and windows.root_of(near) != near:
        return windows.under_another(near, n.rect)
    mine = {id(x) for x in n.walk()}
    return any(x.kind in COVERING and (x.name or x.value) and id(x) not in mine and not x.offscreen and _over(x.rect, n.rect) and not _inside(n, x) for x in top.walk())


def _over(a: tuple, b: tuple) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > 2 and min(a[3], b[3]) - max(a[1], b[1]) > 2


def _inside(n: uia.Node, of: uia.Node) -> bool:
    while n is not None and n is not of:
        n = n.parent
    return n is of


def give_names(nodes: list[uia.Node], hwnd: int = 0, called: bool = False):
    """Puts the text from the picture in the place of a technical name. An entry that cannot be seen or read keeps its technical one.
    called: somebody else found that the name says nothing."""
    nodes = [n for n in nodes if called or mute(n)]
    entries = [n.name for n in nodes if n.kind != "ComboBox"]
    if len(entries) > 1 and len(set(entries)) == len(entries):          # 'plan.docx', 'notes.txt': all different, so these are real names
        nodes = [n for n in nodes if n.kind == "ComboBox"]
    by_window: dict[int, list] = {}
    for n in nodes:
        by_window.setdefault(hwnd or windows.root_of(n.hwnd or uia.window_of(n)), []).append(n)
    for h, all_of_them in by_window.items():
        group = _in_sight(all_of_them, h)
        for other in windows.family(h):                     # the open list of a drop-down is a window of its own, in front of the first one
            if other != h and not group:
                group, h = _in_sight(all_of_them, other), other
        group = [n for n in group[:MOST] if not _covered(n)]
        if not group or windows.closed_to_kiro(h):
            continue
        try:
            texts = pictures.texts_at(h, [n.rect for n in group], alone=True)
            if not any(map(str.strip, texts)):              # a window that was just opened can still be empty
                time.sleep(0.4)
                texts = pictures.texts_at(h, [n.rect for n in group], alone=True)
        except Exception:                                   # no picture: then it stays as it was
            continue
        for n, text, private in zip(group, texts, _private(texts, [n.rect for n in group])):
            if not any(c.isalnum() for c in text) or _same(text, n.value if n.kind == "ComboBox" else n.name):
                continue
            if n.kind == "ComboBox":
                n.value = text
            else:
                n.name, n.kind_name = text[:200], n.name
            n.drawn, n.risky = True, private
            if private:
                known.remember(text, private)


def _private(texts: list[str], boxes: list[tuple]) -> list[str]:
    """'bank' for a text that looks like a card or an account number. In a list of such numbers one that was misread counts too."""
    lines = [ocr.Line(t, b, []) for t, b in zip(texts, boxes)]
    found = {b for b, _ in pictures.private_lines(lines)}
    return ["bank" if b in found or found and re.search(r"\d{4}", t) else "" for t, b in zip(texts, boxes)]


def name_the_chosen(entries: list[uia.Node], of: uia.Node):
    """Writing on the dark bar of the chosen entry is often not readable. But the drop-down itself shows the same words."""
    left = [e for e in entries if mute(e)]
    if len(left) == 1 and left[0].selected and not left[0].offscreen:
        for _ in range(3):                                  # a program that is busy can paint it a moment later
            there = of if of.drawn else uia.refresh(of)
            give_names([there])
            if there.value and not uia.TECHNICAL.fullmatch(there.value.strip()):
                left[0].name, left[0].kind_name = there.value[:200], left[0].name
                left[0].drawn, left[0].risky = True, there.risky
                return
