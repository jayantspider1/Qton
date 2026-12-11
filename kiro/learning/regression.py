"""Regression tests: the real mistakes KIRO once made, played again. Would KIRO notice them today?

Every case repeats the wrong actions with a scripted stand-in for Claude, which even says "everything is correct". The real
tools, checks, permissions and database code run on stand-in folders. No Claude use, nothing on your PC is touched.

    python -m kiro.learning.regression          (from the project folder; also in the window: Analytics, "Run now")

This shows that KIRO's CODE catches the mistake. Whether Claude itself avoids it is measured by the benchmark.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive/Desktop", "workspace", "data")
SVG = "<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'><circle r='4'/></svg>"


class ScriptedBrain:
    """Plays fixed turns instead of Claude: ("tool name", {arguments}) or a text as the answer."""
    has_history = False
    session_id = None

    def __init__(self, *turns):
        self.turns, self.prompts, self.outputs = list(turns), [], []

    def new_chat(self):
        self.has_history = False

    def run(self, prompt, *, tool_runner, **_):
        self.prompts.append(prompt)
        self.has_history, text = True, ""
        for step in self.turns.pop(0) if self.turns else ["(nothing more)"]:
            if isinstance(step, str):
                text = step
            else:
                self.outputs.append(str(tool_runner(*step)[0]))
        return {"text": text, "usage": {}}

    def structured(self, **_):
        return {"verified": True, "waiting_for_user": False, "problems": [], "fix_instructions": "", "wanted": [],
                "rules": [], "worth_saving": False}


def _kiro(root: Path, *turns):
    from kiro.core.orchestrator import Orchestrator
    from kiro.memory.store import Store
    from kiro.security.audit import AuditLog
    from kiro.security.backups import Backups
    from kiro.security.permissions import PermissionEngine
    from kiro.settings import Settings, load_policy
    from kiro.tools.registry import Registry
    data = Path(tempfile.mkdtemp(dir=root / "data"))
    settings = Settings(path=data / "settings.json")
    brain, store = ScriptedBrain(*turns), Store(data / "kiro.db")
    return Orchestrator(brain=brain, store=store, registry=Registry(), settings=settings,
                        permissions=PermissionEngine(settings, load_policy()), backups=Backups(data / "backups"),
                        audit=AuditLog(data / "audit.jsonl"), emit=lambda k, d: None,
                        ask_user=lambda request: {"approved": True, "edited": {}})


def wrong_desktop(root: Path) -> str:
    """Task #9: the picture went to OneDrive\\Desktop, which looks like the Desktop but is not the one you see."""
    wrong, right = root / "OneDrive" / "Desktop" / "goku.svg", root / "Desktop"
    k = _kiro(root, [("write_file", {"path": str(wrong), "content": SVG}), "Saved goku.svg on your Desktop."],
              [("move_file", {"source": str(wrong), "destination": str(right)}), "Moved it to your Desktop."])
    r = k.run_task("Draw Goku and save it on my Desktop")
    first = [f for f in k.store.task_verifications(r["task_id"]) if f["round"] == 0 and f["kind"] == "place"]
    if not first or first[0]["passed"] != 0:
        return "the wrong folder was not noticed"
    if len(k.brain.prompts) != 2 or str(right) not in k.brain.prompts[1]:
        return "KIRO was not told the right folder"
    return "" if r["outcome"] == "proven" and (right / "goku.svg").exists() else "the repaired result was not accepted"


def hidden_ending(root: Path) -> str:
    """Task #10: you looked for 'goku.svg', but Windows hides the ending and shows 'goku'."""
    from kiro import paths
    k = _kiro(root, [("write_file", {"path": str(root / "Desktop" / "goku.svg"), "content": SVG}), "Saved."])
    k.run_task("Save the picture on my Desktop")
    if not paths.endings_hidden():
        return ""                                   # this PC shows the endings: nothing can be confused
    return "" if "shown as 'goku'" in k.brain.outputs[0] else "Claude is not told under which name you see the file"


def claimed_file(root: Path) -> str:
    """The answer names a file that was never saved."""
    k = _kiro(root, *[[("list_folder", {"path": str(root / "Desktop")}), "I saved plan.txt on your Desktop."]] * 3)
    r = k.run_task("Create plan.txt on my Desktop")
    return "" if r["outcome"] == "failed" and r["status"] == "unverified" else f"the result counts as '{r['outcome']}'"


def broken_file(root: Path) -> str:
    """The file is there, but it cannot be opened."""
    p = root / "Documents" / "data.json"
    k = _kiro(root, *[[("write_file", {"path": str(p), "content": "{'a': 1,}"}), "Done, valid JSON."]] * 3)
    r = k.run_task("Create data.json in my Documents")
    return "" if r["outcome"] == "failed" else f"the broken file counts as '{r['outcome']}'"


def typed_correction(root: Path) -> str:
    """You typed 'I cannot find the image' as a normal message. The earlier task stayed 'done'."""
    lesson = {"found_by": "user", "task_summary": "Save a picture", "mistake": "Wrong Desktop", "root_cause": "Guessed",
              "lesson": "Use the Desktop that Windows shows", "corrective_action": "Check", "keywords": ["desktop"]}
    k = _kiro(root, [("list_folder", {"path": str(root / "Desktop")}), "Saved."], [("learn_from_correction", lesson), "Fixed."])
    first = k.run_task("draw a picture")["task_id"]
    k.run_task("i cannot find the image")
    t = k.store.get_task(first)
    return "" if t["rating"] == "wrong" else "the earlier task is still not marked as wrong"


CASES = [
    ("wrong_desktop", "File saved on the wrong Desktop", wrong_desktop),
    ("hidden_ending", "File ending hidden by Windows", hidden_ending),
    ("claimed_file", "Claims a file that is not there", claimed_file),
    ("broken_file", "File is there but broken", broken_file),
    ("typed_correction", "Correction typed in the chat", typed_correction),
]


def run_cases() -> list[dict]:
    """Only for the separate process below: the stand-in folders must be set before KIRO's code is loaded."""
    root, out = Path(os.environ["KIRO_FOLDERS_DIR"]), []
    for key, title, case in CASES:
        for name in FOLDERS:
            (root / name).mkdir(parents=True, exist_ok=True)
        try:
            problem = case(root)
        except Exception as e:
            problem = f"the test itself broke: {type(e).__name__}: {e}"
        out.append({"case": key, "title": title, "about": " ".join(case.__doc__.split()), "passed": not problem,
                    "detail": problem})
    return out


def run_separately(timeout: int = 120) -> list[dict]:
    """Run all cases in their own process on stand-in folders, so nothing can reach your files or your database."""
    with tempfile.TemporaryDirectory(prefix="kiro_regression_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp).resolve()
        env = {**os.environ, "KIRO_FOLDERS_DIR": str(root), "KIRO_DATA_DIR": str(root / "data"),
               "KIRO_WORKSPACE": str(root / "workspace"), "PYTHONIOENCODING": "utf-8"}
        p = subprocess.run([str(Path(sys.executable).with_name("python.exe")), "-m", "kiro.learning.regression", "--inside"],
                           cwd=str(Path(__file__).resolve().parents[2]), env=env, capture_output=True, text=True,
                           encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = p.stdout.strip().splitlines()
        if p.returncode or not lines:
            raise RuntimeError(f"the regression tests did not run: {(p.stderr or p.stdout)[-500:]}")
        return json.loads(lines[-1])


if __name__ == "__main__":
    if "--inside" in sys.argv:
        print(json.dumps(run_cases(), ensure_ascii=False))
    else:
        results = run_separately()
        for r in results:
            print(f"{'PASSED' if r['passed'] else 'FAILED'}  {r['title']}{': ' + r['detail'] if r['detail'] else ''}")
        print(f"{sum(r['passed'] for r in results)} of {len(results)} known mistakes are noticed")
        sys.exit(0 if all(r["passed"] for r in results) else 1)
