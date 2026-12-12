"""Execution log (one JSON line per tool call). KIRO only adds to it and its tools cannot write here. Lines go away only when you
delete a chat for good or when they are older than the keeping time you chose."""
import json
import threading
import time
from pathlib import Path

from ..privacy.redact import clean

_lock = threading.Lock()


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.hide_private = lambda: True

    def write(self, **entry):
        entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        line = json.dumps(clean(entry) if self.hide_private() else entry, ensure_ascii=False, default=str)
        with _lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def all(self) -> list[dict]:
        return self.tail(10 ** 9)

    def remove(self, wanted) -> int:
        """Takes out the lines for which wanted(entry) is true. Returns how many."""
        with _lock:
            if not self.path.exists():
                return 0
            keep, gone = [], 0
            for ln in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    out = bool(wanted(json.loads(ln)))
                except json.JSONDecodeError:
                    out = False
                gone += out
                keep += [] if out else [ln]
            if gone:
                new = self.path.with_suffix(".new")
                new.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
                new.replace(self.path)
            return gone

    def tail(self, n: int = 200) -> list[dict]:
        if not self.path.exists():
            return []
        with _lock, open(self.path, "r", encoding="utf-8") as f:
            lines = f.readlines()[-n:]
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
        return out
