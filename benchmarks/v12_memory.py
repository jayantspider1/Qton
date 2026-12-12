"""The memory of KIRO 1.2, frozen. Only for comparison: the benchmark runs the same KIRO once with this search and once
with the new one, so that nothing but the memory differs. The code below is copied from KIRO 1.2 without changes to what
it finds or writes (store.search, store.always_memories, memory/retriever.py)."""
import json
import re

_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
_STOP = set("""a an and are as at be but by can do does for from get got have how i if in into is it its
let me my of on or our please so that the their then there these this to up us was we what when where which
who why will with would you your make made want need just also some any all now""".split())


def _fts_query(text: str) -> str:
    words = []
    for w in _WORD.findall(text.lower()):
        w = w.strip(".-")
        if len(w) < 3 or w in _STOP:
            continue
        words.append('"' + w.replace('"', "") + '"')
    seen, out = set(), []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return " OR ".join(out[:40])


def _body(m: dict) -> str:
    return " ".join([m["task"], m["mistake"], m["root_cause"], m["lesson"], m["corrective_action"], m["keywords"],
                     " ".join(json.loads(m.get("steps") or "[]"))])


def search(store, text: str, limit: int = 6, kinds=("lesson", "skill")) -> list[dict]:
    q = _fts_query(text)
    if not q:
        return []
    with store._lock:       # its own index: the one of KIRO 2.0 also holds the example requests
        c = store.conn
        c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.old_fts USING fts5(body, tokenize='porter unicode61')")
        c.execute("DELETE FROM temp.old_fts")
        rows = {m["id"]: m for m in store._rows("SELECT * FROM memories")}
        c.executemany("INSERT INTO temp.old_fts(rowid, body) VALUES (?,?)", [(i, _body(m)) for i, m in rows.items()])
        hits = [(r[0], r[1]) for r in c.execute("SELECT rowid, bm25(old_fts) AS s FROM temp.old_fts WHERE old_fts MATCH ? "
                                                "ORDER BY s", (q,))]
        c.commit()
    return [{**rows[i], "score": s} for i, s in hits
            if rows[i]["validation_status"] == "verified" and rows[i]["kind"] in kinds][:limit]


def _fmt_lesson(m: dict) -> str:
    parts = [f"[memory #{m['id']}] RULE: {m['lesson']}"]
    if m.get("mistake"):
        parts.append(f"  past mistake: {m['mistake']}")
    if m.get("root_cause"):
        parts.append(f"  root cause: {m['root_cause']}")
    if m.get("corrective_action"):
        parts.append(f"  how to do it right: {m['corrective_action']}")
    return "\n".join(parts)


def _fmt_skill(m: dict) -> str:
    steps = json.loads(m.get("steps") or "[]")
    lines = [f"[memory #{m['id']}] SKILL: {m['lesson']}"]
    lines += [f"  {i}. {s}" for i, s in enumerate(steps, 1)]
    return "\n".join(lines)


def build_memory_note(store, task_text: str, limit: int = 6) -> tuple[str, list[int]]:
    always = store._rows("SELECT * FROM memories WHERE validation_status='verified' AND (kind='preference' OR "
                         "scope='always') ORDER BY id LIMIT 40")
    related = [m for m in search(store, task_text, limit=limit) if m["id"] not in {a["id"] for a in always}]
    if not always and not related:
        return "", []
    sections = ["KIRO memory for this task (verified by the user; follow these):"]
    prefs = [m for m in always if m["kind"] == "preference"]
    always_rules = [m for m in always if m["kind"] != "preference"]
    if prefs:
        sections.append("User preferences (always apply):\n" +
                        "\n".join(f"[memory #{m['id']}] {m['lesson']}" for m in prefs))
    lessons = always_rules + [m for m in related if m["kind"] == "lesson"]
    if lessons:
        sections.append("Lessons from past mistakes:\n" + "\n".join(_fmt_lesson(m) for m in lessons))
    skills = [m for m in related if m["kind"] == "skill"]
    if skills:
        sections.append("Saved skills that may fit:\n" + "\n".join(_fmt_skill(m) for m in skills))
    sections.append("Before you finish, check your result against every rule above that applies.")
    ids = [m["id"] for m in always] + [m["id"] for m in related]
    return "\n\n".join(sections), ids
