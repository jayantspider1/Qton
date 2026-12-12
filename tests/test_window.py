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


MEM = {"id": 1, "kind": "lesson", "lesson": LESSON, "short": "", "steps": "[]", "examples": '["where is my file"]', "near_misses": "[]",
       "categories": '["files"]', "not_for": "", "scope": "similar_tasks", "validation_status": "verified", "feedback_source": "user",
       "reuse_count": 3, "version": 2, "versions": 2, "review_after": None, "reason": "", "hint": "", "mistake": "m", "root_cause": "",
       "corrective_action": "", "keywords": "", "known": {"approved": True, "worked": True, "good": 4, "bad": 0, "tested": None}}


def memory_page(page, **over):
    page.evaluate("r => { window.calls = []; window.replies = r; window.pywebview.api = new Proxy({}, {get: (_, name) => async (...a) => "
                  "{ window.calls.push([name, ...a]); return window.replies[name] ?? {}; }}); }",
                  {"memory_overview": {"memories": [MEM], "proposals": [], "links": [], "without_card": 0, "search_problem": "", **over}})
    page.evaluate("showView('memory')")
    page.wait_for_selector("#memList > *")
    return page.locator("#memList")


def calls(page, name):
    return [c[1:] for c in page.evaluate("window.calls") if c[0] == name]


def test_memory_shows_what_is_known_and_saves_only_what_you_change(page):
    box = memory_page(page)
    assert "worked in 4 real tasks" in box.inner_text() and "in use" in box.inner_text()
    box.locator(".m-short").fill("Open the folder.")
    box.locator(".m-save").click()
    ch = calls(page, "update_memory")[0][1]
    assert ch["short"] == "Open the folder." and ch["lesson"] == LESSON and "review_after" not in ch
    box.locator(".m-short").fill("")
    box.locator(".m-text").first.fill("Another rule")
    box.locator(".m-save").click()
    assert "short" not in calls(page, "update_memory")[1][1] and page.errors == []      # a short form of the old rule is dropped


def test_a_suggestion_and_a_contradiction_wait_for_your_click(page):
    p = {"id": 5, "memory_id": 1, "why": "Saves tokens.", "now": MEM, "changes": {"short": "Open the folder.", "examples": ["a", "b"]}}
    x = {"id": 9, "a": 1, "b": 2, "kind": "contradicts", "detail": "one opens, one does not", "a_text": LESSON, "b_text": "Never open folders"}
    box = memory_page(page, proposals=[p], links=[x])
    assert "#1 and #2 contradict each other" in box.inner_text() and "Saves tokens." in box.inner_text()
    assert calls(page, "decide_proposal") == [] and calls(page, "decide_link") == []
    box.locator(".p-yes").click()
    box.locator('[data-keep="2"]').click()
    assert calls(page, "decide_proposal") == [[5, "accepted", None]] and calls(page, "decide_link") == [[9, 2]] and page.errors == []


def test_the_approval_window_asks_what_happens_with_a_similar_lesson(page):
    memory_page(page)
    page.evaluate("showView('chat')")
    send(page, "task_started", task_id=1, text="csv", parent_id=None)
    send(page, "approval", id="q", task_id=1, title="Save a lesson", reason="Check it", level="explicit", args={}, can_grant=False,
         editable={"lesson": "Use semicolons", "short": "Semicolons."}, examples=["export as csv"], not_for="",
         relations=[{"id": 2, "kind": "contradicts", "why": "commas or semicolons", "lesson": "Use commas"}])
    box = page.locator(".approval")
    assert "Use commas" in box.inner_text() and "says the opposite" in box.inner_text()
    box.locator('input[value="2"]').check()
    box.locator(".ap-yes").click()
    assert calls(page, "answer_approval")[0][1]["instead_of"] == 2 and page.errors == []


def test_the_window_says_when_kiro_read_text_from_others(page):
    memory_page(page)
    page.evaluate("showView('chat')")
    send(page, "task_started", task_id=1, text="read it", parent_id=None)
    ask = dict(task_id=1, title="Save a lesson", reason="Check it", level="explicit", args={}, can_grant=False, editable={"lesson": "x"})
    send(page, "approval", id="a", outside=["tips.example", "<b>notes</b>.txt", "c.txt", "d.txt", "e.txt"], **ask)
    assert "KIRO read text from others (tips.example, <b>notes</b>.txt, c.txt, d.txt and 1 more)" in page.locator("#ap-a").inner_text()
    send(page, "approval", id="b", outside=[], **ask)
    assert page.locator("#ap-b .outside").count() == 0 and page.errors == []


def test_private_data_in_your_message_is_asked_about_before_it_is_sent(page):
    memory_page(page, )
    page.evaluate("window.replies.send = {ok: false, private: '1 card number'}; showView('chat')")
    page.locator("#input").fill("my card 4111")
    page.locator("#sendBtn").click()
    assert "1 card number" in page.locator("dialog.ask").inner_text()
    page.locator('dialog.ask [data-key=""]').click()
    assert calls(page, "send") == [["my card 4111", ""]] and page.locator("#input").input_value() == "my card 4111"     # nothing lost
    page.locator("#sendBtn").click()
    page.locator('dialog.ask [data-key="hide"]').click()
    page.wait_for_function("window.calls.filter(c => c[0] === 'send').length === 3")
    assert calls(page, "send")[-1] == ["my card 4111", "hide"] and page.errors == []


def test_delete_shows_what_goes_and_does_only_what_you_choose(page):
    memory_page(page)
    page.evaluate("""window.replies.look_delete = {tasks: 2, conversations: 1, copies: 3, old_databases: 1};
      window.replies.delete_chat_for_good = {ok: true}; window.replies.list_chats = {chats: [{id: 7, title: 'Old chat', updated: 1, task_count: 2}], current: null};
      showView('chat'); loadChats()""")
    delete = page.locator(".chat-item .c-del")
    delete.wait_for(state="attached")
    delete.dispatch_event("click")
    box = page.locator("dialog.ask")
    assert "2 tasks" in box.inner_text() and "3 saved older versions" in box.inner_text() and "1 safety copy" in box.inner_text()
    box.locator('[data-key=""]').click()
    assert calls(page, "delete_chat") == [] and calls(page, "delete_chat_for_good") == []
    delete.dispatch_event("click")
    box.locator("input").check()
    box.locator('[data-key="gone"]').click()
    page.wait_for_function("window.calls.some(c => c[0] === 'delete_chat_for_good')")
    assert calls(page, "delete_chat_for_good") == [[7, True]] and page.errors == []


def test_keeping_time_needs_your_yes(page):
    memory_page(page)
    page.evaluate("""window.replies.look_keep_days = {chats: 2, tasks: 5, conversations: 2, log_lines: 9, copies: 1, titles: ['A', 'B']};
      window.replies.set_keep_days = {ok: true, removed: {chats: 2}};
      window.replies.list_models = {models: [{id: 'm', name: 'm', efforts: ['low']}], model: 'm', effort: 'low'};
      window.replies.get_settings = {model: 'm', effort: 'low', check_effort: 'low', keep_days: 0, hide_private: true, memory_budget: 400, _paths: {}, _allowed_real: []};
      window.replies.sign_in_status = {text: '', signed_in: true}; showView('settings')""")
    page.wait_for_function("document.querySelector('#s_memory_budget').value === '400'")
    pick = page.locator("#s_keep_days")
    pick.select_option("30")
    assert "2 chats" in page.locator("dialog.ask").inner_text()
    page.locator('dialog.ask [data-key=""]').click()
    page.wait_for_function("document.querySelector('#s_keep_days').value === '0'")
    assert calls(page, "set_keep_days") == []
    pick.select_option("30")
    page.locator('dialog.ask [data-key="yes"]').click()
    page.wait_for_function("window.calls.some(c => c[0] === 'set_keep_days')")
    assert calls(page, "set_keep_days") == [[30]] and page.errors == []
