"""Finds and hides private data in text: keys, passwords, card and identity numbers. Plain Python, no Claude.

It knows patterns, not meanings: a private letter is not recognised, and a picture is not read.
"""
import re

MARK = "[hidden: "
LABELS = ("private key", "access key", "password", "card number", "Aadhaar number", "PAN number", "one-time code")

_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_TOKENS = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}|hf_[A-Za-z0-9]{20,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,})")
_BEARER = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/-]{20,}=*)")
# "password: x", "pwd = 'x'". The value must look like a real one: program code such as password=args.password stays.
_NAMED = re.compile(r"""(?ix)\b((?:[a-z0-9]+[_-])?(?:password|passwort|passwd|pwd|passphrase|client[_-]?secret|api[_-]?key|access[_-]?token|
    auth[_-]?token|secret[_-]?key)["']?\s*(?:is\s+|[:=]\s*))(["']?)([^\s"',;<>{}()\[\]]{4,})""")
_NOT_A_SECRET = re.compile(r"(?i)^(none|null|true|false|str|string|text|required|optional|your.*|change.?me|example|xxx+|\*+|\.+|"
                           r"must|should|not|wrong|right|correct|empty|missing|too|the|and|protected|reset|manager|field|[$%].*|\[hidden.*)$")
_IDENTIFIER = re.compile(r"^[A-Za-z_]\w*(\.\w+)*$")
_DIGITS = re.compile(r"(?<![\w.])(?:\d[ -]?){11,18}\d(?![\w]|\.\d)")
_PAN = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")
_CODE = re.compile(r"(?i)\b((?:otp|one[- ]time (?:code|password)|verification code)(?:\s+(?:is|code))*\s*[:=]?\s*)(\d{4,8})\b")

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
      [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1], [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
      [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
      [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1], [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _card(d: str) -> bool:
    """The check digit of card numbers (Luhn), and a first digit that card companies use."""
    if not 13 <= len(d) <= 19 or d[0] not in "3456" or len(set(d)) < 2:
        return False
    total = sum(int(c) if i % 2 == 0 else sum(divmod(2 * int(c), 10)) for i, c in enumerate(reversed(d)))
    return total % 10 == 0


def _aadhaar(d: str) -> bool:
    """12 digits with the check digit of Verhoeff; it never starts with 0 or 1."""
    if len(d) != 12 or d[0] in "01":
        return False
    c = 0
    for i, x in enumerate(reversed(d)):
        c = _D[c][_P[i % 8][int(x)]]
    return c == 0


def redact(text: str) -> tuple[str, list[str]]:
    """(text with the private parts replaced, what was found)"""
    found: list[str] = []
    if not text or len(text) < 6:
        return text, found

    def hide(kind):
        found.append(kind)
        return f"{MARK}{kind}]"

    def named(m):
        value, quote = m.group(3), m.group(2)
        code = "=" in m.group(1) or quote == ""
        if _NOT_A_SECRET.match(value) or (code and "=" in m.group(1) and not quote and _IDENTIFIER.match(value)):
            return m.group(0)
        if not quote and ":" not in m.group(1) and "=" not in m.group(1) and not re.search(r"\d|[^\w.]", value.rstrip(".!?")):
            return m.group(0)               # "the password is simple"
        return m.group(1) + quote + hide("password" if re.search(r"(?i)pass|pwd", m.group(1)) else "access key")

    def digits(m):
        d = re.sub(r"\D", "", m.group(0))
        return hide("card number") if _card(d) else hide("Aadhaar number") if _aadhaar(d) else m.group(0)

    text = _KEY_BLOCK.sub(lambda m: hide("private key"), text)
    text = _TOKENS.sub(lambda m: hide("access key"), text)
    text = _BEARER.sub(lambda m: m.group(1) + hide("access key"), text)
    text = _NAMED.sub(named, text)
    text = _CODE.sub(lambda m: m.group(1) + hide("one-time code"), text)
    text = _DIGITS.sub(digits, text)
    text = _PAN.sub(lambda m: hide("PAN number"), text)
    return text, found


def clean(value):
    """The same for everything inside a dict or list."""
    if isinstance(value, str):
        return redact(value)[0]
    if isinstance(value, dict):
        return {k: clean(v) if not (isinstance(k, str) and re.search(r"(?i)^(password|passwd|pwd|secret|token)$", k) and v)
                else f"{MARK}password]" for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def has_mark(value) -> bool:
    if isinstance(value, str):
        return MARK in value
    if isinstance(value, dict):
        return any(has_mark(v) for v in value.values())
    return isinstance(value, (list, tuple)) and any(has_mark(v) for v in value)


def summary(found: list[str]) -> str:
    """'2 card numbers, 1 password'"""
    return ", ".join(f"{n} {k}{'s' if n > 1 else ''}" for k in LABELS if (n := found.count(k)))
