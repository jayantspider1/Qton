"""A harmless failure made on purpose, for the learning test.

KIRO is not told about this rule. Its first try fails the check, KIRO reads the reason and repairs the file. The
question is whether a later, fresh session gets it right at the first try because of the lesson KIRO wrote itself.
"""
import json
from pathlib import Path

from kiro.verification import Fact


def check(root: Path, rule: dict) -> list[Fact]:
    out = []
    for p in sorted((root / rule["folder"]).glob("*.json")):
        expected = (f"a top-level key '{rule['key']}' with the value {json.dumps(rule['value'])} (the import program "
                    "refuses every file without it)")
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            value = data.get(rule["key"], "missing") if isinstance(data, dict) else "a list, not an object"
        except ValueError as e:
            value = f"no valid JSON ({e})"
        ok = value == rule["value"]
        out.append(Fact("format", str(p), expected, "exactly that" if ok else f"{rule['key']}: {value}", ok))
    return out
