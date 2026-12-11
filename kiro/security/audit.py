"""Append-only execution log (one JSON line per tool call). KIRO's tools cannot write here."""
import json
import threading
import time
from pathlib import Path

_lock = threading.Lock()


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, **entry):
        entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        line = json.dumps(entry, ensure_ascii=False, default=str)
        with _lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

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
