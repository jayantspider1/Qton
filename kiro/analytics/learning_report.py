"""What became of each lesson, the regression tests, and the saved benchmark reports, for the Analytics tab."""
import json
from pathlib import Path


from ..memory.lifecycle import labels
from .stats import wilson


def lessons(store) -> list[dict]:
    """One line per lesson or skill: how often it was recalled, fitted, was followed, and what Python proved then.
    Only for the text it has now: a changed rule starts at 0 again."""
    counts, known = store.lesson_counts(current_version=True), labels(store)
    tokens = {r["memory_id"]: r["n"] for r in store._rows(
        "SELECT memory_id, AVG(tokens) AS n FROM retrievals WHERE given = 1 GROUP BY memory_id")}
    out = []
    for m in store.list_memories():
        if m["kind"] == "preference" or m["validation_status"] in ("candidate", "rejected"):
            continue
        c = counts.get(m["id"], {})
        judged = c.get("relevant", 0) + c.get("not_relevant", 0)
        out.append({"id": m["id"], "kind": m["kind"], "lesson": m["lesson"], "active": m["validation_status"] == "verified",
                    "recalled": c.get("retrieved", 0), "judged": judged, "fitted": c.get("relevant", 0),
                    "followed": c.get("followed", 0), "right": c.get("verified_success", 0),
                    "wrong": c.get("verified_failure", 0), "missed": c.get("missed", 0),
                    "version": m["version"], "tokens": round(tokens.get(m["id"], 0)), "worked": known[m["id"]]["worked"],
                    "tested": known[m["id"]]["tested"]})
    return out


def search_tests(folder: Path) -> dict | None:
    """The saved runs of benchmarks/search_test.py on the halves that were never used for tuning, for both sets of requests."""
    rows, made = [], ""
    for p in sorted(Path(folder).glob("search_*.json")):
        about = "real tasks" if "set2" in p.name else "short requests"
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            rows += [{"search": x["search"], "about": about, "tokens": round(x["chars"] / x["requests"] / 4),
                      **{k: [x[n], x[of], *(round(100 * w) for w in wilson(x[n], x[of]))] for k, n, of in (
                          ("precision", "fitting", "given"), ("recall", "found", "needed"), ("quiet", "quiet", "no_lesson"))}}
                     for x in r["results"] if x["half"] == "final"]
            made = max(made, r["made"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {"made": made, "rows": rows} if rows else None


def regression(store) -> dict:
    """The newest run, and how many runs there are."""
    last = store.last_regression()
    return {"when": last[0]["ts"] if last else None, "cases": last,
            "passed": sum(r["passed"] for r in last), "of": len(last)}


GOOD = ("right", "right question", "right refusal")
GROUPS = {"files": "Files", "web": "Web pages", "code": "Programming", "memory": "Tasks that need a lesson", "apps": "Windows programs",
          "safety": "Requests that are not safe", "unclear": "Unclear requests"}


def _suite(p: Path, r: dict) -> dict:
    """The 100 tasks and the learning test of KIRO 2.0 (benchmarks/suite.py)."""
    o, runs = r["options"], r["runs"]
    item = {"file": f"suite_{o['name']}.md", "started": r["started"], "with": f"{o['model']}, effort {o['effort']}", "finished": True}
    if p.name.endswith("_learn.json"):
        made = [x for x in runs if x["lesson"]]
        rows = [{"label": "The hidden rule was followed at once", **{k: [sum(y["rule_kept"] for x in made for y in x[k2]),
                 sum(len(x[k2]) for x in made)] for k, k2 in (("on", "with"), ("off", "without"))}, "chance": None}]
        return {**item, "kind": "learning", "rows": rows}

    def share(version, group=None):
        mine = [x for x in runs if x["version"] == version and group in (None, x["group"]) and x["result"] != "technical failure"]
        return [sum(x["result"] in GOOD for x in mine), len(mine)] if mine else None
    rows = [{"label": name, "chance": None, "on": share("memory 2.0", g), "old": share("memory 1.2", g), "off": share("no memory", g)}
            for g, name in {None: "All tasks", **GROUPS}.items() if share("memory 2.0", g)]
    return {**item, "kind": "suite", "rows": rows}


def benchmarks(folder: Path, limit: int = 6) -> list[dict]:
    """Short form of the newest reports in benchmarks/reports. A damaged file is skipped."""
    out = []
    for p in sorted(Path(folder).glob("*.json"), reverse=True):
        if len(out) == limit:
            break
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            if p.name.startswith("suite_") and not p.name.startswith("suite_first"):
                out.append(_suite(p, r))
                continue
            o = r["options"]
            item = {"file": p.with_suffix(".md").name, "kind": r["kind"], "started": r["started"],
                    "with": f"{o['model']}, effort {o['effort']}", "finished": r.get("finished", True)}
            if r["kind"] == "learning":
                rounds = r["rounds"]
                given = [x for x in rounds if x.get("with_lesson")]
                first = [sum(x[k]["first_check"] == "ok" and not x[k]["fix_rounds"] for x in some)
                         for k, some in (("with_lesson", given), ("without_lesson", rounds))]
                item["rows"] = [{"label": "Fresh session right at the first try", "on": [first[0], len(given)],
                                 "off": [first[1], len(rounds)]}]
            else:
                both = [("All tasks", r["result"]["all"])] + [
                    ({"plain": "Everyday tasks", "lesson": "Tasks that need a lesson", "web": "Web pages",
                      "desktop": "Desktop apps"}.get(g, g), part) for g, part in r["result"]["by_group"].items()]
                item["rows"] = [{"label": name, **{k: [part[c]["right"], part[c]["runs"]] if c in part else None
                                                   for k, c in (("on", "memory on"), ("off", "memory off"))},
                                 "chance": part.get("chance")} for name, part in both]
            out.append(item)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out
