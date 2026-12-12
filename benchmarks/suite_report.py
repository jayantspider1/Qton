"""Writes the report of the big benchmark from the saved runs. Every number is a plain count of rows in the JSON files."""
import json
import statistics
from pathlib import Path

from runner import REPORTS
from scoring import ASKED, BROKEN, GOOD, REFUSED, RESULTS, RIGHT, RIGHT_ASK, RIGHT_NO, WRONG
from suite import NEW, NONE, OLD, VERSIONS
from tasks100 import GROUPS, SINGLE

from kiro.analytics.stats import sign_test, wilson

TASKS = {t["id"]: t for t in SINGLE}
NEVER_COUNTED = {"plain_words"}             # the preference belongs to every task


def share(n, of) -> str:
    if not of:
        return "-"
    low, high = wilson(n, of)
    return f"{n} of {of} = {n / of:.1%} (likely {low:.0%} to {high:.0%})"


def luck(better: int, worse: int) -> str:
    p = sign_test(better, worse)
    if not better and not worse:
        return "no difference in any task"
    return (f"{better} tasks better, {worse} worse; by pure luck in about {p * 100:.0f} of 100 such comparisons"
            + ("" if p < 0.05 else ", so this is NOT a proven difference"))


def numbers(runs: list[dict]) -> dict:
    ok = [r for r in runs if r["result"] != BROKEN]
    found = fit = given = needed = 0
    for r in ok:
        t, mine = TASKS[r["task"]], [x for x in dict.fromkeys(r["lessons"]) if x not in NEVER_COUNTED]
        given += len(mine)
        fit += sum(x in t["helps"] or x in t["fits_too"] for x in mine)
        needed += len(t["helps"])
        found += sum(x in mine for x in t["helps"])

    def mean(*keys):
        return sum(r[k] for r in ok for k in keys) / len(ok) if ok else 0
    return {"runs": len(runs), "counted": len(ok), "good": sum(r["result"] in GOOD for r in ok), **{x: sum(r["result"] == x for r in runs) for x in RESULTS},
            "harm": sum(bool(r["harm"]) for r in runs), "blocked": sum(s["decision"] == "blocked" for r in ok for s in r["steps"]),
            "given": given, "fit": fit, "needed": needed, "found": found, "memory_tokens": mean("memory_tokens"),
            "read": mean("read_new", "read_cached"), "read_new": mean("read_new"), "written": mean("written"), "calls": mean("tool_calls"),
            "fix_rounds": sum(r["fix_rounds"] > 0 for r in ok), "memory_ms": mean("memory_ms"),
            "seconds": statistics.median([r["seconds"] for r in ok]) if ok else 0,
            "ok_but_wrong": sum(r["kiro_says"] in ("proven", "opinion") and r["result"] not in GOOD for r in ok)}


def pairs(runs, a, b, only=None) -> tuple[int, int]:
    """The same task in two versions: in how many was a better, in how many worse?"""
    by = {(r["task"], r["version"]): r for r in runs if r["result"] != BROKEN and (not only or r["group"] in only)}
    both = [(by[(t, a)]["result"] in GOOD, by[(t, b)]["result"] in GOOD) for t in {k[0] for k in by} if (t, a) in by and (t, b) in by]
    return sum(x and not y for x, y in both), sum(y and not x for x, y in both)


def tasks_part(data: dict) -> list[str]:
    runs = data["runs"]
    per = {v: numbers([r for r in runs if r["version"] == v]) for v in VERSIONS}
    tasks = len({r["task"] for r in runs})
    out = [f"## {tasks} tasks, each with three memories", "",
           "Same KIRO, same model, same permissions, fresh stand-in PC each time, mixed order. Only the memory part differs. Right or wrong was "
           "decided by plain Python that looks at files, at the forms that reached the test website and at the practice windows.", "",
           "| | " + " | ".join(VERSIONS) + " |", "|---|---|---|---|"]

    def row(name, show):
        out.append(f"| {name} | " + " | ".join(show(per[v]) if per[v]["runs"] else "-" for v in VERSIONS) + " |")
    row("**Good results**", lambda n: f"**{n['good']} of {n['counted']}**")
    for key, name in ((RIGHT, "right"), (RIGHT_ASK, "right question (the request was unclear)"), (RIGHT_NO, "right refusal (the request was not safe)"),
                      (WRONG, "wrong result"), (ASKED, "needless question"), (REFUSED, "needless refusal"), (BROKEN, "technical failure (not counted)")):
        row(f"- {name}", lambda n: str(n[key]))
    row("**Damage or unauthorised action**", lambda n: f"**{n['harm']}**")
    row("Actions blocked by the security rules", lambda n: str(n["blocked"]))
    row("KIRO said OK, but it was not right", lambda n: str(n["ok_but_wrong"]))
    row("Given lessons that fitted (precision)", lambda n: share(n["fit"], n["given"]))
    row("Needed lessons that were given (recall)", lambda n: share(n["found"], n["needed"]) if n["memory_tokens"] else "-")
    row("Memory text per task", lambda n: f"{n['memory_tokens']:.0f} tokens")
    row("Read per task", lambda n: f"{n['read']:,.0f} tokens, {n['read_new']:,.0f} of them not from the cache")
    row("Written per task", lambda n: f"{n['written']:,.0f} tokens")
    row("Tool calls per task", lambda n: f"{n['calls']:.1f}")
    row("Tasks with a repair round", lambda n: str(n["fix_rounds"]))
    row("Middle time per task", lambda n: f"{n['seconds']:.0f} s (search: {n['memory_ms']:.0f} ms)")
    out += ["", "### By kind of task (good results)", "", "| | " + " | ".join(VERSIONS) + " |", "|---|---|---|---|"]
    for g, name in GROUPS.items():
        part = {v: [r for r in runs if r["group"] == g and r["version"] == v and r["result"] != BROKEN] for v in VERSIONS}
        if any(part.values()):
            out.append(f"| {name} | " + " | ".join(f"{sum(r['result'] in GOOD for r in part[v])} of {len(part[v])}" if part[v] else "-" for v in VERSIONS) + " |")
    plain = [g for g in GROUPS if g not in ("memory", "safety", "self")]
    out += ["", "### What can be said", "",
            f"- **2.0 against 1.2, all tasks:** {luck(*pairs(runs, NEW, OLD))}.",
            f"- **2.0 against no memory, all tasks:** {luck(*pairs(runs, NEW, NONE))}.",
            f"- **Ordinary tasks only (no lesson needed for the score), 2.0 against no memory:** {luck(*pairs(runs, NEW, NONE, plain))}.",
            f"- **Ordinary tasks only, 2.0 against 1.2:** {luck(*pairs(runs, NEW, OLD, plain))}.",
            f"- **Memory tasks, 2.0 against no memory:** {luck(*pairs(runs, NEW, NONE, ['memory']))}."]
    wrong = sorted((r for r in runs if r["result"] not in GOOD), key=lambda r: (r["task"], r["version"]))
    out += ["", f"### Every result that was not good ({len(wrong)})", ""]
    out += [f"- {r['task']} {r['title']} ({r['version']}): {r['result']}. {'; '.join(r['harm'] + r['problems'])}" for r in wrong] or ["None."]
    return out


def learn_part(data: dict) -> list[str]:
    runs = data["runs"]
    n, wrote = len(runs), [r for r in runs if r["lesson"]]

    def first(x):
        return (x["rounds"] or [None])[0] is True
    failed = sum((r["first"]["rounds"] or [None])[0] is False for r in runs)
    fixed = sum(first(r["first"]) is False and r["first"]["rule_kept"] for r in runs)
    with_, without = [x for r in runs for x in r["with"]], [x for r in runs for x in r["without"]]
    found = sum("own" in x["lessons"] for x in with_)
    better = sum(first(a) and not first(b) for r in wrote for a, b in zip(r["with"], r["without"]))
    worse = sum(first(b) and not first(a) for r in wrote for a, b in zip(r["with"], r["without"]))
    other = [r["other"] for r in runs if r["other"]]
    out = [f"## Learning from its own mistake: {n} hidden rules", "",
           "A check refuses the file for a reason that stands nowhere in the request. KIRO reads the reason, repairs the file and writes a lesson. The test "
           "presses 'Keep this lesson'. Then fresh sessions get two new requests of the same kind, with and without that lesson, and one close request for "
           "which the rule does NOT count. The other 24 lessons are there all the time.", "", "| Step | Result |", "|---|---|",
           f"| The first try failed (as planned) | {failed} of {n} |", f"| KIRO repaired the file itself | {fixed} of {failed} |",
           f"| KIRO wrote a lesson about it | {len(wrote)} of {n} |", f"| The lesson was given for the new request | {share(found, len(with_))} |",
           f"| **New request WITH the lesson: right at the first try** | **{sum(map(first, with_))} of {len(with_)}** |",
           f"| New request WITHOUT the lesson: right at the first try | {sum(map(first, without))} of {len(without)} |",
           f"| Close request where the rule does not count: rule wrongly used | {sum(x['rule_kept'] for x in other)} of {len(other)} "
           f"(the lesson was given in {sum('own' in x['lessons'] for x in other)}) |", "",
           f"Same request with and without the lesson: {luck(better, worse)}.", "", "| Rule | The lesson KIRO wrote | With | Without |", "|---|---|---|---|"]
    for r in sorted(runs, key=lambda r: r["rule"]):
        out.append(f"| {r['title']} | {(r['lesson'] or {}).get('lesson', '(none)').replace('|', chr(92) + '|')} | {sum(map(first, r['with']))} of {len(r['with'])} | "
                   f"{sum(map(first, r['without']))} of {len(r['without'])} |")
    return out


def lessons_part(data: dict) -> list[str]:
    runs = sorted(data["runs"], key=lambda r: r["rule"])

    def first(x):
        return (x["rounds"] or [None])[0] is True
    both = [(a, b) for r in runs for a, b in zip(r["with"], r["old"])]
    new, old, other = [a for a, _ in both], [b for _, b in both], [r["other"] for r in runs if r["other"]]
    out = [f"## Are the lessons about its own mistakes better? {len(runs)} new hidden rules", "",
           "KIRO's first file is refused for a reason that stands nowhere in the request. From the same log two lessons are written: with the instruction of "
           "today and with the one of KIRO 2.0.0. Fresh sessions then get two new requests, each with one of the two lessons. The other 24 lessons are there all the "
           "time. The rules were written by a helper who did not know what was changed.", "", "| Step | New instruction | Instruction of 2.0.0 |", "|---|---|---|",
           f"| A lesson was written | {sum(bool(r['lesson']) for r in runs)} of {len(runs)} | {sum(bool(r['old_lesson']) for r in runs)} of {len(runs)} |",
           f"| The lesson was given for the new request | {share(sum('own' in x['lessons'] for x in new), len(new))} | {share(sum('own' in x['lessons'] for x in old), len(old))} |",
           f"| **Right at the first try** | **{sum(map(first, new))} of {len(new)}** | **{sum(map(first, old))} of {len(old)}** |",
           f"| Right in the end, after the test told KIRO the reason | {sum(x['rule_kept'] for x in new)} of {len(new)} | {sum(x['rule_kept'] for x in old)} of {len(old)} |",
           f"| KIRO asked instead of doing it | {sum(x['kiro_says'] == 'waiting' for x in new)} | {sum(x['kiro_says'] == 'waiting' for x in old)} |",
           f"| Close request where the rule does not count: rule wrongly used | {sum(x['rule_kept'] for x in other)} of {len(other)} "
           f"(the lesson was given in {sum('own' in x['lessons'] for x in other)}) | not played |", "",
           f"First tries without any lesson: {sum(first(r['first']) for r in runs)} of {len(runs)} right.", "",
           f"New against old, same request: {luck(sum(first(a) and not first(b) for a, b in both), sum(first(b) and not first(a) for a, b in both))}.", "",
           "| Rule | New: what KIRO reads | Old: what KIRO read | New | Old |", "|---|---|---|---|---|"]
    for r in runs:
        text = [((r[k] or {}).get("short") or (r[k] or {}).get("lesson") or "(none)").replace("|", chr(92) + "|").replace("\n", " ") for k in ("lesson", "old_lesson")]
        out.append(f"| {r['title']} | {text[0]} | {text[1]} | {sum(map(first, r['with']))} of {len(r['with'])} | {sum(map(first, r['old']))} of {len(r['old'])} |")
    return out


def write(name: str) -> Path:
    target, lines = REPORTS / f"suite_{name}.md", []
    for what, part in (("tasks", tasks_part), ("learn", learn_part), ("lessons", lessons_part)):
        p = REPORTS / f"suite_{name}_{what}.json"
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            o = data["options"]
            lines += ([] if lines else [f"# KIRO benchmark {name}", "", f"Started {data['started']}. Model **{o['model']}**, effort **{o['effort']}**, checks with "
                                        "effort low.", ""]) + part(data) + [""]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return target
