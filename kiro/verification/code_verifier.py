"""Programs: does the code compile, and how did its last run end? Compiling only reads the file; it runs nothing."""
import re
from pathlib import Path

from ..security.permissions import resolve_path
from .evidence import Evidence
from .facts import Fact

_EXIT = re.compile(r"exit code: (-?\d+)")
_SCRIPT = re.compile(r"\"[^\"]+\.py\"|'[^']+\.py'|[^\s\"';|&<>()]+\.py\b", re.I)


def exit_code(output: str) -> int | None:
    m = _EXIT.search(output or "")
    return int(m[1]) if m else None


def scripts_in(tool: str, args: dict) -> list[Path]:
    if tool == "test_code":
        return [resolve_path(args.get("path", ""))]
    base = resolve_path(args["working_folder"]) if args.get("working_folder") else None
    return [resolve_path(m.strip("\"'"), base) for m in _SCRIPT.findall(str(args.get("command", "")))]


def check_code(ev: Evidence, made: list[Path]) -> list[Fact]:
    out = []
    for p in made:
        if p.suffix.lower() not in (".py", ".pyw") or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        expected = "Python code without syntax errors"
        try:
            compile(p.read_bytes(), str(p), "exec", dont_inherit=True)
            out.append(Fact("code", str(p), expected, "it compiles", True))
        except (SyntaxError, ValueError) as e:
            where = f" in line {e.lineno}" if getattr(e, "lineno", None) else ""
            out.append(Fact("code", str(p), expected, f"{type(e).__name__}{where}: {getattr(e, 'msg', e)}", False))
            continue
        written = ev.files[p].n if p in ev.files else 0
        runs = [r for r in ev.runs if p in r.files and r.n > written]
        if not runs:
            out.append(Fact("run", str(p), "a test run", "it was never run in this form", None))
        else:
            last = runs[-1]
            found = f"exit code {last.code}" if last.code is not None else "the run was cut off or refused"
            out.append(Fact("run", str(p), "its last run ends without an error", found, last.ok and last.code == 0))
    return out
