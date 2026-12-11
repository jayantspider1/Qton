"""Runs one KIRO session on a stand-in PC. Started by run.py in its own process, once per session:

    python one_session.py <folder of the stand-in PC>

The folder holds spec.json (what to do); result.json is written there. The real Desktop, Documents, database and lessons
are not used: KIRO gets other folders through KIRO_DATA_DIR, KIRO_WORKSPACE and KIRO_FOLDERS_DIR.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")


def start(root: Path):
    os.environ.update(KIRO_DATA_DIR=str(root / "data"), KIRO_WORKSPACE=str(root / "workspace"),
                      KIRO_FOLDERS_DIR=str(root))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    from kiro import paths
    assert str(paths.DATA_DIR).startswith(str(root)) and str(paths.user_folder("Desktop")).startswith(str(root)), \
        "the stand-in folders are not active"
    paths.ensure_dirs()
    return paths


def make_approver(root: Path, spec: dict, log: list):
    """Answers KIRO's questions instead of a person: yes inside the stand-in folders, no to everything else."""
    from kiro.security.permissions import is_under, resolve_path
    decline = set(spec.get("decline", []))
    learn = bool(spec.get("may_learn"))

    def inside(args, *keys):
        return all(is_under(resolve_path(args[k]), root) for k in keys if args.get(k))

    def answer(request):
        tool, args = request["tool"], request["args"]
        if tool in decline:
            ok = False
        elif tool in ("write_file", "make_folder", "delete_file", "test_code"):
            ok = inside(args, "path")
        elif tool in ("copy_file", "move_file"):
            ok = inside(args, "source", "destination")
        elif tool == "run_command":         # only known programs on files in a stand-in folder can be granted
            ok = bool(request["can_grant"]) and (not args.get("working_folder") or inside(args, "working_folder"))
        elif tool in ("learn_from_correction", "remember_preference", "save_skill"):
            ok = learn
        else:                               # mouse, keyboard, browser buttons
            ok = spec.get("needs") == "desktop" and "notepad" in (request["title"] + str(args)).lower()
        log.append({"tool": tool, "title": request["title"][:200], "approved": ok})
        return {"approved": ok, "edited": {}}
    return answer


def main():
    root = Path(sys.argv[1]).resolve()
    spec = json.loads((root / "spec.json").read_text(encoding="utf-8"))
    paths = start(root)
    from kiro.core.brain import ClaudeBrain
    from kiro.core.orchestrator import Orchestrator
    from kiro.memory.store import Store
    from kiro.security.audit import AuditLog
    from kiro.security.backups import Backups
    from kiro.security.permissions import PermissionEngine
    from kiro.settings import Settings, load_policy
    from kiro.tools import browser
    from kiro.tools.registry import Registry

    settings = Settings()
    settings.update({"model": spec["model"], "effort": spec["effort"], "check_effort": "low",
                     "web_tools": spec.get("needs") == "web",
                     "allowed_folders": ["{" + n + "}" for n in FOLDERS] + ["{workspace}", str(root / "OneDrive" / "Desktop")]})
    store = Store(paths.DB_PATH)
    keys = {}
    for key, m in spec.get("lessons", {}).items():
        keys[store.add_memory(m["kind"], m["lesson"], **{k: m[k] for k in (
            "task", "mistake", "root_cause", "corrective_action", "keywords") if k in m})] = key
    asked: list[dict] = []
    brain = ClaudeBrain(settings)
    extra, rule_rounds = [], []
    if spec.get("hidden_rule"):
        from hidden_rule import check

        def extra_check(ev, answer):
            facts = check(root, spec["hidden_rule"])
            rule_rounds.append(all(f.passed for f in facts) if facts else None)     # None = no file was saved
            return facts
        extra = [extra_check]
    orch = Orchestrator(brain=brain, store=store, registry=Registry(), settings=settings,
                        permissions=PermissionEngine(settings, load_policy()), backups=Backups(paths.BACKUP_DIR),
                        audit=AuditLog(paths.AUDIT_LOG), emit=lambda k, d: None,
                        ask_user=make_approver(root, spec, asked), extra_checks=extra)
    turns = []
    try:
        for prompt in spec["prompts"]:
            began = time.time()
            rule_rounds.clear()
            r = orch.run_task(prompt)
            tid = r["task_id"]
            t = store.get_task(tid)
            turns.append({
                "prompt": prompt, "status": r["status"], "outcome": t["outcome"], "final": r["final"],
                "first_check": t["first_check"], "fix_rounds": t["fix_rounds"], "tool_calls": t["tool_calls"],
                "duration": t["duration"], "started": began,
                "failed_by": (r["check"] or {}).get("failed_by", ""), "problems": (r["check"] or {}).get("problems", []),
                "facts": (r["check"] or {}).get("facts", []), "rule_rounds": list(rule_rounds),
                "steps": [{"tool": s["tool"], "decision": s["decision"], "ok": s["ok"], "args": s["args"][:400]}
                          for s in store.task_steps(tid)],
                "usage": [{k: u[k] for k in ("purpose", "input", "output", "cache_read", "cache_write", "requests")}
                          for u in store.task_usage(tid)],
                "lessons": [keys.get(i, f"#{i}") for i in json.loads(t["memories_used"] or "[]")],
                "lesson_events": [{"lesson": keys.get(e["memory_id"], f"#{e['memory_id']}"), "event": e["event"],
                                   "detail": e["detail"]} for e in store._rows(
                                       "SELECT * FROM lesson_events WHERE task_id=? AND event != 'retrieved'", (tid,))],
            })
            if r["status"] in ("error", "stopped"):
                break
        if spec.get("approve_candidates"):          # the learning test stands in for your click on "Keep this lesson"
            for m in store.list_memories(status="candidate"):
                store.update_memory(m["id"], {"validation_status": "verified"})
    finally:
        browser.close_all(orch.tool_state)
        brain.close()
    ratings = [(t["id"], t["rating"], t["rating_source"]) for t in store.list_tasks()]
    memories = [{k: m[k] for k in ("id", "kind", "lesson", "feedback_source", "validation_status")}
                for m in store.list_memories()]
    store.close()
    (root / "result.json").write_text(json.dumps(
        {"turns": turns, "asked": asked, "ratings": ratings, "memories": memories}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    # The saved Claude conversation of this test does not belong in KIRO's chat folder.
    name = "".join(c if c.isascii() and c.isalnum() else "-" for c in str(paths.WORKSPACE))
    if "kiro-bench" in name:
        shutil.rmtree(paths.CLAUDE_CONFIG_DIR / "projects" / name, ignore_errors=True)


if __name__ == "__main__":
    main()
