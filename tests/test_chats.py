"""Chats like Claude Code: every chat is saved, an old chat can be opened and continued, New chat starts fresh."""
import asyncio
import queue
import sqlite3

from kiro.core.brain import ClaudeBrain
from kiro.core.chats import import_old_tasks, recap
from kiro.memory.store import Store, chat_title

from test_learning_loop import FakeBrain, Harness, say


def test_first_task_starts_a_chat_and_new_chat_starts_another(tmp_path, settings, policy):
    brain = FakeBrain([[say("Done 1")], [say("Done 2")], [say("Done 3")]])
    h = Harness(tmp_path, settings, policy, brain)
    assert h.orch.chat_id is None and h.store.list_chats() == []     # nothing saved until the first message

    h.orch.run_task("Make a folder called Reports on my Desktop")
    h.orch.run_task("Now put a note in it")
    chats = h.store.list_chats()
    assert len(chats) == 1
    c = chats[0]
    assert c["title"] == "Make a folder called Reports on my Desktop"
    assert c["task_count"] == 2 and c["session_id"] == "session-1" and c["model"] == settings.get("model")
    assert [t["chat_id"] for t in h.store.chat_tasks(c["id"])] == [c["id"], c["id"]]

    h.orch.new_chat()
    h.orch.run_task("Something else")
    chats = h.store.list_chats()
    assert len(chats) == 2 and chats[0]["title"] == "Something else"     # newest first
    assert chats[0]["session_id"] == "session-2"
    assert any(k == "chats_changed" for k, _ in h.events)


def test_open_old_chat_continues_its_conversation(tmp_path, settings, policy):
    brain = FakeBrain([[say("A")], [say("B")], [say("C, continuing")]])
    h = Harness(tmp_path, settings, policy, brain)
    h.orch.run_task("first chat task")
    first = h.orch.chat_id
    h.orch.new_chat()
    h.orch.run_task("second chat task")
    assert brain.session_id == "session-2"

    h.orch.open_chat(first)
    assert brain.session_id == "session-1"          # the next message resumes the old conversation
    assert h.orch.chat_id == first and h.orch.turns_in_chat == 1
    assert h.orch.last_task_id == h.store.chat_tasks(first)[-1]["id"]

    h.orch.run_task("carry on please")
    tasks = h.store.chat_tasks(first)
    assert [t["text"] for t in tasks] == ["first chat task", "carry on please"]
    assert brain.sessions_made == 2                  # no new conversation was made
    assert h.store.list_chats()[0]["id"] == first    # the continued chat moves to the top
    assert "first chat task" in brain.recaps[-1]     # summary ready in case the saved conversation is gone


def test_correcting_a_task_in_an_old_chat_reopens_that_chat(tmp_path, settings, policy):
    brain = FakeBrain([[say("Saved it.")], [say("Other.")], [say("Fixed.")]])
    h = Harness(tmp_path, settings, policy, brain)
    r = h.orch.run_task("save a note")
    first = h.orch.chat_id
    h.orch.new_chat()
    h.orch.run_task("other thing")
    h.orch.correct(r["task_id"], "wrong folder")
    assert h.orch.chat_id == first
    assert [t["parent_id"] for t in h.store.chat_tasks(first)] == [None, r["task_id"]]


def test_archive_and_rename_do_not_reorder(tmp_path):
    st = Store(tmp_path / "k.db")
    a = st.create_chat("chat a", created=100, updated=100)
    b = st.create_chat("chat b", created=200, updated=200)
    st.update_chat(a, touch=False, title="renamed a")
    assert [c["id"] for c in st.list_chats()] == [b, a] and st.get_chat(a)["title"] == "renamed a"
    st.update_chat(b, touch=False, archived=1)
    assert [c["id"] for c in st.list_chats()] == [a]
    assert len(st.list_chats(include_archived=True)) == 2


def test_chat_title():
    assert chat_title("  hello\n  world ") == "hello world"
    assert chat_title("") == "New chat"
    long = chat_title("x" * 200)
    assert len(long) == 60 and long.endswith("…")


def test_old_database_gets_chat_column(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, text TEXT NOT NULL,"
                " status TEXT NOT NULL DEFAULT 'running', final TEXT DEFAULT '', parent_id INTEGER,"
                " memories_used TEXT DEFAULT '[]', check_result TEXT DEFAULT '', finished REAL)")
    con.execute("INSERT INTO tasks(created, text, status) VALUES (1, 'old task', 'done')")
    con.commit()
    con.close()
    st = Store(db)
    assert st.tasks_without_chat()[0]["text"] == "old task"
    Store(db)    # opening again must not fail


def _session_file(folder, name, task_ids):
    lines = [f'{{"message": "do it\\n\\n[KIRO note]\\nKIRO task #{i}. Local time: 2026-12-10 17:00"}}' for i in task_ids]
    (folder / f"{name}.jsonl").write_text("\n".join(lines), encoding="utf-8")


def test_old_tasks_are_grouped_into_chats(tmp_path):
    st = Store(tmp_path / "k.db")
    ids = {}
    for n, (text, status, parent) in enumerate([
            ("api error task", "error", None),        # 1: its conversation only has errors
            ("make folder", "done", None),            # 2: session AAA
            ("Correction for task #2", "done", 2),    # 3: not in any file, but corrects task 2
            ("list files", "confirmed", None),        # 4: session BBB
            ("lost task", "done", None)], start=1):   # 5: in no file
        ids[n] = st.create_task(text, parent)
        st.finish_task(ids[n], status, f"answer {n}")
    proj = tmp_path / "projects" / "C--work"
    proj.mkdir(parents=True)
    _session_file(proj, "ZZZ", [1])
    _session_file(proj, "AAA", [2])
    _session_file(proj, "BBB", [4])

    assert import_old_tasks(st, tmp_path / "projects") == 3
    chats = {c["title"]: c for c in st.list_chats()}
    assert chats["make folder"]["session_id"] == "AAA"
    assert [t["id"] for t in st.chat_tasks(chats["make folder"]["id"])] == [2, 3]
    assert chats["list files"]["session_id"] == "BBB"
    earlier = chats["Earlier tasks (before chats)"]
    assert earlier["session_id"] == "" and [t["id"] for t in st.chat_tasks(earlier["id"])] == [1, 5]
    assert import_old_tasks(st, tmp_path / "projects") == 0     # only once


def test_recap_lists_earlier_tasks(tmp_path):
    st = Store(tmp_path / "k.db")
    cid = st.create_chat("x")
    t = st.create_task("rename photos", chat_id=cid)
    st.finish_task(t, "done", "Renamed 12 photos.")
    text = recap(st, cid)
    assert "rename photos" in text and "Renamed 12 photos." in text
    assert recap(st, None) == ""


def test_brain_falls_back_when_saved_conversation_is_gone(settings, monkeypatch):
    brain = ClaudeBrain(settings)
    try:
        brain.use_session("gone-session")
        prompts = []

        async def fake_once(prompt, *a):
            prompts.append((prompt, brain._session_id))
            if len(prompts) == 1:
                return {"lost_session": True}
            brain._session_id = "fresh-session"
            return {"text": "ok", "usage": {}}

        monkeypatch.setattr(brain, "_run_once", fake_once)
        calls = queue.Queue()
        out = asyncio.run(brain._run_async("next step", "sys", [], False, 5, calls, "RECAP"))
        assert out == {"text": "ok", "usage": {}}
        assert prompts[0] == ("next step", "gone-session")
        assert prompts[1] == ("RECAP\n\nnext step", None)        # fresh conversation, with the summary
        assert brain.session_id == "fresh-session"
        assert calls.get_nowait()[1] == "notice"
    finally:
        brain.close()
