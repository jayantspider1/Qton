"""Tools that let KIRO learn: save lessons, preferences and skills (each one approved by you)."""
from ..memory.retriever import _fmt_lesson, _fmt_skill
from .base import Tool, ToolContext, schema


def learn_from_correction(ctx: ToolContext, task_summary: str, mistake: str, root_cause: str, lesson: str,
                          corrective_action: str, keywords: list | None = None, applies_always: bool = False):
    mem_id = ctx.store.add_memory(
        "lesson", lesson, task=task_summary, mistake=mistake, root_cause=root_cause,
        corrective_action=corrective_action, keywords=keywords or [],
        scope="always" if applies_always else "similar_tasks", feedback_source="user",
        validation_status="verified", source_task_id=ctx.task_id)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "lesson", "lesson": lesson})
    return (f"Lesson #{mem_id} saved and verified by the user. It will be given to you on similar tasks. "
            "Now fix the current result and verify it.")


def remember_preference(ctx: ToolContext, preference: str):
    mem_id = ctx.store.add_memory("preference", preference, feedback_source="user", source_task_id=ctx.task_id)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "preference", "lesson": preference})
    return f"Preference #{mem_id} saved; it applies to every future task."


def save_skill(ctx: ToolContext, name: str, when_to_use: str, steps: list):
    mem_id = ctx.store.add_memory("skill", f"{name}: {when_to_use}", task=name, steps=[str(s) for s in steps],
                                  keywords=[name], feedback_source="user", source_task_id=ctx.task_id)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "skill", "lesson": name})
    return f"Skill #{mem_id} '{name}' saved."


def search_memory(ctx: ToolContext, query: str):
    found = ctx.store.search(query, limit=8, kinds=("lesson", "skill", "preference"))
    if not found:
        return "No saved memories match."
    return "\n\n".join(_fmt_skill(m) if m["kind"] == "skill" else _fmt_lesson(m) for m in found)


def set_plan(ctx: ToolContext, steps: list):
    ctx.emit("plan", {"steps": [str(s) for s in steps]})
    return "Plan shown to the user."


TOOLS = [
    Tool("learn_from_correction",
         "Call this FIRST whenever the user says you did something wrong, or you find your own mistake that the "
         "user should know about. Describe the mistake, its root cause, and a general, reusable lesson written "
         "as a rule for next time (not just this case). The user reviews and may edit it before it is saved.",
         schema({"task_summary": {"type": "string", "description": "What the task was, in one line"},
                 "mistake": {"type": "string", "description": "What went wrong"},
                 "root_cause": {"type": "string", "description": "Why it went wrong"},
                 "lesson": {"type": "string", "description": "Rule for the future, e.g. 'Always save downloads "
                                                             "to the folder the user names, then verify it exists'"},
                 "corrective_action": {"type": "string", "description": "How to do it right / how it was fixed"},
                 "keywords": {"type": "array", "items": {"type": "string"},
                              "description": "Words that will appear in similar future requests"},
                 "applies_always": {"type": "boolean",
                                    "description": "true if the rule applies to every task, not only similar ones"}},
                ["task_summary", "mistake", "root_cause", "lesson", "corrective_action", "keywords"]),
         learn_from_correction),
    Tool("remember_preference",
         "Save a lasting user preference (e.g. 'Reports go in Documents\\Reports', 'Answer in short points'). "
         "Use when the user says how they always want something done.",
         schema({"preference": {"type": "string"}}, ["preference"]), remember_preference),
    Tool("save_skill",
         "Save a tested, reusable step-by-step procedure after you completed a task that will likely repeat. "
         "Only save steps that actually worked.",
         schema({"name": {"type": "string"}, "when_to_use": {"type": "string"},
                 "steps": {"type": "array", "items": {"type": "string"}}}, ["name", "when_to_use", "steps"]),
         save_skill),
    Tool("search_memory", "Search KIRO's saved lessons, preferences and skills.",
         schema({"query": {"type": "string"}}, ["query"]), search_memory),
    Tool("set_plan", "Show the user your step-by-step plan for a multi-step task (call it before starting).",
         schema({"steps": {"type": "array", "items": {"type": "string"}}}, ["steps"]), set_plan),
]
