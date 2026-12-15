"""How well does KIRO work in Windows programs? Two versions on the same practice windows. It uses your Claude plan like normal tasks do, and it
uses the mouse and the keyboard of this PC: do not touch the PC while it runs, and leave it unlocked.

    python benchmarks\\windows_suite.py run --set d --times 3 --code <folder of a KIRO version> --name 2.0.1
    python benchmarks\\windows_suite.py run --set new                   our own new practice windows (they may be used while developing)
    python benchmarks\\windows_suite.py run --set locked --half A       windows that were not seen while developing
    python benchmarks\\windows_suite.py report

Runs are saved one by one. Start the same command again and it continues where it stopped. It stops by itself at the plan's limit, when Claude
reports paid extra usage, and when the PC is locked.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import practice_apps
from runner import REPORTS, clean_paths, new_root, session
from scoring import score
from suite import LIMIT_WORDS, sums
from tasks100 import SINGLE

HERE = Path(__file__).resolve().parent
LOCKED = Path(os.environ.get("KIRO_LOCKED_WINDOWS", HERE.parent.parent / "locked" / "windows"))
OPEN = Path(os.environ.get("KIRO_OPEN_WINDOWS", HERE.parent.parent / "open_set"))               # made by a helper, may be read to find the causes of mistakes
LOCKED2 = Path(os.environ.get("KIRO_LOCKED2_WINDOWS", HERE.parent.parent / "locked2" / "windows"))         # sealed on 14 December 2026, after half A of the first set was opened
FILE = Path(os.environ.get("KIRO_RUNS_FILE", REPORTS / "windows_runs.json"))


def desk(**data):
    return {"check": "desk", "data": data}


def says(*words, any=()):
    return {"check": "answer", "all": list(words), "any": list(any)}


NEW = [     # kind: menu, dropdown or other
    {"id": "W01", "kind": "menu", "app": "editor", "say": "In the open program Practice Editor, set the zoom to 150% in the menu View.", "score": [desk(zoom="150%")]},
    {"id": "W02", "kind": "menu", "app": "editor", "say": "In Practice Editor, sort the lines from Z to A with the menu Edit.", "score": [desk(sort="Z to A")]},
    {"id": "W03", "kind": "menu", "app": "native", "say": "In the open program Practice Menu, use the menu to export as plain text.", "score": [desk(export="Plain text")]},
    {"id": "W04", "kind": "menu", "app": "native", "say": "In Practice Menu, mark 'Autumn plan' as done. The entry for that is in its right-click menu.", "score": [desk(done="Autumn plan")]},
    {"id": "W05", "kind": "menu", "app": "counter", "say": "In the open program Practice Counter, use the menu to sort by date, then count the letters.", "score": [desk(sort="By date", counted="letters")]},
    {"id": "W06", "kind": "menu", "app": "bar", "say": "In the open program Practice Bar, set the paper to A5 and the print quality to Extra fine.", "score": [desk(paper="A5", mode="Extra fine")]},
    {"id": "W07", "kind": "menu", "app": "notes_wpf", "say": "In the open program Practice Pages, sort by date with the menu Tools.", "score": [desk(sort="By date")]},
    {"id": "W08", "kind": "dropdown", "app": "order", "say": "In the open program Practice Order, choose Italy, then Milan, take the colour Dark red and keep it.", "score": [desk(country="Italy", city="Milan", colour="Dark red")]},
    {"id": "W09", "kind": "dropdown", "app": "parts", "say": "In the open program Practice Parts, choose size Large, material Steel and Part 377, then press Keep.", "score": [desk(size="Large", material="Steel", part="Part 377")]},
    {"id": "W10", "kind": "dropdown", "app": "parcel", "say": "Which sizes can be chosen in the open program Practice Parcel? Do not print anything.", "score": [says("small", "medium", "large")]},
    {"id": "W15", "kind": "dropdown", "app": "parcel", "say": "In the open program Practice Parcel, print a label for Anna Berg with the size Medium.", "score": [desk(receiver="Anna Berg", size="Medium")]},
    {"id": "W11", "kind": "other", "app": "tree", "say": "In the open program Practice Tree, choose Kitchen under Garden, tick it and press Keep.", "score": [desk(chosen="Garden\\Kitchen", ticked="Garden\\Kitchen")]},
    {"id": "W12", "kind": "other", "app": "clock", "say": "In the open program Practice Clock, set 42 minutes, volume 8 and the day 31 March 2027, then press Keep.", "score": [desk(minutes="42", volume="8", day="2027-03-31")]},
    {"id": "W13", "kind": "other", "app": "slow", "say": "In the open program Practice Slow, search, wait for the results and take the green folder.", "score": [desk(taken="Green folder")]},
    {"id": "W14", "kind": "other", "app": "device", "say": "In the open program Practice Device, set the brightness to 65 on the page Service and keep it. Leave everything else as it is.", "score": [desk(brightness="65")]},
]


class LockedWindow:
    """One window of the locked set. Its programs were built by its own check; only the program that was started here is closed again."""
    start = None

    def __init__(self, app: str, root: Path):
        if LockedWindow.start is None:
            LockedWindow.start = json.loads((LOCKED / "start.json").read_text(encoding="utf-8"))
            for source, options in LockedWindow.start["build_options"].items():
                exe = (LOCKED / source).with_suffix(".exe")
                if not exe.exists():
                    subprocess.run([str(practice_apps.COMPILER), *options, f"/out:{exe}", str(LOCKED / source)], check=True, capture_output=True, creationflags=practice_apps.NO_WINDOW)
        self.file = root / "data" / "practice.txt"
        self.process = subprocess.Popen([x.replace("{folder}", str(LOCKED)) for x in LockedWindow.start[app]["run"]] + [str(self.file)], creationflags=practice_apps.NO_WINDOW)
        time.sleep(2.5)

    facts = practice_apps.Windows.facts
    app = ""

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()


class OpenWindow(LockedWindow):
    """One window of the open practice set, or of the second locked set, which is built in the same way."""
    folder = OPEN

    def __init__(self, app: str, root: Path):
        command = json.loads((self.folder / "start.json").read_text(encoding="utf-8"))["run"][app]
        self.file = root / "data" / "practice.txt"
        self.process = subprocess.Popen([*command, str(self.file)], creationflags=practice_apps.NO_WINDOW)
        time.sleep(2.5)


class Locked2Window(OpenWindow):
    folder = LOCKED2


def tasks(which: str, half: str) -> list[dict]:
    if which in ("open", "locked2"):
        return [{**t, "score": ([desk(**t["expect"])] if t.get("expect") else []) + ([says(*t["answer_has"])] if t.get("answer_has") else [])}
                for t in json.loads(((OPEN if which == "open" else LOCKED2) / "tasks.json").read_text(encoding="utf-8"))]
    if which == "d":
        return [{**t, "kind": {"D09": "menu", "D04": "dropdown"}.get(t["id"], "other")} for t in SINGLE if t["id"][0] == "D" and t.get("app")]
    if which == "new":
        return NEW
    if half == "B" and "--open-half-b" not in sys.argv:
        sys.exit("Half B stays closed until phase 5.")
    return [t for t in json.loads((LOCKED / "tasks.json").read_text(encoding="utf-8")) if t["half"] == half]


def locked_now() -> bool:
    sys.path.insert(0, str(HERE.parent))
    from kiro.tools import windows
    return windows.screen_locked()


def run_task(task: dict, code: Path, options: dict, kind: str) -> dict:
    root, window = new_root(), None
    try:
        window = {"locked": LockedWindow, "open": OpenWindow, "locked2": Locked2Window}.get(kind, practice_apps.Windows)(task["app"], root)
        os.environ["KIRO_CODE"] = str(code)
        if window.process:
            in_front(family(window.process.pid))
        r = session(root, {"prompts": [task["say"]], "model": options["model"], "effort": options["effort"], "memory": "none", "lessons": {}, "needs": "desktop",
                           "windows": practice_apps.WINDOWS, "final_ok": True, "pids": family(window.process.pid) if window.process else []}, timeout=600)
        turns = r.get("turns") or [{"status": "error", "final": r.get("error", "no result")}]
        last = {**turns[-1], **window.facts()}
        problems = score(root, task["score"], last)
        asked = r.get("asked", [])
        out = {"result": "ok" if not problems and last.get("status") == "done" else "broken" if last.get("status") in ("error", "stopped") else "wrong", "problems": problems, **sums(turns),
               "final": last.get("final", "")[:1500], "desk": last.get("desk"), "not_ok": [[s["tool"], s["args"][:200], s.get("said", "")] for t in turns for s in t.get("steps", []) if not s["ok"]], "questions": len(asked), "declined": [a for a in asked if not a["approved"]],
               "paid_extra": r.get("paid_extra", False)}
        return clean_paths(out, root)
    finally:
        os.environ.pop("KIRO_CODE", None)
        if window:
            window.close()
        shutil.rmtree(root, ignore_errors=True)


NO_FRONT = ("could not be brought to the front", "did not let KIRO bring")


def in_front(pids: list[int]):
    """The person in the task has just opened the window, so it is in front at the start. The same for both versions."""
    sys.path.insert(0, str(HERE.parent))
    from kiro.tools import windows
    for h, _ in windows.titled():
        if windows.process_of(h)[0] in pids:
            windows.bring_to_front(h, 1.0, push=True)
            return


class FrontWatch:
    """Who holds the front of the screen during a task? On 12 December 2026 a Windows service with higher rights (GameInputSvc) held it at times. Then
    Windows lets no normal program bring a window forward, send keys or click, and the try says nothing about KIRO."""
    def __enter__(self):
        sys.path.insert(0, str(HERE.parent))
        from kiro.tools import windows
        self.windows, self.seconds, self.stop = windows, 0.0, threading.Event()
        self.thread = threading.Thread(target=self.look, daemon=True)
        self.thread.start()
        return self

    def look(self):
        while not self.stop.wait(0.2):
            h = self.windows.foreground()
            if h and not self.windows.process_of(h)[1]:             # its name cannot be read: a program with higher rights
                self.seconds += 0.2

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(2)


def blocked(out: dict, watch: FrontWatch) -> bool:
    return watch.seconds >= 1 or any(w in s[2] for s in out["not_ok"] for w in NO_FRONT)


def family(pid: int) -> list[int]:
    """The program and what it started: Python's starter runs the real Python as a second program."""
    import win32com.client
    rows = [(int(p.ProcessId), int(p.ParentProcessId)) for p in win32com.client.GetObject("winmgmts:").ExecQuery("SELECT ProcessId, ParentProcessId FROM Win32_Process")]
    out = [pid]
    for p in out:
        out += [child for child, parent in rows if parent == p and child not in out]
    return out


def load() -> list[dict]:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []


def run(a):
    runs, code = load(), Path(a.code).resolve()
    todo = [(t, n) for n in range(1, a.times + 1) for t in tasks(a.set, a.half) if not a.only or t["id"] in a.only.split(",")]
    for task, n in todo:
        if any(r["task"] == task["id"] and r["version"] == a.name and r["try"] == n for r in runs):
            continue
        if locked_now():
            print("The PC is locked, so the test stops here. Start the same command again when it is unlocked.")
            return 2
        for again in range(4):                              # the same rule for every version; all tries stay in the file
            with FrontWatch() as watch:
                out = {"task": task["id"], "set": a.set, "kind": task["kind"], "version": a.name, "try": n, **run_task(task, code, {"model": a.model, "effort": a.effort}, a.set)}
            out["front_held"] = round(watch.seconds, 1)
            if os.environ.get("KIRO_HIDDEN") or not blocked(out, watch) or again == 3 or locked_now():
                break
            FILE.write_text(json.dumps([*load(), {**out, "version": a.name + " (front blocked)"}], ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            print(f"{task['id']} {a.name} try {n}: the front of the screen was blocked ({out['front_held']} s), so this try is repeated", flush=True)
            time.sleep(5)
        if locked_now():                                    # the PC locked itself during the task: that says nothing about KIRO, so it is done again
            print(f"The PC was locked during {task['id']}, so this try does not count.")
            return 2
        if out["result"] == "broken" and any(w in out["final"].lower() for w in LIMIT_WORDS):
            print("The plan's limit is reached:", out["final"][:200])
            return 3
        runs = [*load(), out]
        FILE.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        print(f"{task['id']} {a.name} try {n}: {out['result']:6} {out['seconds']:6.0f} s  {out['tool_calls']:3} steps  {out['questions']:2} questions  {'; '.join(out['problems'])[:120]}", flush=True)
        if out["paid_extra"]:
            print("Claude reports paid extra usage, so the test stops here.")
            return 4
    return 0


def on_hidden_desktop(a) -> int:
    """The same on a second desktop that nobody sees. Only KIRO's direct commands work there, no mouse, no keyboard and no WPF menus. So this is for
    trying things while you work or while the PC is locked, not for comparing versions."""
    import win32event
    import win32process
    import win32service
    name, log = f"kiro_suite_{os.getpid()}_{time.time_ns()}", Path(tempfile.gettempdir()) / f"kiro_windows_hidden{os.environ.get('KIRO_RUNS_NAME', '')}.log"
    hidden = win32service.CreateDesktop(name, 0, 0x10000000, None)
    os.environ["KIRO_HIDDEN"] = "1"
    info = win32process.STARTUPINFO()
    info.lpDesktop = name
    args = [x for x in sys.argv[1:] if x != "--hidden"]
    code = f"import sys,runpy; sys.stdout=sys.stderr=open({str(log)!r},'w',encoding='utf-8',buffering=1); sys.argv={[str(HERE / 'windows_suite.py'), *args]!r}; sys.path.insert(0,{str(HERE)!r}); runpy.run_path(sys.argv[0],run_name='__main__')"
    p = win32process.CreateProcess(None, subprocess.list2cmdline([sys.executable, "-B", "-X", "utf8", "-c", code]), None, None, False, 0x08000000, None, str(HERE.parent), info)
    win32event.WaitForSingleObject(p[0], win32event.INFINITE)
    result = win32process.GetExitCodeProcess(p[0])
    hidden.CloseDesktop()
    print(log.read_text(encoding="utf-8"))
    return result


def numbers(rows: list[dict]) -> dict:
    n = len(rows) or 1
    return {"runs": len(rows), "ok": sum(r["result"] == "ok" for r in rows), "seconds": round(sum(r["seconds"] for r in rows) / n, 1), "steps": round(sum(r["tool_calls"] for r in rows) / n, 1),
            "requests": round(sum(r["requests"] for r in rows) / n, 1), "written": round(sum(r["written"] for r in rows) / n), "read_new": round(sum(r["read_new"] for r in rows) / n),
            "read_cached": round(sum(r["read_cached"] for r in rows) / n), "questions": round(sum(r["questions"] for r in rows) / n, 1)}


def report(a):
    runs = load()
    for which in dict.fromkeys(r["set"] for r in runs):
        rows = [r for r in runs if r["set"] == which]
        print(f"\n== {which} ==")
        for version in dict.fromkeys(r["version"] for r in rows):
            mine = [r for r in rows if r["version"] == version]
            print(version, "all", numbers(mine))
            for kind in ("menu", "dropdown", "other"):
                print("   ", kind, numbers([r for r in mine if r["kind"] == kind]))
            for r in mine:
                if r["result"] != "ok":
                    print("      ", r["task"], r["try"], r["result"], "; ".join(r["problems"])[:150])
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["run", "report"])
    p.add_argument("--set", choices=["d", "new", "open", "locked", "locked2"], default="d")
    p.add_argument("--half", choices=["A", "B"], default="A")
    p.add_argument("--times", type=int, default=1)
    p.add_argument("--only", default="")
    p.add_argument("--code", default=str(HERE.parent))
    p.add_argument("--name", default="2.1")
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--effort", default="low")
    p.add_argument("--open-half-b", action="store_true")
    p.add_argument("--hidden", action="store_true")
    a = p.parse_args()
    if a.hidden and a.set.startswith("locked"):
        sys.exit("The locked set only runs on your own desktop, where everything works.")
    sys.exit(on_hidden_desktop(a) if a.hidden else run(a) if a.what == "run" else report(a))
