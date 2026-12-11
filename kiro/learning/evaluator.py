"""Evaluator (critic): checks a finished task against the request, using the tool evidence."""
import json

from ..core.prompts import CHECKER_SCHEMA, CHECKER_SYSTEM


def action_log_text(actions: list[dict], limit: int = 14000) -> str:
    lines = []
    for i, a in enumerate(actions, 1):
        args = json.dumps(a["args"], ensure_ascii=False)
        if len(args) > 400:
            args = args[:400] + "..."
        status = "OK" if a["ok"] else ("BLOCKED" if a.get("decision") == "blocked" else
                                       "DECLINED" if a.get("decision") == "denied" else "ERROR")
        lines.append(f"{i}. {a['tool']} {args}\n   -> {status}: {a['result'][:700]}")
    text = "\n".join(lines)
    return text[-limit:] if len(text) > limit else text


def check_task(brain, task_text: str, memory_note: str, actions: list[dict], final_answer: str,
               stop_event=None) -> dict | None:
    prompt = (f"USER REQUEST:\n{task_text}\n\n"
              f"MEMORY RULES GIVEN TO THE AGENT:\n{memory_note or '(none)'}\n\n"
              f"ACTION LOG:\n{action_log_text(actions) or '(no tool calls)'}\n\n"
              f"AGENT'S FINAL ANSWER:\n{final_answer}")
    return brain.structured(system=CHECKER_SYSTEM, prompt=prompt, json_schema=CHECKER_SCHEMA,
                            stop_event=stop_event)
