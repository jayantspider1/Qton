"""Counts for the Analytics tab. Every number is a plain count of rows in KIRO's database, nothing is estimated.

A row is always {"n": 5, "of": 8}: 5 of 8. When "of" is 0 the window says "no data yet".
"Not measured" are tasks from before KIRO 1.2: they are counted as such and never guessed.
"""
WORKED = "t.outcome IN ('proven', 'opinion', 'failed', 'unchecked')"      # KIRO did something on the PC and finished


def _row(key: str, label: str, n: int, of: int, about: str) -> dict:
    return {"key": key, "label": label, "n": int(n or 0), "of": int(of or 0), "about": about}


def _by_kind(store, since: float) -> list[dict]:
    """Results for each kind of task. A task can be of several kinds, then it is counted in each."""
    out: dict[str, dict] = {}
    for t in store._rows(f"SELECT category, outcome, rating, {WORKED} AS worked FROM tasks t WHERE t.created >= ? AND "
                         "t.status != 'running' AND t.memory_tokens IS NOT NULL", (since,)):
        for kind in (t["category"] or "unknown").split(", "):
            k = out.setdefault(kind, {"kind": kind, "tasks": 0, "worked": 0, "proven": 0, "failed": 0, "wrong": 0})
            k["tasks"] += 1
            k["worked"] += bool(t["worked"])
            k["proven"] += t["outcome"] == "proven"
            k["failed"] += t["outcome"] == "failed"
            k["wrong"] += t["rating"] == "wrong"
    return sorted(out.values(), key=lambda k: -k["tasks"])


def collect(store, since: float = 0) -> dict:
    """since: only tasks from this time on (seconds since 1970, 0 = all)."""
    def count(where: str, table: str = "tasks t", what: str = "COUNT(*)"):
        return store._rows(f"SELECT {what} AS n FROM {table} WHERE t.created >= ? AND ({where})", (since,))[0]["n"] or 0

    def events(*names) -> int:
        marks = ",".join(f"'{n}'" for n in names)
        return count(f"e.event IN ({marks})", "lesson_events e JOIN tasks t ON t.id = e.task_id")

    def steps(where: str) -> int:
        return count(where, "steps s JOIN tasks t ON t.id = s.task_id")

    total = count("t.status != 'running'")
    measured = count("t.status != 'running' AND t.tool_calls IS NOT NULL")
    worked = count(f"{WORKED} AND t.tool_calls IS NOT NULL")
    outcomes = {r["outcome"]: r["n"] for r in store._rows(
        "SELECT outcome, COUNT(*) AS n FROM tasks t WHERE t.created >= ? AND status != 'running' AND tool_calls IS NOT NULL "
        "GROUP BY outcome", (since,))}
    good, wrong = count("t.rating = 'good'"), count("t.rating = 'wrong'")
    fits, fits_not = events("relevant"), events("not_relevant")
    followed, followed_not = events("followed"), events("not_followed")
    proven_ok, proven_bad = events("verified_success"), events("verified_failure")
    again = count("t.id IN (SELECT task_id FROM lesson_events WHERE event = 'not_followed') "
                  "AND (t.outcome = 'failed' OR t.rating = 'wrong')")
    had_fitting = count("t.id IN (SELECT task_id FROM lesson_events WHERE event = 'relevant')")
    both = "lesson_events e JOIN tasks t ON t.id = e.task_id"       # misses are only noted from KIRO 2.0 on
    found, missed = (count(f"e.event = '{e}' AND t.memory_tokens IS NOT NULL", both) for e in ("relevant", "missed"))
    looked = "retrievals r JOIN tasks t ON t.id = r.task_id"
    searched = count("t.memory_tokens IS NOT NULL")
    similar = count("t.id IN (SELECT task_id FROM retrievals WHERE given = 1 AND why != 'always applies')")
    reasons = {r["why"]: r["n"] for r in store._rows(
        f"SELECT r.why, COUNT(*) AS n FROM {looked} WHERE t.created >= ? AND r.given = 0 GROUP BY r.why", (since,))}
    asked, no = count("1=1", what="SUM(t.approvals)"), count("1=1", what="SUM(t.declined)")
    with_usage = count("1=1", "ai_usage u JOIN tasks t ON t.id = u.task_id", "COUNT(DISTINCT u.task_id)")
    usage = {r["purpose"]: {"read": r["r"] or 0, "written": r["w"] or 0, "tasks": r["t"]} for r in store._rows(
        "SELECT u.purpose, SUM(u.input + u.cache_read + u.cache_write) AS r, SUM(u.output) AS w, "
        "COUNT(DISTINCT u.task_id) AS t FROM ai_usage u JOIN tasks t ON t.id = u.task_id WHERE t.created >= ? "
        "GROUP BY u.purpose", (since,))}
    return {
        "tasks": total, "measured": measured, "older": total - measured,
        "outcomes": outcomes,
        "results": [
            _row("proven", "Proved right by Python", outcomes.get("proven", 0), worked,
                 "Python looked at the real files, apps or pages and found what you asked for, and Claude agreed."),
            _row("opinion", "Only Claude's opinion", outcomes.get("opinion", 0), worked,
                 "Claude's checker says it is right, but there was nothing Python could check."),
            _row("failed", "Problems left at the end", outcomes.get("failed", 0), worked,
                 "The last check still found a problem. KIRO told you so."),
            _row("unchecked", "Not checked", outcomes.get("unchecked", 0), worked,
                 "The check did not work or is turned off."),
            _row("first_time", "Right at the first check", count("t.first_check = 'ok' AND t.tool_calls IS NOT NULL"),
                 count("t.first_check IN ('ok', 'failed') AND t.tool_calls IS NOT NULL"),
                 "No fix round was needed."),
            _row("repaired", "Repaired by KIRO itself",
                 count("t.fix_rounds > 0 AND t.outcome IN ('proven', 'opinion')"), count("t.fix_rounds > 0"),
                 "The first check found a problem and KIRO fixed it without you."),
        ],
        "ratings": [
            _row("good", "You pressed 'Correct'", good, total, "Your verdict, not KIRO's."),
            _row("wrong", "You said it was wrong", wrong, total, "With the button or as a message in the chat."),
            _row("missed", "Proved right, but you said wrong", count("t.outcome = 'proven' AND t.rating = 'wrong'"),
                 count("t.outcome = 'proven' AND t.rating != ''"),
                 "Here KIRO's checks missed something. These are the most useful tasks to look at."),
        ],
        "lessons": [
            _row("fits", "Recalled lessons that fitted the task", fits, fits + fits_not,
                 "Judged by Claude after each task. Text-only answers are not judged."),
            _row("followed", "Fitting lessons KIRO followed", followed, followed + followed_not, "Judged by Claude."),
            _row("worked", "Followed, and Python proved the result right", proven_ok, proven_ok + proven_bad,
                 "Only tasks where Python could check something."),
            _row("again", "Known mistake made again", again, had_fitting,
                 "A fitting lesson was recalled but not followed, and the result was wrong."),
        ],
        "search": [
            _row("precision", "Precision: given lessons that fitted", fits, fits + fits_not,
                 "Judged by Claude after each task in which KIRO did something."),
            _row("recall", "Recall: fitting lessons that were found", found, found + missed,
                 "A missed lesson is only noticed when you correct KIRO and it already had the same lesson. So the real number can "
                 "be lower. The search test below measures it exactly."),
            _row("similar", "Tasks that got a lesson because it is similar", similar, searched,
                 "The others needed none, or none was close enough. Rules for every task are not counted here."),
        ],
        "memory": {"searched": searched, "tokens": count("1=1", what="SUM(t.memory_tokens)"),
                   "ms": round(count("1=1", what="SUM(t.memory_ms)"), 1),
                   "always": count("r.given = 1 AND r.why = 'always applies'", looked, "SUM(r.tokens)"),
                   "given": count("r.given = 1", looked), "left_out": reasons},
        "kinds": _by_kind(store, since),
        "recalled": events("retrieved"), "judged": fits + fits_not,
        "safety": [
            _row("asked", "Tasks where KIRO asked you first", count("t.approvals > 0"), measured,
                 "Because something would be changed, deleted, started or saved as a lesson."),
            _row("declined", "Questions you answered with no", no, asked, ""),
            _row("blocked", "Actions stopped by the security rules", steps("s.decision = 'blocked'"), steps("1=1"),
                 "KIRO tried something that is never allowed. The action did not run."),
        ],
        "effort": {
            "tasks": measured, "tool_calls": count("1=1", what="SUM(t.tool_calls)"),
            "seconds": round(count("1=1", what="SUM(t.duration)") - count("1=1", what="SUM(t.waited)"), 1),
            "waited": round(count("1=1", what="SUM(t.waited)"), 1), "usage_tasks": with_usage, "usage": usage,
        },
        "models": store._rows(
            f"""SELECT t.model, t.effort, COUNT(*) AS tasks, SUM({WORKED}) AS worked, SUM(t.outcome = 'proven') AS proven,
                SUM(t.outcome = 'failed') AS failed, SUM(t.rating = 'wrong') AS wrong FROM tasks t
                WHERE t.created >= ? AND t.status != 'running' AND t.tool_calls IS NOT NULL
                GROUP BY t.model, t.effort ORDER BY tasks DESC""", (since,)),
        "weeks": store._rows(
            f"""SELECT strftime('%Y-%m-%d', t.created, 'unixepoch', 'localtime', 'weekday 0', '-6 days') AS week,
                COUNT(*) AS tasks, SUM({WORKED}) AS worked, SUM(t.outcome = 'proven') AS proven,
                SUM(t.outcome = 'failed') AS failed, SUM(t.rating = 'wrong') AS wrong FROM tasks t
                WHERE t.created >= ? AND t.status != 'running' AND t.tool_calls IS NOT NULL
                GROUP BY week ORDER BY week DESC LIMIT 12""", (since,)),
    }
