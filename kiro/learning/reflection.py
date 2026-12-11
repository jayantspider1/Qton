"""Reflection: turn a self-corrected mistake into a candidate lesson (you approve it before it is used)."""
from ..core.prompts import REFLECT_SCHEMA, REFLECT_SYSTEM
from .evaluator import action_log_text


def reflect_on_self_correction(brain, task_text: str, actions: list[dict], problems: list[str],
                               stop_event=None) -> dict | None:
    prompt = (f"USER REQUEST:\n{task_text}\n\n"
              f"PROBLEMS FOUND DURING THE TASK:\n" + ("\n".join(f"- {p}" for p in problems) or "(tool errors only)") +
              f"\n\nACTION LOG:\n{action_log_text(actions)}")
    result = brain.structured(system=REFLECT_SYSTEM, prompt=prompt, json_schema=REFLECT_SCHEMA,
                              stop_event=stop_event)
    if not result or not result.get("worth_saving") or not result.get("lesson", "").strip():
        return None
    return result
