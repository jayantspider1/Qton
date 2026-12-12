"""The life of a lesson: candidate -> you approve it -> it is used -> you keep, change or archive it.

Two things are kept strictly apart:
  approved  = you read this version and want it (only a click of yours gives this)
  tested    = the same task was done with and without it, and it was better with it (only a saved test gives this)

`usable()` is the one gate. Every way a lesson can reach Claude (the task note and the search_memory tool) passes it.
"""
import time

from ..analytics.stats import fisher
from .migrations import TEXT_FIELDS

STATES = ("candidate", "verified", "disabled", "archived", "rejected")      # 'verified' means: approved and switched on
WORKED_MIN = 3              # this many proven successes before "worked in real tasks" is shown
TEST_MIN_RUNS = 5


def usable(m: dict, conflicts: dict | None = None, now: float | None = None) -> str:
    """'' when this lesson may be given to Claude, else the reason why not."""
    if m["validation_status"] != "verified" or not m["approved_at"]:
        return {"candidate": "not approved yet", "disabled": "turned off", "archived": "archived",
                "rejected": "rejected"}.get(m["validation_status"], "not approved yet")
    if m["review_after"] and m["review_after"] <= (now or time.time()):
        return "its review date has passed"
    if m["replaced_by"]:
        return f"replaced by #{m['replaced_by']}"
    if conflicts and m["id"] in conflicts:
        return f"contradicts #{conflicts[m['id']]}, which you approved later"
    return ""


def held_back_by_conflict(store) -> dict[int, int]:
    """While you have not decided about a contradiction, only the lesson you approved last is used.
    Returns {lesson that is held back: the other one}."""
    out = {}
    for x in store.open_links("contradicts"):
        a, b = store.get_memory(x["a"]), store.get_memory(x["b"])
        if a and b and not usable(a) and not usable(b):
            older, newer = sorted((a, b), key=lambda m: (m["approved_at"], m["id"]))
            out[older["id"]] = newer["id"]
    return out


def labels(store) -> dict[int, dict]:
    """What is known about the CURRENT version of each lesson. Counted, never guessed."""
    counts, tests = store.lesson_counts(current_version=True), store.memory_tests()
    out = {}
    for m in store.list_memories():
        c = counts.get(m["id"], {})
        good, bad = c.get("verified_success", 0), c.get("verified_failure", 0)
        t = next((t for t in tests if t["memory_id"] == m["id"] and t["version"] == m["version"]), None)
        out[m["id"]] = {
            "approved": bool(m["approved_at"]) and m["validation_status"] in ("verified", "disabled", "archived"),
            "worked": good >= WORKED_MIN and not bad, "good": good, "bad": bad,
            "tested": judge_test(t) if t else None}
    return out


def judge_test(t: dict) -> dict:
    """A test only counts as 'better with the lesson' when luck is an unlikely explanation."""
    chance = fisher(t["with_right"], t["with_runs"], t["without_right"], t["without_runs"])
    enough = min(t["with_runs"], t["without_runs"]) >= TEST_MIN_RUNS
    more = t["with_right"] / max(t["with_runs"], 1) - t["without_right"] / max(t["without_runs"], 1)
    result = "better" if enough and more > 0 and chance < 0.05 else "worse" if enough and more < 0 and chance < 0.05 \
        else "no clear difference"
    return {"result": result, "with": [t["with_right"], t["with_runs"]], "without": [t["without_right"], t["without_runs"]],
            "chance": round(chance, 4), "model": t["model"], "effort": t["effort"], "report": t["report"]}


def restore_version(store, mem_id: int, version: int) -> int:
    """Bring back an old text. The history stays: the old text becomes a new version."""
    old = next((v for v in store.memory_versions(mem_id) if v["version"] == int(version)), None)
    if not old:
        raise ValueError(f"memory #{mem_id} has no version {version}")
    store.update_memory(mem_id, {k: old[k] for k in TEXT_FIELDS}, changed_by="user", reason=f"version {version} brought back")
    return store.get_memory(mem_id)["version"]


def archive(store, mem_id: int, replaced_by: int | None = None):
    store.update_memory(mem_id, {"validation_status": "archived", "replaced_by": replaced_by})
