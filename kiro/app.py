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
from .learning import regression
from .memory.store import Store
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

    def send(self, text: str):
        text = (text or "").strip()
        if not text:
            return {"ok": False}
        self._app.submit(lambda: self._app.orch.run_task(text))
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

    def correct(self, task_id: int, text: str):
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "Please say what was wrong."}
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
