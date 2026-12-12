"""Before a lesson is saved: how will it be found again, and does it fit together with the lessons you already have?

One small request to Claude answers both. This PC first picks the few saved lessons that are close; Claude then says what they
have to do with the new one. The answer is only shown to you. You decide, nothing is merged, replaced or turned off by itself.
"""
from ..core.prompts import CARD_FIELDS, CARD_SYSTEM, SITUATIONS_SCHEMA, card_of, card_prompt, keep_exact

RELATIONS = {"duplicate": "says the same", "extends": "adds to", "contradicts": "says the opposite of"}
CLOSE_WORDS = 0.30          # share of common words
CLOSE_MEANING = 0.86        # similarity of two rules (multilingual-e5-small gives unrelated rules about 0.80)
MOST = 5

DESCRIBE_SYSTEM = """You prepare a new rule of KIRO Pro, a Windows assistant agent, before the user is asked to save it.
1. Describe the rule so that a small search program finds it again when a fitting request comes, and only then. Do not change
   what the rule says and do not add anything that is not in it.
2. Compare it with the rules that are already saved, if any are given. kind:
   duplicate = following the saved rule leads to the same behaviour, so the new one adds nothing;
   extends = about the same thing, and the new rule adds a detail or an exception; both can be followed together;
   contradicts = there is a request for which both rules apply, and they cannot both be followed;
   different = anything else. Two rules about the same program or file type that say different, compatible things are different.
   why: one short sentence for the user."""

DESCRIBE_SCHEMA = {
    "type": "object",
    "properties": {
        **CARD_FIELDS,
        "saved_rules": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "kind": {"type": "string", "enum": [*RELATIONS, "different"]},
                           "why": {"type": "string"}},
            "required": ["id", "kind", "why"], "additionalProperties": False}},
    },
    "required": [*CARD_FIELDS, "saved_rules"], "additionalProperties": False,
}


def close_ones(store, search, text: str, skip: int | None = None) -> list[dict]:
    """The saved lessons that could be the same or the opposite (plain code, no Claude). Archived and rejected ones do not count,
    turned-off ones do: you may have forgotten that you have them."""
    from .hybrid import words
    mine = words(text)
    others = [m for m in store.list_memories() if m["id"] != skip and m["validation_status"] in ("verified", "disabled", "candidate")]
    near = search.alike(text, others)
    out = []
    for m in others:
        theirs = words(m["lesson"])
        shared = len(mine & theirs) / max(min(len(mine), len(theirs)), 1)
        if shared >= CLOSE_WORDS or near.get(m["id"], 0) >= CLOSE_MEANING:
            out.append((near.get(m["id"], 0) + shared, m))
    return [m for _, m in sorted(out, key=lambda x: -x[0])[:MOST]]


def situations(brain, m: dict, stop_event=None) -> list[str]:
    """Requests in which the rule matters although they do not name it. They make the search find it in real tasks."""
    try:
        r = brain.structured(system=CARD_SYSTEM, prompt=card_prompt(m), json_schema=SITUATIONS_SCHEMA, stop_event=stop_event) or {}
    except Exception:
        return []
    return [x for x in r.get("situations") or [] if isinstance(x, str) and x.strip()]


def describe(brain, store, search, draft: dict, skip: int | None = None, stop_event=None) -> dict:
    """{'card': {...}, 'relations': [{'id','kind','why','lesson'}]}. Empty parts when Claude gave no usable answer: saving a lesson
    never fails because of this. draft: lesson, task, mistake, root_cause, corrective_action, steps."""
    near = close_ones(store, search, draft["lesson"], skip)
    prompt = "NEW RULE\n" + card_prompt(draft) + "\n\nRULES ALREADY SAVED:\n" + (
        "\n".join(f"#{m['id']}: {m['lesson']}" for m in near) or "(none is close)")
    try:
        r = brain.structured(system=DESCRIBE_SYSTEM, prompt=prompt, json_schema=DESCRIBE_SCHEMA, stop_event=stop_event) or {}
    except Exception:
        r = {}
    card = card_of(r)
    if card:
        card = keep_exact(card_of(r, situations(brain, draft, stop_event)), draft["lesson"])
    known = {m["id"]: m for m in near}
    relations = [{"id": x["id"], "kind": x["kind"], "why": x.get("why", ""), "lesson": known[x["id"]]["lesson"]}
                 for x in r.get("saved_rules") or [] if x.get("id") in known and x.get("kind") in RELATIONS]
    return {"card": card, "relations": relations}
