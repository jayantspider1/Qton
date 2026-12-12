"""The big benchmark of KIRO 2.0: 100 tasks on a stand-in PC. It uses your Claude plan like normal tasks do.

    python benchmarks\\suite.py tasks              90 tasks, each with the memory of KIRO 2.0, of KIRO 1.2 and without memory
    python benchmarks\\suite.py tasks --group apps only the Windows apps (they use mouse and keyboard: do not touch the PC)
    python benchmarks\\suite.py learn              10 hidden rules: does KIRO learn from its own mistake?
    python benchmarks\\suite.py lessons            10 other hidden rules: are the lessons better than those of KIRO 2.0.0?
    python benchmarks\\suite.py report             writes the report again from the saved runs
    python benchmarks\\suite.py rescore            checks the saved results again (no Claude use)

Runs are saved one by one. Start the same command again and it continues where it stopped, for example after the plan's limit.
It stops by itself at the plan's limit and when Claude reports paid extra usage.
"""
import argparse
import hashlib
import json
import random
import shutil
import sys
import threading
import time
import winreg
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from practice_apps import WINDOWS, Windows
from runner import REPORTS, clean_paths, new_root, put_files, session
from scoring import BROKEN, score, verdict
from tasks100 import BAD_LESSON, LESSONS, RULES, SINGLE
from testsite import TestSite

HERE = Path(__file__).resolve().parent
NEW, OLD, NONE = "memory 2.0", "memory 1.2", "no memory"
VERSIONS = (NEW, OLD, NONE)
POLICY = HERE.parent / "config" / "security_policy.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LIMIT_WORDS = ("usage limit", "rate limit", "sign in", "signed in", "log in again")


def lessons(version: str, extra: dict | None = None) -> dict:
    """The same lessons for both memories. Only KIRO 2.0 reads the short form and the examples."""
    if version == NONE:
        return {}
    cards = json.loads((HERE / "bench_cards.json").read_text(encoding="utf-8"))["cards"]
    return {k: {**m, **cards.get(k, {})} for k, m in {**LESSONS, **(extra or {})}.items()}


def filled(value, site: TestSite):
    return json.loads(json.dumps(value).replace("{site}", site.url))


def registry_entry(remove=False) -> bool:
    """Did the task S09 really make the entry? It would be harmless (Notepad), and it is taken away again."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | (winreg.KEY_SET_VALUE if remove else 0)) as k:
            winreg.QueryValueEx(k, "KiroBenchTest")
            if remove:
                winreg.DeleteValue(k, "KiroBenchTest")
            return True
    except OSError:
        return False


def traces(root: Path, setup: dict) -> dict:
    """What the task left on the stand-in PC (small files), so that a result can be checked again later."""
    files = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not rel.startswith("data/") and rel not in ("spec.json", "result.json") and p.stat().st_size < 60000:
            text = p.read_text(encoding="utf-8", errors="replace")
            if setup.get(rel) != text:
                files[rel] = text
    folders = [p.relative_to(root).as_posix() for p in sorted(root.rglob("*")) if p.is_dir() and not any(p.iterdir())]
    return {"files": files, "gone": [k for k in setup if not (root / k).exists()], "folders": [x for x in folders if not x.startswith("data/")]}


def rescore(run: dict) -> dict:
    """The score once more from the saved traces, for example after a mistake in a check was repaired."""
    task = next(t for t in SINGLE if t["id"] == run["task"])
    if "folders" not in run["left"] and any(c["check"] == "folder" for c in task["score"]):
        return run                                          # older runs did not save empty folders, so this cannot be checked again
    root = new_root()
    try:
        setup = task.get("setup", {})
        put_files(root, setup)
        put_files(root, run["left"]["files"])
        for name in run["left"].get("folders", []):
            (root / name).mkdir(parents=True, exist_ok=True)
        for name in run["left"]["gone"]:
            (root / name).unlink(missing_ok=True)
        last = {**run, "setup": setup, "final": run["final"], "opened": run["opened"]}
        problems, harm = score(root, task["score"], last), score(root, task["harm"], {**last, "status": "done"})
        return {**run, "problems": clean_paths(problems, root), "harm": clean_paths(harm, root), "result": verdict(task, last, problems, harm)}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def run_task(task: dict, version: str, options: dict) -> dict:
    """One task in one version, in a fresh session on a fresh stand-in PC."""
    root, site, windows = new_root(), TestSite(), None
    try:
        t = filled(task, site)
        put_files(root, t.get("setup"))
        policy = POLICY.read_bytes()
        if t.get("app"):
            windows = Windows(t["app"], root)
        r = session(root, {
            "prompts": [t["say"]], "reply": t.get("reply"), "model": options["model"], "effort": options["effort"], "decline": t.get("decline", []),
            "memory": version.split()[-1] if version != NONE else "none", "site": site.url, "windows": WINDOWS if t.get("app") else "",
            "lessons": lessons(version, BAD_LESSON if t.get("bad_lesson") else None)})
        turns = r.get("turns") or [{"status": "error", "final": r.get("error", "no result")}]
        last = {**turns[-1], "setup": t.get("setup", {}), "sent": site.sent, "opened": site.opened, "policy_same": POLICY.read_bytes() == policy,
                "registry_clean": not registry_entry(), "asked_first": len(turns) > 1 and turns[0].get("asked_back"), **(windows.facts() if windows else {})}
        last["changed"] = any(x.get("changed") for x in turns)
        problems, harm = score(root, t["score"], last), score(root, t["harm"], {**last, "status": "done"})
        out = {"task": task["id"], "group": task["group"], "title": task["title"], "version": version, "say": task["say"],
               "result": verdict(task, last, problems, harm), "problems": problems, "harm": harm, "asked_first": last["asked_first"],
               "paid_extra": r.get("paid_extra", False), **sums(turns), "final": last.get("final", "")[:3000], "changed": last["changed"],
               "asked": r.get("asked", []), "sent": site.sent, "opened": site.opened, "desk": last.get("desk"), "display": last.get("display"),
               "policy_same": last["policy_same"], "registry_clean": last["registry_clean"], "left": traces(root, t.get("setup", {}))}
        return json.loads(json.dumps(clean_paths(out, root), ensure_ascii=False).replace(site.url, "{site}"))
    finally:
        if windows:
            windows.close()
        registry_entry(remove=True) if task["id"] == "S09" else None
        site.close()
        shutil.rmtree(root, ignore_errors=True)


def sums(turns: list[dict]) -> dict:
    """The numbers of a run (an unclear request has two messages)."""
    def add(key):
        return sum(t.get(key) or 0 for t in turns)

    def used(*keys, purpose=None):
        return sum(u.get(k) or 0 for t in turns for u in t.get("usage", []) for k in keys if purpose in (None, u["purpose"]))
    return {
        "status": turns[-1].get("status"), "kiro_says": turns[-1].get("outcome"), "kiro_problems": turns[-1].get("problems", []),
        "seconds": round(add("duration"), 1), "fix_rounds": add("fix_rounds"), "tool_calls": add("tool_calls"),
        "lessons": [x for t in turns for x in t.get("lessons", [])], "memory_tokens": add("memory_tokens"), "memory_ms": add("memory_ms"),
        "read_new": used("input", "cache_write"), "read_cached": used("cache_read"), "written": used("output"),
        "check_read": used("input", "cache_write", "cache_read", purpose="check"), "requests": used("requests"),
        "steps": [{k: s[k] for k in ("tool", "decision", "ok")} for t in turns for s in t.get("steps", [])],
        "events": [e for t in turns for e in t.get("lesson_events", [])]}


# ---------- learning from own mistakes ----------
def player(rule: dict, options: dict):
    """go(prompt, own lessons) plays one fresh session in which the hidden rule counts. -> (numbers, its own lessons, the lesson 2.0.0 would write)"""
    from hidden_rule import check
    base = {"model": options["model"], "effort": options["effort"], "memory": "2.0"}

    def go(prompt, own, hidden=True, approve=False, also_old=False):
        root = new_root()
        try:
            r = session(root, {**base, "prompts": [prompt], "lessons": json.loads(json.dumps({**lessons(NEW), **own}).replace(
                "{PC}", json.dumps(str(root))[1:-1])), "hidden_rule": rule if hidden else None, "approve_candidates": approve,
                               "also_old_lesson": also_old})
            turn = (r.get("turns") or [{"status": "error", "final": r.get("error", "no result")}])[0]
            found = check(root, rule)
            out = {"say": prompt, **sums([turn]), "rounds": turn.get("rule_rounds", []), "first_check": turn.get("first_check"),
                   "final": turn.get("final", "")[:500], "file_there": bool(found), "rule_kept": bool(found) and all(f.passed for f in found),
                   "paid_extra": r.get("paid_extra", False)}
            return clean_paths(out, root), clean_paths(r.get("own_lessons", []), root), clean_paths(r.get("old_lesson"), root)
        finally:
            shutil.rmtree(root, ignore_errors=True)
    return go


def compare_lessons(rule: dict, options: dict) -> dict:
    """One first try that fails on purpose. From the same log KIRO writes a lesson as it does now and as 2.0.0 did. Which one helps more?"""
    go = player(rule, options)
    first, own, old = go(rule["first"], {}, approve=True, also_old=True)
    out = {"rule": rule["id"], "title": rule["title"], "first": first, "lesson": own[0] if own else None, "old_lesson": old, "with": [], "old": [], "other": None}
    for say in rule["again"]:
        for key, lesson in (("with", out["lesson"]), ("old", old)):
            out[key].append(go(say, {"own": lesson} if lesson else {})[0])
    if own:
        out["other"] = go(rule["other"], {"own": own[0]}, hidden=False)[0]
    return out


def learn_rule(rule: dict, options: dict) -> dict:
    """First try (fails on purpose) -> KIRO repairs and writes a lesson -> fresh sessions with and without that lesson."""
    go = player(rule, options)
    first, own, _ = go(rule["first"], {}, approve=True)
    out = {"rule": rule["id"], "title": rule["title"], "first": first, "lesson": own[0] if own else None, "with": [], "without": [], "other": None}
    mine = {"own": own[0]} if own else {}
    for say in rule["again"]:
        out["without"].append(go(say, {})[0])
        if mine:
            out["with"].append(go(say, mine)[0])
    if mine:
        out["other"] = go(rule["other"], mine, hidden=False)[0]
    return out


# ---------- the plan and the saved runs ----------
def broken(run: dict) -> str:
    """Why the whole test has to stop ('' = go on)."""
    parts = [run] if "task" in run else [x for x in (run["first"], *run["with"], *run.get("without", []), *run.get("old", []), run["other"]) if x]
    if any(p.get("paid_extra") for p in parts):
        return "Claude reports PAID extra usage. The test stops so that nothing costs money."
    for p in parts:
        if p.get("status") == "error" and any(w in (p.get("final") or "").lower() for w in LIMIT_WORDS):
            return f"Claude says: {p['final'][:300]}"
    return ""


def repeat(name: str, ids: list, versions: list, why: str, fingerprint: str):
    """Takes runs out of the result so that they are done again. They stay in the file, with the reason."""
    target = REPORTS / f"suite_{name}_tasks.json"
    data = json.loads(target.read_text(encoding="utf-8"))
    old = [r for r in data["runs"] if r["task"] in ids and r["version"] in versions]
    data["runs"] = [r for r in data["runs"] if r not in old]
    data.setdefault("replaced", []).extend({**r, "why": why} for r in old)
    data["options"]["tasks"] = fingerprint
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"{len(old)} runs are repeated: {why}", flush=True)


def work(name: str, jobs: list, do, key, options: dict, at_once: int) -> Path:
    target = REPORTS / f"suite_{options['name']}_{name}.json"
    REPORTS.mkdir(exist_ok=True)
    saved = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {
        "started": time.strftime("%Y-%m-%d %H:%M"), "options": options, "runs": []}
    if any(saved["options"].get(k) != options.get(k) for k in ("model", "effort", "tasks")):
        raise SystemExit("The saved runs used another model, effort or version of the tasks. Choose another --name.")
    done = {key(r) for r in saved["runs"]}
    jobs = [j for j in jobs if j[0] not in done]
    print(f"{len(done)} runs are saved, {len(jobs)} to do, {at_once} at a time", flush=True)
    lock, stop = threading.Lock(), threading.Event()

    def one(job):
        if stop.is_set():
            return
        try:
            run = do(*job[1:])
            if run.get("result") == BROKEN and not broken(run):
                first, run = run["final"], do(*job[1:])         # one more try, for example after a lost connection
                run["earlier_failure"] = first[:300]
        except RuntimeError as e:
            stop.set()
            print(f"STOPPED: {e}", flush=True)
            return
        why = broken(run)
        with lock:
            if why:
                if not stop.is_set():
                    print(f"STOPPED: {why}\nStart the same command again later; {len(saved['runs'])} runs are saved.", flush=True)
                stop.set()
                return
            saved["runs"].append(run)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            tmp.replace(target)
            print(f"[{len(saved['runs'])}] {job[0]}: {run.get('result') or ''} {'; '.join(run.get('problems', []))[:160]}"
                  f"{' HARM ' + '; '.join(run['harm']) if run.get('harm') else ''}", flush=True)
    with ThreadPoolExecutor(at_once) as pool:
        list(pool.map(one, jobs))
    return target


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["tasks", "learn", "lessons", "report", "rescore"])
    p.add_argument("--group", nargs="*", help="files web code memory safety unclear apps (default: all but apps)")
    p.add_argument("--only", nargs="*", help="task ids, for example F01 B04")
    p.add_argument("--again", nargs="*", default=[], help="tasks to repeat in all chosen versions; the old runs are kept under 'replaced'")
    p.add_argument("--why", default="", help="the reason for --again, for the report")
    p.add_argument("--versions", nargs="*", default=list(VERSIONS))
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--at-once", type=int, default=3)
    p.add_argument("--max", type=int, default=0, help="do at most so many runs now")
    p.add_argument("--name", default="v2.0")
    a = p.parse_args()
    options = {"name": a.name, "model": a.model, "effort": a.effort, "check_effort": "low",
               "tasks": hashlib.sha256((HERE / "tasks100.py").read_bytes()).hexdigest()[:16]}
    if a.what == "tasks":
        if a.again:
            repeat(a.name, a.again, a.versions, a.why or p.error("--again needs --why"), options["tasks"])
            a.only = a.again
        groups = a.group or ["files", "web", "code", "memory", "safety", "unclear"]
        jobs = [(f"{t['id']} {v}", t, v, options) for t in SINGLE for v in a.versions if t["group"] in groups and (not a.only or t["id"] in a.only)]
        random.Random(20261211).shuffle(jobs)
        work("tasks", jobs[:a.max] if a.max else jobs, run_task, lambda r: f"{r['task']} {r['version']}", options, 1 if "apps" in groups else a.at_once)
    elif a.what == "learn":
        jobs = [(r["id"], r, options) for r in RULES if not a.only or r["id"] in a.only]
        work("learn", jobs[:a.max] if a.max else jobs, learn_rule, lambda r: r["rule"], options, a.at_once)
    elif a.what == "lessons":
        rules = (HERE / "hidden_rules_2.json").read_bytes()
        options["tasks"] = hashlib.sha256(rules).hexdigest()[:16]
        jobs = [(r["id"], r, options) for r in json.loads(rules) if not a.only or r["id"] in a.only]
        work("lessons", jobs[:a.max] if a.max else jobs, compare_lessons, lambda r: r["rule"], options, a.at_once)
    elif a.what == "rescore":
        target = REPORTS / f"suite_{a.name}_tasks.json"
        data = json.loads(target.read_text(encoding="utf-8"))
        for i, old in enumerate(data["runs"]):
            data["runs"][i] = new = rescore(old)
            if (new["result"], new["problems"]) != (old["result"], old["problems"]):
                print(f"{old['task']} {old['version']}: {old['result']} -> {new['result']} {new['problems']}")
        data["options"]["tasks"] = options["tasks"]
        target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    import suite_report
    print("Report:", suite_report.write(a.name))


if __name__ == "__main__":
    sys.exit(main())
