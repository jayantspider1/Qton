"""What a window looked like before and after an action, and how the action ended:

    done       the change was seen
    failed     nothing happened, for sure
    unknown    the action was sent, but no effect could be seen. KIRO must look again and never just repeat it
    cancelled  you stopped it, or said no
"""
import re
import time
from dataclasses import dataclass, field

from . import ui_tree, windows
from .base import DONE, UNKNOWN, Answer, ToolContext, ToolError, clip, untrusted

# a time or a countdown. Never '12.50': that can be a price, and a changed price must be noticed
CLOCK = re.compile(r"(?<![\d.,:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::(?P<s>[0-5]\d))?(?: ?(?P<half>[ap])\.?m\.?)?(?![\d:])"
                   r"|\bin (?P<left>\d+) ?(?P<unit>s|sec|secs|seconds?|min|mins|minutes?)\b", re.I)
QUIET, LONGEST = 0.25, 2.0              # seconds without a change; seconds to wait for a change
STEADY = 1.3                            # a number that stays this long is an answer and no counter
TOO_BIG = 0.8                           # a window that takes longer to read is only compared roughly


@dataclass
class Look:
    """How it looked at one moment."""
    windows: dict = field(default_factory=dict)         # of this program: {window: title}
    lines: dict = field(default_factory=dict)           # {key of the element: text}
    reading: object = None
    rough: bool = False                                 # the window could not be read (quickly): only its title is known
    title: str = ""
    ticking: set = field(default_factory=set)           # lines that change by themselves: a clock, a counter
    at: float = field(default_factory=time.time)


def start(ctx: ToolContext, hwnd: int) -> Look:
    """The look before an action. KIRO did nothing since the last reading, so what is different now changes by itself, and later it is no
    proof that the action worked."""
    ctx.state["acted_at"] = time.monotonic()
    before = look(ctx, hwnd)
    if not before.rough:
        since = ctx.state.get("acted", {}).get(hwnd, 0)
        seen = [_lines(r) for n, r in sorted(ctx.state.get("readings", {}).items()) if r.hwnd == hwnd and n >= since] + [before.lines]
        for a, b in zip(seen, seen[1:]):
            before.ticking |= {k for k, v in b.items() if k in a and _only_numbers(a[k][0], v[0])}
    return before


def _only_numbers(a: str, b: str) -> bool:
    """The same words with other numbers, or with more or fewer dots."""
    return a != b and [c for c in a if c.isalpha()] == [c for c in b if c.isalpha()]


def _by_itself(before: Look, key, old: str, new: str) -> bool:
    return key in before.ticking and _only_numbers(old, new) or went_on(old, new, before.at, time.time())


def went_on(old: str, new: str, then: float, now: float) -> bool:
    """Is it the same text, apart from a clock or a countdown that went on? The time of an appointment is no clock: a clock showed the real
    time before, and it shows the real time now."""
    if old == new:
        return True
    if CLOCK.sub("\0", old) != CLOCK.sub("\0", new):
        return False
    return all(a.group() == b.group() or _ticked(a, b, then, now) for a, b in zip(CLOCK.finditer(old), CLOCK.finditer(new)))


TIMER = re.compile(r"\b(?:left|remaining|remains?|expires?|time-?out|elapsed|countdown|closes|ends|verbleib\w*|restzeit|noch|restant\w*|resta\w*|queda\w*)\b", re.I)


def _ticked(a, b, then: float, now: float) -> bool:
    if a["left"]:                                           # 'in 9 seconds': never more than before, and not faster than the time
        unit = 60 if a["unit"].lower().startswith("m") else 1
        return b["left"] is not None and a["unit"] == b["unit"] and 0 <= (int(a["left"]) - int(b["left"])) * unit <= now - then + unit + 2
    if b["left"]:
        return False
    if TIMER.search(a.string[max(0, a.start() - 40):a.end() + 20]) and bool(a["s"]) == bool(b["s"]):           # 'Time left 04:58' went on as long as the user waited
        passed = [int(x["h"]) * (3600 if x["s"] else 60) + int(x["m"]) * (60 if x["s"] else 1) + int(x["s"] or 0) for x in (a, b)]
        if abs(abs(passed[0] - passed[1]) - (now - then)) <= 4:
            return True
    return _shows(a, then) and _shows(b, now)


def _shows(clock, moment: float) -> bool:
    """Does this clock show this moment? It may be a minute wrong."""
    t = time.localtime(moment)
    real, hour = t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec, int(clock["h"])
    if clock["half"]:
        hour = hour % 12 + (12 if clock["half"].lower() == "p" else 0)
    off = abs(hour * 3600 + int(clock["m"]) * 60 + int(clock["s"] or 0) - real)
    return min(off, 86400 - off) <= 90


def look(ctx: ToolContext, hwnd: int, keep: bool = False) -> Look:
    gui = windows._gui()
    if not windows.is_open(hwnd):
        return Look(_of_program(ctx, hwnd), {}, None)
    slow = ctx.state.setdefault("slow_windows", {})                # {window: how often in a row it took too long}
    if slow.get(hwnd, 0) >= 2 and not keep:
        return Look(_of_program(ctx, hwnd), {}, None, True, gui.GetWindowText(hwnd))
    began = time.monotonic()
    try:
        r = ui_tree.read(ctx, hwnd, keep)
    except ToolError:
        return Look(_of_program(ctx, hwnd), {}, None, True, gui.GetWindowText(hwnd))
    slow[hwnd] = slow.get(hwnd, 0) + 1 if time.monotonic() - began > TOO_BIG else 0
    return Look(_of_program(ctx, hwnd), _lines(r), r, False, gui.GetWindowText(hwnd))


def _lines(r) -> dict:
    """{key of the element: (text, its number)}"""
    lines, n = {}, {}
    for text, i in r.lines:
        if i == ui_tree.FRAME_LINE or text.startswith("--- the window") or i < 0 and text.lstrip().startswith("("):         # (...) is KIRO's own help
            continue
        key = r.items[i].key if i >= 0 else text
        n[key] = n.get(key, 0) + 1
        lines[(key, n[key])] = (text.strip().replace(" (has the keyboard)", "").replace(", has the keyboard", ""), i)
    return lines


def _of_program(ctx: ToolContext, hwnd: int) -> dict:
    """All windows of the program, so that a new one is noticed even when it does not belong to the old one."""
    pid = windows.process_of(hwnd)[0] if windows.is_open(hwnd) else 0
    pid = pid or ctx.state.get("acted_pid", 0)
    ctx.state["acted_pid"] = pid
    gui = windows._gui()
    return {h: gui.GetWindowText(h) for h in windows.visible() if windows.process_of(h)[0] == pid and windows.cls_of(h) not in windows.NOT_A_WINDOW
            and windows._has_size(h)}


def same(a: Look, b: Look, before: Look | None = None) -> bool:
    """Nothing changed, apart from what changes by itself."""
    if a.rough or b.rough:
        return (a.windows, a.title) == (b.windows, b.title)
    return a.windows == b.windows and a.lines.keys() == b.lines.keys() and \
        all(v[0] == b.lines[k][0] or before is not None and _by_itself(before, k, v[0], b.lines[k][0]) for k, v in a.lines.items())


def _numbers_only(before: Look, now: Look) -> set:
    """The changed lines, when nothing but numbers changed. Empty = something else changed as well."""
    if before.rough or now.rough or before.windows != now.windows or before.lines.keys() != now.lines.keys():
        return set()
    changed = {k for k, v in now.lines.items() if v[0] != before.lines[k][0] and not _by_itself(before, k, before.lines[k][0], v[0])}
    return changed if all(_only_numbers(before.lines[k][0], now.lines[k][0]) for k in changed) else set()


def settle(ctx: ToolContext, hwnd: int, before: Look, longest: float = LONGEST) -> Look:
    """Wait until something has changed and then stays as it is. The Stop button ends the waiting."""
    end, last, calm, steps, steady = time.monotonic() + longest, None, 0.0, {}, ctx.state.setdefault("steady", set())
    while True:
        now = look(ctx, hwnd)
        if last is not None and not now.rough:
            for k, v in now.lines.items():
                if k in last.lines and _only_numbers(last.lines[k][0], v[0]):
                    steps[k] = steps.get(k, 0) + 1
                    if steps[k] > 1:                        # it goes on and on: a clock, not the answer to what KIRO did
                        before.ticking.add(k)
        if last is not None and same(now, last, before):
            if not same(now, before, before):
                numbers = _numbers_only(before, now)        # only numbers are different: an answer stays, a counter goes on
                if time.monotonic() - calm >= (STEADY if numbers - steady else QUIET):
                    steady |= numbers
                    return now
                if numbers - steady:
                    end = max(end, calm + STEADY + 0.3)
        else:
            calm = time.monotonic()
        last = now
        if time.monotonic() >= end or ctx.stop.is_set():
            return now
        time.sleep(0.08)


def difference(ctx: ToolContext, hwnd: int, before: Look, after: Look, most: int = 25) -> tuple[bool, str]:
    """(did anything change that can come from the action, what changed in words with new numbers)"""
    out = []
    for h, t in after.windows.items():
        if h not in before.windows and not windows.belongs(h, hwnd):
            out.append(f"a new window opened: '{t or '(no title)'}'")
    if not windows.is_open(hwnd):
        out.append("the window is closed now")
        rest = [t for t in after.windows.values() if t]
        return True, "; ".join(out) + (f". Still open in this program: {', '.join(repr(t) for t in rest[:6])}" if rest else "")
    for h, t in before.windows.items():
        if h not in after.windows and t:
            out.append(f"the window '{t}' closed")
    if after.rough or before.rough:
        if before.title != after.title:
            out.append(f"the title is '{after.title}' now")
        return bool(out), "; ".join(out)
    if before.title != after.title and not _only_numbers(before.title, after.title) and not went_on(before.title, after.title, before.at, time.time()):
        out.append(f"the title of the window is '{clip(after.title, 200)}' now   (before: '{_short(before.title)}')")
    kept = look(ctx, hwnd, keep=True)                   # with numbers that can be used in the next step
    old = {k: v[0] for k, v in before.lines.items()}
    new, gone, alone = [], [v for k, v in old.items() if k not in kept.lines], 0
    for k, (text, i) in kept.lines.items():
        if k in old and old[k] != text and _by_itself(before, k, old[k], text):
            alone += 1
            continue
        if k not in old:
            if text in gone and i < 0:
                gone.remove(text)
                continue
            new.append(f"+ {kept.reading.ref(i)} {text}" if i >= 0 else f"+ {text}")
        elif old[k] != text:
            new.append(f"~ {kept.reading.ref(i)} {text}   (before: {_short(old[k])})" if i >= 0 else f"~ {text}")
    out += new[:most] + ([f"... and {len(new) - most} more new lines: call read_window"] if len(new) > most else [])
    if gone:
        out.append("- gone: " + "; ".join(_short(g) for g in gone[:8]) + (f" and {len(gone) - 8} more" if len(gone) > 8 else ""))
    ctx.state.setdefault("acted", {})[hwnd] = kept.reading.number if kept.reading else 0
    if alone and not out:
        return False, "Only a clock or a counter that runs by itself changed."
    return bool(out), "\n".join(out)


def _short(text: str) -> str:
    return text if len(text) <= 90 else text[:87] + "..."


WEAK = {"error": "the program answered with an error", "gone": "the element disappeared at that moment", "slow": "the program has not answered yet"}


def report(ctx: ToolContext, hwnd: int, before: Look, did: str, proved: str = "", longest: float = LONGEST, answer: str = "", command: bool = False) -> Answer:
    """The result of an action. 'proved' says that the wanted state was read back, also when nothing else changed. 'answer' is what the
    command answered: after an error, a changed line can also be the error message. command: an entry of a menu, and many of them show nothing."""
    after = settle(ctx, hwnd, before, min(longest, 0.8) if proved else longest)
    changed, text = difference(ctx, hwnd, before, after)
    title = after.windows.get(hwnd) or before.windows.get(hwnd) or "the window"
    if not changed and proved:
        return Answer(f"Done: {did}. {proved}")
    if answer in WEAK:
        did += f" ({WEAK[answer]})"
        if changed and windows.is_open(hwnd) and after.windows.keys() == before.windows.keys():
            return Answer(f"NOT SURE whether it worked: {did}. Look at what changed, and do not simply repeat it.\n" + untrusted(f"window '{title}'", "What changed:\n" + text), UNKNOWN)
    if not changed:
        if after.rough:
            return Answer(f"Sent, but not checked: {did}. KIRO cannot compare this window quickly. Call read_window or take_screenshot to see whether "
                          "it worked, before you do anything else there.", UNKNOWN)
        busy = " The program does not answer at the moment." if windows.is_open(hwnd) and windows.hangs(windows.root_of(hwnd)) else ""
        return Answer(f"NOT SURE whether it worked: {did}, but nothing in the window changed within {longest:g} seconds.{' ' + text if text else ''}{busy} Look again with read_window (some "
                      "programs need longer). Do not simply repeat it." + (" Many commands show nothing: when the window says nothing about it either, go on, and tell the user "
                      "that it was chosen once and cannot be seen. A second time could undo it." if command else ""), UNKNOWN)
    if not proved and _numbers_only(before, after):
        text += "\nOnly a number changed. If it is a counter that runs slowly by itself, this is no proof."
    return Answer(f"Done: {did}. {proved}".rstrip() + "\n" + untrusted(f"window '{title}'", "What changed (the numbers can be used; older numbers stay good):\n" + text), DONE)
