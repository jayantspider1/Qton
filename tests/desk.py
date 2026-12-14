"""Practice windows on a second Windows desktop that nobody sees, so these tests never disturb you and also work while the PC is locked.
The mouse and the keyboard only exist on your own desktop, so tests here only use the direct commands."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parent.parent / "benchmarks"
sys.path.insert(0, str(BENCH))
import practice_apps  # noqa: E402

SLOW = {a for name, apps in practice_apps.MORE.items() if name in ("Practice3.cs", "Practice5.cs") or name[8:-3].isdigit() and int(name[8:-3]) >= 7 for a in apps}        # WPF needs longer to start


def use(tmp_path: Path, apps: list[str] | str, steps: list, seconds: int = 120) -> tuple[list[dict], dict]:
    """(what each tool call gave, {window: what its program wrote down})"""
    win32service = pytest.importorskip("win32service")
    import win32event
    import win32process
    apps = [apps] if isinstance(apps, str) else apps
    name = f"kiro_test_{os.getpid()}_{time.time_ns()}"              # with the process: test groups can run at the same time
    hidden = win32service.CreateDesktop(name, 0, 0x10000000, None)

    def start(args):
        info = win32process.STARTUPINFO()
        info.lpDesktop = name
        return win32process.CreateProcess(None, subprocess.list2cmdline(args), None, None, False, 0x08000000, None, None, info)
    files = {a: tmp_path / f"{a}.txt" for a in apps}
    started = [start(practice_apps.command(a, files[a])) for a in apps]
    try:
        time.sleep(2.5 if len(apps) > 1 or apps[0] in SLOW else 1.5)
        todo, done = tmp_path / "steps.json", tmp_path / "result.json"
        todo.write_text(json.dumps(steps), encoding="utf-8")
        runner = start([str(Path(sys.executable).with_name("python.exe")), "-B", "-W", "ignore", "-X", "utf8", str(Path(__file__).with_name("desk_runner.py")), str(todo), str(done)])
        waited = win32event.WaitForSingleObject(runner[0], seconds * 1000)
        if waited != 0:
            win32process.TerminateProcess(runner[0], 1)
        assert waited == 0, "the steps took too long"
        time.sleep(0.3)
        out = json.loads(done.read_text(encoding="utf-8"))
        assert not [x for x in out if x.get("status") == "crashed"], [x["text"] for x in out if x.get("status") == "crashed"]
        facts = {a: dict(x.split("=", 1) for x in f.read_text(encoding="utf-8-sig").splitlines() if "=" in x) if f.exists() else {} for a, f in files.items()}
        return out, facts
    finally:
        for p in started:
            try:
                win32process.TerminateProcess(p[0], 0)
            except Exception:
                pass
        hidden.CloseDesktop()


def show(out: list[dict]) -> str:
    return "\n".join(f"{x['tool']} {x.get('args')} -> {x.get('level')} {x.get('status')}: {str(x.get('text') or x.get('reason'))[:400]}" for x in out)
