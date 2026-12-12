"""Tools that let KIRO learn: save lessons, preferences and skills (each one approved by you)."""
from ..memory.budget import full_text
from ..memory.lifecycle import held_back_by_conflict, usable
from .base import Tool, ToolContext, schema

# "card" below: how the lesson is found again (prompts.CARD_FIELDS). KIRO adds it before you are asked (memory/similar.py), together
# with "relations" and "instead_of". These are not in the tool descriptions, because those are sent with every task; a request of
# Claude that names them is refused.


def _connect(ctx: ToolContext, mem_id: int, instead_of: int, relations: list | None):
    """Note how the new lesson belongs to older ones. instead_of: you chose that it takes the place of this one."""
    for r in relations or []:
        done = "replaced" if r["id"] == instead_of else "" if r["kind"] == "contradicts" else "both kept"
        ctx.store.add_link(mem_id, r["id"], r["kind"], "claude", r.get("why", ""), done)
    if instead_of and ctx.store.get_memory(instead_of):
        ctx.store.update_memory(instead_of, {"validation_status": "archived", "replaced_by": mem_id})


def _wrong_task(ctx: ToolContext, found_by: str, wrong_task: int) -> int | None:
    """The earlier task that the user says went wrong. None when the mistake belongs to the task that runs now."""
    now = ctx.store.get_task(ctx.task_id) if ctx.store and ctx.task_id else None
    if found_by != "user" or not now:
        return None
    if now["parent_id"]:                        # the "That was wrong" button already marked it
        return None
    before = [t for t in ctx.store.chat_tasks(now["chat_id"]) if t["id"] < now["id"]] if now["chat_id"] else []
    ids = {t["id"] for t in before}
    if wrong_task in ids:
        return wrong_task
    did = [t["id"] for t in before if t["status"] not in ("error", "refused", "running", "interrupted")]
    return did[-1] if did else None


def preview_learn(ctx: ToolContext, found_by: str = "kiro", wrong_task: int = 0, **_) -> dict:
    return {"wrong_task": _wrong_task(ctx, found_by, wrong_task)}


def learn_from_correction(ctx: ToolContext, task_summary: str, mistake: str, root_cause: str, lesson: str,
                          corrective_action: str, keywords: list | None = None, applies_always: bool = False,
                          found_by: str = "kiro", wrong_task: int = 0, instead_of: int = 0, relations: list | None = None,
                          **card):
    wrong = _wrong_task(ctx, found_by, wrong_task)
    if wrong:
        ctx.store.rate_task(wrong, "wrong", "chat")
        ctx.emit("task_rated", {"task_id": wrong, "rating": "wrong"})
    mem_id = ctx.store.add_memory(
        "lesson", lesson, task=task_summary, mistake=mistake, root_cause=root_cause,
        corrective_action=corrective_action, keywords=keywords or [],
        scope="always" if applies_always else "similar_tasks", feedback_source="user",
        validation_status="verified", source_task_id=ctx.task_id, **card)
    _connect(ctx, mem_id, instead_of, relations)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "lesson", "lesson": lesson})
    return (f"Lesson #{mem_id} saved and approved by the user. It will be given to you on similar tasks. "
            "Now fix the current result and verify it.")


def remember_preference(ctx: ToolContext, preference: str):
    mem_id = ctx.store.add_memory("preference", preference, feedback_source="user", source_task_id=ctx.task_id)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "preference", "lesson": preference})
    return f"Preference #{mem_id} saved; it applies to every future task."


def save_skill(ctx: ToolContext, name: str, when_to_use: str, steps: list, instead_of: int = 0, relations: list | None = None,
               **card):
    mem_id = ctx.store.add_memory("skill", f"{name}: {when_to_use}", task=name, steps=[str(s) for s in steps],
                                  keywords=[name], feedback_source="user", source_task_id=ctx.task_id, **card)
    _connect(ctx, mem_id, instead_of, relations)
    ctx.emit("memory_saved", {"id": mem_id, "kind": "skill", "lesson": name})
    return f"Skill #{mem_id} '{name}' saved."


def search_memory(ctx: ToolContext, query: str = "", number: int = 0):
    """Same gate as the task note: only approved, switched-on lessons can come out here."""
    if number:
        m = ctx.store.get_memory(number)
        why = usable(m, held_back_by_conflict(ctx.store)) if m else "there is no such memory"
        return f"Memory #{number} cannot be used: {why}." if why else full_text(m)
    if ctx.search is not None:
        found = [h.memory for h in ctx.search.rank(query) if h.given][:5]
    else:
        found = ctx.store.search(query, limit=5)
    ids = {m["id"] for m in found}
    found += [m for m in ctx.store.search(query, limit=5, kinds=("preference", "lesson")) if m["id"] not in ids
              and (m["kind"] == "preference" or m["scope"] == "always")]
    return "\n\n".join(full_text(m) for m in found) if found else "No saved memories match."


def set_plan(ctx: ToolContext, steps: list):
    ctx.emit("plan", {"steps": [str(s) for s in steps]})
    return "Plan shown to the user."


TOOLS = [
    Tool("learn_from_correction",
         "Call this FIRST whenever the user says you did something wrong, or you find your own mistake that the "
         "user should know about. Describe the mistake, its root cause, and a lesson written as a rule for next "
         "time. The user reviews and may edit it before it is saved.",
         schema({"found_by": {"type": "string", "enum": ["user", "kiro"],
                              "description": "user = the user said it was wrong; kiro = you noticed it yourself"},
                 "wrong_task": {"type": "integer", "description": "KIRO task number of the earlier request whose "
                                "result was wrong (leave out if the mistake is in the current request)"},
                 "task_summary": {"type": "string", "description": "What the task was, in one line"},
                 "mistake": {"type": "string", "description": "What went wrong"},
                 "root_cause": {"type": "string", "description": "Why it went wrong"},
                 "lesson": {"type": "string", "description": "The rule for the future: for which thing it counts and exactly "
                                                             "what has to be done, as a settled fact, exact values in double quotes. "
                                                             "Never 'check the format first' when the format is known now"},
                 "corrective_action": {"type": "string", "description": "How to do it right / how it was fixed"},
                 "keywords": {"type": "array", "items": {"type": "string"},
                              "description": "Words that will appear in similar future requests"},
                 "applies_always": {"type": "boolean",
                                    "description": "true if the rule applies to every task, not only similar ones"}},
                ["found_by", "task_summary", "mistake", "root_cause", "lesson", "corrective_action", "keywords"]),
         learn_from_correction, preview_learn),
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
    Tool("search_memory", "Search KIRO's saved lessons, preferences and skills, or read one of them in full by its number.",
         schema({"query": {"type": "string"}, "number": {"type": "integer"}}, []), search_memory),
    Tool("set_plan", "Show the user your step-by-step plan for a multi-step task (call it before starting).",
         schema({"steps": {"type": "array", "items": {"type": "string"}}}, ["steps"]), set_plan),
]
