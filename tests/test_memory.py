from kiro.memory.retriever import build_memory_note
from kiro.memory.store import Store


def test_lessons_are_found_for_similar_tasks(tmp_path):
    s = Store(tmp_path / "m.db")
    lid = s.add_memory("lesson", "Save downloaded PDFs to the folder the user names, then verify it exists",
                       task="Download and save a PDF", mistake="Saved in Downloads",
                       root_cause="Default browser download path", corrective_action="Move file and verify",
                       keywords=["pdf", "download", "save", "folder"])
    s.add_memory("lesson", "Unrelated rule about spreadsheets", keywords=["excel"])
    found = s.search("please download the invoice pdf and save it to Desktop\\Bills")
    assert found and found[0]["id"] == lid
    assert s.search("") == []


def test_only_verified_memories_are_used(tmp_path):
    s = Store(tmp_path / "m.db")
    cand = s.add_memory("lesson", "candidate rule about pdf", keywords=["pdf"], validation_status="candidate",
                        feedback_source="self")
    assert s.search("pdf") == []
    s.update_memory(cand, {"validation_status": "verified"})
    assert [m["id"] for m in s.search("pdf")] == [cand]
    s.update_memory(cand, {"validation_status": "disabled"})
    assert s.search("pdf") == []


def test_preferences_always_included(tmp_path):
    s = Store(tmp_path / "m.db")
    pid = s.add_memory("preference", "Answer in short bullet points")
    note, ids = build_memory_note(s, "what is the weather")
    assert pid in ids and "short bullet points" in note
    note2, ids2 = build_memory_note(Store(tmp_path / "empty.db"), "anything")
    assert note2 == "" and ids2 == []


def test_edit_reindexes(tmp_path):
    s = Store(tmp_path / "m.db")
    mid = s.add_memory("lesson", "old text", keywords=["alpha"])
    s.update_memory(mid, {"lesson": "new rule about zebra crossings", "keywords": "zebra"})
    assert s.search("alpha") == []
    assert s.search("zebra")[0]["id"] == mid
    s.delete_memory(mid)
    assert s.search("zebra") == []
