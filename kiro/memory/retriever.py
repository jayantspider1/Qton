"""Turns stored, verified memories into the note KIRO reads before each task."""
import json

from .store import Store


def _fmt_lesson(m: dict) -> str:
    parts = [f"[memory #{m['id']}] RULE: {m['lesson']}"]
    if m.get("mistake"):
        parts.append(f"  past mistake: {m['mistake']}")
    if m.get("root_cause"):
        parts.append(f"  root cause: {m['root_cause']}")
    if m.get("corrective_action"):
        parts.append(f"  how to do it right: {m['corrective_action']}")
    return "\n".join(parts)


def _fmt_skill(m: dict) -> str:
    steps = json.loads(m.get("steps") or "[]")
    lines = [f"[memory #{m['id']}] SKILL: {m['lesson']}"]
    lines += [f"  {i}. {s}" for i, s in enumerate(steps, 1)]
    return "\n".join(lines)


def build_memory_note(store: Store, task_text: str, limit: int = 6) -> tuple[str, list[int]]:
    """Return (note text, memory ids used). Empty note when nothing applies."""
    always = store.always_memories()
    related = [m for m in store.search(task_text, limit=limit) if m["id"] not in {a["id"] for a in always}]
    if not always and not related:
        return "", []

    sections = ["KIRO memory for this task (verified by the user; follow these):"]
    prefs = [m for m in always if m["kind"] == "preference"]
    always_rules = [m for m in always if m["kind"] != "preference"]
    if prefs:
        sections.append("User preferences (always apply):\n" +
                        "\n".join(f"[memory #{m['id']}] {m['lesson']}" for m in prefs))
    lessons = always_rules + [m for m in related if m["kind"] == "lesson"]
    if lessons:
        sections.append("Lessons from past mistakes:\n" + "\n".join(_fmt_lesson(m) for m in lessons))
    skills = [m for m in related if m["kind"] == "skill"]
    if skills:
        sections.append("Saved skills that may fit:\n" + "\n".join(_fmt_skill(m) for m in skills))
    sections.append("Before you finish, check your result against every rule above that applies.")
    ids = [m["id"] for m in always] + [m["id"] for m in related]
    return "\n\n".join(sections), ids
