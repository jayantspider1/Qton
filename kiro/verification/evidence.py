"""What KIRO's tools said they did during one task, with the exact values (the execution log only keeps short ones).

The verifiers compare this with the real PC at the end. For file contents only a checksum is kept.
"""
import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..security.permissions import is_under, resolve_path

HASH_LIMIT = 200_000_000
# Tools after which a file or window may look different without KIRO's file tools knowing about it
OUTSIDE = {"run_command", "click_element", "type_text", "press_keys", "mouse_click", "choose", "fill_field", "set_box", "open_app", "open_path"}


@dataclass
class Expect:
    exists: bool
    how: str                    # written | appended | copied | moved | moved away | deleted | folder
    n: int                      # number of the action, to know what came later
    sha: str = ""
    tail: bytes = b""
    folder: bool = False


@dataclass
class Run:
    n: int
    command: str
    ok: bool
    code: int | None
    files: list = field(default_factory=list)       # scripts this run started


def file_sha(p: Path) -> str:
    try:
        if p.stat().st_size > HASH_LIMIT:
            return ""
        h = hashlib.sha256()
        with open(p, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


class Evidence:
    def __init__(self):
        self.started = time.time() - 0.05       # Windows' clock for files is a little less exact
        self.n = 0
        self.last_outside = 0
        self.files: dict[Path, Expect] = {}
        self.runs: list[Run] = []
        self.apps: list[dict] = []
        self.typed: list[dict] = []
        self.filled: list[dict] = []
        self.page: dict | None = None
        self.fields: list[dict] = []
        self.refused = 0                # actions you declined or the rules blocked
        self._before: dict = {}

    # ---------- called by the orchestrator around every tool ----------
    def before(self, name: str, args: dict):
        self._before = {}
        if name in ("copy_file", "move_file"):
            src, dst = resolve_path(args["source"]), resolve_path(args["destination"])
            dst = dst / src.name if dst.is_dir() else dst
            self._before = {"src": src, "dst": dst, "folder": src.is_dir(),
                            "sha": "" if src.is_dir() else file_sha(src)}
        elif name == "open_app":
            from .desktop_verifier import open_windows
            self._before = {"windows": set(open_windows())}

    def refuse(self):
        self.refused += 1

    def after(self, name: str, args: dict, ok: bool, state: dict, output: str = ""):
        self.n += 1
        b, self._before = self._before, {}
        if name in OUTSIDE:
            self.last_outside = self.n
        if name in ("run_command", "test_code"):
            from .code_verifier import exit_code, scripts_in
            self.runs.append(Run(self.n, str(args.get("command") or args.get("path") or "")[:300], ok,
                                 exit_code(output), scripts_in(name, args)))
            return
        if not ok:
            return
        if name == "write_file":
            p, data = resolve_path(args["path"]), str(args["content"]).encode("utf-8")
            if args.get("mode") == "append":
                self.files[p] = Expect(True, "appended", self.n, tail=data[-4000:])
            else:
                self.files[p] = Expect(True, "written", self.n, sha=hashlib.sha256(data).hexdigest())
        elif name == "make_folder":
            self.files[resolve_path(args["path"])] = Expect(True, "folder", self.n, folder=True)
        elif name == "copy_file":
            self.files[b["dst"]] = Expect(True, "copied", self.n, sha=b["sha"], folder=b["folder"])
        elif name == "move_file":
            src, dst = b["src"], b["dst"]
            inside = {p: e for p, e in self.files.items() if p != src and is_under(p, src)}
            for p, e in inside.items():                     # files KIRO made inside a folder it moves
                del self.files[p]
                self.files[dst / p.relative_to(src)] = e
            self.files[src] = Expect(False, "moved away", self.n)
            self.files[dst] = Expect(True, "moved", self.n, sha=b["sha"], folder=b["folder"])
        elif name == "delete_file":
            gone = resolve_path(args["path"])
            for p in [p for p in self.files if is_under(p, gone)]:
                del self.files[p]
            self.files[gone] = Expect(False, "deleted", self.n)
        elif name == "open_app":
            self.apps.append({"name": str(args["name"]), "before": b.get("windows", set())})
        elif name == "type_text":
            self.typed.append({"hwnd": state.get("approved_window"), "text": str(args["text"])})
        elif name == "fill_field":
            self.filled.append(state.get("last_fill") or {})
        elif name == "browser_open":
            self.page = {"url": str(args["url"]), "status": state.get("web_status")}
        elif name in ("browser_type", "browser_select"):
            from .browser_verifier import read_back
            self.fields.append(read_back(state, name, args))

    # ---------- for the verifiers ----------
    def results(self) -> list[Path]:
        """Files and folders KIRO made, changed or brought somewhere, and that should be there now."""
        return [p for p, e in self.files.items() if e.exists]
