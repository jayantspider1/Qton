"""Suggestions for approved lessons, contradictions, and what the Memory tab shows. Nothing may change by itself."""
import json

import pytest

from kiro.app import KiroApi
from kiro.core.prompts import CORRECTION_FRESH_TEMPLATE, CORRECTION_TEMPLATE, LESSON_STYLE, REFLECT_SYSTEM, keep_exact, system_prompt
from kiro.learning import proposals
from kiro.memory import lifecycle
from kiro.memory.hybrid import HybridSearch
from kiro.memory.similar import describe
from kiro.memory.store import Store
from kiro.tools import memory_tools
from test_learning_loop import FakeBrain, Harness, say, tool

CARD = {"short": "Save CSV with semicolons.", "examples": ["export as csv"], "near_misses": ["what is csv"], "categories": ["files"],
        "not_for": ""}


class Answers:
    """Claude's answers in order; None = no usable answer."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def structured(self, *, prompt, **_):
        self.asked.append(prompt)
        return self.answers.pop(0) if self.answers else None


class Window:
    """Just enough of KiroApp for KiroApi."""

    def __init__(self, store, brain=None):
        self.store, self.brain, self.busy, self.events = store, brain, False, []
        self.orch = type("O", (), {"search": HybridSearch(store)})()
        self.orch.search.problem = "off in this test"


@pytest.fixture()
def s(tmp_path):
    st = Store(tmp_path / "k.db")
    yield st
    st.close()


def test_a_suggestion_changes_nothing_until_you_accept_it(s):
    m = s.add_memory("lesson", "Use semicolons in CSV files, because Excel here needs them")
    s.add_memory("preference", "Short answers")
    assert proposals.suggest_cards(s, Answers(CARD)) == 1
    assert s.get_memory(m)["short"] == "" and s.get_memory(m)["version"] == 1
    assert proposals.suggest_cards(s, Answers(CARD)) == 0               # one suggestion per text is enough
    api = KiroApi(Window(s))
    p = api.memory_overview()["proposals"][0]
    api.decide_proposal(p["id"], "changed", {"short": "CSV: semicolons."})
    now = s.get_memory(m)
    assert (now["short"], now["version"]) == ("CSV: semicolons.", 2) and json.loads(now["examples"]) == ["export as csv"]
    assert now["lesson"] == "Use semicolons in CSV files, because Excel here needs them"       # the rule itself is untouched
    assert api.memory_overview()["proposals"] == [] and s.memory_versions(m)[1]["short"] == ""


def test_left_as_it_is_is_respected_and_not_asked_again(s):
    m = s.add_memory("lesson", "Use semicolons")
    proposals.suggest_cards(s, Answers(CARD))
    KiroApi(Window(s)).decide_proposal(s.open_proposals()[0]["id"], "left")
    assert s.get_memory(m)["version"] == 1 and proposals.suggest_cards(s, Answers(CARD)) == 0


def test_a_suggestion_for_an_old_text_disappears(s):
    m = s.add_memory("lesson", "Use semicolons")
    proposals.suggest_cards(s, Answers(CARD))
    s.update_memory(m, {"lesson": "Use tabs"})
    assert s.open_proposals() == []


def test_unusable_answers_make_no_suggestion(s):
    s.add_memory("lesson", "Use semicolons")
    for answer in (None, {}, {"short": "x"}):
        assert proposals.suggest_cards(s, Answers(answer)) == 0


def test_comparing_finds_a_contradiction_and_you_decide(s):
    a = s.add_memory("lesson", "Save tables as CSV files with semicolons")
    b = s.add_memory("lesson", "Save tables as CSV files with commas")
    s.add_memory("lesson", "Speak slowly in videos")
    w = Window(s)
    brain = Answers({"pairs": [{"pair": 1, "kind": "contradicts", "why": "semicolons or commas"}, {"pair": 9, "kind": "duplicate", "why": ""}]})
    assert proposals.compare_all(s, w.orch.search, brain) == 1 and "Speak slowly" not in brain.asked[0]
    assert proposals.compare_all(s, w.orch.search, Answers()) == 0             # a known pair is not asked again
    api = KiroApi(w)
    x = api.memory_overview()["links"][0]
    assert {i["id"]: i["reason"] for i in api.memory_overview()["memories"]}[a] == f"contradicts #{b}, which you approved later"
    assert api.decide_link(x["id"], 99) == {"ok": False}                       # only one of the two can be kept
    api.decide_link(x["id"], a)
    assert s.get_memory(b)["validation_status"] == "archived" and s.get_memory(b)["replaced_by"] == a
    assert lifecycle.held_back_by_conflict(s) == {} and api.memory_overview()["links"] == []


def test_both_are_right_gives_both_back(s):
    a, b = s.add_memory("lesson", "Pictures as PNG"), s.add_memory("lesson", "Pictures as SVG")
    s.add_link(a, b, "contradicts")
    api = KiroApi(Window(s))
    api.decide_link(s.open_links()[0]["id"], 0)
    assert len(s.active_memories()) == 2


def test_hints_are_plain_counts_and_need_enough_of_them():
    m = {"scope": "always"}
    assert proposals.hint(m, {"relevant": 1, "not_relevant": 3}, "") == ""
    assert "fitted only 1 of the 6 times" in proposals.hint(m, {"relevant": 1, "not_relevant": 5}, "")
    assert "wrong 3 of 4 times" in proposals.hint(m, {"verified_success": 1, "verified_failure": 3}, "")
    assert proposals.hint(m, {"relevant": 5, "not_relevant": 1, "verified_success": 5}, "") == ""


# ---------- the whole way: correction -> comparison -> approval window -> saved ----------
LESSON = dict(found_by="user", task_summary="Export", mistake="Commas", root_cause="Habit",
              lesson="Save CSV files with semicolons", corrective_action="Save again", keywords=["csv"])


def learn(tmp_path, settings, policy, relations, answer):
    brain = FakeBrain([[tool("learn_from_correction", **LESSON), say("Learned.")]])
    h = Harness(tmp_path, settings, policy, brain)
    old = h.store.add_memory("lesson", "Save CSV files with commas")
    brain.checks = [{**CARD, "saved_rules": [{**r, "id": old} for r in relations]}]
    ask = h.orch.ask_user
    h.orch.ask_user = lambda req: {**ask(req), **answer}
    h.orch.run_task("From now on csv with semicolons, you did it wrong")
    return h, old, h.store.list_memories()[0]


def test_the_approval_window_shows_the_contradiction_and_your_choice_counts(tmp_path, settings, policy):
    rel = [{"kind": "contradicts", "why": "commas or semicolons"}]
    h, old, new = learn(tmp_path, settings, policy, rel, {"instead_of": 1})
    asked = h.approvals[0]
    assert asked["relations"][0]["lesson"] == "Save CSV files with commas" and asked["examples"] == ["export as csv"]
    assert asked["editable"]["short"] == "Save CSV with semicolons."
    assert new["short"] == "Save CSV with semicolons." and new["validation_status"] == "verified"
    assert h.store.get_memory(old)["validation_status"] == "archived"


def test_a_changed_rule_drops_the_short_form_made_for_the_old_one(tmp_path, settings, policy):
    _, _, new = learn(tmp_path, settings, policy, [], {"edited": {"lesson": "Save CSV files with tabs", "short": "Save CSV with semicolons."}})
    assert new["lesson"] == "Save CSV files with tabs" and new["short"] == ""
    assert json.loads(new["examples"]) == ["export as csv"]


def test_saying_no_saves_nothing(tmp_path, settings, policy):
    h, old, new = learn(tmp_path, settings, policy, [{"kind": "duplicate", "why": ""}], {"approved": False})
    assert new["id"] == old and h.store.open_links() == []


def test_claude_cannot_set_the_hidden_fields_itself(tmp_path, settings, policy):
    brain = FakeBrain([[tool("learn_from_correction", **LESSON, instead_of=1), say("ok")]])
    h = Harness(tmp_path, settings, policy, brain)
    old = h.store.add_memory("lesson", "Save CSV files with commas")
    h.orch.run_task("csv please")
    assert brain.results[0][1] is False and h.store.get_memory(old)["validation_status"] == "verified"


# ---------- numbers for Analytics ----------
def test_a_lesson_that_was_there_but_not_given_counts_as_missed(tmp_path, settings, policy):
    from kiro.analytics import learning_report, metrics
    h, old, new = learn(tmp_path, settings, policy, [{"kind": "duplicate", "why": "same"}], {"approved": False})
    n = metrics.collect(h.store)
    given = {r["memory_id"] for r in h.store.task_retrievals(1) if r["given"]}
    assert given == {old} and h.store.lesson_counts()[old].get("missed") is None       # it was given, so it was not missed
    h.store._exec("UPDATE retrievals SET given=0")
    h.orch._note_missed(1, [{"id": old, "kind": "duplicate"}, {"id": new["id"], "kind": "extends"}], None)
    n = metrics.collect(h.store)
    assert {r["key"]: (r["n"], r["of"]) for r in n["search"]}["recall"] == (0, 1)
    assert [x["missed"] for x in learning_report.lessons(h.store)] == [1]


def test_note_size_kind_of_task_and_reasons_are_counted(tmp_path, settings, policy):
    from kiro.analytics import metrics
    h = Harness(tmp_path, settings, policy, FakeBrain([[say("a")], [say("b")]]))
    h.store.add_memory("preference", "Answer in short points")
    h.store.add_memory("lesson", "Use semicolons in CSV files", **{**CARD, "examples": ["export my table as csv"]})
    h.orch.run_task("export my table as csv")
    h.orch.run_task("Tell me a joke about cats")
    n = metrics.collect(h.store)
    rows = {r["key"]: (r["n"], r["of"]) for r in n["search"]}
    tokens = [t["memory_tokens"] for t in h.store.list_tasks()]
    assert rows["similar"] == (1, 2) and n["memory"]["searched"] == 2 and n["memory"]["tokens"] == sum(tokens) > 0
    assert n["memory"]["given"] == 3 and n["memory"]["left_out"] == {"below the limit": 1}
    assert "files" in {k["kind"] for k in n["kinds"]} and sum(k["worked"] for k in n["kinds"]) == 0


def test_a_saved_search_test_is_shown_with_its_range(tmp_path):
    from kiro.analytics import learning_report
    assert learning_report.search_tests(tmp_path) is None
    (tmp_path / "search_2.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "search_1.json").write_text(json.dumps({"made": "today", "results": [
        {"search": "KIRO 2.0", "half": "final", "requests": 10, "chars": 400, "fitting": 9, "given": 10, "found": 9, "needed": 9,
         "quiet": 1, "no_lesson": 2}]}), encoding="utf-8")
    saved = json.loads((tmp_path / "search_1.json").read_text(encoding="utf-8"))
    (tmp_path / "search_set2_final.json").write_text(json.dumps({**saved, "made": "tomorrow"}), encoding="utf-8")
    saved["results"][0]["half"] = "tune"                    # the half the search was adjusted with says nothing: not shown
    (tmp_path / "search_set1_tune.json").write_text(json.dumps(saved), encoding="utf-8")
    test = learning_report.search_tests(tmp_path)
    row = test["rows"][0]
    assert test["made"] == "tomorrow" and [r["about"] for r in test["rows"]] == ["short requests", "real tasks"]
    assert row["precision"] == [9, 10, 60, 98] and row["tokens"] == 10


# ---------- a lesson must say what is known, and the short form must keep it ----------
def test_the_short_form_keeps_exact_values():
    """Seen in the learning test of 2.0.0: the rule named the key and its value, the short form only said 'find the required format'."""
    rule = 'Files for the import program: the top-level key "schema" has the value "kiro-import-2".'
    lost = {"short": "Before writing an import file, find its required format.", "examples": ["x"]}
    assert keep_exact(lost, rule)["short"] == rule                              # the rule is short enough to be read as it is
    long = rule + " The program is old." * 20
    assert keep_exact(lost, long)["short"] == lost["short"] + ' Exactly: "schema", "kiro-import-2".'
    good = {"short": "Import files: key schema = kiro-import-2.", "examples": ["x"]}
    assert keep_exact(good, rule) is good and keep_exact({}, rule) == {}
    assert keep_exact(lost, "Save files where the user's folder is, don't guess.") is lost       # no exact value, nothing to lose


def test_new_lessons_and_suggestions_both_keep_them(s):
    rule = 'Labels for the jam: the year is written "Y26".'
    draft = {"lesson": rule, "task": "labels"}
    vague = {**CARD, "short": "Check how the year is written.", "saved_rules": []}
    assert describe(Answers(vague), s, HybridSearch(s), draft)["card"]["short"] == rule
    m = s.add_memory("lesson", rule)
    proposals.suggest_cards(s, Answers(vague))
    assert s.open_proposals()[0]["changes"]["short"] == rule and s.get_memory(m)["short"] == ""


def test_claude_is_told_to_write_the_fact_everywhere():
    correct = next(t for t in memory_tools.TOOLS if t.name == "learn_from_correction")
    assert LESSON_STYLE in REFLECT_SYSTEM and "lesson that is general" not in REFLECT_SYSTEM
    assert "Never 'check the format first'" in correct.schema["properties"]["lesson"]["description"]
    for text in (correct.description, CORRECTION_TEMPLATE, CORRECTION_FRESH_TEMPLATE, system_prompt()):
        assert "GENERAL rule" not in text and "general rule" not in text and "general, reusable" not in text
