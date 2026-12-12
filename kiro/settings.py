"""Settings: defaults from config/default_settings.json, your changes in DATA_DIR/settings.json.

Only the desktop window (you) can change settings. KIRO's tools cannot reach
these files: the permission engine blocks every path inside KIRO's own folders.
"""
import json
import os
import re
import threading
from pathlib import Path

from . import paths

_lock = threading.Lock()

ALLOWED_EFFORTS = ("low", "medium", "high", "xhigh", "max")
USER_EDITABLE = {
    "model", "effort", "check_effort", "use_refusal_fallback", "web_tools", "max_turns_per_task",
    "max_fix_rounds", "verify_results", "learn_from_self_corrections", "lessons_per_task", "memory_budget",
    "screenshot_max_width", "allowed_folders", "hide_private", "keep_days",
}


def expand_folder(p: str) -> Path:
    """{Desktop}, {Documents}, {Downloads}, {Pictures}, {Videos} and {Music} are the folders Windows really uses."""
    p = p.replace("{workspace}", str(paths.WORKSPACE))
    for name in paths.KNOWN_FOLDERS:
        if "{" + name.lower() + "}" in p.lower():
            p = re.sub(re.escape("{" + name + "}"), lambda _: str(paths.user_folder(name)), p, flags=re.I)
    return Path(os.path.expandvars(p)).expanduser()


class Settings:
    def __init__(self, path: Path | None = None, defaults_path: Path | None = None):
        self.path = Path(path or paths.SETTINGS_PATH)
        self.defaults_path = Path(defaults_path or paths.DEFAULT_SETTINGS_PATH)
        self._data: dict = {}
        self.on_saved = None            # called after you save settings in the window
        self.reload()

    def reload(self) -> None:
        with _lock:
            data = json.loads(self.defaults_path.read_text(encoding="utf-8"))
            if self.path.exists():
                try:
                    data.update(json.loads(self.path.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    pass
            self._data = data

    def get(self, key, default=None):
        return self._data.get(key, default)

    def __getitem__(self, key):
        return self._data[key]

    def as_dict(self) -> dict:
        return dict(self._data)

    def update(self, changes: dict) -> dict:
        """Called only from the desktop window (the user)."""
        clean = {}
        for k, v in changes.items():
            if k not in USER_EDITABLE:
                continue
            if k in ("effort", "check_effort") and v not in ALLOWED_EFFORTS:
                continue
            if k in ("max_turns_per_task", "max_fix_rounds", "lessons_per_task", "screenshot_max_width", "memory_budget",
                     "keep_days"):
                v = int(v)
            if k == "keep_days" and v not in (0, 30, 90, 365):
                continue
            if k == "allowed_folders":
                v = [str(x).strip() for x in v if str(x).strip()]
            clean[k] = v
        with _lock:
            stored = {}
            if self.path.exists():
                try:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    stored = {}
            stored.update(clean)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(stored, indent=2), encoding="utf-8")
            if self.on_saved:
                self.on_saved()
        self.reload()
        return self.as_dict()

    def allowed_folders(self) -> list[Path]:
        return [expand_folder(p) for p in self._data.get("allowed_folders", [])]


def load_policy(path: Path | None = None) -> dict:
    return json.loads(Path(path or paths.POLICY_PATH).read_text(encoding="utf-8"))
