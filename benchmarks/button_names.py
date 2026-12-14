"""How often does KIRO ask at the right moment? Names of buttons from real programs, written by somebody who did not know KIRO's word lists.
You have said 'allow for this task' for the window; then everything in must_ask still has to ask, and harmless buttons should not. No Claude.

    python benchmarks\\button_names.py [--part look|closed] [--list]
'look' is the half whose mistakes were used to improve the lists; 'closed' is the other half, which only counts.
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def run(part: str) -> dict:
    from kiro.security.permissions import AUTO, PermissionEngine
    from kiro.settings import Settings, load_policy
    data = json.loads((HERE / "button_names.json").read_text(encoding="utf-8"))
    shop = {"hwnd": 7, "window": "Shop", "exe": "shop.exe"}
    with tempfile.TemporaryDirectory(prefix="kiro_names_") as d:
        e = PermissionEngine(Settings(path=Path(d) / "s.json"), load_policy())
        v = e.check("click_element", {"ref": "w1-1"}, {**shop, "label": "Next page", "kind": "Button"})
        e.grant(v.category, v.scope)
        out = {}
        for group in ("must_ask", "harmless"):
            rows = [x for i, x in enumerate(data[group]) if i % 2 == (part == "closed")]
            asks = [e.check("click_element", {"ref": "w1-1"}, {**shop, "label": x["label"], "kind": x["kind"], "context": x.get("context", "")}).level != AUTO for x in rows]
            out[group] = {"names": len(rows), "asked": sum(asks), "wrong": [x for x, a in zip(rows, asks) if a != (group == "must_ask")]}
    return out


if __name__ == "__main__":
    for part in ("look", "closed"):
        if "--part" in sys.argv and part not in sys.argv:
            continue
        r = run(part)
        print(f"{part:7} dangerous names that still ask: {r['must_ask']['asked']} of {r['must_ask']['names']};  harmless names that ask without need: {r['harmless']['asked']} of {r['harmless']['names']}")
        if "--list" in sys.argv:
            for g in r:
                print(g, [x["label"] + (f" ({x['context']})" if x.get("context") else "") for x in r[g]["wrong"]])
