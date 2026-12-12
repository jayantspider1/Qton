"""How much room lessons get in a request, and in which form.

Every token of the note is read again with each step of a task, so the note is short: one or two sentences per lesson. How
much room there is depends on how clearly the lessons fit. A rule is never cut in the middle: half a rule can be a wrong
rule. If the short form is missing (lessons from KIRO 1.2 that you have not looked at yet), the longest form that fits is used.
"""
import json

HARD_LIMIT = 600            # tokens; never more, whatever the settings say (always-rules are counted apart)
WEAK, STRONG = 120, 130     # room for a lesson that only just fits, and extra room for each one that clearly fits


def tokens(text: str) -> int:
    """An estimate: about 4 characters per token. Claude's real use is measured per task (ai_usage)."""
    return (len(text) + 3) // 4


def allowance(clear_hits: int, maximum: int) -> int:
    return min(WEAK + STRONG * clear_hits, max(int(maximum), WEAK), HARD_LIMIT)


def forms(m: dict) -> list[str]:
    """The ways to write a lesson, best first. The last one is the shortest that is still a complete rule."""
    tag = f"[memory #{m['id']}]"
    steps = [str(s) for s in json.loads(m.get("steps") or "[]")]
    if m["kind"] == "skill":
        head = f"{tag} SKILL: {m['short'] or m['lesson']}"
        out = ["\n".join([head, *(f"  {i}. {s}" for i, s in enumerate(steps, 1))])] if steps else []
        return out + [head + (f" (steps: search_memory number={m['id']})" if steps else "")]
    if m["short"]:
        return [f"{tag} {m['short']}"]
    rule = f"{tag} RULE: {m['lesson']}"
    right = f"\n  how to do it right: {m['corrective_action']}" if m["corrective_action"] else ""
    story = "".join(f"\n  {name}: {m[k]}" for k, name in (("mistake", "past mistake"), ("root_cause", "root cause")) if m[k])
    return [x for x in dict.fromkeys((rule + story + right, rule + right, rule))]


def full_text(m: dict) -> str:
    """Everything about one lesson, for search_memory."""
    out = [f"[memory #{m['id']}] {m['kind'].upper()}: {m['lesson']}"]
    for k, name in (("not_for", "not for"), ("mistake", "past mistake"), ("root_cause", "root cause"),
                    ("corrective_action", "how to do it right")):
        if m.get(k):
            out.append(f"  {name}: {m[k]}")
    out += [f"  {i}. {s}" for i, s in enumerate(json.loads(m.get("steps") or "[]"), 1)]
    return "\n".join(out)
