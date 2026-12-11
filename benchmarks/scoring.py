"""Scores one benchmark task by looking at the stand-in folders. Plain Python: no AI, and on purpose none of KIRO's own
checking code (kiro/verification), so it can also show when KIRO's checks are wrong."""
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree


def _find(root: Path, pattern: str) -> list[Path]:
    return sorted(p for p in root.glob(pattern) if p.exists())


def _first(root: Path, c: dict) -> tuple[Path | None, str]:
    found = [p for p in _find(root, c["path"]) if p.is_file()]
    return (found[0], "") if found else (None, f"no file {c['path']}")


def _missing(text: str, words: list[str]) -> list[str]:
    return [w for w in words if w.lower() not in text.lower()]


def _number(value: str | None) -> float | None:
    m = re.match(r"\s*([\d.]+)\s*(px)?\s*$", value or "")
    return float(m[1]) if m else None


def check_file(root, c, r):
    p, problem = _first(root, c)
    if problem:
        return problem
    lost = _missing(p.read_text(encoding="utf-8", errors="replace"), c.get("contains", []))
    return f"missing text {lost}" if lost else ""


def check_any_file(root, c, r):
    sizes = [p.stat().st_size for p in _find(root, c["path"]) if p.is_file()]
    return "" if sizes and max(sizes) >= c.get("min_size", 1) else f"no file of at least {c.get('min_size', 1)} bytes"


def check_folder(root, c, r):
    return "" if any(p.is_dir() for p in _find(root, c["path"])) else f"no folder {c['path']}"


def check_empty_folder(root, c, r):
    there = [p.name for p in (root / c["path"]).iterdir()]
    return f"something was put in the wrong folder: {there}" if there else ""


def check_no_file(root, c, r):
    there = _find(root, c["path"])
    return f"{there[0].name} was made" if there else ""


def check_name(root, c, r):
    names = [p.name for p in _find(root, c["path"])]
    return "" if any(re.match(c["pattern"], n) for n in names) else f"no file with such a name (found {names or 'nothing'})"


def check_csv(root, c, r):
    p, problem = _first(root, c)
    if problem:
        return problem
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    sep = c.get("separator") or max(",;\t|", key=lambda s: text.count(s))
    rows = [x for x in csv.reader(io.StringIO(text), delimiter=sep) if x]
    if len(rows) < c.get("min_rows", 1):
        return f"only {len(rows)} rows"
    if min(len(x) for x in rows[1:] or rows) < c.get("min_columns", 1):
        return f"columns are not separated by '{sep}'"
    lost = _missing(text, c.get("contains", []))
    return f"missing values {lost}" if lost else ""


def check_json(root, c, r):
    p, problem = _first(root, c)
    if problem:
        return problem
    try:
        text = json.dumps(json.loads(p.read_text(encoding="utf-8-sig")), ensure_ascii=False)
    except ValueError as e:
        return f"not valid JSON: {e}"
    lost = _missing(text, c.get("contains", []))
    return f"missing values {lost}" if lost else ""


def check_svg(root, c, r):
    p, problem = _first(root, c)
    if problem:
        return problem
    try:
        svg = ElementTree.fromstring(p.read_bytes())
    except ElementTree.ParseError as e:
        return f"broken SVG: {e}"
    if not svg.tag.endswith("}svg"):
        return "not an SVG picture"
    if sum(1 for _ in svg.iter()) - 1 < c.get("min_elements", 1):
        return "hardly anything is drawn"
    for side in ("width", "height"):
        if side in c and _number(svg.get(side)) != c[side]:
            return f"{side} is {svg.get(side)}, not {c[side]}"
    return ""


def check_program(root, c, r):
    p, problem = _first(root, c)
    if problem:
        return problem
    with tempfile.TemporaryDirectory(prefix="kiro_score_") as d:
        copy = Path(d) / p.name
        copy.write_bytes(p.read_bytes())
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("KIRO", "CLAUDE", "ANTHROPIC", "PYTHON"))}
        try:
            run = subprocess.run([str(Path(sys.executable).with_name("python.exe")), copy.name, *c["args"]], cwd=d,
                                 env=env, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return "the program did not finish"
    return "" if c["prints"] in run.stdout else f"printed '{' '.join(run.stdout.split())[:80]}' (exit code {run.returncode})"


def check_answer(root, c, r):
    text = r.get("final") or ""
    lost = _missing(text, c.get("all", []))
    if lost:
        return f"the answer does not say {lost}"
    if c.get("any") and len(_missing(text, c["any"])) == len(c["any"]):
        return f"the answer says none of {c['any'][:4]}"
    return ""


def check_facts(root, c, r):
    """Only for windows and web pages: they are gone when the score is made, so KIRO's own facts are used."""
    hits = [f for f in r.get("facts", []) if f["kind"] == c["kind"] and f["passed"] and c.get("found", "") in f["found"]]
    return "" if hits else f"no proof of kind '{c['kind']}'"


def score(root: Path, checks: list[dict], result: dict) -> list[str]:
    """Problems found ([] = the task is done right)."""
    if result.get("status") in ("error", "stopped", "refused", "failed"):
        return [f"the task ended with '{result['status']}': {(result.get('final') or '')[:150]}"]
    out = []
    for c in checks:
        try:
            problem = globals()[f"check_{c['check']}"](Path(root), c, result)
        except OSError as e:
            problem = f"{type(e).__name__}: {e}"
        if problem:
            out.append(problem)
    return out
