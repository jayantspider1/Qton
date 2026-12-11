"""Saves what Claude used for each task: the work itself, the checks, and the learning calls.

The numbers are Claude's own (from the answer of each request). A request that was cut off by Stop or by an error
reports no numbers, so it is not counted.
"""
PURPOSES = ("work", "check", "learn")
KEYS = ("input", "output", "cache_read", "cache_write", "requests")


class TokenTracker:
    def __init__(self, store, brain, settings):
        self.store, self.brain, self.settings = store, brain, settings

    def discard(self):
        """Forget notes that belong to no task (for example a request that was still running when you pressed Stop)."""
        take = getattr(self.brain, "take_usage", None)
        if take:
            take()

    def collect(self, task_id: int, purpose: str, fallback: dict | None = None):
        """Take over what the brain noted since the last call. fallback: for brains that do not note anything."""
        take = getattr(self.brain, "take_usage", None)
        entries = take() if take else ([{"usage": fallback, "seconds": 0}] if fallback else [])
        for e in entries:
            if any((e["usage"] or {}).get(k) for k in KEYS):
                self.store.add_usage(task_id, purpose, e["usage"], e.get("model") or self.settings.get("model", ""),
                                     e.get("seconds", 0))

    def total(self, task_id: int) -> dict:
        rows = self.store.task_usage(task_id)
        return {k: sum(r[k] or 0 for r in rows) for k in KEYS}
