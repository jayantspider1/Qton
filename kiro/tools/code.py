"""test_code: run a Python file on a COPY in a temporary folder, with a time limit, after your approval.

This keeps test output and accidents away from your files. It is not a sandbox: the program still runs with your
Windows rights. That is why the approval shows its code, and why it counts for exactly this code only.
"""
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from ..security.permissions import network_or_device, resolve_path
from . import proc
from .base import STOPPED, Tool, ToolContext, ToolError, clip, schema, untrusted

MAX_SHOWN = 4800
NEIGHBOURS = {".py", ".txt", ".json", ".csv", ".md", ".ini", ".yaml", ".yml", ".toml"}


def _neighbours(ctx: ToolContext, p: Path) -> list[Path]:
    """Small files next to the program that it may need (other modules, test data)."""
    out = []
    for f in sorted(p.parent.iterdir()):
        if f != p and f.is_file() and f.suffix.lower() in NEIGHBOURS and f.stat().st_size < 1_000_000 and not ctx.hidden(f):
            out.append(f)
    return out[:60]


def _is_test(p: Path, text: str) -> bool:
    return p.name.startswith("test_") or p.stem.endswith("_test") or bool(
        re.search(r"^(import pytest|from pytest)", text, re.M) and re.search(r"^def test_", text, re.M))


def preview_test(ctx: ToolContext, path: str, **_) -> dict:
    if network_or_device(path):
        return {}                                   # the permission check explains it
    p = resolve_path(path)
    if p.suffix.lower() != ".py" or ctx.hidden(p) or not p.is_file():
        return {}
    text = p.read_text(encoding="utf-8", errors="replace")
    if len(text) > MAX_SHOWN:
        text = text[:MAX_SHOWN] + f"\n... [{len(text) - MAX_SHOWN} more characters: open the file to read all of it]"
    return {"show": {"code": text}}


def test_code(ctx: ToolContext, path: str, arguments: list | None = None, typed_input: str = "",
              timeout_seconds: int = 30):
    p = resolve_path(path)
    timeout = max(2, min(int(timeout_seconds), 120))
    python = str(Path(sys.executable).with_name("python.exe"))
    # Nothing about KIRO or Claude is handed to the program.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC", "KIRO", "PYTHON"))}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    folder = Path(tempfile.mkdtemp(prefix="kiro_test_run_"))
    try:
        for f in [p, *_neighbours(ctx, p)]:
            shutil.copy2(f, folder / f.name)
        text = p.read_text(encoding="utf-8", errors="replace")
        if _is_test(p, text):
            cmd = [python, "-s", "-m", "pytest", "-q", "-p", "no:cacheprovider", p.name]
        else:
            cmd = [python, "-s", p.name, *(str(a) for a in arguments or [])]
        r = proc.run(cmd, cwd=str(folder), timeout=timeout, stop=ctx.stop, env=env, typed=typed_input)
        made = sorted(f.name for f in folder.iterdir() if f.name != p.name and not (p.parent / f.name).exists())
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    out = f"exit code: {r.code}\n--- output ---\n{r.out.strip()}"
    if r.err.strip():
        out += f"\n--- errors ---\n{r.err.strip()}"
    if made:
        out += "\n--- files it made in the test folder (deleted again) ---\n" + ", ".join(made[:20])
    result = untrusted(f"test run of {p.name}", clip(out, 12000))
    if r.ended == "stopped":
        raise ToolError(f"{STOPPED} The test run was ended.\n{result}")
    if r.ended == "timeout":
        raise ToolError(f"The program did not finish within {timeout} seconds and was ended. A program with a window or "
                        f"one that waits for input needs typed_input, or cannot be tested this way.\n{result}")
    if r.code != 0:
        raise ToolError(result)
    return result


TOOLS = [
    Tool("test_code", "Run a Python file you wrote, to prove that it works. It runs on a copy in a separate temporary "
         "folder (with the small files next to it), so your real files are not touched, and its output and exit code "
         "come back. Files named test_*.py run with pytest. The user approves it. Use typed_input for programs that "
         "ask questions with input().",
         schema({"path": {"type": "string", "description": "The .py file"},
                 "arguments": {"type": "array", "items": {"type": "string"}},
                 "typed_input": {"type": "string", "description": "Lines the program gets as keyboard input"},
                 "timeout_seconds": {"type": "integer", "description": "Default 30, at most 120"}}, ["path"]),
         test_code, preview_test),
]
