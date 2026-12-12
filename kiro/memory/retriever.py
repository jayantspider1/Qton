"""Turns the lessons that fit a request into the short note KIRO reads before each task."""
import time
from dataclasses import dataclass, field

from ..core.task_kind import task_kinds
from .budget import allowance, forms, tokens
from .hybrid import HybridSearch, focus
from .store import Store

AGAIN_AFTER = 10        # messages: after that a lesson is written out again in the same chat
KEEP_ROWS = 8           # how many lessons per task are noted for Analytics, given or not


@dataclass
class Note:
    work: str = ""                          # for the working Claude
    rules: str = ""                         # for the checking Claude, which does not see the chat: always written out
    ids: list[int] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)      # why each lesson was given or left out
    tokens: int = 0
    always_tokens: int = 0                  # part of it for rules that you said always apply
    ms: int = 0
    kinds: list[str] = field(default_factory=list)


def build_note(store: Store, search: HybridSearch, text: str, limit: int = 6, budget: int = 400,
               seen: dict | None = None, turn: int = 0) -> Note:
    """seen: {(memory id, version): message number} of lessons already written out in this chat. It is updated."""
    began = time.perf_counter()
    out, seen = Note(kinds=sorted({k for p in focus(text) for k in task_kinds(p)})), {} if seen is None else seen
    always, hits = store.always_memories(), search.rank(text)

    used, left = [], allowance(sum(h.given and h.score >= search.clear_limit(h) for h in hits), budget)
    for h in hits:
        if not h.given:
            continue
        if len(used) >= limit:
            h.given, h.why = False, "more lessons than allowed per task"
            continue
        ways = forms(h.memory)
        fitting = next((w for w in ways if tokens(w) <= left), None)
        if fitting is None and not used:    # the best lesson is never dropped for its length
            fitting = ways[-1]
        if fitting is None:
            h.given, h.why = False, "budget used up"
            continue
        h.tokens = tokens(fitting)
        left -= h.tokens
        used.append((h.memory, fitting))

    written, short = [], []
    for m, way in [(m, forms(m)[0]) for m in always] + used:
        key = (m["id"], m["version"])
        if key in seen and 0 <= turn - seen[key] < AGAIN_AFTER:
            short.append(f"#{m['id']}")
        else:
            written.append((m, way))
            seen[key] = turn
    everything = [(m, forms(m)[0]) for m in always] + used
    out.ids = [m["id"] for m, _ in everything]
    if everything:
        out.rules = "\n".join(w for _, w in everything)
        parts = []
        if written:
            parts.append("KIRO memory, approved by the user. Follow each rule that fits this request and check your result against "
                         "it:\n" + "\n".join(w for _, w in written))
        if short:
            parts.append("Still valid from earlier in this chat: memory " + ", ".join(short) + ".")
        out.work = "\n".join(parts)
    out.tokens = tokens(out.work)
    out.always_tokens = sum(tokens(w) for m, w in written if m in always)
    out.rows = [{"id": m["id"], "version": m["version"], "given": True, "why": "always applies", "tokens": tokens(forms(m)[0])}
                for m in always]
    for i, h in enumerate(hits):
        if h.given or i < KEEP_ROWS:
            out.rows.append({"id": h.memory["id"], "version": h.memory["version"], "word_rank": h.word_rank,
                             "meaning": h.meaning, "score": h.score, "given": h.given, "why": h.why, "tokens": h.tokens})
    out.ms = round((time.perf_counter() - began) * 1000)
    return out


def build_memory_note(store: Store, task_text: str, limit: int = 6) -> tuple[str, list[int]]:
    """(note, memory ids) for one request, without a chat around it."""
    note = build_note(store, HybridSearch(store), task_text, limit=limit)
    return note.work, note.ids
