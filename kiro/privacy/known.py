"""Private values that KIRO saw in a window (a PIN, an account number) and did not pass on.

The tools leave such values out when they describe a window. This is the second net at the only way out to Claude: also an error message, a
title or a recognised picture text must not carry a value that was left out before. Only in memory: nothing here is written down, and it is
gone when KIRO closes. Password fields never get here, because their content is never read.
"""
import re
import threading

from ..security import words
from .redact import MARK

MOST, LONGEST = 2000, 200
OWN = re.compile(r"(?i)\bw\d+-\d+\b|untrusted|\bkiro\b")
_INNER = re.compile(r"\{[^{}]*[=:][^{}]*\}|[(\[][^()\[\]]*=[^()\[\]]*[)\]]")
_PAIR = re.compile(r"""(["']?)([^\W\d][\w .-]{0,40}?)\1(\s*[=:]\s*)("[^"]*"|'[^']*'|[^,;|{}()\[\]]*)""")
WHAT = "private field"
_lock = threading.Lock()
_values: dict[str, str] = {}            # value -> 'secret', 'bank' or 'personal'
_rules: dict[bool, object] = {}


def remember(value: str, kind: str):
    value = " ".join(str(value or "").split())
    if len(value) > LONGEST or MARK in value or not _telling(value):
        return
    with _lock:
        _values.pop(value, None)
        _values[value] = kind or "secret"
        while len(_values) > MOST:
            _values.pop(next(iter(_values)))
        _rules.clear()


def _telling(value: str) -> bool:
    """Only values with a digit. '3', 'yes' or 'Delete' stand everywhere, also in KIRO's own sentences: a window could switch off a warning or
    hide the name of a button by having such a word in a private cell. The same goes for the numbers that KIRO gives (w3-12)."""
    signs = [c for c in value if c.isalnum()]
    return len(signs) >= 3 and any(c.isdigit() for c in signs) and not OWN.search(value)


def _rule(hiding: bool):
    with _lock:
        if hiding not in _rules:
            some = sorted((v for v, kind in _values.items() if hiding or kind == "secret"), key=len, reverse=True)
            _rules[hiding] = re.compile(r"(?<!\w)(?<!\d[-./:])(?:" + "|".join(map(_pattern, some)) + r")(?![-./:]\d)(?!\w)", re.I) if some else None
        return _rules[hiding]


def _pattern(value: str) -> str:
    digits = re.sub(r"[ .\-/]", "", value)
    if digits.isdigit() and len(digits) >= 6:               # 1234 5678 and 1234-5678 are the same number
        return r"[ .\-/]{0,3}".join(digits)
    return r"\s+".join(re.escape(part) for part in value.split())


def hide(text: str, hiding: bool = True) -> tuple[str, list[str]]:
    """(text without the values that KIRO left out before, what was found). When you allowed private data for a task, only codes stay hidden."""
    rule = _rule(bool(hiding)) if text else None
    if rule is None:
        return text, []
    new, n = rule.subn(f"{MARK}{WHAT}]", text)
    return new, [WHAT] * n


def without_pairs(name: str) -> str:
    """Some programs use a whole record as the name of a row or an entry: 'Guest { Name = Bond, Pin = 5822 }'. Nobody sees that on the screen, so the
    private part is taken out as soon as the name is read."""
    if not name or "=" not in name and "{" not in name:
        return name

    def pair(m):
        kind = words.private(words.plain(words.apart(m[2])), m[2])
        value = m[4].strip().strip("\"'")
        if not kind or not value:
            return m[0]
        remember(value, kind)
        return f"{m[1]}{m[2]}{m[1]}{m[3]}‹private›"
    return _INNER.sub(lambda m: m[0][0] + _PAIR.sub(pair, m[0][1:-1]) + m[0][-1], name)


def forget():
    with _lock:
        _values.clear()
        _rules.clear()
