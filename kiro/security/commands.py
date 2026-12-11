"""Reads a PowerShell command the way PowerShell does (quotes, several lines, variables, wildcards), so the
permission engine can judge the programs and the files in it instead of only searching the text.

This module only describes a command; permissions.py decides. Text can never prove that a command is safe, so
the rule is the other way round: a command runs without asking only if every part of it is understood.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# Unquoted characters that can run other code, write files or hide something: never "read-only".
_ODD = set("(){}`&<>@#[]")
_SMART = "\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u2013\u2014\u2015"    # PowerShell accepts these as quotes and dashes
_PATH_VARS = {"userprofile", "localappdata", "appdata", "temp", "tmp", "public", "programdata", "programfiles",
              "windir", "systemroot", "systemdrive", "onedrive", "homedrive", "homepath"}
_VAR = re.compile(r"\$\{?env:([A-Za-z_()0-9]+)\}?", re.I)
_PERCENT_VAR = re.compile(r"%([A-Za-z_()0-9]+)%")
_HOME = re.compile(r"\$\{?home\}?(?![A-Za-z0-9_])", re.I)
_PWD = re.compile(r"\$\{?pwd\}?(?![A-Za-z0-9_])", re.I)

GLOB_LIMIT = 400


@dataclass
class Token:
    text: str
    quoted: bool = False


@dataclass
class Parsed:
    segments: list = field(default_factory=list)     # each one a list of Token; a new segment after | ; && || newline
    piped: list = field(default_factory=list)        # piped[i]: segment i gets its input from segment i-1
    odd: set = field(default_factory=set)            # why the command is not simple

    @property
    def simple(self) -> bool:
        return not self.odd

    def tokens(self):
        for s in self.segments:
            yield from s


# Where-Object { $_.Length -gt 1MB -and $_.Name -like '*x*' }: compares values only. No calls such as $_.Delete().
_VALUE = r"""(?:\$_(?:\.\w+)*(?![\w.(\[])|'[^']*'|"[^"$`]*"|\d+(?:\.\d+)?(?:kb|mb|gb|tb)?(?![\w.(])|\$(?:true|false|null)\b)"""
_COMPARE = r"-[ci]?(?:eq|ne|gt|ge|lt|le|like|notlike|match|notmatch|contains|notcontains|in|notin|and|or)\b"
_FILTER = re.compile(r"(?<![\w-])(where-object|where|\?)\s*\{\s*(?:-not\s+)?" + _VALUE + r"(?:\s*" + _COMPARE +
                     r"\s*(?:-not\s+)?" + _VALUE + r")*\s*\}", re.I)


def parse(command: str) -> Parsed:
    command = _FILTER.sub(lambda m: m.group(1) + " ", command)
    p = Parsed()
    seg: list[Token] = []
    buf, quoted, started = "", False, False
    piped_next = False

    def end_token():
        nonlocal buf, quoted, started
        if started:
            seg.append(Token(buf, quoted))
        buf, quoted, started = "", False, False

    def end_segment(pipe=False):
        nonlocal seg, piped_next
        end_token()
        if seg:
            p.segments.append(seg)
            p.piped.append(piped_next)
            seg = []
            piped_next = pipe
        else:
            piped_next = piped_next or pipe

    if any(c in _SMART for c in command):
        p.odd.add("typographic quotes or dashes")
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if c in "'\"":
            j, part = i + 1, ""
            while True:
                if j >= n:
                    p.odd.add("a quote that does not end")
                    break
                if command[j] == c:
                    if j + 1 < n and command[j + 1] == c:       # doubled quote = one quote character
                        part += c
                        j += 2
                        continue
                    break
                if c == '"' and command[j] == "`":
                    p.odd.add("`")
                    j += 1
                    if j < n:
                        part += command[j]
                        j += 1
                    continue
                if c == '"' and command[j] == "$" and j + 1 < n and command[j + 1] == "(":
                    p.odd.add("$(")
                part += command[j]
                j += 1
            buf += part
            quoted = started = True
            i = j + 1
            continue
        if c in "\r\n;":
            end_segment()
        elif c == "|":
            if command[i:i + 2] == "||":
                end_segment()
                i += 1
            else:
                end_segment(pipe=True)
        elif command[i:i + 2] == "&&":
            end_segment()
            i += 1
        elif c.isspace():
            end_token()
        elif c == ",":
            end_token()
        elif c in _ODD:
            p.odd.add(c)
            if c in "[]":           # also used in wildcards: keep it in the word
                buf += c
                started = True
            else:
                end_token()
        else:
            buf += c
            started = True
        i += 1
    end_segment()
    if any(t.text == "--%" for t in p.tokens()):
        p.odd.add("--%")
    return p


def expand(text: str, cwd: Path) -> tuple[str, bool]:
    """Fill in folder variables. Returns (text, fully_known)."""
    def env(m):
        name = m.group(1).lower()
        if name in _PATH_VARS or name == "programfiles(x86)":
            return os.environ.get(m.group(1), m.group(0))
        return m.group(0)
    out = _VAR.sub(env, text)
    out = _HOME.sub(lambda m: str(Path.home()), out)
    out = _PWD.sub(lambda m: str(cwd), out)
    out = _PERCENT_VAR.sub(env, out)
    return out, "$" not in out


def is_url(text: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]+://", text, re.I))


def provider_of(text: str) -> str:
    """'env' for env:NAME, 'hkcu' for hkcu:\\..., '' for normal paths (C:\\...)."""
    m = re.match(r"^([A-Za-z][A-Za-z0-9]+):(?!/)", text)
    return m.group(1).lower() if m else ""


def has_wildcard(text: str) -> bool:
    return any(c in text for c in "*?[")


def operand(tok: Token) -> str:
    """The value in a word: 'C:\\x' for -Path:C:\\x and --output=C:\\x, '' for plain options such as -Recurse."""
    t = tok.text
    if tok.quoted and not t.startswith("-"):
        return t
    if t.startswith("-"):
        m = re.match(r"^--?[\w-]+[:=](.+)$", t, re.S)
        return m.group(1) if m else ""
    if t.startswith("/") and len(t) <= 12 and "/" not in t[1:] and "\\" not in t and "." not in t:
        m = re.match(r"^/[\w-]+:(.+)$", t)            # a switch such as /all or /f
        return m.group(1) if m else ""
    return t


def looks_like_path(text: str) -> bool:
    if not text or is_url(text):
        return False
    return ("\\" in text or "/" in text or bool(re.match(r"^[A-Za-z]:", text)) or text.startswith(("~", "."))
            or has_wildcard(text))


def glob_matches(full: Path, limit: int = GLOB_LIMIT) -> tuple[Path, list[Path], bool]:
    """(folder before the first wildcard, matching items, list is complete)."""
    parts = full.parts
    k = next((i for i, part in enumerate(parts) if has_wildcard(part)), len(parts))
    root = Path(*parts[:k])
    if k == len(parts):
        return root, [root], True
    found = []
    try:
        for m in root.glob(str(Path(*parts[k:]))):
            found.append(m)
            if len(found) >= limit:
                return root, found, False
    except (OSError, ValueError, NotImplementedError, IndexError):
        return root, found, False
    return root, found, True
