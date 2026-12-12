"""Finds the weights and limits for the lesson search (kiro/memory/search_weights.json).

Only the halves 'tune' of search_set.json and search_set_b.json are used. The halves 'final' are never scored here. To avoid learning the set by
heart, every number printed comes from cross-validation: each request is scored with weights that were made without
this request and without its lesson.

    python benchmarks\\search_tune.py            show the results
    python benchmarks\\search_tune.py --write    also save the weights for KIRO
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import numpy as np  # noqa: E402
from search_test import cards_and_everyday, fill, load  # noqa: E402

from kiro.memory.hybrid import SIGNALS, WEIGHTS, HybridSearch  # noqa: E402
from kiro.memory.store import Store  # noqa: E402


def collect(data, requests, cards, everyday) -> dict:
    """All signals: name -> table (requests x lessons)."""
    empty = {"base": 0, "first": 0, "further": 0}
    weights = {n: {**empty, "weights": dict.fromkeys(s, 0)} for n, s in SIGNALS.items()}
    with tempfile.TemporaryDirectory() as d:
        store = Store(Path(d) / "k.db")
        names = fill(store, data, cards)
        search = HybridSearch(store, weights=weights, everyday=everyday)
        if not search.load():
            raise SystemExit(search.problem)
        memories = store.active_memories(("lesson", "skill"))
        rows = [search.signals(r["text"], memories) for r in requests]
        fts = [{m["id"]: i for i, m in enumerate(store.search(r["text"], limit=1000), 1)} for r in requests]
        store.close()
    table = {k: np.array([[s[k] for s in row] for row in rows]) for k in rows[0][0]}
    table["fts"] = np.array([[1 / f[m["id"]] if m["id"] in f else 0.0 for m in memories] for f in fts])
    return table, [names[m["id"]] for m in memories]


def train(x, y, l2):
    """Logistic regression with Newton steps."""
    mu, sd = x.mean(0), x.std(0) + 1e-9
    z = np.c_[(x - mu) / sd, np.ones(len(x))]
    b, keep = np.zeros(z.shape[1]), np.r_[np.ones(x.shape[1]), 0]
    for _ in range(30):
        p = 1 / (1 + np.exp(-z @ b))
        grad = z.T @ (p - y) + l2 * len(x) * keep * b
        hess = (z * (p * (1 - p))[:, None]).T @ z + l2 * len(x) * np.diag(keep) + 1e-9 * np.eye(len(b))
        b -= np.linalg.solve(hess, grad)
    w = b[:-1] / sd
    return w, float(b[-1] - (w * mu).sum())


def cross_validate(x, need, ok, group, l2, folds=10, locked=None):
    """locked: columns (lessons) of the half 'final'. They are in the memory, but nothing is learned from them."""
    out, ids = np.zeros(need.shape), sorted(set(group.tolist()))
    np.random.default_rng(0).shuffle(ids)
    fold = {g: i % folds for i, g in enumerate(ids)}
    mine = np.array([fold[g] for g in group])
    for f in range(folds):
        test = mine == f
        use = np.repeat(~test[:, None], need.shape[1], 1) & ~(ok & ~need)
        if locked is not None:
            use &= ~locked
        for g in ids:
            if fold[g] == f and g >= 0:            # the two sets have different lessons in the same column
                use[group // 1000 == g // 1000, g % 1000] = False
        w, base = train(x[use], need[use].astype(float), l2)
        out[test] = x[test] @ w + base
    return out


def given(s, first, further):
    r, best = np.arange(len(s)), s.argmax(1)
    g = s >= further
    g[r, best] = s[r, best] >= first
    return g


def numbers(g, need, ok):
    quiet = ~ok.any(1)
    return {"recall": (g & need).sum() / need.sum(), "precision": (g & ok).sum() / max(g.sum(), 1),
            "quiet": (quiet & ~g.any(1)).sum() / quiet.sum()}


def choose(s, need, ok, least=0.0):
    """The limits with the best balance, where finding a needed lesson counts double (F2): a missed lesson repeats a
    mistake, a needless one costs a few tokens. least: the recall that must be reached; when that is not possible, a little less."""
    best = None
    for first in np.quantile(s.max(1), np.linspace(0, 0.7, 141)):
        for further in np.quantile(s, np.linspace(0.93, 1, 141)):
            if further < first:
                continue
            n = numbers(given(s, first, further), need, ok)
            if n["recall"] < least - 1e-9:
                continue
            value = 5 * n["precision"] * n["recall"] / max(4 * n["precision"] + n["recall"], 1e-9)
            if best is None or value > best[0]:
                best = (value, float(first), float(further), n)
    return best[1:] if best else choose(s, need, ok, least - .05)


def one_set(which: str) -> dict:
    """The tuning half of one set: signals, what is needed, what also fits, groups for the cross-validation."""
    data = load(which)
    requests = [r for r in data["requests"] if r["half"] == "tune"]
    cards, everyday = cards_and_everyday(data, which)
    (table, keys), (plain, _) = collect(data, requests, cards, everyday), collect(data, requests, None, everyday)
    need, ok = (np.array([[k in r["needs"] or (more and k in r["fits_too"]) for k in keys] for r in requests])
                for more in (False, True))
    start = 1000 if which else 0
    group = np.array([start + keys.index(r["needs"][0]) if r["needs"] else -1 - i % 10 for i, r in enumerate(requests)])
    locked = np.repeat([[k in data.get("locked", []) for k in keys]], len(requests), 0)
    return {"table": table, "plain": plain, "need": need, "ok": ok, "group": group, "locked": locked}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", action="store_true")
    p.add_argument("--least", type=float, default=0, help="the recall that the limits must reach at least")
    a = p.parse_args()
    sets = [one_set(""), one_set("_b")]

    def both(key):
        return np.concatenate([s[key] for s in sets])
    table, plain = ({k: np.concatenate([s[name][k] for s in sets]) for k in sets[0][name]} for name in ("table", "plain"))
    need, ok, group, locked = (both(k) for k in ("need", "ok", "group", "locked"))
    parts = {"set 1": slice(0, len(sets[0]["need"])), "set 2": slice(len(sets[0]["need"]), None)}
    for name, part in parts.items():
        top = lambda s: np.mean([ok[part][i, s[part][i].argmax()] for i in range(len(need[part])) if need[part][i].any()])  # noqa: B023, E731
        rrf = sum(1 / (60 + (-x).argsort(1).argsort(1) + 1) for x in (table["fts"], table["examples3"]))
        print(f"{name}, right lesson in first place: FTS5 words {top(table['fts']):.0%}, meaning {top(table['examples3']):.0%}, both by rank fusion {top(rrf):.0%}, "
              f"conditions {top(table['cue'] + table['cue_words']):.0%}")
    old = [s for s in SIGNALS["card"] if not s.startswith("cue") and s not in ("centre", "stands_out")]
    tests = {"card, signals as before": (table, old), "card": (table, SIGNALS["card"]), "card + fts": (table, SIGNALS["card"] + ["fts"]),
             "plain": (plain, SIGNALS["plain"]), "words": (table, SIGNALS["words"]), "bare": (plain, SIGNALS["bare"])}
    # Older lessons without example requests must not be found much less often than in KIRO 1.2.
    least = {"plain": 0.75, "bare": 0.70, "card": a.least, "words": a.least and a.least - .05}
    out = {"about": "Made by benchmarks/search_tune.py from the halves 'tune' of search_set.json and search_set_b.json. 'cv' = cross-validated results.",
           "made": time.strftime("%Y-%m-%d"), "model": "multilingual-e5-small"}
    for name, (t, signals) in tests.items():
        x = np.stack([t[s] for s in signals], -1)
        s = cross_validate(x, need, ok, group, 1e-3, locked=locked)
        first, further, n = choose(s, need, ok, least.get(name, 0))
        g = given(s, first, further)
        each = " | ".join(f"{k}: " + " ".join(f"{q} {v:.0%}" for q, v in numbers(g[part], need[part], ok[part]).items()) for k, part in parts.items())
        print(f"{name:<24} recall {n['recall']:.1%} precision {n['precision']:.1%} quiet {n['quiet']:.1%} || {each} || limits {first:.2f} / {further:.2f}")
        if name in SIGNALS:
            use = ~(ok & ~need) & ~locked
            w, base = train(x[use], need[use].astype(float), 1e-3)
            out[name] = {"weights": {k: round(float(v), 4) for k, v in zip(signals, w)}, "base": round(base, 4),
                         "first": round(first, 3), "further": round(further, 3),
                         "cv": {k: round(float(v), 3) for k, v in n.items()}}
    if a.write:
        WEIGHTS.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        print("saved", WEIGHTS)


if __name__ == "__main__":
    main()
