"""The conditions of a lesson that Python checks in a request."""
import json

import pytest

from kiro.memory import cues
from kiro.memory.cues import Seen
from kiro.memory.hybrid import HybridSearch
from kiro.memory.store import Store

CSV = {"actions": ["make", "change"], "details": [], "words": ["csv", "table", "list"]}
COPY = {"actions": ["change"], "details": ["file"], "words": []}
DATE = {"actions": ["make", "send"], "details": ["date"], "words": ["letter", "email", "invitation"]}


@pytest.mark.parametrize("text, actions, details", [
    ("Rename IMG_7.jpg to beach.jpg", {"rename"}, {"file"}),
    ("greet.py on my Desktop does not start. Find out why and repair it.", {"change"}, {"file", "folder"}),
    ("The rent in budget.txt went up from 900 to 950", {"change"}, {"file", "number", "money"}),
    ("Write to Anna Berg that we meet on 3 March at 10:30", {"make"}, {"date", "time", "person"}),
    ("lemon cake, 40 minutes at 350 degrees Fahrenheit", set(), {"temperature", "time"}),
    ("Call me at +91 98765 43210 or ravi@example.com", set(), {"phone", "email"}),
    ("It costs 12 euros and weighs 3 kg", set(), {"money", "measure"}),
    ("Back up my photos, then delete the old ones", {"move", "delete"}, set()),
    ("What is the capital of France?", {"ask"}, set())])
def test_what_python_sees(text, actions, details):
    s = Seen(text)
    assert actions <= s.actions and details <= s.details


def test_words_and_endings():
    s = Seen("Put the planets into moons.csv, please. Two letters are in the LETTERS folder")
    assert s.has(".csv") and s.has("csv") and s.has("letter") and s.has("letters folder")
    assert not s.has("table") and not s.has("let") and not s.has("\u00b0F") and not s.has("")
    assert Seen("my spread sheets").has("spread sheet") and not Seen("bread").has("read")


def test_a_set_fits_only_with_all_its_parts():
    assert all(cues.parts(COPY, Seen("Change the port in config.ini"))) and not all(cues.parts(COPY, Seen("Open config.ini")))
    assert all(cues.parts(DATE, Seen("write an invitation for next Friday"))) and not all(cues.parts(DATE, Seen("write an invitation")))


def test_rare_words_say_more():
    background = [Seen(x) for x in ["make a list of birds", "write a list", "create a list of names", "tell me a joke", "open paint"] * 10]
    says = cues.weights(CSV, background)
    assert says["csv"] > .9 > .5 > says["list"]
    assert cues.fit([CSV], [says], Seen("make a csv list")) == (says["csv"], 1.0, 2 / 3)
    assert cues.fit([CSV], [says], Seen("tell me a joke"))[0] == 0 and cues.fit([], [], Seen("x")) == (0, 0, 0)


def test_broken_or_missing_conditions_do_no_harm():
    assert cues.load("not json") == [] and cues.load(None) == [] and cues.load('[{"actions": []}, 5, {"words": ["a"]}]') == [{"words": ["a"]}]
    assert cues.in_words(COPY) == "you want to change something and it names a file"
    assert cues.in_words(CSV) == "you want to make or change something and it has a word like csv, table, list"


def test_saved_with_the_lesson_and_kept_in_each_version(tmp_path):
    store = Store(tmp_path / "k.db")
    i = store.add_memory("lesson", "Keep a copy", examples=["x"], cues=[COPY])
    assert json.loads(store.get_memory(i)["cues"]) == [COPY]
    store.update_memory(i, {"cues": [CSV]})
    m = store.get_memory(i)
    assert m["version"] == 2 and json.loads(m["cues"]) == [CSV]
    search = HybridSearch(store, everyday=["tell me a joke"])
    search.problem = "no model in this test"
    with_, without = (search.signals(x, [m])[0] for x in ("save a csv table", "tell me a joke"))
    assert with_["cue"] > 0 and with_["cue_part"] == 1 and without["cue"] == 0
    store.close()
