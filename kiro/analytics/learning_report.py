"""What became of each lesson, the regression tests, and the saved benchmark reports, for the Analytics tab."""
import json
from pathlib import Path


def lessons(store) -> list[dict]:
    """One line per lesson or skill: how often it was recalled, fitted, was followed, and what Python proved then."""
    counts = store.lesson_counts()
    out = []
    for m in store.list_memories():
        if m["kind"] == "preference" or m["validation_status"] in ("candidate", "rejected"):
            continue
        c = counts.get(m["id"], {})
        judged = c.get("relevant", 0) + c.get("not_relevant", 0)
        out.append({"id": m["id"], "kind": m["kind"], "lesson": m["lesson"], "active": m["validation_status"] == "verified",
                    "recalled": c.get("retrieved", 0), "judged": judged, "fitted": c.get("relevant", 0),
                    "followed": c.get("followed", 0), "right": c.get("verified_success", 0),
                    "wrong": c.get("verified_failure", 0)})
    return out


def regression(store) -> dict:
    """The newest run, and how many runs there are."""
    last = store.last_regression()
    return {"when": last[0]["ts"] if last else None, "cases": last,
            "passed": sum(r["passed"] for r in last), "of": len(last)}


def benchmarks(folder: Path, limit: int = 6) -> list[dict]:
    """Short form of the newest reports in benchmarks/reports. A damaged file is skipped."""
    out = []
    for p in sorted(Path(folder).glob("*.json"), reverse=True):
        if len(out) == limit:
            break
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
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
