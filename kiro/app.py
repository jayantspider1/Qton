"""Glue between the desktop window and the agent.

The window calls methods on KiroApi (pywebview js_api). Agent work runs on ONE
worker thread (Playwright and UI Automation need a single, stable thread).
Events go back to the window through window.kiroEvent(...).
"""
import json
import queue
import threading
import time
import traceback

from . import AGENT_NAME, __version__, paths
from .analytics import learning_report, metrics
from .core.brain import ClaudeBrain
from .core.chats import import_old_tasks
from .core.orchestrator import Orchestrator
from .learning import proposals, regression
from .memory import cues, lifecycle
from .memory.store import Store
from .privacy.export import export_memories
from .privacy.redact import redact, summary
from .privacy.retention import CHOICES, Retention
from .security.audit import AuditLog
from .security.backups import Backups
from .security.permissions import PermissionEngine
from .security.self_guard import SelfGuard
from .settings import Settings, load_policy
from .tools import browser
from .tools.registry import Registry


class KiroApp:
    def __init__(self, window_getter=None, *, brain=None, settings=None, store=None):
        paths.ensure_dirs()
        self._window_getter = window_getter or (lambda: None)
        self.settings = settings or Settings()
        self.store = store or Store(paths.DB_PATH)
        try:   # tasks from before chats existed -> chats (once)
            import_old_tasks(self.store, paths.CLAUDE_CONFIG_DIR / "projects")
        except Exception:
            traceback.print_exc()
        self.store.close_interrupted_tasks()         # still "running" from a KIRO that was closed
        self.audit = AuditLog(paths.AUDIT_LOG)
        self.backups = Backups(paths.BACKUP_DIR)
        self.store.hide_private = self.audit.hide_private = lambda: bool(self.settings.get("hide_private", True))
        self.retention = Retention(self.store, self.audit, self.backups, paths.CLAUDE_CONFIG_DIR / "projects")
        self.permissions = PermissionEngine(self.settings, load_policy())
        self.guard = SelfGuard(paths.APP_DIR, self.settings.path, paths.DATA_DIR / "changed_by_commands")
        self.settings.on_saved = self.guard.settings_saved
        self.brain = brain or ClaudeBrain(self.settings)
        self._pending: dict[str, dict] = {}
        self._pending_lock = threading.Lock()
        self.busy = False
        self.closing = self.closed = False
        self.orch = Orchestrator(brain=self.brain, store=self.store, registry=Registry(),
                                 permissions=self.permissions, settings=self.settings, backups=self.backups,
                                 audit=self.audit, emit=self.emit, ask_user=self.ask_user, guard=self.guard)
        self._jobs: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="kiro-worker", daemon=True)
        self._worker.start()
        self.submit(self._at_start)

    def _at_start(self):
        """Runs once on the worker: the keeping time you chose, then the language model (so the first task need not wait)."""
        try:
            self.retention.clean_up(int(self.settings.get("keep_days", 0) or 0))
        except Exception:
            traceback.print_exc()
        self.orch.search.load()

    # ---------- events to the window ----------
    def emit(self, kind: str, data: dict):
        w = self._window_getter()
        if w is None or self.closing:       # talking to a window that is closing would block or crash
            return
        payload = json.dumps({"type": kind, **data}, ensure_ascii=False, default=str)
        try:
            w.evaluate_js(f"window.kiroEvent && window.kiroEvent({payload})")
        except Exception:
            pass

    # ---------- approvals (worker thread waits, window answers) ----------
    def ask_user(self, request: dict) -> dict:
        ev = threading.Event()
        with self._pending_lock:
            self._pending[request["id"]] = {"event": ev, "answer": None}
        self.emit("approval", request)
        while not ev.wait(0.25):
            if self.orch.stopped:
                break
        with self._pending_lock:
            item = self._pending.pop(request["id"], None)
        self.emit("approval_closed", {"id": request["id"]})
        return (item or {}).get("answer") or {"approved": False}

    def answer_approval(self, req_id: str, answer: dict):
        with self._pending_lock:
            item = self._pending.get(req_id)
            if item:
                item["answer"] = answer
                item["event"].set()

    # ---------- worker ----------
    def _work(self):
        while True:
            fn = self._jobs.get()
            self.busy = True
            self.emit("busy", {"busy": True})
            try:
                fn()
            except Exception as e:
                self.emit("error", {"text": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]})
            finally:
                self.busy = False
                self.emit("busy", {"busy": False})

    def submit(self, fn):
        self._jobs.put(fn)

    def call_on_worker(self, fn, timeout: float = 60):
        """Run fn on the worker thread (between tasks) and return its result."""
        box, done = {}, threading.Event()

        def job():
            try:
                box["value"] = fn()
            except Exception as e:
                box["error"] = e
            finally:
                done.set()
        self.submit(job)
        if not done.wait(timeout):
            raise TimeoutError("KIRO is busy")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def on_closing(self) -> bool:
        """The X button. The window disappears at once; KIRO stops its work in the background and then ends.
        (Returning False tells the window to wait: it must stay alive until the worker thread is done with it.)"""
        if self.closed:
            return True
        if not self.closing:
            self.closing = True
            w = self._window_getter()
            try:
                w.hide()
            except Exception:
                pass

            def finish():
                try:
                    self.shutdown()
                finally:
                    self.closed = True
                    w.destroy()
            threading.Thread(target=finish, name="kiro-closing", daemon=True).start()
        return False

    def shutdown(self):
        self.closing = True
        self.orch.stop()
        done = threading.Event()

        def close():
            browser.close_all(self.orch.tool_state)
            done.set()
        self.submit(close)
        done.wait(10)
        try:
            self.brain.close()   # ends the Claude program cleanly
        except Exception:
            pass


class KiroApi:
    """Methods the window's JavaScript can call (window.pywebview.api.<name>)."""

    def __init__(self, app: KiroApp):
        self._app = app

    # chat
    def info(self):
        a = self._app
        return {"name": AGENT_NAME, "version": __version__, "model": a.settings.get("model"),
                "effort": a.settings.get("effort"), "busy": a.busy, "workspace": str(paths.WORKSPACE)}

    def _private(self, text: str, private: str) -> tuple[str, dict | None]:
        """Does your own message contain a key, a password or a card number? Then you decide before Claude gets it.
        private: '' = ask, 'hide' = send without it, 'show' = send it as it is."""
        hidden, found = redact(text)
        if not found or not self._app.settings.get("hide_private", True) or private == "show":
            return text, None
        return (hidden, None) if private == "hide" else (text, {"ok": False, "private": summary(found)})

    def send(self, text: str, private: str = ""):
        text = (text or "").strip()
        if not text:
            return {"ok": False}
        text, question = self._private(text, private)
        if question:
            return question
        self._app.submit(lambda: self._app.orch.run_task(text, show_private=private == "show"))
        return {"ok": True}

    def show_private(self, task_id: int):
        """You allow that Claude sees the private data KIRO hid, only until the running task ends."""
        o = self._app.orch
        if not self._app.busy or o.last_task_id != int(task_id):
            return {"ok": False}
        o.show_private = True
        return {"ok": True}

    def stop(self):
        self._app.orch.stop()
        return {"ok": True}

    def new_chat(self):
        if self._app.busy:
            return {"ok": False, "message": "KIRO is working on a task. Stop it or wait, then start a new chat."}
        self._app.call_on_worker(self._app.orch.new_chat)
        return {"ok": True}

    # chats (like Claude Code's session list)
    def list_chats(self):
        return {"chats": self._app.store.list_chats(), "current": self._app.orch.chat_id}

    def open_chat(self, chat_id: int):
        """Show an earlier chat and make it current: the next message continues it."""
        a = self._app
        if a.busy:
            return {"ok": False, "message": "KIRO is working on a task. Stop it or wait, then open the chat."}
        chat_id = int(chat_id)
        chat = a.store.get_chat(chat_id)
        if not chat:
            return {"ok": False, "message": "That chat no longer exists."}
        model_changed = False
        known = {m["id"] for m in a.brain.list_models()}
        if chat["model"] and chat["model"] in known and chat["model"] != a.settings.get("model"):
            a.settings.update({"model": chat["model"]})      # continue with the model the chat used
            model_changed = True
        a.call_on_worker(lambda: a.orch.open_chat(chat_id))
        return {"ok": True, "chat": chat, "turns": self._chat_turns(chat_id), "model_changed": model_changed,
                "model": a.settings.get("model"), "effort": a.settings.get("effort")}

    def _chat_turns(self, chat_id: int) -> list[dict]:
        st = self._app.store
        out = []
        for t in st.chat_tasks(chat_id):
            try:
                check = json.loads(t["check_result"] or "{}") or None
            except json.JSONDecodeError:
                check = None
            out.append({
                "id": t["id"], "text": t["text"], "status": t["status"], "final": t["final"] or "",
                "parent_id": t["parent_id"], "created": t["created"], "check": check, "outcome": t["outcome"],
                "rating_source": t["rating_source"],
                "steps": [{"tool": s["tool"], "decision": s["decision"], "ok": bool(s["ok"]),
                           "preview": (s["result_preview"] or "")[:300]} for s in st.task_steps(t["id"])],
            })
        return out

    def rename_chat(self, chat_id: int, title: str):
        title = (title or "").strip()
        if not title:
            return {"ok": False}
        self._app.store.update_chat(int(chat_id), touch=False, title=title)
        return {"ok": True}

    def delete_chat(self, chat_id: int):
        """Remove a chat from the list (its tasks stay in History; lessons are kept)."""
        a = self._app
        chat_id = int(chat_id)
        was_current = chat_id == a.orch.chat_id
        if was_current:
            if a.busy:
                return {"ok": False, "message": "KIRO is working in this chat. Stop it or wait first."}
            a.call_on_worker(a.orch.new_chat)
        a.store.update_chat(chat_id, touch=False, archived=1)
        return {"ok": True, "was_current": was_current}

    def look_delete(self, chat_id: int):
        """What "Delete for good" would remove. Changes nothing."""
        return self._app.retention.look([int(chat_id)])

    def delete_chat_for_good(self, chat_id: int, copies: bool = False):
        a, chat_id = self._app, int(chat_id)
        if a.busy:
            return {"ok": False, "message": "KIRO is working on a task. Stop it or wait first."}
        was_current = chat_id == a.orch.chat_id
        if was_current:
            a.call_on_worker(a.orch.new_chat)           # closes Claude's conversation, so that its file can be deleted
        removed = a.call_on_worker(lambda: a.retention.delete_chats([chat_id], copies=bool(copies)))
        return {"ok": True, "was_current": was_current, "removed": removed}

    def look_keep_days(self, days: int):
        """What would be removed now with this keeping time. Changes nothing."""
        days = int(days)
        return self._app.retention.look_old(days, keep=self._app.orch.chat_id) if days in CHOICES else {}

    def set_keep_days(self, days: int):
        """You chose how long chats are kept, after you saw what goes."""
        a, days = self._app, int(days)
        if days not in CHOICES:
            return {"ok": False, "message": "Unknown keeping time."}
        if a.busy:
            return {"ok": False, "message": "KIRO is working on a task. Stop it or wait first."}
        a.settings.update({"keep_days": days})
        return {"ok": True, "removed": a.call_on_worker(lambda: a.retention.clean_up(days, keep=a.orch.chat_id))}

    def export_memories(self):
        """Lessons as files in your Documents folder. Nothing is uploaded."""
        import os
        folder = export_memories(self._app.store, paths.user_folder("Documents"))
        if not paths.STAND_IN:
            os.startfile(str(folder))
        return {"ok": True, "folder": str(folder)}

    def correct(self, task_id: int, text: str, private: str = ""):
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "Please say what was wrong."}
        text, question = self._private(text, private)
        if question:
            return question
        self._app.submit(lambda: self._app.orch.correct(int(task_id), text))
        return {"ok": True}

    def mark_good(self, task_id: int):
        self._app.orch.mark_good(int(task_id))
        return {"ok": True}

    def clear_rating(self, task_id: int):
        """Take back 'you said this was wrong' when KIRO misunderstood your message."""
        self._app.store.clear_rating(int(task_id))
        t = self._app.store.get_task(int(task_id))
        return {"ok": True, "status": t["status"], "outcome": t["outcome"]}

    def answer_approval(self, req_id: str, answer: dict):
        self._app.answer_approval(req_id, answer or {})
        return {"ok": True}

    # memory (lessons / preferences / skills)
    def list_memories(self):
        return self._app.store.list_memories()

    def memory_overview(self):
        """Everything for the Memory tab: the lessons with their state, suggestions, and lessons that repeat or contradict."""
        st = self._app.store
        conflicts, known, counts = lifecycle.held_back_by_conflict(st), lifecycle.labels(st), st.lesson_counts(True)
        out = []
        for m in st.list_memories():
            reason = lifecycle.usable(m, conflicts)
            out.append({**m, "reason": reason, "known": known[m["id"]], "versions": len(st.memory_versions(m["id"])),
                        "when": [cues.in_words(c) for c in cues.load(m["cues"])],
                        "hint": proposals.hint(m, counts.get(m["id"], {}), reason)})
        by_id = {m["id"]: m for m in out}
        return {"memories": out, "proposals": [{**p, "now": by_id[p["memory_id"]]} for p in st.open_proposals()],
                "links": [{**x, "a_text": by_id[x["a"]]["lesson"], "b_text": by_id[x["b"]]["lesson"]} for x in st.open_links()
                          if all(i in by_id and by_id[i]["validation_status"] in ("verified", "candidate") for i in (x["a"], x["b"]))],
                "without_card": len(proposals.without_card(st)), "search_problem": self._app.orch.search.problem}

    def memory_versions(self, mem_id: int):
        return self._app.store.memory_versions(int(mem_id))

    def restore_version(self, mem_id: int, version: int):
        return {"ok": True, "version": lifecycle.restore_version(self._app.store, int(mem_id), int(version))}

    def decide_proposal(self, proposal_id: int, decision: str, edited: dict | None = None):
        """decision: accepted, changed (with your own text) or left (nothing changes)"""
        self._app.store.decide_proposal(int(proposal_id), decision, edited)
        return {"ok": True}

    def decide_link(self, link_id: int, keep: int):
        """Two lessons repeat or contradict each other. keep: the number of the one you keep, 0 = both are right."""
        st = self._app.store
        x = next((x for x in st.open_links() if x["id"] == int(link_id)), None)
        if not x or int(keep) not in (0, x["a"], x["b"]):
            return {"ok": False}
        if keep:
            lifecycle.archive(st, x["b"] if int(keep) == x["a"] else x["a"], replaced_by=int(keep))
        st.decide_link(x["id"], f"kept #{int(keep)}" if keep else "both kept")
        return {"ok": True}

    def suggest_lesson_texts(self):
        """Lets Claude write short forms and example requests, and look for repeated or contradictory lessons. Only suggestions."""
        a = self._app
        if a.busy:
            return {"ok": False, "message": "KIRO is working on a task. Try again when it is done."}

        def job():
            a.orch.stop_event.clear()
            made = proposals.suggest_cards(a.store, a.brain, a.orch.stop_event)
            found = proposals.compare_all(a.store, a.orch.search, a.brain, a.orch.stop_event)
            a.orch.tokens.collect(0, "learn")          # belongs to no task
            a.emit("suggestions", {"made": made, "found": found})
        a.submit(job)
        return {"ok": True}

    def update_memory(self, mem_id: int, changes: dict):
        self._app.store.update_memory(int(mem_id), changes or {})
        return {"ok": True}

    def add_memory(self, kind: str, text: str):
        if not (text or "").strip():
            return {"ok": False}
        mem_id = self._app.store.add_memory(kind, text.strip(), feedback_source="user")
        return {"ok": True, "id": mem_id}

    def delete_memory(self, mem_id: int):
        self._app.store.delete_memory(int(mem_id))
        return {"ok": True}

    # history
    def list_tasks(self):
        return self._app.store.list_tasks(200)

    def task_steps(self, task_id: int):
        return self._app.store.task_steps(int(task_id))

    def audit_tail(self):
        return list(reversed(self._app.audit.tail(300)))

    def recent_changes(self):
        return self._app.backups.recent(60)

    def undo_change(self, entry_id: int):
        try:
            return {"ok": True, "message": self._app.backups.undo(int(entry_id))}
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}

    # analytics
    def analytics(self, days: int = 0):
        """Plain counts from the database. days = 0: everything."""
        st = self._app.store
        since = time.time() - int(days) * 86400 if int(days or 0) > 0 else 0
        return {"numbers": metrics.collect(st, since), "lessons": learning_report.lessons(st),
                "regression": learning_report.regression(st),
                "search": learning_report.search_tests(paths.APP_DIR / "benchmarks" / "reports"),
                "benchmarks": learning_report.benchmarks(paths.APP_DIR / "benchmarks" / "reports")}

    def run_regression(self):
        """Plays KIRO's known mistakes again on stand-in folders (no Claude use)."""
        try:
            results = regression.run_separately()
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}
        self._app.store.add_regression_run(results)
        return {"ok": True}

    # settings + sign-in
    def get_settings(self):
        d = self._app.settings.as_dict()
        d["_paths"] = {"data": str(paths.DATA_DIR), "workspace": str(paths.WORKSPACE),
                       "policy": str(paths.POLICY_PATH), "audit": str(paths.AUDIT_LOG)}
        d["_allowed_real"] = [str(p) for p in self._app.settings.allowed_folders()]
        return d

    def save_settings(self, changes: dict):
        return self._app.settings.update(changes or {})

    def list_models(self):
        models = self._app.brain.list_models()
        return {"models": models, "model": self._app.settings.get("model"),
                "effort": self._app.settings.get("effort")}

    def set_model(self, model: str, effort: str):
        """Change the brain from the chat screen. A different model starts a new chat on the next task."""
        known = {m["id"]: m for m in self._app.brain.list_models()}
        if model not in known:
            return {"ok": False, "message": f"{model} is not available to this account."}
        if effort not in known[model]["efforts"]:
            effort = "high" if "high" in known[model]["efforts"] else known[model]["efforts"][-1]
        changed_model = model != self._app.settings.get("model")
        s = self._app.settings.update({"model": model, "effort": effort})
        return {"ok": True, "model": s["model"], "effort": s["effort"], "new_chat": changed_model}

    def test_connection(self):
        if self._app.busy:
            return {"ok": False, "message": "KIRO is busy with a task. Try again when it is done."}
        ok, msg = self._app.brain.check_connection()
        return {"ok": ok, "message": msg}

    def _open_auth_window(self, logout: bool):
        if self._app.busy:
            return {"ok": False, "message": "KIRO is busy with a task. Stop it or wait, then try again."}
        try:
            self._app.brain.open_sign_in_window(logout=logout)
        except Exception as e:
            return {"ok": False, "message": str(e)}
        if logout:
            return {"ok": True, "message": "A window opened to sign KIRO out of Claude."}
        return {"ok": True, "message": "A sign-in window opened. In the browser, sign in with your Claude Pro "
                                       "account and approve. Then come back here and click 'Test connection'."}

    def sign_in(self):
        """Opens a window running Claude's own sign-in (your Claude subscription, in the browser)."""
        return self._open_auth_window(logout=False)

    def sign_out(self):
        return self._open_auth_window(logout=True)

    def sign_in_status(self):
        st = self._app.brain.status()
        return {"text": st["text"], "signed_in": st["signed_in"], "subscription": st.get("subscription", False)}

    def open_folder(self, which: str):
        import os
        target = {"workspace": paths.WORKSPACE, "data": paths.DATA_DIR, "project": paths.APP_DIR,
                  "reports": paths.APP_DIR / "benchmarks" / "reports"}.get(which)
        if target:
            os.startfile(str(target))
        return {"ok": bool(target)}
