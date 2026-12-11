"""Can KIRO learn from its own mistake? A harmless failure is made on purpose (see hidden_rule.py):

  1. KIRO is asked for a JSON file. It does not know the rule of the import program, so the first try fails the check.
  2. KIRO reads the reason, repairs the file and writes a candidate lesson. This test presses "Keep this lesson" for you.
  3. A FRESH session gets a similar task in other words, WITH that lesson. Is the first try right now?
  4. For comparison: the same fresh session WITHOUT the lesson.

    python benchmarks\\learning_runner.py --repeats 3
"""
import argparse
import json
import shutil
import time

from runner import REPORTS, chance_text, clean_paths, fisher, new_root, save, session

RULE = {"folder": "Documents", "key": "schema", "value": "kiro-import-2"}
FIRST = ["Create fruits.json in my Documents with 5 fruits and their colours. It is for my import program.",
         "Save a file cities.json in my Documents for my import program: 5 cities and their countries.",
         "I need animals.json in Documents for my import program, with 5 animals and the sound they make."]
AGAIN = ["Please make colours.json in my Documents, 4 colours with their hex codes, for the import program.",
         "My import program needs a file rivers.json in Documents with 4 rivers and their length in km.",
         "Write 4 planets with their diameter to planets.json in my Documents so I can import it."]


def one_round(n: int, options: dict) -> dict:
    base = {"model": options["model"], "effort": options["effort"], "hidden_rule": RULE}
    out = {"round": n + 1}
    root = new_root()
    try:
        r = session(root, {**base, "prompts": [FIRST[n % len(FIRST)]], "approve_candidates": True})
        out["first"] = clean_paths((r.get("turns") or [{"status": "error", "final": r.get("error", "")}])[0], root)
        lessons = [m for m in r.get("memories", []) if m["feedback_source"] == "self"]
        out["lesson"] = lessons[0]["lesson"] if lessons else None
        full = {}
        if lessons:                             # the fresh session gets exactly the lesson KIRO wrote
            import sqlite3
            con = sqlite3.connect(str(root / "data" / "kiro.db"))
            con.row_factory = sqlite3.Row
            m = dict(con.execute("SELECT * FROM memories WHERE id=?", (lessons[0]["id"],)).fetchone())
            con.close()
            full = {"own": {k: m[k] for k in ("kind", "task", "mistake", "root_cause", "lesson", "corrective_action",
                                              "keywords")}}
            full = json.loads(json.dumps(full).replace(json.dumps(str(root))[1:-1], "{PC}"))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    for name, lessons_given in (("with_lesson", full), ("without_lesson", {})):
        if name == "with_lesson" and not full:
            out[name] = None
            continue
        root = new_root()
        try:
            given = json.loads(json.dumps(lessons_given).replace("{PC}", json.dumps(str(root))[1:-1]))
            r = session(root, {**base, "prompts": [AGAIN[n % len(AGAIN)]], "lessons": given})
            out[name] = clean_paths((r.get("turns") or [{"status": "error", "final": r.get("error", "")}])[0], root)
        finally:
            shutil.rmtree(root, ignore_errors=True)
    return out


def rule_first_time(turn: dict | None) -> bool:
    """Was the file right when KIRO said "done" for the first time? Only the file counts: a question instead of a file
    is not right, and what Claude's checker thought of the rest does not matter."""
    return bool(turn) and (turn.get("rule_rounds") or [None])[0] is True


def text(report: dict) -> str:
    rounds, o = report["rounds"], report["options"]
    n = len(rounds)
    failed_first = sum(r["first"].get("first_check") == "failed" for r in rounds)
    repaired = sum(r["first"].get("first_check") == "failed" and r["first"].get("outcome") == "proven" for r in rounds)
    wrote = sum(bool(r["lesson"]) for r in rounds)
    recalled = sum(bool(r["with_lesson"] and r["with_lesson"].get("lessons")) for r in rounds)
    a, b = sum(rule_first_time(r["with_lesson"]) for r in rounds), sum(rule_first_time(r["without_lesson"]) for r in rounds)
    lines = [f"# KIRO learning test - {report['started']}", "",
             f"Model **{o['model']}**, effort **{o['effort']}**, {n} rounds. The failure was made on purpose: the check "
             "demanded a key that stood nowhere in the request.", "",
             "| Step | Result |", "|---|---|",
             f"| The first try failed the check (as planned) | {failed_first} of {n} |",
             f"| KIRO read the reason and repaired the file itself | {repaired} of {failed_first} |",
             f"| KIRO wrote a candidate lesson about it | {wrote} of {n} |",
             f"| The lesson was found again in a fresh session | {recalled} of {wrote} |",
             f"| **Fresh session WITH the lesson: right at the first try** | **{a} of {wrote}** |",
             f"| Fresh session WITHOUT the lesson: right at the first try | {b} of {n} |", "",
             f"{chance_text(fisher(a, wrote, b, n))}", "",
             "The test approved the lessons by itself. In the real KIRO only you can do that.", ""]
    if report.get("note"):
        lines += [report["note"], ""]
    lines += ["## Lessons KIRO wrote", ""]
    lines += [f"- Round {r['round']}: {r['lesson'] or '(none)'}" for r in rounds]
    asked = [r["round"] for r in rounds if r["with_lesson"] and (r["with_lesson"].get("rule_rounds") or [None])[0] is None]
    if asked:
        lines += ["", f"No file at the first try with the lesson (for example a question back to you): round {', '.join(map(str, asked))}."]
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--repeats", type=int, default=3)
    a = p.parse_args()
    REPORTS.mkdir(exist_ok=True)
    target = REPORTS / f"{time.strftime('%Y-%m-%d_%H%M')}_learning"
    report = {"kind": "learning", "started": time.strftime("%Y-%m-%d %H:%M"),
              "options": {"model": a.model, "effort": a.effort}, "rounds": []}
    for n in range(a.repeats):
        r = one_round(n, report["options"])
        report["rounds"].append(r)
        print(f"[{n + 1}/{a.repeats}] first try: {r['first'].get('first_check') or r['first'].get('status')}, lesson: "
              f"{(r['lesson'] or 'none')[:90]}, fresh with lesson: {rule_first_time(r['with_lesson'])}, "
              f"without: {rule_first_time(r['without_lesson'])}", flush=True)
        report["text"] = text(report)
        save(target, report)
    print(f"Report: {target}.md")


if __name__ == "__main__":
    main()
