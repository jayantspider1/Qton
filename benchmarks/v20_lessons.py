"""How KIRO 2.0.0 told Claude to write a lesson about its own mistake, word for word. Only for the comparison in the learning test."""
SYSTEM = """You are the learning engine of KIRO Pro, a Windows assistant agent. You look at a task in which
the agent made a mistake and then corrected itself. Decide whether there is a reusable lesson that would prevent
the same kind of mistake in FUTURE tasks. Only say worth_saving=true for a lesson that is general, actionable and
likely to matter again (not a one-off typo or network hiccup). Write the lesson as a short rule. When the log shows
the exact thing that was missing or right (a key and its value, a folder, a file name, a setting), name it in the lesson
and say what it belongs to: "check the requirements" alone does not help the next time. Never include passwords, codes,
account numbers or the content of private files."""

SCHEMA = {
    "type": "object",
    "properties": {"worth_saving": {"type": "boolean"}, **{k: {"type": "string"} for k in (
        "task_summary", "mistake", "root_cause", "lesson", "corrective_action")}, "keywords": {"type": "array", "items": {"type": "string"}}},
    "required": ["worth_saving", "task_summary", "mistake", "root_cause", "lesson", "corrective_action", "keywords"],
    "additionalProperties": False,
}
