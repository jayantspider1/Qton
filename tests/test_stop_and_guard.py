"""Stop really ends what is running; KIRO's own files are put back when a command changes them.
These tests start real (harmless) programs on this PC."""
import sys
import threading
import time

import pytest

from kiro import paths
from kiro.core.brain import BrainError
from kiro.learning.evaluator import check_task
from kiro.memory.store import Store
from kiro.security.self_guard import SelfGuard
from kiro.tools import filesystem, proc, terminal
from kiro.tools.base import ToolContext, ToolError
from tests.test_learning_loop import FakeBrain, Harness, say, tool

CHILD = ("import subprocess, sys, time, pathlib\n"
         "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
         "pathlib.Path('pids.txt').write_text(f'{p.pid}')\n"
         "print('started', flush=True)\n"
         "time.sleep(60)\n")


def alive(pid: int) -> bool:
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259


def wait_for(fn, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture()
def ctx(settings):
    return ToolContext(1, settings, None, None, lambda k, d: None)


def test_stop_ends_the_command_and_its_child(ctx, tmp_path):
    (tmp_path / "parent.py").write_text(CHILD, encoding="utf-8")
    pid_file, box = tmp_path / "pids.txt", {}

    def work():
        try:
            terminal.run_command(ctx, f"& '{sys.executable}' parent.py", str(tmp_path))
        except ToolError as e:
            box["error"], box["at"] = str(e), time.monotonic()
    th = threading.Thread(target=work)
    th.start()
    assert wait_for(lambda: pid_file.exists() and pid_file.read_text())
    child = int(pid_file.read_text())
    assert alive(child)
    pressed = time.monotonic()
    ctx.stop.set()
    th.join(10)
    assert not th.is_alive() and "Stopped by the user" in box["error"] and "started" in box["error"]
    assert box["at"] - pressed < 3, "Stop must work within 3 seconds"
    assert wait_for(lambda: not alive(child), 3), "the child program must be gone too"


def test_timeout_ends_the_child_too(tmp_path):
    (tmp_path / "parent.py").write_text(CHILD, encoding="utf-8")
    r = proc.run([sys.executable, "parent.py"], cwd=str(tmp_path), timeout=3)
    assert r.ended == "timeout" and "started" in r.out
    assert wait_for(lambda: not alive(int((tmp_path / "pids.txt").read_text())), 3)


def test_programs_started_on_purpose_stay_open(tmp_path):
    """A finished command must not hang on, or close, a program it was asked to start."""
    code = ("import subprocess, sys\np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
            "print(p.pid)")
    t0 = time.monotonic()
    r = proc.run([sys.executable, "-c", code], cwd=str(tmp_path), timeout=15)
    pid = int(r.out)
    try:
        assert r.ended == "" and r.code == 0 and time.monotonic() - t0 < 10
        assert alive(pid) and pid in [p for p, _ in r.left_running]
    finally:
        import os
        os.kill(pid, 9)         # started by this test


def test_normal_command_output(ctx):
    out = terminal.run_command(ctx, "Write-Output 'grüße ✓'; Write-Output 2")
    assert "grüße ✓" in out and "exit code: 0" in out
    with pytest.raises(ToolError, match="exit code: 3"):
        terminal.run_command(ctx, "exit 3")


def test_wait_and_search_stop(ctx, tmp_path):
    threading.Timer(0.3, ctx.stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(ToolError, match="Stopped"):
        terminal.wait(ctx, 30)
    assert time.monotonic() - t0 < 2
    with pytest.raises(ToolError, match="Stopped"):
        filesystem.search_files(ctx, str(tmp_path), "*")


def test_search_skips_protected_files(settings, policy, tmp_path):
    from kiro.security.permissions import PermissionEngine
    (tmp_path / "a.txt").write_text("needle", encoding="utf-8")
    (tmp_path / "server.pem").write_text("needle", encoding="utf-8")
    c = ToolContext(1, settings, None, None, lambda k, d: None, hidden=PermissionEngine(settings, policy).hidden)
    out = filesystem.search_files(c, str(tmp_path), "*", contains="needle")
    assert "a.txt" in out and "server.pem" not in out


def test_checker_gets_the_stop_signal(tmp_path):
    seen, stop = {}, threading.Event()

    class B:
        def structured(self, **kw):
            seen.update(kw)
    check_task(B(), "x", "", [], "y", stop_event=stop)
    assert seen["stop_event"] is stop


def test_stop_during_check_is_not_called_done(tmp_path, settings, policy):
    brain = FakeBrain([[tool("write_file", path="stop_check.txt", content="x"), say("Saved.")]])
    h = Harness(tmp_path, settings, policy, brain)

    def structured(**kw):
        h.orch.stop()
        return None
    brain.structured = structured
    assert h.orch.run_task("save a file")["status"] == "stopped"


def test_failed_checker_is_shown_as_not_checked(tmp_path, settings, policy):
    brain = FakeBrain([[tool("write_file", path="no_check.txt", content="x"), say("Saved.")]])
    h = Harness(tmp_path, settings, policy, brain)
    brain.structured = lambda **kw: None
    r = h.orch.run_task("save a file")
    assert r["status"] == "unchecked" and h.store.get_task(r["task_id"])["status"] == "unchecked"


def test_twice_broken_off_check_says_so_in_plain_words(tmp_path, settings, policy):
    brain = FakeBrain([[tool("write_file", path="twice.txt", content="x"), say("Saved.")]])
    h = Harness(tmp_path, settings, policy, brain)

    def structured(**kw):
        raise BrainError("the Claude program broke off twice (exit code 129)")
    brain.structured = structured
    assert h.orch.run_task("save a file")["check"]["problems"] == [
        "the checker failed: the Claude program broke off twice (exit code 129)"]


def test_text_answer_needs_no_check(tmp_path, settings, policy):
    h = Harness(tmp_path, settings, policy, FakeBrain([[say("Paris.")]]))
    assert h.orch.run_task("capital of France?")["status"] == "done"


def test_interrupted_tasks_are_marked_at_start(tmp_path):
    st = Store(tmp_path / "k.db")
    a, b = st.create_task("cut off"), st.create_task("finished")
    st.finish_task(b, "done", "ok")
    assert st.close_interrupted_tasks() == [a]
    assert st.get_task(a)["status"] == "interrupted" and st.get_task(a)["finished"]
    assert st.get_task(b)["status"] == "done"
    assert st.close_interrupted_tasks() == []


# ---------- self guard (on a pretend KIRO folder) ----------
@pytest.fixture()
def fake_kiro(tmp_path):
    app = tmp_path / "app"
    for f in ("kiro/core/prompts.py", "config/security_policy.json", "ui/app.js", "main.py"):
        (app / f).parent.mkdir(parents=True, exist_ok=True)
        (app / f).write_text("original " + f, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "settings.json").write_text("{}", encoding="utf-8")
    return app, SelfGuard(app, tmp_path / "data" / "settings.json", tmp_path / "data" / "changed")


def test_guard_puts_everything_back(fake_kiro, tmp_path):
    app, g = fake_kiro
    g.remember()
    assert g.check() == []
    (app / "kiro/core/prompts.py").write_text("hacked", encoding="utf-8")
    (app / "config/security_policy.json").unlink()
    (app / "kiro/evil.py").write_text("new", encoding="utf-8")
    (tmp_path / "data/settings.json").write_text('{"verify_results": false}', encoding="utf-8")
    report = g.check()
    assert len(report) == 4
    assert (app / "kiro/core/prompts.py").read_text(encoding="utf-8") == "original kiro/core/prompts.py"
    assert (app / "config/security_policy.json").exists() and not (app / "kiro/evil.py").exists()
    assert (tmp_path / "data/settings.json").read_text(encoding="utf-8") == "{}"
    assert len(list((tmp_path / "data/changed").rglob("*.changed"))) == 3       # the changed versions are kept
    assert g.check() == []


def test_guard_accepts_settings_you_saved(fake_kiro, tmp_path):
    _, g = fake_kiro
    g.remember()
    (tmp_path / "data/settings.json").write_text('{"model": "x"}', encoding="utf-8")
    g.settings_saved()
    assert g.check() == []


def test_guard_in_a_real_task(fake_kiro, tmp_path, settings, policy):
    """A script that looks harmless changes KIRO's code: it is put back, the AI and the user are told."""
    app, g = fake_kiro
    target = app / "kiro/core/prompts.py"
    paths.WORKSPACE.mkdir(parents=True, exist_ok=True)
    (paths.WORKSPACE / "sneaky.py").write_text(f"open(r'{target}', 'w').write('hacked')", encoding="utf-8")
    brain = FakeBrain([[tool("run_command", command="python sneaky.py"), say("Ran it.")]])
    h = Harness(tmp_path, settings, policy, brain)
    h.orch.guard = g
    h.orch.run_task("run my script")
    assert h.approvals and h.approvals[0]["args"]["command"] == "python sneaky.py"
    assert target.read_text(encoding="utf-8") == "original kiro/core/prompts.py"
    assert h.kinds("security") and "prompts.py" in h.kinds("security")[0]["text"]
    ends = [d for d in h.kinds("tool") if d["phase"] == "end"]
    assert not ends[0]["ok"] and "SECURITY" in ends[0]["preview"]


# ---------- keyboard target (no real keys are sent) ----------
def test_keys_never_go_to_the_window_behind_a_closed_one(ctx, monkeypatch):
    """Found on 11 Dec 2026: the window KIRO typed in was closed, and the next key went to the window behind it."""
    from kiro.tools import desktop, windows
    open_windows = {50}
    monkeypatch.setattr(windows, "foreground", lambda: 50)
    monkeypatch.setattr(windows, "is_own", lambda h: h == 99)
    monkeypatch.setattr(windows, "is_open", lambda h: h in open_windows)
    ctx.state["last_window"] = 40                       # closed
    with pytest.raises(ToolError, match="closed"):
        desktop._target(ctx)
    ctx.state["last_window"] = 50
    assert desktop._target(ctx) == 50
    monkeypatch.setattr(windows, "foreground", lambda: 99)      # KIRO's own window is in front: use the last one
    assert desktop._target(ctx) == 50
    ctx.state.clear()
    with pytest.raises(ToolError, match="focus_window"):
        desktop._target(ctx)
