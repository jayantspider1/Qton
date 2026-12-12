"""Writes the search cards (short form, example requests, kinds) for the 40 lessons of search_set.json, with the same prompt
KIRO uses when it describes one of your lessons. The writer sees one lesson at a time and never a test request.
Uses your Claude plan: two small requests per lesson.

    python benchmarks\\make_cards.py                   the 40 lessons of the search test
    python benchmarks\\make_cards.py everyday          the same, and the everyday requests of the search are written anew
    python benchmarks\\make_cards.py bench             the lessons of the 100 tasks (tasks100.py)
    python benchmarks\\make_cards.py second            the 40 lessons of the second search test (search_set_b.json)
    python benchmarks\\make_cards.py cues [bench]      only adds the conditions ('cues') to cards that are there already
    python benchmarks\\make_cards.py situations [bench] only adds the indirect example requests
"""
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "search_cards.json"

EVERYDAY = """Write 150 short requests that different people type to an assistant on their Windows PC. They are a neutral
background sample, so cover everything evenly: opening and closing apps, finding, moving, deleting and listing files, questions
about the PC, general knowledge, questions about words and their meaning, history, science, sports, films, small talk, jokes, stories,
recipes, time and weather, hardware, ideas and advice. Keep them simple: no request with special wishes for format, style or place.
Vary length and tone. No duplicates."""


def main(bench=False, second=False, only_cues=False, only_situations=False, everyday=False, model="claude-opus-5-5"):
    tmp = tempfile.mkdtemp(prefix="kiro-bench-cards-")
    os.environ.update(KIRO_DATA_DIR=str(Path(tmp) / "data"), KIRO_WORKSPACE=str(Path(tmp) / "workspace"))
    sys.path[:0] = [str(HERE.parent), str(HERE)]
    import truststore
    truststore.inject_into_ssl()
    from kiro import paths
    from kiro.core.brain import ClaudeBrain
    from kiro.core.prompts import CARD_SCHEMA, CARD_SYSTEM, card_of, card_prompt
    from kiro.memory.similar import situations
    from kiro.settings import Settings
    paths.ensure_dirs()
    s = Settings()
    s.update({"model": model, "check_effort": "low"})
    brain = ClaudeBrain(s)
    target = HERE / "bench_cards.json" if bench else HERE / "search_cards_b.json" if second else TARGET
    old = json.loads(target.read_text(encoding="utf-8"))["cards"] if only_cues or only_situations else {}
    if only_cues:
        schema = {"type": "object", "properties": {"cues": CARD_SCHEMA["properties"]["cues"]}, "required": ["cues"], "additionalProperties": False}
    else:
        schema = CARD_SCHEMA
    if bench:
        from tasks100 import BAD_LESSON, LESSONS
        lessons = {k: m for k, m in {**LESSONS, **BAD_LESSON}.items() if m["kind"] != "preference"}
    else:
        lessons = json.loads((HERE / ("search_set_b.json" if second else "search_set.json")).read_text(encoding="utf-8"))["lessons"]

    def one(item):
        key, m = item
        if only_situations:
            return key, card_of(old[key], situations(brain, m))
        made = brain.structured(system=CARD_SYSTEM, prompt=card_prompt(m), json_schema=schema)
        return key, {**old[key], **made} if only_cues and made else card_of(made, situations(brain, m))
    with ThreadPoolExecutor(4) as pool:
        cards = dict(pool.map(one, lessons.items()))
    if everyday:
        write_everyday(brain, model)
    brain.close()
    shutil.rmtree(tmp, ignore_errors=True)
    bad = [k for k, c in cards.items() if not c or len(c["examples"]) < 12]
    target.write_text(json.dumps({"written_by": model, "cards": cards}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(len(cards), "cards; incomplete:", bad, "; fewest examples:", min(len(c.get("examples", [])) for c in cards.values()))


def write_everyday(brain, model):
    everyday = brain.structured(system=EVERYDAY, prompt="Write the 150 requests.", json_schema={
        "type": "object", "properties": {"requests": {"type": "array", "items": {"type": "string"}}}, "required": ["requests"],
        "additionalProperties": False})["requests"]
    (HERE.parent / "kiro" / "memory" / "everyday_requests.json").write_text(
        json.dumps({"about": "Requests of all kinds that people type to an assistant. The search compares a new request with them: a "
                             "lesson only fits when its examples are closer than these.", "written_by": model,
                    "requests": everyday}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(bench="bench" in sys.argv[1:], second="second" in sys.argv[1:], only_cues="cues" in sys.argv[1:], only_situations="situations" in sys.argv[1:],
         everyday="everyday" in sys.argv[1:])
