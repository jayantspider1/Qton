"""Made search_set_b.json once, from two independent opinions. Kept so that everybody can see how the labels were made.

    python benchmarks\\join_labels.py author.json labels.json

The author wrote lessons and requests without knowing how KIRO searches. A second reader said for each request which lessons matter,
without seeing the author's intention. needs = both say so. fits_too = only one of them says so, or the second reader says "maybe":
such a lesson counts neither as missed nor as wrong. Half of the LESSONS (with all their requests) is locked as 'final'.
"""
import collections
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def half(text: str) -> str:
    return "final" if hashlib.sha256(("kiro" + text).encode()).digest()[0] % 2 else "tune"


def main(author, labels):
    data, seen = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (author, labels))
    order = sorted(data["lessons"], key=lambda k: hashlib.sha256(("kiro" + k).encode()).hexdigest())
    locked = set(order[:len(order) // 2])
    out = []
    for i, r in enumerate(data["requests"]):
        second, mine = seen[str(i)], {r["meant_for"]} - {None}
        needs = [k for k in second["needs"] if k in mine]
        also = [k for k in dict.fromkeys([*second["needs"], *second["maybe"], *mine]) if k not in needs]
        named = [*needs, *also]
        out.append({"text": r["text"], "needs": needs, "fits_too": also, "source": "real task" if needs else "unclear" if also else "none",
                    "half": ("final" if named[0] in locked else "tune") if named else half(r["text"])})
    result = {"about": __doc__.split("\n\n")[2].replace("\n", " "), "locked": sorted(locked), "lessons": data["lessons"], "requests": out}
    raw = (json.dumps(result, ensure_ascii=False, indent=1) + "\n").encode()
    (HERE / "search_set_b.json").write_bytes(raw)
    (HERE / "search_set_b.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n")
    for h in ("tune", "final"):
        part = [r for r in out if r["half"] == h]
        print(h, len(part), "requests,", sum(len(r["needs"]) for r in part), "needed lessons,", dict(collections.Counter(r["source"] for r in part)))


if __name__ == "__main__":
    main(*sys.argv[1:3])
