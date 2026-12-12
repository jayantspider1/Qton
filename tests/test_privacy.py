"""Private data stays out of the records and away from Claude, and "delete for good" leaves nothing behind."""
import json
import time
from pathlib import Path

import pytest

from kiro import paths
from kiro.app import KiroApi, KiroApp
from kiro.privacy.export import export_memories
from kiro.privacy.retention import DAY
from kiro.settings import Settings
from test_learning_loop import FakeBrain, Harness, say, tool

SECRET = "Password: sunshine77"
GONE = "Zebra crossing plan 4711"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    for name in ("DATA_DIR", "CLAUDE_CONFIG_DIR", "BACKUP_DIR"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    monkeypatch.setattr(paths, "DB_PATH", tmp_path / "data_dir" / "kiro.db")
    monkeypatch.setattr(paths, "AUDIT_LOG", tmp_path / "data_dir" / "audit.jsonl")
    brain = FakeBrain([])
    brain.list_models, brain.close = lambda: [], lambda: None
    made = []

    def make():
        a = KiroApp(brain=brain, settings=Settings(path=tmp_path / "settings.json"))
        a.ask_user = a.orch.ask_user = lambda req: {"approved": True, "edited": {}}
        a.heard = []
        a.emit = a.orch.emit = lambda kind, data: a.heard.append((kind, data))
        a.call_on_worker(lambda: None)
        made.append(a)
        return a
    yield make
    for a in made:
        a.call_on_worker(lambda: None)
        a.store.close()


def wait(a):
    a.call_on_worker(lambda: None)


def everything(folder: Path) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


# ---------- the filter in real use ----------
def read_secret(tmp_path, settings, policy, *more, **how):
    f = Path(paths.WORKSPACE) / f"note_{tmp_path.name}.txt"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"Wifi guest\n{SECRET}\n", encoding="utf-8")
    brain = FakeBrain([[tool("read_file", path=str(f)), *more, say("Read it.")]])
    h = Harness(tmp_path, settings, policy, brain)
    h.orch.run_task("Read my note", **how)
    return h, brain, f


def test_a_password_in_a_file_does_not_reach_claude_or_the_records(tmp_path, settings, policy):
    h, brain, _ = read_secret(tmp_path, settings, policy)
    assert "sunshine77" not in str(brain.results) and "[hidden: password]" in str(brain.results)
    assert h.kinds("private_hidden") == [{"task_id": 1, "text": "1 password"}]
    h.store.close()
    assert b"sunshine77" not in everything(tmp_path)


def test_you_can_allow_it_for_one_task_and_it_is_still_not_written_down(tmp_path, settings, policy):
    h, brain, f = read_secret(tmp_path, settings, policy, show_private=True)
    assert "sunshine77" in str(brain.results)
    brain.turns = [[tool("read_file", path=str(f)), say("Again.")]]
    h.orch.run_task("Read my note")
    assert "sunshine77" not in str(brain.results[-1])           # only for that one task
    h.store.close()
    assert b"sunshine77" not in everything(tmp_path)


def test_a_hidden_place_is_never_written_back_over_the_real_data(tmp_path, settings, policy):
    f = Path(paths.WORKSPACE) / f"note_{tmp_path.name}.txt"
    h, brain, _ = read_secret(tmp_path, settings, policy, tool("write_file", path=str(f), content="Wifi guest\nPassword: [hidden: password]\n"))
    name, ok, text = brain.results[1]
    assert name == "write_file" and not ok and "destroy the real data" in text and "sunshine77" in f.read_text(encoding="utf-8")


def test_the_filter_can_be_turned_off(tmp_path, settings, policy):
    settings.update({"hide_private": False})
    _, brain, _ = read_secret(tmp_path, settings, policy)
    assert "sunshine77" in str(brain.results)


def test_lessons_never_contain_private_data(tmp_path, settings, policy):
    h = Harness(tmp_path, settings, policy, FakeBrain([]))
    m = h.store.add_memory("lesson", f"Log in with {SECRET}", mistake="card 4111 1111 1111 1111")
    h.store.update_memory(m, {"lesson": "Use Password: moonlight88"})
    h.store.close()
    assert not any(x in everything(tmp_path) for x in (b"sunshine77", b"moonlight88", b"1111 1111"))


def test_your_own_message_is_asked_about_first(app):
    a = app()
    api, card = KiroApi(a), "Note my card 4111 1111 1111 1111 please"
    assert api.send(card) == {"ok": False, "private": "1 card number"} and a.brain.prompts == []
    a.brain.turns = [[say("ok")], [say("ok")]]
    assert api.send(card, "hide")["ok"] and api.send(card, "show")["ok"]
    wait(a)
    assert "4111" not in a.brain.prompts[0] and "4111 1111 1111 1111" in a.brain.prompts[1]
    assert all("4111" not in t["text"] for t in a.store.list_tasks()) and not a.orch.show_private is None
    a.brain.turns = [[say("ok")]]
    api.send("hello")
    wait(a)
    assert a.orch.show_private is False and api.show_private(99) == {"ok": False}


# ---------- delete for good ----------
def chat_with_traces(a, text=GONE):
    """A chat with a changed file, a saved Claude conversation, and an old check conversation."""
    f = Path(paths.WORKSPACE) / f"{time.time_ns()}.txt"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"old {text}", encoding="utf-8")
    a.brain.turns = [[tool("write_file", path=str(f), content=f"new {text}"), tool("read_file", path=str(f)), say(f"Done: {text}")]]
    a.call_on_worker(a.orch.new_chat)
    a.submit(lambda: a.orch.run_task(f"Write the {text}"))
    wait(a)
    chat = a.store.get_chat(a.orch.chat_id)
    projects = paths.CLAUDE_CONFIG_DIR / "projects" / "ws"
    projects.mkdir(parents=True, exist_ok=True)
    (projects / f"{chat['session_id']}.jsonl").write_text(json.dumps({"text": text}), encoding="utf-8")
    (projects / f"check-{chat['id']}.jsonl").write_text(json.dumps({"text": f"USER REQUEST:\nWrite the {text}"}), encoding="utf-8")
    return chat["id"], f


def test_deleted_for_good_is_in_no_table_and_no_file(app, tmp_path):
    a = app()
    api = KiroApi(a)
    keep, _ = chat_with_traces(a, "Harmless list")
    m = a.store.add_memory("lesson", "A lesson stays", source_task_id=1)
    gone, f = chat_with_traces(a)
    a.store.add_lesson_event(m, "verified_success", task_id=a.orch.last_task_id, detail=GONE)
    look = api.look_delete(gone)
    assert (look["tasks"], look["conversations"], look["copies"]) == (1, 2, 1) and a.store.get_chat(gone)      # only looked
    r = api.delete_chat_for_good(gone, copies=True)
    assert r["ok"] and r["was_current"] and r["removed"]["conversations"] == 2 and r["removed"]["copies"] == 1
    assert f.read_text(encoding="utf-8") == f"new {GONE}"                   # your own file is yours
    f.unlink()
    left = everything(tmp_path)
    assert GONE.encode() not in left and b"Harmless list" in left           # the other chat is complete
    assert a.store.get_chat(keep) and a.store.get_memory(m)["lesson"] == "A lesson stays"
    assert a.store.lesson_counts()[m]["verified_success"] == 1              # the count of the lesson stays
    assert (paths.CLAUDE_CONFIG_DIR / "projects" / "ws" / f"check-{keep}.jsonl").exists()


def test_without_the_tick_the_saved_versions_stay_for_undo(app):
    a = app()
    gone, f = chat_with_traces(a)
    KiroApi(a).delete_chat_for_good(gone)
    assert a.backups.undo(a.backups.recent()[0]["id"]).startswith("Restored") and f.read_text(encoding="utf-8") == f"old {GONE}"


def test_nothing_is_deleted_while_kiro_works(app):
    a = app()
    gone, _ = chat_with_traces(a)
    a.busy = True
    api = KiroApi(a)
    assert not api.delete_chat_for_good(gone)["ok"] and not api.set_keep_days(30)["ok"] and a.store.get_chat(gone)
    a.busy = False


# ---------- keeping time ----------
def test_by_default_everything_is_kept_forever(app):
    a = app()
    chat, _ = chat_with_traces(a)
    a.store._exec("UPDATE chats SET updated=1")
    assert a.settings.get("keep_days") == 0 and a.retention.clean_up(0) == {} and a.retention.too_old(0) == []
    a._at_start()
    assert a.store.get_chat(chat)


def test_keeping_time_shows_first_then_removes_only_what_is_older(app, tmp_path):
    a = app()
    old, f = chat_with_traces(a)
    new, _ = chat_with_traces(a, "Fresh list")
    a.store._exec("UPDATE chats SET updated=? WHERE id=?", (time.time() - 40 * DAY, old))
    api = KiroApi(a)
    assert api.look_keep_days(30)["chats"] == 1 and api.look_keep_days(90)["chats"] == 0 and a.store.get_chat(old)
    assert api.set_keep_days(45)["ok"] is False                             # only the offered times
    assert api.set_keep_days(30)["removed"]["chats"] == 1
    f.unlink()
    assert a.store.get_chat(old) is None and a.store.get_chat(new)
    assert GONE.encode() not in everything(paths.CLAUDE_CONFIG_DIR)
    # and at every later start
    a.store._exec("UPDATE chats SET updated=? WHERE id=?", (time.time() - 40 * DAY, new))
    a.call_on_worker(a._at_start)
    assert a.store.get_chat(new) is None


def test_old_log_lines_and_old_saved_versions_go_too(app):
    a = app()
    chat_with_traces(a)
    later = time.time() + 60 * DAY
    assert a.retention.look_old(30, now=later)["log_lines"] == len(a.audit.all()) > 0
    r = a.retention.clean_up(30, now=later)
    assert r["copies"] == 1 and a.audit.all() == [] and a.backups.recent() == [] and not list(a.backups.dir.glob("*/*/*"))


def test_backups_never_delete_outside_their_folder(app, tmp_path):
    a, precious = app(), tmp_path / "precious" / "x.txt"
    precious.parent.mkdir()
    precious.write_text("keep me")
    a.backups.index.write_text(json.dumps({"id": 1, "ts": "2020", "task_id": 1, "backup": str(precious)}) + "\n")
    a.backups.remove(a.backups.older_than("2021"))
    assert precious.exists()


# ---------- export ----------
def test_export_is_complete_and_readable(app, tmp_path):
    a = app()
    m = a.store.add_memory("lesson", "Use semicolons", mistake="Used commas", short="CSV: semicolons.", examples=["export as csv"])
    a.store.update_memory(m, {"lesson": "Use semicolons in CSV files"})
    a.store.add_memory("skill", "Make a report", steps=["Open", "Write"])
    folder = export_memories(a.store, tmp_path / "out")
    md, js = (folder / "lessons.md").read_text(encoding="utf-8"), json.loads((folder / "lessons.json").read_text(encoding="utf-8"))
    assert "## Lesson #1 (in use)" in md and "Used commas" in md and "1. Open" in md
    assert [v["lesson"] for v in js["memories"][0]["versions"]] == ["Use semicolons", "Use semicolons in CSV files"]
    assert export_memories(a.store, tmp_path / "out") != folder             # never overwrites an earlier export
