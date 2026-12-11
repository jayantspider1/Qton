"""The real window page (ui/) in an invisible Edge, with a stand-in for the Python side."""
import re
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parent.parent / "ui"
ANSWER = "My name is KIRO Pro."
LESSON = "Open the folder after saving"
OUTCOMES = {"proven": "✓ proven", "opinion": "Claude's opinion", "failed": "problems found", "unchecked": "not checked",
            "waiting": "waiting for you", "answer": "answered"}
STATUSES = ["done", "confirmed", "corrected", "unverified", "unchecked", "stopped", "failed", "error", "refused", "interrupted"]


@pytest.fixture(scope="module")
def edge():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        yield b
        b.close()


@pytest.fixture()
def page(edge):
    pg = edge.new_page(viewport={"width": 1100, "height": 800})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.add_init_script("window.replies = {}; window.pywebview = {api: new Proxy({}, "
                       "{get: (_, name) => async () => window.replies[name] ?? {}})};")
    pg.goto((UI / "index.html").as_uri())
    yield pg
    pg.close()


def send(page, event, **data):
    page.evaluate("ev => window.kiroEvent(ev)", {"type": event, **data})


def look(page, i=0):
    t = page.locator(".turn").nth(i)
    return t, t.locator(".turn-head .pill"), t.locator(":scope > .answer")


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_the_answer_is_written_once_and_never_into_the_badge(page, outcome):
    send(page, "task_started", task_id=1, text="what is your name?", parent_id=None)
    send(page, "assistant_text", task_id=1, text="One moment.")
    send(page, "task_done", task_id=1, status="done", outcome=outcome, final=ANSWER, usage=None)
    turn, pill, answer = look(page)
    assert pill.inner_text() == OUTCOMES[outcome]
    assert answer.inner_text().strip() == ANSWER
    assert turn.inner_text().count(ANSWER) == 1
    assert pill.bounding_box()["height"] < 30            # a small badge, not an oval around the text
    # a next question in the same chat must not touch the first answer
    send(page, "task_started", task_id=2, text="and now?", parent_id=1)
    send(page, "task_done", task_id=2, status="done", outcome="answer", final="Second.", usage=None)
    assert answer.inner_text().strip() == ANSWER and look(page, 1)[2].inner_text().strip() == "Second."
    assert page.errors == []


def test_a_reopened_chat_shows_every_answer_in_its_place(page):
    kinds = [("done", o) for o in OUTCOMES] + [(s, "") for s in STATUSES]
    page.evaluate("r => { window.replies = r; }", {
        "open_chat": {"ok": True, "model": "m", "turns": [
            {"id": i, "text": "q", "status": s, "outcome": o, "final": f"Answer number {i}.", "parent_id": None, "check": None,
             "rating_source": None, "steps": []} for i, (s, o) in enumerate(kinds, 1)]},
        "list_chats": {"chats": [], "current": 1}})
    page.evaluate("openChat(1)")
    page.wait_for_function(f"document.querySelectorAll('.turn').length === {len(kinds)}")
    for i in range(len(kinds)):
        _, pill, answer = look(page, i)
        assert answer.inner_text().strip() == f"Answer number {i + 1}.", kinds[i]
        assert "Answer" not in pill.inner_text() and pill.bounding_box()["height"] < 30, kinds[i]


def test_the_chat_does_not_list_lessons_and_skills(page):
    send(page, "task_started", task_id=1, text="save a file", parent_id=None)
    send(page, "memories_used", task_id=1, memories=[{"id": 1, "kind": "lesson", "lesson": LESSON}])
    send(page, "memory_saved", id=7, kind="skill", lesson=LESSON)
    send(page, "task_done", task_id=1, status="done", outcome="proven", final=ANSWER, usage=None)
    text = page.locator("#chat").inner_text()
    assert LESSON not in text and "🧠" not in text and not re.search(r"(lesson|skill) #\d", text)
    assert "You can see it in Memory" in text
    # a suggested lesson is still shown: nothing is learned without your OK
    send(page, "candidate_lesson", task_id=1, id=8, lesson=LESSON, mistake="m", root_cause="r")
    assert LESSON in page.locator("#chat").inner_text()
