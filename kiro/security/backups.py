"""Rollback support: every file change KIRO makes can be undone from the window."""
import json
import shutil
import threading
import time
from pathlib import Path

MAX_BACKUP_BYTES = 200 * 1024 * 1024  # files bigger than this are not copied (moves can still be undone)
_lock = threading.Lock()


class Backups:
    def __init__(self, backup_dir: Path):
        self.dir = Path(backup_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index = self.dir / "index.jsonl"

    def _copy(self, src: Path) -> str:
        if not src.exists() or not src.is_file() or src.stat().st_size > MAX_BACKUP_BYTES:
            return ""
        slot = self.dir / time.strftime("%Y%m%d_%H%M%S") / f"{time.time_ns()}"
        slot.mkdir(parents=True, exist_ok=True)
        dst = slot / src.name
        shutil.copy2(src, dst)
        return str(dst)

    def record(self, action: str, task_id: int | None, path: Path, new_path: Path | None = None,
               existed_before: bool = True) -> dict:
        """Call BEFORE changing the file. action: write | move | delete | create."""
        entry = {
            "id": time.time_ns(), "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "task_id": task_id,
            "action": action, "path": str(path), "new_path": str(new_path) if new_path else "",
            "existed_before": existed_before,
            "backup": self._copy(Path(path)) if action in ("write", "delete") and existed_before else "",
            "undone": False,
        }
        with _lock, open(self.index, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return entry

    def _all(self) -> list[dict]:
        if not self.index.exists():
            return []
        out = []
        for ln in self.index.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
        return out

    def of_tasks(self, task_ids) -> list[dict]:
        return [e for e in self._all() if e.get("task_id") in task_ids]

    def older_than(self, day: str) -> list[dict]:
        return [e for e in self._all() if e.get("ts", "") < day]

    def remove(self, entries: list[dict]) -> int:
        """Deletes these saved versions for good. Undo is then no longer possible for them."""
        gone = {e["id"] for e in entries}
        if not gone:
            return 0
        with _lock:
            for e in entries:
                p = Path(e["backup"]) if e.get("backup") else None
                if p and self.dir.resolve() in p.resolve().parents:          # never anything outside KIRO's own folder
                    shutil.rmtree(p.parent, ignore_errors=True)
                    if p.parent.parent.is_dir() and not any(p.parent.parent.iterdir()):
                        p.parent.parent.rmdir()
            self.index.write_text("".join(json.dumps(x) + "\n" for x in self._all() if x["id"] not in gone), encoding="utf-8")
        return len(gone)

    def recent(self, n: int = 50) -> list[dict]:
        return list(reversed(self._all()))[:n]

    def undo(self, entry_id: int) -> str:
        with _lock:
            entries = self._all()
            match = [e for e in entries if e["id"] == entry_id]
            if not match:
                return "Nothing to undo."
            e = match[0]
            if e.get("undone"):
                return "Already undone."
            path, new_path, backup = Path(e["path"]), Path(e["new_path"]) if e["new_path"] else None, e["backup"]
            if e["action"] == "move" and new_path:
                if not new_path.exists():
                    return f"Cannot undo: {new_path} no longer exists."
                if path.exists():
                    return f"Cannot undo: {path} exists again; not overwriting it."
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(new_path), str(path))
                msg = f"Moved back to {path}"
            elif e["action"] == "write" and not e.get("existed_before"):
                if path.exists():
                    from send2trash import send2trash
                    send2trash(str(path))
                msg = f"Removed the new file {path} (it is in the Recycle Bin)."
            elif backup and Path(backup).exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup, path)
                msg = f"Restored {path} from backup."
            else:
                return ("No backup copy was kept (file was too big). For a delete, restore it from the "
                        "Recycle Bin.")
            e["undone"] = True
            self.index.write_text("".join(json.dumps(x) + "\n" for x in entries), encoding="utf-8")
            return msg
