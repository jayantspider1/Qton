"""Your lessons as files you can read and keep: one page to read (Markdown) and the same as JSON. Nothing is uploaded."""
import json
import time
from pathlib import Path

from ..memory.lifecycle import labels
from .redact import clean

KEEP = ("id", "kind", "lesson", "short", "steps", "scope", "task", "mistake", "root_cause", "corrective_action", "keywords",
        "categories", "examples", "near_misses", "not_for", "cues", "validation_status", "version", "feedback_source", "created", "updated",
        "approved_at", "review_after", "replaced_by")


def _day(ts) -> str:
    return time.strftime("%d %B %Y", time.localtime(ts)) if ts else ""


def export_memories(store, folder: Path) -> Path:
    """Writes lessons.md and lessons.json into a new folder and returns it."""
    base = Path(folder) / f"KIRO lessons {time.strftime('%Y-%m-%d %H.%M')}"
    target, n = base, 2
    while target.exists():
        target, n = Path(f"{base} ({n})"), n + 1
    known, counts = labels(store), store.lesson_counts(current_version=True)
    items, md = [], ["# What KIRO has learned", "", f"Exported on {_day(time.time())}. Private data such as passwords and card numbers "
                                                    "is hidden in this file.", ""]
    for m in reversed(store.list_memories()):
        item = {k: json.loads(m[k] or "[]") if k in ("steps", "categories", "examples", "near_misses", "cues") else m[k] for k in KEEP}
        item["versions"] = [{"version": v["version"], "date": _day(v["ts"]), "lesson": v["lesson"], "short": v["short"],
                             "reason": v["reason"]} for v in reversed(store.memory_versions(m["id"]))]
        item["counts"], item["known"] = counts.get(m["id"], {}), known[m["id"]]
        item = clean(item)
        items.append(item)
        state = {"verified": "in use", "disabled": "turned off", "candidate": "waiting for your approval"}.get(
            m["validation_status"], m["validation_status"])
        md += [f"## {m['kind'].capitalize()} #{m['id']} ({state})", "", item["lesson"], ""]
        md += [f"- **{name}:** {item[k]}" for k, name in (("short", "Short form"), ("mistake", "Mistake"), ("root_cause", "Why it happened"),
                                                         ("corrective_action", "Right way"), ("not_for", "Not for")) if item[k]]
        md += [f"{i}. {s}" for i, s in enumerate(item["steps"], 1)]
        if item["examples"]:
            md.append("- **Used when you ask something like:** " + "; ".join(item["examples"]))
        c = item["counts"]
        md.append(f"- **So far:** given {c.get('retrieved', 0)} times, proved right {c.get('verified_success', 0)} times, proved wrong "
                  f"{c.get('verified_failure', 0)} times. Saved on {_day(m['created'])}, text number {m['version']}.")
        md.append("")
    target.mkdir(parents=True)
    (target / "lessons.md").write_text("\n".join(md), encoding="utf-8", newline="\n")
    (target / "lessons.json").write_text(json.dumps({"exported": time.strftime("%Y-%m-%d %H:%M"), "memories": items}, ensure_ascii=False,
                                                    indent=1), encoding="utf-8", newline="\n")
    return target
