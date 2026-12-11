"""Chats: a chat is a list of tasks plus the id of Claude's saved conversation, so an old chat can be
opened again and continued exactly where it stopped (like Claude Code's session list).

- Claude Code keeps every conversation as a file in KIRO's own Claude folder
  (claude_config/projects/<workspace>/<session id>.jsonl). Reopening = resuming that session.
- Tasks made before chats existed are grouped into chats once, by finding which saved
  conversation mentions "KIRO task #N".
- If a saved conversation is gone, KIRO starts a fresh one and gives Claude recap() instead.
"""
import re
from pathlib import Path

_TASK_IN_SESSION = re.compile(r"KIRO task #(\d+)\. Local time")


def import_old_tasks(store, projects_dir: Path) -> int:
    """Put tasks that have no chat yet into chats. Returns the number of chats made."""
    loose = store.tasks_without_chat()
    if not loose:
        return 0
    by_id = {t["id"]: t for t in loose}
    session_of: dict[int, str] = {}
    for f in sorted(Path(projects_dir).glob("*/*.jsonl")):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for n in {int(x) for x in _TASK_IN_SESSION.findall(text)}:
            if n in by_id:
                session_of.setdefault(n, f.stem)
    for t in loose:                                    # a correction belongs with the task it corrects
        if t["id"] not in session_of and t["parent_id"] in session_of:
            session_of[t["id"]] = session_of[t["parent_id"]]

    groups: dict[str, list[dict]] = {}
    for t in loose:
        groups.setdefault(session_of.get(t["id"], ""), []).append(t)
    earlier = groups.pop("", [])
    for sid, tasks in list(groups.items()):
        if all(t["status"] == "error" for t in tasks):  # a conversation that never worked: not worth a chat
            earlier += groups.pop(sid)

    made = 0
    for sid, tasks in sorted(groups.items(), key=lambda kv: kv[1][0]["id"]):
        cid = store.create_chat(tasks[0]["text"], session_id=sid, created=tasks[0]["created"],
                                updated=tasks[-1]["finished"] or tasks[-1]["created"])
        store.set_task_chat([t["id"] for t in tasks], cid)
        made += 1
    if earlier:
        earlier.sort(key=lambda t: t["id"])
        cid = store.create_chat("Earlier tasks (before chats)", created=earlier[0]["created"],
                                updated=earlier[-1]["finished"] or earlier[-1]["created"])
        store.set_task_chat([t["id"] for t in earlier], cid)
        made += 1
    return made


def recap(store, chat_id: int | None, limit: int = 10) -> str:
    """Short summary of a chat's earlier tasks, for when its saved Claude conversation is gone."""
    if not chat_id:
        return ""
    tasks = [t for t in store.chat_tasks(chat_id) if t["status"] not in ("running",)][-limit:]
    if not tasks:
        return ""
    lines = ["[KIRO: earlier in this chat. The saved conversation could not be reopened, so here is a summary.]"]
    for t in tasks:
        answer = " ".join((t["final"] or "(no answer)").split())
        if len(answer) > 400:
            answer = answer[:400] + "..."
        lines.append(f"- Task #{t['id']} ({t['status']}): {' '.join(t['text'].split())[:300]}\n  Your answer: {answer}")
    return "\n".join(lines)
