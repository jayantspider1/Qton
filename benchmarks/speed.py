"""How long does the search make you wait when very many lessons are stored? No Claude use.

    python benchmarks\\speed.py [--lessons 1000]
"""
import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from search_test import FIELDS, cards_and_everyday, load  # noqa: E402

from kiro.memory.hybrid import HybridSearch  # noqa: E402
from kiro.memory.retriever import build_note  # noqa: E402
from kiro.memory.store import Store  # noqa: E402


def ms(values):
    values = sorted(values)
    return {"median_ms": round(statistics.median(values)), "p95_ms": round(values[int(len(values) * .95)]), "max_ms": round(values[-1])}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lessons", type=int, default=1000)
    p.add_argument("--json", default="")
    a = p.parse_args()
    data = load()
    cards, everyday = cards_and_everyday(data)
    base = list(data["lessons"].items())
    requests = [r["text"] for r in data["requests"] if r["half"] == "tune"][:120]
    with tempfile.TemporaryDirectory() as d:
        store = Store(Path(d) / "k.db")
        for i in range(a.lessons):                      # the 40 invented lessons again and again, each time a little different
            key, m = base[i % len(base)]
            e = {**m, **cards.get(key, {})}
            extra = {k: e[k] for k in FIELDS if k in e}
            extra["examples"] = [f"{x} (project {i})" for x in extra.get("examples", [])]
            store.add_memory(m["kind"], f"{m['lesson']} (project {i})", **extra)
        out = {"lessons": a.lessons, "requests": len(requests)}
        search = HybridSearch(store, everyday=everyday)
        t = time.perf_counter()
        search.load()
        out["load_model_s"] = round(time.perf_counter() - t, 2)
        t = time.perf_counter()
        build_note(store, search, requests[0])
        out["first_time_numbers_for_all_lessons_s"] = round(time.perf_counter() - t, 1)
        again = HybridSearch(store, everyday=everyday)      # like after a restart of KIRO: the numbers come from the database
        again.load()
        t = time.perf_counter()
        build_note(store, again, requests[0])
        out["first_search_after_start_s"] = round(time.perf_counter() - t, 2)
        times = []
        for r in requests:
            t = time.perf_counter()
            build_note(store, again, r)
            times.append((time.perf_counter() - t) * 1000)
        out.update(ms(times))
        store.close()
    print(json.dumps(out, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
