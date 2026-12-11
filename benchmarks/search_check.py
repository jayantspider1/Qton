"""How well does the memory search find the right lesson? Only the search is tested: no Claude use, about one second.

Every wording of every task in task_dataset.json is searched in a throw-away database with the dataset's lessons.
'helps' in the dataset says which lessons fit. This is the starting point any better search has to beat.

    python benchmarks\\search_check.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from runner import dataset  # noqa: E402

from kiro.memory.store import Store  # noqa: E402


def check() -> dict:
    data = dataset()
    out = {"searches": 0, "recalled": 0, "fitting": 0, "expected": 0, "missed": []}
    with tempfile.TemporaryDirectory() as d:
        store = Store(Path(d) / "k.db")
        keys = {store.add_memory(m["kind"], m["lesson"], **{k: v for k, v in m.items() if k not in ("kind", "lesson")}): key
                for key, m in data["lessons"].items()}
        for t in data["tasks"]:
            for prompt in t["prompts"]:
                hits = [keys[m["id"]] for m in store.search(prompt)]
                right = set(hits) & set(t["helps"])
                out["searches"] += 1
                out["recalled"] += len(hits)
                out["fitting"] += len(right)
                out["expected"] += len(t["helps"])
                out["missed"] += [f"{t['id']} \"{prompt}\": {x}" for x in t["helps"] if x not in right]
        store.close()
    return out


if __name__ == "__main__":
    r = check()
    print(f"{r['searches']} searches, {len(dataset()['lessons'])} lessons in memory")
    print(f"Needed lessons that were found:   {r['fitting']} of {r['expected']}")
    print(f"Recalled lessons that were needed: {r['fitting']} of {r['recalled']}")
    for m in r["missed"]:
        print("  missed:", m)
