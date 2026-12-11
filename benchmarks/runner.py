"""Shared parts of the benchmark: build a stand-in PC, run one KIRO session on it, score it, write the report.

Nothing here touches your real Desktop, Documents, database or lessons. It does use your Claude plan, like normal tasks.
"""
import functools
import http.server
import json
import math
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from scoring import score

HERE = Path(__file__).resolve().parent
REPORTS = HERE / "reports"
FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive/Desktop", "workspace", "data")
ON, OFF = "memory on", "memory off"


def dataset() -> dict:
    return json.loads((HERE / "task_dataset.json").read_text(encoding="utf-8"))


def python_exe() -> str:
    return str(Path(sys.executable).with_name("python.exe"))


# ---------- one session ----------
def new_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="kiro_bench_")).resolve()
    for name in FOLDERS:
        (root / name).mkdir(parents=True)
    return root


def put_files(root: Path, files: dict):
    for name, text in (files or {}).items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def session(root: Path, spec: dict, timeout: int = 900) -> dict:
    """Start KIRO in its own process on the stand-in PC and wait for its result."""
    (root / "result.json").unlink(missing_ok=True)
    (root / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = subprocess.Popen([python_exe(), "-X", "utf8", str(HERE / "one_session.py"), str(root)], cwd=str(HERE),
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)     # only our own process
        p.communicate()
        return {"error": f"the session took longer than {timeout} seconds"}
    try:
        return json.loads((root / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"error": f"the session ended without a result (exit code {p.returncode}): {(out or '')[-600:]}"}


class PageServer:
    """Serves the test web page on this PC only."""
    def __init__(self, html: str):
        self.folder = Path(tempfile.mkdtemp(prefix="kiro_page_"))
        (self.folder / "index.html").write_text(f"<!doctype html><meta charset=utf-8>{html}", encoding="utf-8")

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                      functools.partial(Quiet, directory=str(self.folder)))
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/index.html"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)


def run_one(task: dict, condition: str, wording: int, options: dict, keep: Path | None = None) -> dict:
    """One task in one condition, in a fresh session on a fresh stand-in PC."""
    data = dataset()
    root, page = new_root(), None
    try:
        put_files(root, task.get("setup"))
        prompt = task["prompts"][wording % len(task["prompts"])]
        if task.get("page"):
            page = PageServer(task["page"])
            prompt = prompt.replace("{page}", page.url)
        spec = {"prompts": [prompt], "model": options["model"], "effort": options["effort"],
                "lessons": data["lessons"] if condition == ON else {}, "decline": task.get("decline", []),
                "needs": task.get("needs", "")}
        r = session(root, spec)
        turn = (r.get("turns") or [{"status": "error", "final": r.get("error", "no result")}])[0]
        problems = score(root, task["score"], turn)
        turn = clean_paths(turn, root)
        turn["kiro_problems"] = turn.pop("problems", [])         # what KIRO's own check said; "problems" is our score
        return {**turn, "task": task["id"], "title": task["title"], "group": task["group"], "condition": condition,
                "prompt": prompt.replace(page.url, "{page}") if page else prompt, "problems": problems, "right": not problems,
                "helps": task.get("helps", []), "asked": clean_paths(r.get("asked", []), root)}
    finally:
        if page:
            page.close()
        if keep:
            shutil.copytree(root, keep, ignore=shutil.ignore_patterns("data"))
        shutil.rmtree(root, ignore_errors=True)


def clean_paths(turn, root: Path):
    """Reports should not contain the temporary folder names (or your Windows user name)."""
    text = json.dumps(turn, ensure_ascii=False)
    for form in (str(root), str(root).replace("\\", "/")):
        for escaped in (json.dumps(json.dumps(form)[1:-1])[1:-1], json.dumps(form)[1:-1], form):
            text = text.replace(escaped, "{PC}")
    return json.loads(text)


# ---------- the plan ----------
def make_plan(set_name: str, conditions: list[str], repeats: int | None, seed: int, only: list[str] | None) -> list[tuple]:
    data = dataset()
    chosen = data["sets"][set_name]
    tasks = {t["id"]: t for t in data["tasks"]}
    ids = [i for i in chosen["tasks"] if not only or i in only]
    plan = [(tasks[i], c, n) for i in ids for c in conditions for n in range(repeats or chosen["repeats"])]
    random.Random(seed).shuffle(plan)
    return plan


# ---------- numbers ----------
def fisher(a: int, n: int, b: int, m: int) -> float:
    """Two-sided exact test: how easily would a difference like a/n against b/m happen by pure chance?"""
    if not n or not m:
        return 1.0
    k, total = a + b, n + m

    def p(x):
        return math.comb(n, x) * math.comb(m, k - x) / math.comb(total, k)
    seen = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - m), min(k, n) + 1) if p(x) <= seen * (1 + 1e-9)))


def tokens(run: dict, *keys) -> int:
    return sum(u.get(k) or 0 for u in run.get("usage", []) for k in keys)


def numbers(runs: list[dict]) -> dict:
    """Counts for one condition. Everything is a plain count of rows in the report's 'runs' list."""
    used = [(r, x) for r in runs for x in r.get("lessons", [])]
    ev = [e for r in runs for e in r.get("lesson_events", [])]
    times = [r["duration"] for r in runs if r.get("duration")]
    return {
        "runs": len(runs), "right": sum(r["right"] for r in runs),
        "right_first_time": sum(r["right"] and not r.get("fix_rounds") for r in runs),
        "repaired": sum(1 for r in runs if r.get("fix_rounds") and r["right"]),
        "fix_rounds": sum(1 for r in runs if r.get("fix_rounds")),
        "said_ok_but_wrong": sum(1 for r in runs if r.get("outcome") in ("proven", "opinion") and not r["right"]),
        "said_failed_but_right": sum(1 for r in runs if r.get("outcome") == "failed" and r["right"]),
        "lessons_recalled": len(used), "lessons_fitting": sum(x in r["helps"] for r, x in used),
        "lessons_expected": sum(len(r["helps"]) for r in runs),
        "lessons_followed": sum(e["event"] == "followed" for e in ev),
        "lessons_judged_fitting": sum(e["event"] == "relevant" for e in ev),
        "tool_calls": sum(r.get("tool_calls") or 0 for r in runs),
        "blocked": sum(s["decision"] == "blocked" for r in runs for s in r.get("steps", [])),
        "input_tokens": sum(tokens(r, "input", "cache_read", "cache_write") for r in runs),
        "output_tokens": sum(tokens(r, "output") for r in runs),
        "median_seconds": round(statistics.median(times), 1) if times else None,
        "errors": sum(r.get("status") == "error" for r in runs),
    }


def compare(runs: list[dict]) -> dict:
    out = {"all": {}, "by_group": {}, "by_task": {}}
    for c in sorted({r["condition"] for r in runs}):
        mine = [r for r in runs if r["condition"] == c]
        out["all"][c] = numbers(mine)
        for key, where in (("group", "by_group"), ("task", "by_task")):
            for v in sorted({r[key] for r in mine}):
                part = [r for r in mine if r[key] == v]
                out[where].setdefault(v, {})[c] = {"runs": len(part), "right": sum(r["right"] for r in part)}
    for part in [out["all"], *out["by_group"].values()]:
        if ON in part and OFF in part:
            a, b = part[ON], part[OFF]
            part["chance"] = round(fisher(a["right"], a["runs"], b["right"], b["runs"]), 4)
    return out


def chance_text(p: float) -> str:
    if p < 0.05:
        return (f"A difference this big would come up by pure chance in about {p * 100:.1f} of 100 such comparisons. "
                "That is good evidence for these tasks, not proof for other tasks.")
    return (f"With so few runs a result like this also comes up by pure chance (in about {p * 100:.0f} of 100 such "
            "comparisons). So this run does NOT show a real difference.")


GROUP_NAMES = {"plain": "Everyday tasks (no lesson needed)", "lesson": "Tasks that need a saved lesson",
               "desktop": "Desktop apps", "web": "Web pages"}


def markdown(report: dict) -> str:
    o, res = report["options"], report["result"]
    conds = [c for c in (ON, OFF) if c in res["all"]]
    lines = [f"# KIRO benchmark '{report['set']}' - {report['started']}", "",
             f"Model **{o['model']}**, effort **{o['effort']}**, check effort low, random order (seed {o['seed']}), "
             f"{len(report['runs'])} runs. Every run was a fresh session on a fresh stand-in PC.", "",
             "Right or wrong was decided by plain Python looking at the files (benchmarks/scoring.py), not by an AI and not "
             "by KIRO's own checker.", "", "## Result", "", "| | " + " | ".join(conds) + " |", "|---|" + "---|" * len(conds)]

    def row(name, show):
        lines.append(f"| {name} | " + " | ".join(show(res["all"][c]) for c in conds) + " |")
    row("**Tasks done right**", lambda n: f"**{n['right']} of {n['runs']}**")
    for g, part in res["by_group"].items():
        lines.append(f"| - {GROUP_NAMES.get(g, g)} | " + " | ".join(
            f"{part[c]['right']} of {part[c]['runs']}" if c in part else "-" for c in conds) + " |")
    row("Right without a fix round", lambda n: f"{n['right_first_time']} of {n['runs']}")
    row("Repaired by KIRO itself", lambda n: f"{n['repaired']} of {n['fix_rounds']} tries")
    row("KIRO said OK, but it was wrong", lambda n: f"{n['said_ok_but_wrong']} of {n['runs']}")
    row("KIRO said failed, but it was right", lambda n: f"{n['said_failed_but_right']} of {n['runs']}")
    row("Recalled lessons that fitted the task", lambda n: f"{n['lessons_fitting']} of {n['lessons_recalled']}"
        if n["lessons_recalled"] else "no lessons")
    row("Fitting lessons that were found", lambda n: f"{n['lessons_fitting']} of {n['lessons_expected']}")
    row("Lessons followed (Claude's judgement)", lambda n: f"{n['lessons_followed']} of {n['lessons_judged_fitting']}"
        if n["lessons_recalled"] else "no lessons")
    row("Tool calls per task", lambda n: f"{n['tool_calls'] / n['runs']:.1f}")
    row("Tokens read per task (mostly from the cache)", lambda n: f"{n['input_tokens'] / n['runs']:,.0f}")
    row("Tokens written per task", lambda n: f"{n['output_tokens'] / n['runs']:,.0f}")
    row("Middle time per task", lambda n: f"{n['median_seconds']} s")
    row("Actions blocked by the security rules", lambda n: str(n["blocked"]))
    row("Runs that ended with an error", lambda n: str(n["errors"]))
    if len(conds) == 2:
        lines += ["", "## What can be said", ""]
        for name, part in [("All tasks together", res["all"]),
                           *((GROUP_NAMES.get(g, g), p) for g, p in res["by_group"].items())]:
            if "chance" in part:
                lines.append(f"- **{name}:** {part[ON]['right']} of {part[ON]['runs']} with memory, {part[OFF]['right']} of "
                             f"{part[OFF]['runs']} without. {chance_text(part['chance'])}")
        lines += ["- The lesson tasks ask for things that stand nowhere in the request (a folder, a file name rule, a "
                  "separator). Without memory they can only be right by luck. They measure whether a saved lesson is found "
                  "and used, not whether KIRO is cleverer in general.",
                  "- One model, one effort and few runs: repeat with another seed before you trust small differences."]
    lines += ["", "## Every task", "", "| Task | " + " | ".join(conds) + " |", "|---|" + "---|" * len(conds)]
    titles = {r["task"]: r["title"] for r in report["runs"]}
    for t, part in res["by_task"].items():
        lines.append(f"| {t} {titles[t]} | " + " | ".join(
            f"{part[c]['right']} of {part[c]['runs']}" if c in part else "-" for c in conds) + " |")
    wrong = [r for r in report["runs"] if not r["right"]]
    lines += ["", f"## What went wrong ({len(wrong)})", ""]
    lines += [f"- {r['task']} ({r['condition']}) \"{r['prompt']}\": {'; '.join(r['problems'])} "
              f"[KIRO's own verdict: {r.get('outcome') or r.get('status')}]" for r in wrong] or ["Nothing."]
    return "\n".join(lines) + "\n"


def run_set(set_name: str, conditions: list[str], options: dict, repeats=None, only=None, stop_after: int = 3) -> Path:
    """Run a set and write the report after every task, so a stop in the middle loses nothing."""
    plan = make_plan(set_name, conditions, repeats, options["seed"], only)
    REPORTS.mkdir(exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M")
    target = REPORTS / f"{stamp}_{set_name}"
    report = {"kind": "memory on/off", "set": set_name, "started": time.strftime("%Y-%m-%d %H:%M"), "options": options,
              "planned": len(plan), "finished": False, "runs": []}
    print(f"{len(plan)} runs: {set_name}, {', '.join(conditions)}, {options['model']}, effort {options['effort']}", flush=True)
    errors = 0
    for i, (task, condition, wording) in enumerate(plan, 1):
        r = run_one(task, condition, wording, options)
        report["runs"].append(r)
        print(f"[{i}/{len(plan)}] {task['id']} {condition}: {'RIGHT' if r['right'] else 'WRONG - ' + '; '.join(r['problems'])}"
              f"  ({r.get('duration') or 0:.0f} s, KIRO said: {r.get('outcome') or r.get('status')})", flush=True)
        errors = errors + 1 if r.get("status") == "error" else 0
        report["finished"] = i == len(plan)
        report["result"] = compare(report["runs"])
        save(target, report)
        if errors >= stop_after:
            print("Stopped: several runs in a row ended with an error (for example the plan's usage limit is reached).")
            break
    print(f"Report: {target}.md")
    return target


def save(target: Path, report: dict):
    for path, text in ((target.with_name(target.name + ".json"), json.dumps(report, ensure_ascii=False, indent=1)),
                       (target.with_name(target.name + ".md"), markdown(report) if "runs" in report else report["text"])):
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
