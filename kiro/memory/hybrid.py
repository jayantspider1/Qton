"""Finds the lessons that fit a request: word search and meaning search together, on this PC, offline.

  1  gate       only usable lessons (memory/lifecycle.py)
  2  two views  words: SQLite FTS5 (BM25) and shared words; meaning: a small language model (memory/embedder.py)
  3  score      the signals are weighed together; the weights come from benchmarks/search_tune.py
  4  limits     the best lesson must pass the first limit, every further one a much higher limit. "None" is a normal answer.

The order alone (for example by rank fusion) cannot say that NO lesson fits: something is always first. That is why
there is a score with limits. The score compares a request not only with the rule but also with example requests the rule
is for, with requests that only look similar, and with everyday requests that need no lesson.
"""
import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from ..core.task_kind import task_kinds
from . import cues
from .embedder import ModelMissing, SmallModel
from .store import _STOP, Store

log = logging.getLogger("kiro.search")
HERE = Path(__file__).resolve().parent
WEIGHTS = HERE / "search_weights.json"
EVERYDAY = HERE / "everyday_requests.json"
MODEL = "multilingual-e5-small"
MISS = 100                  # vector parts above this number are near misses

# Which signals each set of weights uses. 'card' = the lesson has example requests, 'plain' = it has none (older lessons).
# 'words' and 'bare' are the same two when the language model is not available.
SIGNALS = {
    "card": ["rule", "example", "examples3", "centre", "stands_out", "miss", "everyday", "shared", "shared_n", "kind",
             "cue", "cue_part", "cue_words"],
    "plain": ["rule", "everyday", "shared", "shared_n", "kind"],
    "words": ["shared", "shared_n", "kind", "cue", "cue_part", "cue_words"],
    "bare": ["shared", "shared_n"],
}


# Words that stand in nearly every request and say nothing about which lesson fits.
COMMON = _STOP | set("could give help new off out pls put save show tell than them use about like create write open find file files "
                     "folder one".split())


@dataclass
class Hit:
    memory: dict
    score: float
    set: str                        # which weights were used
    word_rank: int | None = None    # place in the FTS5 word search
    meaning: float | None = None    # similarity to the closest example or the rule
    given: bool = False
    why: str = ""
    tokens: int = 0


def _stem(w: str) -> str:
    for s in ("ations", "ation", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s", "e"):
        if w.endswith(s) and len(w) - len(s) >= 3:
            return w[:-len(s)] + ("y" if s in ("ies", "ied") else "")
    return w


def words(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"\w+(?:\.\w+)?", text.lower()) if len(w) > 1 and w not in COMMON}


def focus(text: str) -> list[str]:
    """The parts of a request to search with. In a long message the wish stands at the start or the end; a pasted text in
    the middle would hide it."""
    if len(text) <= 400:
        return [text]
    sentences = [x.strip() for x in re.split(r"[.!?:\n]+(?=\s|$)", text) if len(x.strip()) >= 12] or [text]
    parts = [sentences[0][:200], sentences[-1][-200:], text[:200].rsplit(" ", 1)[0], text[-200:].split(" ", 1)[-1]]
    return list(dict.fromkeys(parts))


def _list(m: dict, key: str) -> list[str]:
    try:
        return [str(x) for x in json.loads(m.get(key) or "[]")]
    except ValueError:
        return []


def rule_text(m: dict) -> str:
    return f"{m['task']}. {m['short'] or m['lesson']}" if m["task"] else (m["short"] or m["lesson"])


class HybridSearch:
    def __init__(self, store: Store, model_dir: Path | None = None, weights: dict | None = None,
                 everyday: list[str] | None = None):
        self.store, self._dir = store, model_dir
        self._weights = weights or json.loads(WEIGHTS.read_text(encoding="utf-8"))
        self._everyday = everyday or json.loads(EVERYDAY.read_text(encoding="utf-8"))["requests"]
        self._model: SmallModel | None = None
        self._bg = None
        self._cache: dict[int, tuple] = {}      # memory id -> (version, rule, examples, near misses, centre, usual closeness)
        self._words: dict[int, tuple] = {}      # memory id -> (version, its words)
        self._cues: dict[int, tuple] = {}       # memory id -> (version, conditions, how much each of them says)
        self._seen = [cues.Seen(x) for x in self._everyday]
        self._lock = threading.RLock()
        self.problem = ""                       # why the meaning search is off ('' = it works or was not tried yet)

    # ---------- the language model ----------
    def load(self) -> bool:
        """Loads the model once (about a second). False = only the word search is available."""
        with self._lock:
            if self._model or self.problem:
                return bool(self._model)
            try:
                self._model = SmallModel(MODEL, self._dir)
                self._bg = self._model.numbers(self._everyday)
            except ModelMissing as e:
                self.problem = str(e)
            except Exception as e:              # a broken file must never stop a task
                self.problem = f"{MODEL} could not be started: {type(e).__name__}: {e}"
            if self.problem:
                self._model = None
                log.warning("Meaning search is off: %s", self.problem)
            return bool(self._model)

    def _numbers(self, m: dict):
        """The stored numbers of a lesson. Made and saved when they are missing or belong to an older text."""
        np = self._model.np
        hit = self._cache.get(m["id"])
        if hit and hit[0] == m["version"]:
            return hit[1:]
        rows = self.store.vectors(m["id"], m["version"], MODEL)
        examples, misses = _list(m, "examples"), _list(m, "near_misses")
        if len(rows) != 1 + len(examples) + len(misses):
            parts = [0, *range(1, len(examples) + 1), *range(MISS + 1, MISS + 1 + len(misses))]
            made = self._model.numbers([rule_text(m), *examples, *misses])
            rows = dict(zip(parts, made))
            self.store.save_vectors(m["id"], m["version"], MODEL, {p: v.tobytes() for p, v in rows.items()})
        else:
            rows = {p: np.frombuffer(b, dtype=np.float32) for p, b in rows.items()}

        def pick(lo, hi):
            part = [v for p, v in sorted(rows.items()) if lo < p <= hi]
            return np.stack(part) if part else None
        mine, centre, usual = pick(0, MISS), None, None
        if mine is not None:
            centre = mine.mean(0) / max(float(np.linalg.norm(mine.mean(0))), 1e-9)
            # how close everyday requests come to this lesson: some lessons are close to nearly everything
            far = np.sort(self._bg @ mine.T, 1)[:, ::-1][:, :3].mean(1)
            usual = (float(far.mean()), max(float(far.std()), 1e-3))
        out = (rows[0], mine, pick(MISS, 10 ** 6), centre, usual)
        self._cache[m["id"]] = (m["version"], *out)
        return out

    def alike(self, text: str, memories: list[dict]) -> dict[int, float]:
        """How similar other lessons are to this rule: {id: similarity}. Empty when the language model is not there."""
        if not memories or not self.load():
            return {}
        with self._lock:
            mine = self._model.numbers([text])[0]
            theirs = self._model.numbers([m["lesson"] for m in memories])
        return {m["id"]: float(v @ mine) for m, v in zip(memories, theirs)}

    def _words_of(self, m: dict) -> set[str]:
        hit = self._words.get(m["id"])
        if not hit or hit[0] != m["version"]:
            hit = self._words[m["id"]] = (m["version"], words(" ".join(
                [m["lesson"], m["task"], m["keywords"], *_list(m, "examples")])))
        return hit[1]

    def _cues_of(self, m: dict) -> tuple[list, list]:
        hit = self._cues.get(m["id"])
        if not hit or hit[0] != m["version"]:
            found = cues.load(m.get("cues"))
            hit = self._cues[m["id"]] = (m["version"], found, [cues.weights(c, self._seen) for c in found])
        return hit[1:]

    # ---------- signals ----------
    def signals(self, text: str, memories: list[dict]) -> list[dict]:
        """The raw signals of every lesson for this request."""
        meaning = self.load()
        kinds, asked, seen = set(task_kinds(text)), words(text), cues.Seen(text)
        if meaning:
            np = self._model.np
            q_rule, q_same = self._model.numbers([text], query=True)[0], self._model.numbers([text])[0]
            everyday = float((self._bg @ q_same).max())
        out = []
        for m in memories:
            own = set(_list(m, "categories"))
            same = asked & self._words_of(m)
            s = {"shared": len(same) / max(len(asked), 1), "shared_n": min(len(same), 3) / 3,
                 "kind": 0.5 if not kinds or not own else float(bool(kinds & own)), "described": bool(_list(m, "examples"))}
            s["cue"], s["cue_part"], s["cue_words"] = cues.fit(*self._cues_of(m), seen)
            if meaning:
                rule, examples, misses, centre, usual = self._numbers(m)
                s["rule"], s["everyday"] = float(rule @ q_rule), everyday
                if examples is not None:
                    near = np.sort(examples @ q_same)[::-1]
                    s["example"], s["examples3"], s["centre"] = float(near[0]), float(near[:3].mean()), float(centre @ q_same)
                    s["stands_out"] = (s["examples3"] - usual[0]) / usual[1]        # compared with everyday requests
                    s["miss"] = float((misses @ q_same).max()) if misses is not None else everyday
            out.append(s)
        return out

    def score(self, s: dict) -> tuple[float, str]:
        name = "card" if "example" in s else "plain" if "rule" in s else "words" if s["described"] else "bare"
        w = self._weights[name]
        return w["base"] + sum(w["weights"].get(k, 0) * s[k] for k in SIGNALS[name]), name

    def clear_limit(self, h: Hit) -> float:
        """Above this a lesson fits clearly, not only because it is the best one there is."""
        return self._weights[h.set]["further"]

    # ---------- the search ----------
    def rank(self, text: str, kinds=("lesson", "skill")) -> list[Hit]:
        """All usable lessons, best first. `given` says which of them pass the limits."""
        if not words(text) and len(re.findall(r"\w+", text)) < 3:       # "ok thanks"; but "where is my file" is a real request
            return []
        memories = [m for m in self.store.active_memories(kinds) if m["kind"] != "preference" and m["scope"] != "always"]
        if not memories:
            return []
        places = {m["id"]: i for i, m in enumerate(self.store.search(text, limit=1000, kinds=kinds), 1)}
        with self._lock:
            hits = []
            for m, *views in zip(memories, *(self.signals(part, memories) for part in focus(text))):
                (value, name), s = max(((self.score(s), s) for s in views), key=lambda x: x[0][0])
                hits.append(Hit(m, round(value, 3), name, places.get(m["id"]),
                                round(max(s["rule"], s.get("example", 0)), 3) if "rule" in s else None))
        hits.sort(key=lambda h: -h.score)
        for i, h in enumerate(hits):
            w = self._weights[h.set]
            limit = w["first"] if i == 0 else w["further"]
            h.given = h.score >= limit
            h.why = "fits" if h.given else "below the limit"
        return hits
