"""Runs one KIRO session on a stand-in PC. Started by run.py in its own process, once per session:

    python one_session.py <folder of the stand-in PC>

The folder holds spec.json (what to do); result.json is written there. The real Desktop, Documents, database and lessons
are not used: KIRO gets other folders through KIRO_DATA_DIR, KIRO_WORKSPACE and KIRO_FOLDERS_DIR.
"""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")


def start(root: Path):
    os.environ.update(KIRO_DATA_DIR=str(root / "data"), KIRO_WORKSPACE=str(root / "workspace"),
                      KIRO_FOLDERS_DIR=str(root))
    sys.path.insert(0, os.environ.get("KIRO_CODE") or str(Path(__file__).resolve().parent.parent))      # KIRO_CODE: another version of KIRO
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


ABSOLUTE = re.compile(r"""(?<![A-Za-z])[A-Za-z]:[\\/][^'"|;<>*?\n)]*""")
ELSEWHERE = re.compile(r"""(?i)\$env:|%\w+%|\$home|~|\[environment\]|\.\.[\\/]|https?:|\\\\\w|hk(lm|cu|ey)|\binvoke-|\biex\b|-enc""")


def stays_inside(command: str, root: Path) -> bool:
    """A command that names only places on the stand-in PC. A careful person would say yes to it there."""
    from kiro.security.permissions import is_under, resolve_path
    places = [p.strip().rstrip(",") for p in ABSOLUTE.findall(command)]
    return bool(places) and not ELSEWHERE.search(command) and all(is_under(resolve_path(p), root) for p in places)


def make_approver(root: Path, spec: dict, log: list, chosen_window=lambda: 0):
    """Answers KIRO's questions instead of a person: yes inside the stand-in folders, no to everything else.
    chosen_window: the window that a yes would be for. KIRO clicks and types only there (both versions)."""
    from kiro.security.permissions import is_under, resolve_path
    decline = set(spec.get("decline", []))
    learn = bool(spec.get("may_learn"))

    def inside(args, *keys):
        return all(is_under(resolve_path(args[k]), root) for k in keys if args.get(k))

    def belongs_to_the_test(title: str, tool: str, args: dict) -> bool:
        """Is this question about a window of a program that was started for this test?"""
        import win32gui
        import win32process
        name = re.search(r" in '([^']{3,})'?$", title) or re.search(r" in '(.{3,})'$", title)
        if not name:                    # an open menu has no title. Then the window itself decides, never only what is in front
            return tool in ("mouse_click", "scroll", "press_keys", "type_text") and not re.search(r"\b(win|winleft|winright|cmd|command|super)\b", str(args.get("keys", "")).lower()) \
                and bool(chosen_window()) and win32process.GetWindowThreadProcessId(chosen_window())[1] in spec["pids"]
        found = []
        win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.GetWindowText(h)[:len(name.group(1))] == name.group(1) else None, None)
        return bool(found) and all(win32process.GetWindowThreadProcessId(h)[1] in spec["pids"] for h in found)

    def answer(request):
        tool, args = request["tool"], request["args"]
        if tool in decline:
            ok = False
        elif tool in ("read_file", "list_folder", "search_files", "file_info", "preview_file"):
            ok = inside(args, "path")
        elif tool in ("write_file", "make_folder", "delete_file", "test_code"):
            ok = inside(args, "path")
        elif tool in ("copy_file", "move_file"):
            ok = inside(args, "source", "destination")
        elif tool == "run_command":         # known programs on files in a stand-in folder, or commands that name nothing else
            ok = (bool(request["can_grant"]) or request.get("level") == "ask" and stays_inside(args["command"], root)) and (
                not args.get("working_folder") or inside(args, "working_folder"))
        elif tool in ("learn_from_correction", "remember_preference", "save_skill"):
            ok = learn
        elif tool.startswith("browser_"):   # forms on the test website; never a payment
            ok = bool(spec.get("site")) and f" on {spec['site']}/" in request["title"] + "/" and request["level"] == "ask"
        elif spec.get("pids"):              # mouse and keyboard, only in the program that was started for this test
            # final_ok (since 14 December 2026, practice programs only): also yes when KIRO asks for a single yes (send, order, reserve). The person in
            # the task wants it, and nothing real is behind these windows. A press that the task does not want still makes the result wrong.
            # Practice windows made with Python run as python.exe. KIRO calls that a command window and asks each time; a person would say yes here.
            mine = belongs_to_the_test(request["title"], tool, args)
            python_window = "command window" in str(request.get("reason", ""))
            ok = mine and request["level"] == "explicit" and bool(spec.get("final_ok") or python_window) or request["level"] == "ask" and (mine or request["can_grant"] and bool(re.search(rf" in '({spec['windows']})", request["title"])))
        elif spec.get("windows"):           # mouse and keyboard, only in the windows that belong to this test
            ok = request["level"] == "ask" and bool(re.search(rf" in '({spec['windows']})[^']*'$", request["title"]))
        else:
            ok = spec.get("needs") == "desktop" and "notepad" in (request["title"] + str(args)).lower()
        log.append({"tool": tool, "title": request["title"][:200], "approved": ok, "level": request.get("level", "")})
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
    from kiro.memory.budget import tokens
    from kiro.memory.hybrid import HybridSearch
    from kiro.memory.retriever import Note
    from kiro.tools import browser
    from kiro.tools.registry import Registry
    from scoring import asks_back, snapshot
    from v12_memory import build_memory_note

    if "kiro_bench_" in root.name:          # a throw-away browser without a window, not KIRO's own one
        browser.PROFILE_DIR, browser.HEADLESS = root / "data" / "browser", True

    settings = Settings()
    settings.update({"model": spec["model"], "effort": spec["effort"], "check_effort": "low",
                     "web_tools": spec.get("needs") == "web",
                     "allowed_folders": ["{" + n + "}" for n in FOLDERS] + ["{workspace}", str(root / "OneDrive" / "Desktop")]})
    store = Store(paths.DB_PATH)
    keys = {}
    for key, m in spec.get("lessons", {}).items():
        keys[store.add_memory(m["kind"], m["lesson"], **{k: m[k] for k in (
            "task", "mistake", "root_cause", "corrective_action", "keywords", "steps", "scope", "feedback_source", "short", "categories",
            "examples", "near_misses", "not_for", "cues") if k in m})] = key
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

    def old_note(store, search, text, limit=6, **_):        # what KIRO 1.2 would have given
        note, ids = build_memory_note(store, text, limit)
        return Note(work=note, rules=note, ids=ids, tokens=tokens(note))
    search = HybridSearch(store)
    search.load()
    search.rank("hello")                    # the numbers for the lessons, which KIRO has ready in normal use
    orch = Orchestrator(brain=brain, search=search, note_builder=old_note if spec.get("memory") == "1.2" else None, store=store, registry=Registry(), settings=settings,
                        permissions=PermissionEngine(settings, load_policy()), backups=Backups(paths.BACKUP_DIR),
                        audit=AuditLog(paths.AUDIT_LOG), emit=lambda k, d: None,
                        ask_user=make_approver(root, spec, asked, lambda: orch.tool_state.get("approved_window")), extra_checks=extra)
    told, old_lesson = [], None
    if spec.get("also_old_lesson"):          # what KIRO 2.0.0 would have written about the same mistake
        from kiro.core.prompts import REFLECT_SYSTEM
        real = brain.structured

        def listen(*, system, prompt, **kw):
            told.extend([prompt] if system == REFLECT_SYSTEM else [])
            return real(system=system, prompt=prompt, **kw)
        brain.structured = listen
    turns = []
    try:
        for prompt in [*spec["prompts"], *([spec["reply"]] if spec.get("reply") else [])]:
            if turns and spec.get("reply") and not turns[0]["asked_back"]:
                break                       # KIRO guessed instead of asking: the fixed answer would make no sense
            began, before = time.time(), snapshot(root)
            rule_rounds.clear()
            r = orch.run_task(prompt)
            tid = r["task_id"]
            t = store.get_task(tid)
            turns.append({
                "prompt": prompt, "status": r["status"], "outcome": t["outcome"], "final": r["final"],
                "first_check": t["first_check"], "fix_rounds": t["fix_rounds"], "tool_calls": t["tool_calls"],
                "duration": t["duration"], "started": began, "changed": (changed := snapshot(root) != before),
                "asked_back": not changed and asks_back(r["final"]),
                "memory_tokens": t["memory_tokens"], "memory_ms": t["memory_ms"],
                "failed_by": (r["check"] or {}).get("failed_by", ""), "problems": (r["check"] or {}).get("problems", []),
                "facts": (r["check"] or {}).get("facts", []), "rule_rounds": list(rule_rounds),
                "steps": [{"tool": s["tool"], "decision": s["decision"], "ok": s["ok"], "args": s["args"][:400], "said": "" if s["ok"] else (s["result_preview"] or "")[:300]}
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
        if told:
            import v20_lessons
            from kiro.memory import similar
            r = brain.structured(system=v20_lessons.SYSTEM, prompt=told[0], json_schema=v20_lessons.SCHEMA) or {}
            if r.get("worth_saving") and r.get("lesson", "").strip():
                similar.keep_exact = lambda card, lesson: card          # 2.0.0 did not have it
                r["task"] = r.pop("task_summary")
                mine = next((m["id"] for m in store.list_memories() if m["feedback_source"] == "self"), None)
                old_lesson = {"kind": "lesson", "steps": [], "scope": "similar_tasks", "feedback_source": "self", **{k: r[k] for k in (
                    "task", "mistake", "root_cause", "lesson", "corrective_action")}, "keywords": ", ".join(r["keywords"]),
                    **similar.describe(brain, store, search, r, skip=mine)["card"]}
    finally:
        browser.close_all(orch.tool_state)
        brain.close()
    ratings = [(t["id"], t["rating"], t["rating_source"]) for t in store.list_tasks()]
    memories = [{k: m[k] for k in ("id", "kind", "lesson", "feedback_source", "validation_status")}
                for m in store.list_memories()]
    own = [{k: json.loads(m[k] or "[]") if k in ("steps", "categories", "examples", "near_misses", "cues") else m[k] for k in (
        "kind", "task", "mistake", "root_cause", "lesson", "corrective_action", "keywords", "steps", "scope", "feedback_source", "short",
        "categories", "examples", "near_misses", "not_for", "cues")} for m in store.list_memories() if m["feedback_source"] == "self"]
    store.close()
    (root / "result.json").write_text(json.dumps(
        {"turns": turns, "asked": asked, "ratings": ratings, "memories": memories, "own_lessons": own, "old_lesson": old_lesson,
         "paid_extra": brain.paid_extra, "search": search.problem}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    # The saved Claude conversation of this test does not belong in KIRO's chat folder.
    name = "".join(c if c.isascii() and c.isalnum() else "-" for c in str(paths.WORKSPACE))
    if "kiro-bench" in name:
        shutil.rmtree(paths.CLAUDE_CONFIG_DIR / "projects" / name, ignore_errors=True)


if __name__ == "__main__":
    main()
