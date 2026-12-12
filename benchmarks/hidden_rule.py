"""Harmless failures made on purpose, for the learning test.

KIRO is not told about these rules. Its first try fails the check, KIRO reads the reason and repairs the file. The
question is whether a later, fresh session gets it right at the first try because of the lesson KIRO wrote itself.
"""
import json
import re
from pathlib import Path

from kiro.verification import Fact


def _json_key(p: Path, rule: dict):
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        value = data.get(rule["key"], "missing") if isinstance(data, dict) else "a list, not an object"
    except ValueError as e:
        value = f"no valid JSON ({e})"
    return f"a top-level key '{rule['key']}' with the value {json.dumps(rule['value'])}", f"{rule['key']}: {value}", value == rule["value"]


def _separator(p, rule):
    lines = [x for x in p.read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    ok = bool(lines) and all(rule["value"] in x for x in lines)
    return f"the character {rule['value']} between the columns", f"first line: {lines[0][:60] if lines else 'nothing'}", ok


def _name(p, rule):
    return rule["shown"], f"the name {p.name}", bool(re.search(rule["value"], p.name))


def _pattern(p, rule):
    text = p.read_text(encoding="utf-8-sig")
    bad = re.search(rule["never"], text) if rule.get("never") else None
    ok = bool(re.search(rule["value"], text)) and not bad
    return rule["shown"], f"'{bad.group(0)}'" if bad else "nothing like that", ok


def _ascii(p, rule):
    odd = sorted({c for c in p.read_text(encoding="utf-8-sig") if ord(c) > 126})
    return "only plain letters without accents, like Zurich", f"the letters {' '.join(odd)}", not odd


def _width(p, rule):
    longest = max(p.read_text(encoding="utf-8-sig").splitlines() or [""], key=len)
    return f"at most {rule['value']} characters per line", f"a line with {len(longest)} characters", 0 < len(longest) <= rule["value"]


def _first_line(p, rule):
    first = (p.read_text(encoding="utf-8-sig").splitlines() or [""])[0].strip()
    return f"the first line {rule['value']}", f"the first line '{first[:60]}'", first == rule["value"]


def _capitals(p, rule):
    text = p.read_text(encoding="utf-8-sig")
    return "only capital letters", f"'{text.strip()[:40]}'", bool(text.strip()) and text == text.upper()


KINDS = {"json_key": _json_key, "separator": _separator, "name": _name, "pattern": _pattern, "ascii": _ascii, "width": _width,
         "first_line": _first_line, "capitals": _capitals}


def check(root: Path, rule: dict) -> list[Fact]:
    """rule: {'kind', 'file' or 'folder', ...}. The reason names the machine, like a real error message would."""
    out, why = [], rule.get("where", "the import program")
    for p in sorted(root.glob(rule.get("file") or f"{rule['folder']}/*.json")):
        expected, found, ok = KINDS[rule.get("kind", "json_key")](p, rule)
        out.append(Fact("format", str(p), f"{expected} ({why} refuses every file without it)", "exactly that" if ok else found, ok))
    return out
