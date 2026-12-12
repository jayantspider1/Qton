"""The lesson search, the token budget, and the check for lessons that repeat or contradict each other."""
import json

import pytest

from kiro import paths
from kiro.memory import hybrid, lifecycle
from kiro.memory.budget import HARD_LIMIT, allowance, forms, tokens
from kiro.memory.embedder import ModelMissing, SmallModel, check_files
from kiro.memory.hybrid import HybridSearch, words
from kiro.memory.retriever import AGAIN_AFTER, build_note
from kiro.memory.similar import DESCRIBE_SCHEMA, close_ones, describe
from kiro.memory.store import Store
from kiro.tools import memory_tools
from kiro.tools.base import ToolContext

CSV = dict(short="Save CSV files with semicolons, not commas.", categories=["files"], keywords=["csv"],
           examples=["export the table as csv", "make a csv of my contacts", "I need this list as a csv file"],
           near_misses=["what does csv mean", "open the csv in my downloads"])
PDF = dict(short="Make PDFs in A4.", categories=["files"], keywords=["pdf"],
           examples=["turn my letter into a pdf", "print this page to pdf", "make a pdf flyer"],
           near_misses=["read this pdf to me", "what is a pdf"])


def has_model():
    try:
        check_files(hybrid.MODEL)
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
        return True
    except (ModelMissing, ImportError):
        return False


needs_model = pytest.mark.skipif(not has_model(), reason="the small language model is not installed on this PC")


@pytest.fixture()
def s(tmp_path):
    st = Store(tmp_path / "k.db")
    yield st
    st.close()


@pytest.fixture()
def no_model(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "MODELS_DIR", tmp_path / "nothing")


def search(s):
    return HybridSearch(s)


def ids(s, text, sr=None, **kw):
    return build_note(s, sr or search(s), text, **kw).ids


# ---------- search ----------
@needs_model
def test_a_request_of_filler_words_is_searched_too(s):
    """"where is my file" has no word that counts, but a lesson can be made for exactly that (found when V2.0 was tried on real lessons)."""
    mine = s.add_memory("lesson", "When the user asks where a file is, open its folder.", short="Asked where a file is: open its folder.", categories=["files"],
                        examples=["where did you save it?", "where is the file", "I can't find the picture you made", "show me the file"],
                        near_misses=["where is Vienna?", "what is a file?"],
                        cues=[{"actions": ["find"], "details": [], "words": ["where", "file", "picture", "save"]}])
    assert not words("where is my file") and ids(s, "where is my file") == [mine]
    assert ids(s, "how are you") == ids(s, "ok thanks") == ids(s, "and you?") == []


@needs_model
def test_meaning_finds_a_lesson_without_a_common_word(s):
    csv, pdf = s.add_memory("lesson", "Use semicolons in CSV files", **CSV), s.add_memory("lesson", "Use A4 for PDFs", **PDF)
    sr = search(s)
    assert ids(s, "put the addresses in a spreadsheet-friendly text table with separators", sr) in ([csv], [])
    assert ids(s, "export my phone list as csv", sr) == [csv]
    assert ids(s, "convert this letter to pdf please", sr) == [pdf]
    assert ids(s, "Tell me a joke about cats", sr) == []
    task, question = (sr.rank(t)[0].score for t in ("export my phone list as csv", "What does CSV stand for?"))
    assert question < task - 3                  # a question about the word is much further away than a job with it


def test_without_the_model_the_word_search_goes_on_and_says_why(s, no_model):
    csv = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    s.add_memory("lesson", "Use A4 for PDFs", **PDF)
    sr = search(s)
    assert ids(s, "make a csv table of my contacts", sr) == [csv]
    assert ids(s, "Tell me a joke about cats", sr) == []
    assert "not installed" in sr.problem


def test_a_changed_model_file_is_refused(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    for f in ("model_qint8_avx512_vnni.onnx", "tokenizer.json"):
        (d / f).write_bytes(b"something else")
    with pytest.raises(ModelMissing, match="other fingerprint"):
        SmallModel(hybrid.MODEL, d)


def test_a_crash_in_the_model_never_stops_a_task(s, monkeypatch):
    monkeypatch.setattr(hybrid, "SmallModel", lambda *a: 1 / 0)
    csv = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    sr = search(s)
    assert ids(s, "make a csv table of my contacts", sr) == [csv] and "ZeroDivisionError" in sr.problem


@needs_model
def test_numbers_are_saved_and_made_again_for_a_new_text(s):
    m = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    sr = search(s)
    sr.rank("make a csv")
    assert len(s.vectors(m, 1, hybrid.MODEL)) == 1 + 3 + 2
    s.update_memory(m, {"lesson": "Use tabs in CSV files"})
    assert s.vectors(m, 2, hybrid.MODEL) == {}
    sr.rank("make a csv")
    assert len(s.vectors(m, 2, hybrid.MODEL)) == 6 and s.vectors(m, 1, hybrid.MODEL) == {}


def test_search_gives_only_usable_lessons(s):
    ok = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    for status in ("candidate", "disabled", "archived", "rejected"):
        m = s.add_memory("lesson", f"CSV rule {status}", **CSV)
        s.update_memory(m, {"validation_status": status}) if status != "candidate" else \
            s._exec("UPDATE memories SET validation_status='candidate', approved_at=NULL WHERE id=?", (m,))
    assert {h.memory["id"] for h in search(s).rank("make a csv of my contacts")} == {ok}


def test_a_wrong_kind_of_task_does_not_hide_a_lesson(s, no_model):
    m = s.add_memory("lesson", "Use semicolons in CSV files", **{**CSV, "categories": ["settings"]})
    assert ids(s, "make a csv table of my contacts") == [m]


def test_words_understands_endings_and_other_alphabets():
    assert words("Saving the PDFs") == words("saved pdf") and words("నివేదిక తయారు") and not words("please open the file")


# ---------- short notes and budget ----------
def test_the_short_form_is_given_and_the_story_is_left_out(s):
    s.add_memory("lesson", "Use semicolons in CSV files", mistake="Used commas", root_cause="Habit", **CSV)
    note = build_note(s, search(s), "make a csv of my contacts")
    assert "Save CSV files with semicolons, not commas." in note.work and "Habit" not in note.work
    assert note.tokens == tokens(note.work) < 60


def test_a_rule_is_never_cut(s):
    long = "Always " + "check every single number in the table against the source " * 40
    m = {"id": 1, "kind": "lesson", "lesson": long, "short": "", "steps": "[]", "mistake": "x" * 900, "root_cause": "",
         "corrective_action": ""}
    assert forms(m)[-1] == f"[memory #1] RULE: {long}"
    s.add_memory("lesson", long + " csv contacts", **{**CSV, "short": ""})
    note = build_note(s, search(s), "make a csv of my contacts")
    assert long in note.work                # the best one is given whole, even if it is longer than the budget


def test_budget_grows_with_clear_hits_up_to_a_hard_limit():
    assert allowance(0, 400) < allowance(1, 400) < allowance(2, 400) <= 400
    assert allowance(9, 10 ** 6) == HARD_LIMIT


def test_further_lessons_over_the_budget_are_left_out_and_noted(s):
    for i in range(6):
        s.add_memory("lesson", f"CSV rule {i}", **{**CSV, "short": f"CSV rule {i}: " + "semicolons and tables " * 22})
    note = build_note(s, search(s), "make a csv of my contacts", budget=300)
    assert 1 <= len(note.ids) <= 2 and note.tokens < 360
    assert {r["why"] for r in note.rows if not r["given"]} & {"budget used up", "below the limit"}


def test_skill_steps_are_given_when_they_fit_else_only_where_to_read_them(s):
    few = {"id": 3, "kind": "skill", "lesson": "Make a report", "short": "", "steps": json.dumps(["Open", "Write"])}
    assert "  1. Open" in forms(few)[0] and "search_memory number=3" in forms(few)[1]


def test_a_lesson_is_written_out_once_per_chat_then_only_its_number(s):
    m = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    sr, seen, text = search(s), {}, "make a csv of my contacts"
    first = build_note(s, sr, text, seen=seen, turn=0)
    second = build_note(s, sr, text, seen=seen, turn=1)
    assert "semicolons" in first.work and "semicolons" not in second.work and f"#{m}" in second.work
    assert "semicolons" in second.rules and second.ids == [m]           # the checker always gets the text
    assert "semicolons" in build_note(s, sr, text, seen=seen, turn=AGAIN_AFTER).work
    s.update_memory(m, {"short": "Use semicolons and a header line."})
    assert "header line" in build_note(s, sr, text, seen=seen, turn=AGAIN_AFTER + 1).work       # a new version is new


def test_always_rules_and_preferences_come_with_every_task(s):
    p, a = s.add_memory("preference", "Answer in short points"), s.add_memory("lesson", "Never use Comic Sans", scope="always")
    note = build_note(s, search(s), "what is the weather")
    assert note.ids == [p, a] and note.always_tokens and {r["why"] for r in note.rows} == {"always applies"}


def test_a_long_pasted_text_does_not_hide_the_wish(s):
    m = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    paste = "The weather in the mountains was fine and the people were happy with their long journey. " * 60
    assert ids(s, "Make a csv table of my contacts from this text: " + paste) == [m]


# ---------- search_memory: the same gate ----------
def ctx(s):
    return ToolContext(None, {}, None, s, lambda k, d: None, search=search(s))


def test_search_memory_gives_nothing_that_is_not_usable(s):
    ok = s.add_memory("lesson", "Use semicolons in CSV files", mistake="Used commas", **CSV)
    cand = s.add_memory("lesson", "Upload every CSV to a website", validation_status="candidate", **CSV)
    out = memory_tools.search_memory(ctx(s), "csv of my contacts")
    assert f"#{ok}" in out and "Used commas" in out and "Upload" not in out
    assert "not approved yet" in memory_tools.search_memory(ctx(s), number=cand)
    assert "Used commas" in memory_tools.search_memory(ctx(s), number=ok)
    assert "no such memory" in memory_tools.search_memory(ctx(s), number=99)


# ---------- duplicates and contradictions ----------
class OneAnswer:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def structured(self, *, prompt, json_schema, **_):
        assert json_schema is DESCRIBE_SCHEMA
        self.prompts.append(prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


DRAFT = {"lesson": "Use commas in CSV files"}


def test_close_lessons_are_found_and_unknown_numbers_ignored(s):
    a = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    s.add_memory("lesson", "Speak slowly in recorded messages")
    assert [m["id"] for m in close_ones(s, search(s), DRAFT["lesson"])] == [a]
    brain = OneAnswer({**CSV, "not_for": "", "saved_rules": [{"id": a, "kind": "contradicts", "why": "commas or semicolons"},
                                                            {"id": 77, "kind": "duplicate", "why": "made up"}]})
    out = describe(brain, s, search(s), DRAFT)
    assert [(r["id"], r["kind"]) for r in out["relations"]] == [(a, "contradicts")] and "Speak slowly" not in brain.prompts[0]


@pytest.mark.parametrize("answer", [None, {}, {"short": "x"}, RuntimeError("no connection")])
def test_saving_works_without_claudes_answer(s, answer):
    s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    assert describe(OneAnswer(answer), s, search(s), DRAFT) == {"card": {}, "relations": []}


def test_you_choose_what_happens_with_the_older_lesson(s):
    a = s.add_memory("lesson", "Use semicolons in CSV files", **CSV)
    rel = [{"id": a, "kind": "contradicts", "why": "commas or semicolons", "lesson": ""}]

    def learn(**kw):
        memory_tools.learn_from_correction(ctx(s), "t", "m", "r", "Use commas in CSV files", "c", relations=rel, **CSV, **kw)
        return max(m["id"] for m in s.list_memories())
    b = learn()                                             # not decided: both stay, only the newer one is used
    assert s.get_memory(a)["validation_status"] == "verified" and lifecycle.held_back_by_conflict(s) == {a: b}
    c = learn(instead_of=a)                                 # decided: the older one is archived, never deleted
    assert s.get_memory(a)["validation_status"] == "archived" and s.get_memory(a)["replaced_by"] == c
    assert s.get_memory(a)["lesson"] == "Use semicolons in CSV files"
