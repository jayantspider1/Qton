"""How long chats are kept, and deleting for good.

Nothing is removed unless you choose a keeping time or press "Delete for good". Lessons always stay (they have their own
Delete button). What "for good" means: the rows are overwritten in the database, Claude's saved conversation and the lines in
the execution log are removed. Copies outside KIRO's control (your OneDrive, Windows backups) are not reached.
"""
import json
import shutil
import sqlite3
import time
from pathlib import Path

DAY = 86400
CHOICES = (0, 365, 90, 30)          # days; 0 = keep everything


def _sessions(projects: Path) -> dict[str, list[Path]]:
    """Claude's saved conversations on this PC: name -> files and folders that belong to it."""
    out: dict[str, list[Path]] = {}
    for f in Path(projects).glob("*/*"):
        if f.suffix == ".jsonl" or f.is_dir():
            out.setdefault(f.stem if f.suffix == ".jsonl" else f.name, []).append(f)
    return out


def _remove(paths_: list[Path]) -> int:
    n = 0
    for p in paths_:
        try:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            n += 1
        except OSError:
            pass                    # still open somewhere: the next clean-up gets it
    return n


def _check_sessions(store, projects: Path, texts: list[str]) -> list[Path]:
    """Saved conversations of KIRO's checks (older versions kept them). They belong to no chat and are never opened again;
    here those that contain the text of one of these tasks."""
    own = {c["session_id"] for c in store.list_chats(limit=10 ** 6, include_archived=True) if c["session_id"]}
    marks = [json.dumps(" ".join(t.split())[:60], ensure_ascii=False)[1:-1] for t in texts if len(t.strip()) >= 6]
    out = []
    for name, files in _sessions(projects).items():
        if name in own:
            continue
        for f in files:
            if f.suffix == ".jsonl":
                text = f.read_text(encoding="utf-8", errors="ignore")
                if any(m in text for m in marks):
                    out += files
                    break
    return out


class Retention:
    def __init__(self, store, audit, backups, projects: Path):
        self.store, self.audit, self.backups, self.projects = store, audit, backups, Path(projects)

    # ---------- one chat ----------
    def look(self, chat_ids: list[int]) -> dict:
        """What would go. Nothing is changed."""
        tasks = [t for c in chat_ids for t in self.store.chat_tasks(c)]
        ids = {t["id"] for t in tasks}
        files = self._chat_files(chat_ids, tasks)
        copies = self.backups.of_tasks(ids)
        return {"chats": len(chat_ids), "titles": [(self.store.get_chat(c) or {}).get("title", "") for c in chat_ids][:20],
                "tasks": len(tasks), "conversations": len([f for f in files if f.suffix == ".jsonl"]),
                "copies": len(copies), "old_databases": len(self.old_databases())}

    def old_databases(self) -> list[Path]:
        """Full copies made before an update. They still contain what is deleted now."""
        return sorted((self.store.db_path.parent / "db_backups").glob("*.db"))

    def _chat_files(self, chat_ids, tasks) -> list[Path]:
        sessions = _sessions(self.projects)
        names = {c["session_id"] for i in chat_ids if (c := self.store.get_chat(i)) and c["session_id"]}
        return [f for n in names for f in sessions.get(n, [])] + _check_sessions(self.store, self.projects, [t["text"] for t in tasks])

    def delete_chats(self, chat_ids: list[int], copies: bool = False) -> dict:
        """For good. copies: also the saved versions of files that these tasks changed (then Undo no longer works for them)."""
        tasks = [t for c in chat_ids for t in self.store.chat_tasks(c)]
        ids = {t["id"] for t in tasks}
        removed = {"chats": len(chat_ids), "tasks": len(tasks), "conversations": _remove(self._chat_files(chat_ids, tasks))}
        with self.store._lock:
            c = self.store.conn
            c.execute("PRAGMA secure_delete = ON")          # overwrite, do not only mark as free
            marks = [(i,) for i in ids]
            for table in ("steps", "verifications", "ai_usage", "retrievals"):
                c.executemany(f"DELETE FROM {table} WHERE task_id=?", marks)
            # the counts of a lesson stay (it worked 4 times), without the task they came from
            c.executemany("UPDATE lesson_events SET task_id=NULL, detail='' WHERE task_id=?", marks)
            c.executemany("UPDATE memories SET source_task_id=NULL WHERE source_task_id=?", marks)
            c.executemany("DELETE FROM tasks WHERE id=?", marks)
            c.executemany("DELETE FROM chats WHERE id=?", [(i,) for i in chat_ids])
            c.commit()
            self._shrink()
        removed["log_lines"] = self.audit.remove(lambda e: e.get("task_id") in ids)
        removed["copies"] = self.backups.remove(self.backups.of_tasks(ids)) if copies else 0
        return removed

    def _shrink(self):
        """Rewrites the database file, so that no old text is left in free parts of it."""
        try:
            self.store.conn.execute("VACUUM")
            self.store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError:
            pass                    # another program reads it now; secure_delete has already overwritten the rows

    # ---------- the keeping time ----------
    def too_old(self, days: int, now: float | None = None, keep: int | None = None) -> list[int]:
        if not days:
            return []
        limit = (now or time.time()) - days * DAY
        return [c["id"] for c in self.store.list_chats(limit=10 ** 6, include_archived=True) if c["updated"] < limit and c["id"] != keep]

    def look_old(self, days: int, now: float | None = None, keep: int | None = None) -> dict:
        out = self.look(self.too_old(days, now, keep))
        day = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((now or time.time()) - days * DAY)) if days else ""
        out["log_lines"] = sum(e.get("ts", "") < day for e in self.audit.all()) if days else 0
        out["copies"] = len(self.backups.older_than(day)) if days else 0
        return out

    def clean_up(self, days: int, now: float | None = None, keep: int | None = None) -> dict:
        """Removes everything older than the keeping time. Days 0: nothing."""
        if days not in CHOICES or not days:
            return {}
        day = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((now or time.time()) - days * DAY))
        old = self.too_old(days, now, keep)
        out = self.delete_chats(old) if old else {"chats": 0, "tasks": 0, "conversations": 0, "log_lines": 0}
        out["log_lines"] += self.audit.remove(lambda e: e.get("ts", "") < day)
        out["copies"] = self.backups.remove(self.backups.older_than(day))
        return out
