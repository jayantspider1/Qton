"""How well does KIRO find the right lesson? 40 invented lessons, 360 requests, no Claude use.

    python benchmarks\\search_test.py                     the half for choosing settings ('tune')
    python benchmarks\\search_test.py --half final        the half that is measured once, at the end

Precision = of the lessons that were given, how many fitted. Recall = of the needed lessons, how many were given.
"""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import v12_memory  # noqa: E402

from kiro.analytics.stats import wilson  # noqa: E402
from kiro.memory.store import Store  # noqa: E402

FIELDS = ("task", "mistake", "root_cause", "corrective_action", "keywords", "steps", "short", "categories", "examples",
          "near_misses", "not_for", "cues")


def load(which: str = "") -> dict:
    """which: "" = the first set (short requests about the topic of a lesson), "_b" = the second set (real tasks, where the lesson
    matters for a part of the request). The lessons of the half 'final' of the second set are in no request of the half 'tune'."""
    raw = (HERE / f"search_set{which}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != (HERE / f"search_set{which}.sha256").read_text().strip():
        raise SystemExit(f"search_set{which}.json is not the frozen set any more. Results would not be comparable.")
    return json.loads(raw)


def cards_and_everyday(data: dict, which: str = "") -> tuple[dict, list[str]]:
    """The search cards and the everyday requests. Sentences that happen to be the same as a test request are left out, so
    that the search cannot know an answer beforehand."""
    def same(x):
        return x.lower().strip(" .?!")
    asked = {same(r["text"]) for r in data["requests"]}
    cards = json.loads((HERE / f"search_cards{which}.json").read_text(encoding="utf-8"))["cards"]
    for c in cards.values():
        for field in ("examples", "near_misses"):
            c[field] = [x for x in c[field] if same(x) not in asked]
    everyday = json.loads((HERE.parent / "kiro" / "memory" / "everyday_requests.json").read_text(encoding="utf-8"))
    return cards, [x for x in everyday["requests"] if same(x) not in asked]


def fill(store: Store, data: dict, cards: dict | None = None) -> dict[int, str]:
    """cards: short form, examples and kind of task for each lesson, written like KIRO does it when it saves a lesson."""
    ids = {}
    for key, m in data["lessons"].items():
        extra = {**m, **((cards or {}).get(key) or {})}
        ids[store.add_memory(m["kind"], m["lesson"], **{k: extra[k] for k in FIELDS if k in extra})] = key
    return ids


def measure(requests: list[dict], find) -> dict:
    """find(text) -> (list of lesson keys, number of characters given to Claude)"""
    out = {"requests": len(requests), "given": 0, "fitting": 0, "needed": 0, "found": 0, "chars": 0, "quiet": 0,
           "no_lesson": 0, "missed": [], "wrong": [], "by_source": {}}
    began = time.perf_counter()
    for r in requests:
        keys, chars = find(r["text"])
        ok, needs = set(r["needs"]) | set(r["fits_too"]), set(r["needs"])
        part = out["by_source"].setdefault(r["source"], {"needed": 0, "found": 0, "given": 0, "fitting": 0})
        for d in (out, part):
            d["given"] += len(keys)
            d["fitting"] += sum(k in ok for k in keys)
            d["needed"] += len(needs)
            d["found"] += len(needs & set(keys))
        out["chars"] += chars
        if not ok:
            out["no_lesson"] += 1
            out["quiet"] += not keys
        out["missed"] += [f"{k}: {r['text']}" for k in needs - set(keys)]
        out["wrong"] += [f"{k}: {r['text']}" for k in keys if k not in ok]
    out["ms"] = round((time.perf_counter() - began) * 1000 / max(len(requests), 1), 1)
    return out


def line(name: str, m: dict) -> str:
    def share(n, of):
        a, b = wilson(n, of)
        return f"{n:>3}/{of:<3} {100 * n / of if of else 0:5.1f}% ({100 * a:.0f}-{100 * b:.0f})"
    return (f"{name:<34} precision {share(m['fitting'], m['given'])}  recall {share(m['found'], m['needed'])}  "
            f"quiet {share(m['quiet'], m['no_lesson'])}  {m['chars'] / m['requests'] / 4:5.0f} tokens  {m['ms']:.0f} ms")


def finders(store: Store, plain: Store, names: dict, everyday: list[str]) -> dict:
    """The searches that are compared. Each gets only the request, like in a real task (a new chat every time)."""
    from kiro.memory.hybrid import HybridSearch
    from kiro.memory.retriever import build_note

    def old(text):
        note, ids = v12_memory.build_memory_note(plain, text)
        return [names[i] for i in ids], len(note)

    def new(st, search):
        def find(text):
            note = build_note(st, search, text)
            return [names[i] for i in note.ids], len(note.work)
        return find

    full, bare = HybridSearch(store, everyday=everyday), HybridSearch(plain, everyday=everyday)
    if not full.load():
        raise SystemExit(full.problem)
    bare.load()
    words_only = HybridSearch(store, everyday=everyday)
    words_only.problem = "turned off for this test"
    return {"KIRO 1.2": old, "KIRO 2.0": new(store, full), "KIRO 2.0, lessons without examples": new(plain, bare),
            "KIRO 2.0, language model missing": new(store, words_only)}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--half", default="tune", choices=["tune", "final", "all"])
    p.add_argument("--set", default="", choices=["", "b"], help="b = the second set")
    p.add_argument("--show", action="store_true", help="also list what was missed and what was wrong")
    p.add_argument("--only", default="", help="only the searches whose name contains this")
    p.add_argument("--json", default="", help="also save all results in this file")
    a = p.parse_args()
    which = f"_{a.set}" if a.set else ""
    data = load(which)
    cards, everyday = cards_and_everyday(data, which)
    saved = {"made": time.strftime("%Y-%m-%d %H:%M"), "set": (HERE / f"search_set{which}.sha256").read_text().strip(), "results": []}
    with tempfile.TemporaryDirectory() as d:
        store, plain = Store(Path(d) / "k.db"), Store(Path(d) / "p.db")
        names = fill(store, data, cards)
        assert names == fill(plain, data)
        for half in (("tune", "final") if a.half == "all" else (a.half,)):
            requests = [r for r in data["requests"] if r["half"] == half]
            for name, find in finders(store, plain, names, everyday).items():
                if a.only not in name:
                    continue
                find("warm up")             # numbers of the lessons are made once, when a lesson is saved
                m = measure(requests, find)
                saved["results"].append({"half": half, "search": name, **m})
                print(line(f"{name} [{half}]", m))
                print("    " + ", ".join(f"{s}: {x['found']} of {x['needed']}" for s, x in m["by_source"].items() if x["needed"]))
                if a.show:
                    print("\n".join(["  missed " + x for x in m["missed"]] + ["  wrong  " + x for x in m["wrong"]]))
        store.close(), plain.close()
    if a.json:
        Path(a.json).write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
