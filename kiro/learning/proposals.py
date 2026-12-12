"""Suggestions for lessons you already approved. Nothing here changes a lesson: every suggestion waits in the Memory tab until
you accept it, change it or leave the lesson as it is."""
import json

from ..core.prompts import CARD_SCHEMA, CARD_SYSTEM, card_of, card_prompt, keep_exact
from ..memory.lifecycle import usable
from ..memory.similar import RELATIONS, close_ones, situations

JUDGED_MIN = 5              # so many times judged before KIRO says anything about a lesson
PAIRS_MOST = 30

PAIRS_SYSTEM = """You compare saved rules of KIRO Pro, a Windows assistant agent, two at a time. kind:
duplicate = following one leads to the same behaviour as following the other;
extends = about the same thing, the second adds a detail or an exception; both can be followed together;
contradicts = there is a request for which both rules apply, and they cannot both be followed;
different = anything else. why: one short sentence for the user."""
PAIRS_SCHEMA = {
    "type": "object",
    "properties": {"pairs": {"type": "array", "items": {
        "type": "object",
        "properties": {"pair": {"type": "integer"}, "kind": {"type": "string", "enum": [*RELATIONS, "different"]},
                       "why": {"type": "string"}},
        "required": ["pair", "kind", "why"], "additionalProperties": False}}},
    "required": ["pairs"], "additionalProperties": False}


def without_card(store) -> list[dict]:
    """Approved lessons and skills that have no short form or no example requests yet, and no suggestion waiting."""
    waiting = {p["memory_id"] for p in store.open_proposals()}
    return [m for m in store.list_memories(status="verified") if m["kind"] != "preference" and m["id"] not in waiting
            and (not m["short"] or not json.loads(m["examples"] or "[]"))]


def suggest_cards(store, brain, stop_event=None) -> int:
    """One small request to Claude per lesson: a short form and example requests. Returns how many suggestions were made."""
    made = 0
    for m in reversed(without_card(store)):
        if stop_event is not None and stop_event.is_set():
            break
        r = brain.structured(system=CARD_SYSTEM, prompt=card_prompt(m), json_schema=CARD_SCHEMA, stop_event=stop_event)
        if not card_of(r):
            continue
        card = keep_exact(card_of(r, situations(brain, m, stop_event)), m["lesson"])
        made += store.add_proposal(m["id"], card,
                                   "The rule stays as it is. The short form saves tokens in every task, and the example requests help "
                                   "KIRO to find the lesson when it fits and to leave it out when it does not.") is not None
    return made


def compare_all(store, search, brain, stop_event=None) -> int:
    """Looks for approved lessons that repeat or contradict each other. Returns how many were found."""
    active, pairs, seen = [m for m in store.list_memories() if not usable(m) and m["kind"] != "preference"], [], set()
    for m in active:
        for other in close_ones(store, search, m["lesson"], skip=m["id"]):
            key = (min(m["id"], other["id"]), max(m["id"], other["id"]))
            if not usable(other) and other["kind"] != "preference" and key not in seen and not store.linked(*key):
                seen.add(key)
                pairs.append((store.get_memory(key[0]), store.get_memory(key[1])))
    pairs, found = pairs[:PAIRS_MOST], 0
    if not pairs:
        return 0
    prompt = "\n\n".join(f"PAIR {i}\n{card_prompt(a)}\n---\n{card_prompt(b)}" for i, (a, b) in enumerate(pairs, 1))
    r = brain.structured(system=PAIRS_SYSTEM, prompt=prompt, json_schema=PAIRS_SCHEMA, stop_event=stop_event) or {}
    for x in r.get("pairs") or []:
        if 1 <= x.get("pair", 0) <= len(pairs) and x.get("kind") in RELATIONS:
            a, b = pairs[x["pair"] - 1]
            found += store.add_link(a["id"], b["id"], x["kind"], "claude", x.get("why", ""),
                                    "both kept" if x["kind"] == "extends" else "") is not None
    return found


def hint(m: dict, counts: dict, reason: str) -> str:
    """One plain sentence when the numbers of a lesson look bad. It never changes anything."""
    if reason.startswith("its review date"):
        return "You wanted to look at this lesson again by now. KIRO does not use it until you say it is still right."
    fitted, judged = counts.get("relevant", 0), counts.get("relevant", 0) + counts.get("not_relevant", 0)
    good, bad = counts.get("verified_success", 0), counts.get("verified_failure", 0)
    if bad >= 2 and bad > good:
        return f"The rule was followed, but the result was wrong {bad} of {good + bad} times. Please check the rule."
    if judged >= JUDGED_MIN and fitted * 2 < judged:
        more = "turn off 'for every task', or " if m["scope"] == "always" else ""
        return f"It fitted only {fitted} of the {judged} times it was given. You could {more}change the example requests."
    return ""
