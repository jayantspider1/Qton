import subprocess
import sys
import threading

from kiro.paths import APP_DIR
from kiro.single_instance import SingleInstance

HOLD = ("import sys; from kiro.single_instance import SingleInstance as S; s = S(sys.argv[1], 'KIRO test title');\n"
        "print(s.acquire(), flush=True); sys.stdin.read()")


def test_second_start_is_refused_and_free_again_after_a_crash(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(tmp_path)], cwd=str(APP_DIR), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "True"
        second = SingleInstance(tmp_path, "KIRO test title")
        assert not second.acquire(0.2)
        assert second.start_or_show(patience=0.5) == "hidden"       # running, but no window with that title
        other = SingleInstance(tmp_path / "other", "KIRO test title")
        assert other.acquire()                                      # another data folder is another KIRO
        other.release()
        threading.Timer(1.0, p.kill).start()                        # the first KIRO crashes
        assert second.start_or_show(patience=10) == "start"
        second.release()
    finally:
        p.kill()


def test_closing_hides_the_window_then_ends_cleanly(tmp_path, settings, tmp_root):
    """The X button used to freeze the window for seconds and crash at the end (found 11 Dec 2026)."""
    import time

    from kiro.app import KiroApp
    from kiro.memory.store import Store
    from tests.test_learning_loop import FakeBrain

    class Window:
        calls = []

        def hide(self):
            self.calls.append("hide")

        def destroy(self):
            self.calls.append("destroy")

        def evaluate_js(self, code):
            self.calls.append("js")
    w, brain = Window(), FakeBrain([])
    brain.close = lambda: None
    app = KiroApp(lambda: w, brain=brain, settings=settings, store=Store(tmp_path / "k.db"))
    t0 = time.monotonic()
    assert app.on_closing() is False and w.calls[0] == "hide"       # returns at once, the window waits
    app.emit("notice", {"text": "x"})
    while not app.closed and time.monotonic() - t0 < 5:
        time.sleep(0.02)
    time.sleep(0.05)
    assert app.closed and w.calls == ["hide", "destroy"], "nothing may talk to a window that is closing"
    assert app.on_closing() is True
