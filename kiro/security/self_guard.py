"""KIRO can never change its own code, security policy or settings.

The permission engine already refuses every path inside KIRO's folders. This guard is the second lock: a script or
program can do things its command text does not show. So KIRO looks at its own files before an approved command, and
again after it and at the end of the task. Anything that changed is put back, and you are told.
"""
import time
from pathlib import Path

from .permissions import is_under

WATCHED_FOLDERS = ("kiro", "ui", "config", "tests", "benchmarks")
WATCHED_SUFFIXES = (".py", ".bat", ".ps1", ".txt", ".json")       # files next to main.py


class SelfGuard:
    def __init__(self, app_dir: Path, settings_path: Path, quarantine: Path):
        self.app_dir = Path(app_dir)
        self.settings_path = Path(settings_path)
        self.quarantine = Path(quarantine)          # changed versions are kept here, nothing is thrown away
        self._before: dict[Path, bytes] | None = None

    def _files(self):
        for name in WATCHED_FOLDERS:
            folder = self.app_dir / name
            if folder.is_dir():
                yield from (p for p in folder.rglob("*") if p.is_file() and not self._report(p))
        if self.app_dir.is_dir():
            yield from (p for p in self.app_dir.iterdir() if p.is_file() and p.suffix.lower() in WATCHED_SUFFIXES)
        if self.settings_path.is_file():
            yield self.settings_path

    def _report(self, p: Path) -> bool:
        """Benchmark reports are results, not program code: a benchmark may write one while KIRO works."""
        return is_under(p, self.app_dir / "benchmarks" / "reports")

    @staticmethod
    def _cache(p: Path) -> bool:
        return "__pycache__" in p.parts

    def _read_all(self) -> dict[Path, bytes]:
        out = {}
        for p in self._files():
            try:
                out[p] = p.read_bytes()
            except OSError:
                pass
        return out

    # ---------- used by the orchestrator ----------
    def remember(self):
        """Call right before a command runs. The first call in a task counts until forget()."""
        if self._before is None:
            self._before = self._read_all()

    def forget(self):
        self._before = None

    def settings_saved(self):
        """You changed the settings in the window while a command was running: that is fine."""
        if self._before is not None and self.settings_path.is_file():
            self._before[self.settings_path] = self.settings_path.read_bytes()

    def check(self) -> list[str]:
        """Put back everything that changed. Returns one line per file ([] = nothing changed)."""
        if self._before is None:
            return []
        before, now, report = self._before, self._read_all(), []
        for p in sorted(set(before) | set(now)):
            old, new = before.get(p), now.get(p)
            if old == new:
                continue
            if self._cache(p):                      # Python's own cache: remove it, Python makes it again
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            try:
                if new is not None:
                    self._keep(p, new)
                if old is None:
                    p.unlink()
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(old)
                what = "added and removed again" if old is None else \
                    ("deleted and put back" if new is None else "changed and put back")
            except OSError as e:
                what = f"changed and COULD NOT be put back ({type(e).__name__}). Restore it from a backup"
            report.append(f"{self._name(p)}: {what}")
        return report

    def _name(self, p: Path) -> str:
        return str(p.relative_to(self.app_dir)) if p.is_relative_to(self.app_dir) else p.name

    def _keep(self, p: Path, content: bytes):
        slot = self.quarantine / time.strftime("%Y%m%d_%H%M%S")
        slot.mkdir(parents=True, exist_ok=True)
        (slot / (self._name(p).replace("\\", "__").replace("/", "__") + ".changed")).write_bytes(content)
