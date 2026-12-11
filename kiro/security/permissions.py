"""Permission and safety layer (blueprint section 09).

Every tool call passes through PermissionEngine.check() BEFORE it runs. The
rules are plain Python + config/security_policy.json, outside the AI model, so
nothing the model writes (or reads on a web page) can talk its way past them.

Levels:
  auto     - runs without asking (reading allowed folders, searching, screenshots)
  ask      - you approve or deny in the window; some can be allowed for the rest of the task
  explicit - you must approve every single time (payments, permanent delete, installs, saving lessons)
  block    - never runs (security settings, admin commands, secrets, KIRO's own files)
"""
import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths

AUTO, ASK, EXPLICIT, BLOCK = "auto", "ask", "explicit", "block"


@dataclass
class Verdict:
    level: str
    reason: str
    category: str = ""        # non-empty -> "allow for the rest of this task" is offered
    title: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def needs_user(self) -> bool:
        return self.level in (ASK, EXPLICIT)


def resolve_path(p: str | os.PathLike, base: Path | None = None) -> Path:
    """Absolute, normalized path. Relative paths are taken inside KIRO's workspace."""
    raw = os.path.expandvars(str(p).strip().strip('"'))
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (base or paths.WORKSPACE) / path
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()


def _n(p: Path | str) -> str:
    return os.path.normcase(str(p)).rstrip("\\/")


def is_under(child: Path | str, parent: Path | str) -> bool:
    c, p = _n(child), _n(parent)
    return c == p or c.startswith(p + os.sep)


class PermissionEngine:
    def __init__(self, settings, policy: dict, *, app_dir: Path | None = None, data_dir: Path | None = None,
                 workspace: Path | None = None):
        self.settings = settings
        self.policy = policy
        self.app_dir = resolve_path(app_dir or paths.APP_DIR)
        self.data_dir = resolve_path(data_dir or paths.DATA_DIR)
        self.workspace = resolve_path(workspace or paths.WORKSPACE)
        self.local_base = resolve_path(paths.LOCAL_BASE)
        appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        self.anthropic_dir = resolve_path(Path(appdata) / "Anthropic")
        self.claude_config = resolve_path(paths.CLAUDE_CONFIG_DIR)       # KIRO's Claude sign-in
        self.user_claude_dir = resolve_path(Path.home() / ".claude")      # the user's own Claude Code sign-in
        self._grants: set[str] = set()
        self._blocked_cmd = [re.compile(p, re.I) for p in policy.get("command_blocked_patterns", [])]
        self._delete_cmd = [re.compile(p, re.I) for p in policy.get("command_delete_patterns", [])]
        self._install_cmd = [re.compile(p, re.I) for p in policy.get("command_install_patterns", [])]
        self._readonly = {c.lower() for c in policy.get("command_readonly_commands", [])}

    # ----- per-task grants ("allow for the rest of this task") -----
    def reset_grants(self):
        self._grants.clear()

    def grant(self, category: str):
        if category:
            self._grants.add(category)

    def _maybe_granted(self, v: Verdict) -> Verdict:
        if v.level == ASK and v.category and v.category in self._grants:
            return Verdict(AUTO, f"allowed for this task: {v.reason}", v.category, v.title)
        return v

    # ----- path rules -----
    def allowed_folders(self) -> list[Path]:
        return [resolve_path(p) for p in self.settings.allowed_folders()]

    def _is_kiro_internal(self, p: Path) -> bool:
        if is_under(p, self.workspace):
            return False
        return (is_under(p, self.app_dir) or is_under(p, self.data_dir) or is_under(p, self.local_base)
                or is_under(p, self.anthropic_dir) or is_under(p, self.user_claude_dir))

    def _secret_reason(self, p: Path) -> str:
        parts = [x.lower() for x in p.parts]
        for name in self.policy.get("secret_folder_names", []):
            if name.lower() in parts[:-1] or (parts and parts[-1] == name.lower()):
                return f"'{name}' folders hold keys or passwords"
        base = p.name.lower()
        for pat in self.policy.get("secret_file_patterns", []):
            if fnmatch.fnmatch(base, pat.lower()):
                return f"files named like '{pat}' hold keys, passwords or browser logins"
        return ""

    def _sensitive_word(self, p: Path) -> str:
        base = p.name.lower()
        for w in self.policy.get("sensitive_name_words", []):
            if w.lower() in base:
                return w
        return ""

    def _in_allowed(self, p: Path) -> bool:
        return any(is_under(p, root) for root in self.allowed_folders())

    def check_read(self, raw_path) -> Verdict:
        p = resolve_path(raw_path)
        secret = self._secret_reason(p)
        if secret:
            return Verdict(BLOCK, f"Protected: {secret}. Open it yourself if you need it.")
        if (is_under(p, self.data_dir) or is_under(p, self.anthropic_dir) or is_under(p, self.claude_config)
                or is_under(p, self.user_claude_dir)):
            return Verdict(BLOCK, "KIRO's own database, logs and sign-in files are not readable by tools "
                                  "(use search_memory for lessons).")
        word = self._sensitive_word(p)
        if word:
            return Verdict(ASK, f"the name contains '{word}', it may hold private data", "",
                           f"Read {p}")
        if self._in_allowed(p) or is_under(p, self.app_dir):
            return Verdict(AUTO, "inside your allowed folders")
        return Verdict(ASK, "outside your allowed folders", "read_outside", f"Read {p}")

    def check_write(self, raw_path, action: str = "write") -> Verdict:
        p = resolve_path(raw_path)
        secret = self._secret_reason(p)
        if secret:
            return Verdict(BLOCK, f"Protected: {secret}.")
        if self._is_kiro_internal(p):
            return Verdict(BLOCK, "KIRO cannot change its own code, settings, security policy, memory "
                                  "database or sign-in files. Only you can.")
        for root in self.policy.get("blocked_write_roots", []):
            if is_under(p, resolve_path(root)):
                return Verdict(BLOCK, f"{root} is a system folder; changes there are blocked.")
        if is_under(p, self.workspace):
            return Verdict(AUTO, "inside KIRO's workspace")
        exists = p.exists()
        if not self._in_allowed(p):
            return Verdict(ASK, "outside your allowed folders", "", f"{action.capitalize()} {p}")
        if action == "write" and not exists:
            return Verdict(AUTO, "new file in an allowed folder")
        if action == "mkdir":
            return Verdict(AUTO, "new folder in an allowed folder")
        return Verdict(ASK, "changes an existing file (a backup is kept so you can undo)", "modify_files",
                       f"{action.capitalize()} {p}")

    # ----- commands -----
    def check_command(self, command: str) -> Verdict:
        cmd = command.strip()
        low = cmd.lower()
        title = f"Run: {cmd[:300]}"
        for rx in self._blocked_cmd:
            if rx.search(low):
                return Verdict(BLOCK, f"Blocked command pattern ({rx.pattern}): admin, security, system or "
                                      "KIRO-internal changes are never run by KIRO.", title=title)
        for name in self.policy.get("secret_folder_names", []):
            if re.search(r"[\\/]" + re.escape(name.lower()) + r"(?:[\\/\s\"']|$)", low):
                return Verdict(BLOCK, f"the command touches a protected '{name}' folder", title=title)
        for tok in re.split(r"[\s\"'<>|;]+", low):
            base = tok.replace("/", "\\").rsplit("\\", 1)[-1]
            for pat in self.policy.get("secret_file_patterns", []):
                if base and fnmatch.fnmatch(base, pat.lower()):
                    return Verdict(BLOCK, f"the command touches a protected file ({pat})", title=title)
        if any(rx.search(low) for rx in self._delete_cmd):
            return Verdict(EXPLICIT, "this command DELETES files permanently (no Recycle Bin)", title=title)
        if any(rx.search(low) for rx in self._install_cmd):
            return Verdict(EXPLICIT, "this command installs or removes software", title=title)
        if self._is_readonly(low):
            return Verdict(AUTO, "read-only command")
        return Verdict(ASK, "runs a command on your PC", "commands", title)

    def _is_readonly(self, low: str) -> bool:
        if any(ch in low for ch in (">", "{", "`", "$(")) or "&" in low.replace("&&", ""):
            return False
        segments = [s.strip() for s in re.split(r"\|\||&&|[|;]", low) if s.strip()]
        if not segments:
            return False
        for seg in segments:
            first = seg.split()[0]
            two = " ".join(seg.split()[:2])
            if first not in self._readonly and two not in self._readonly:
                return False
        for verb_noun in re.findall(r"(?<![\w-])([a-z]+-[a-z]+)\b", low):
            if verb_noun not in self._readonly:
                return False
        return True

    # ----- browser -----
    def check_browser_action(self, tool: str, ctx: dict) -> Verdict:
        label = (ctx.get("label") or "").lower()
        kind = (ctx.get("input_type") or "").lower()
        autocomplete = (ctx.get("autocomplete") or "").lower()
        title = f"{tool.replace('_', ' ')}: '{ctx.get('label', '')[:120]}' on {ctx.get('url', '')[:120]}"
        if tool == "browser_type":
            if kind == "password" or "one-time-code" in autocomplete or re.search(r"\b(otp|passcode|pin|cvv|cvc)\b", label):
                return Verdict(BLOCK, "Password, OTP, PIN and card-security fields are protected. "
                                      "Please type these yourself.", title=title)
            if re.search(r"card number|credit card|debit card|iban|account number", label):
                return Verdict(BLOCK, "Payment and bank details are protected. Please type these yourself.",
                               title=title)
            return Verdict(AUTO, "typing into a normal field")
        if tool == "browser_press":
            key = (ctx.get("key") or "").lower()
            if key in ("enter", "return") and not ctx.get("is_search"):
                return Verdict(ASK, "pressing Enter may submit a form", "", title)
            return Verdict(AUTO, "key press")
        for w in self.policy.get("browser_payment_words", []):
            if re.search(r"\b" + re.escape(w) + r"\b", label):
                return Verdict(EXPLICIT, f"PAYMENT / PURCHASE: the button says '{ctx.get('label', '')}'. "
                                         "KIRO never pays without your explicit approval.", title=title)
        if ctx.get("is_submit"):
            return Verdict(ASK, "this submits a form", "", title)
        for w in self.policy.get("browser_ask_words", []):
            if re.search(r"\b" + re.escape(w) + r"\b", label):
                return Verdict(ASK, f"the button says '{ctx.get('label', '')}' - this may send, publish, "
                                    "delete or agree to something", "", title)
        return Verdict(AUTO, "ordinary click")

    # ----- main entry -----
    def check(self, tool: str, args: dict, ctx: dict | None = None) -> Verdict:
        ctx = ctx or {}
        v = self._check(tool, args, ctx)
        if not v.title:
            v.title = tool.replace("_", " ")
        return self._maybe_granted(v)

    def _check(self, tool: str, args: dict, ctx: dict) -> Verdict:
        if tool in ("read_file", "list_folder", "search_files", "file_info", "read_document"):
            return self.check_read(args.get("path", ""))
        if tool == "write_file":
            return self.check_write(args.get("path", ""), "write")
        if tool == "make_folder":
            return self.check_write(args.get("path", ""), "mkdir")
        if tool in ("copy_file", "move_file"):
            src = self.check_read(args.get("source", "")) if tool == "copy_file" else \
                self.check_write(args.get("source", ""), "move")
            if src.level == BLOCK:
                return src
            dest = resolve_path(args.get("destination", ""))
            if dest.is_dir():
                dest = dest / resolve_path(args.get("source", "")).name
            dst = self.check_write(dest, "write")
            if dst.level == BLOCK:
                return dst
            if tool == "move_file":
                in_ws = is_under(resolve_path(args.get("source", "")), self.workspace) and \
                    is_under(resolve_path(args.get("destination", "")), self.workspace)
                if in_ws:
                    return Verdict(AUTO, "inside KIRO's workspace")
                return Verdict(ASK, "moves or renames a file (undo is available)", "modify_files",
                               f"Move {args.get('source')} -> {args.get('destination')}")
            worst = max((src, dst), key=lambda v: [AUTO, ASK, EXPLICIT, BLOCK].index(v.level))
            if worst.level == AUTO:
                return worst
            return Verdict(worst.level, worst.reason, worst.category,
                           f"Copy {args.get('source')} -> {args.get('destination')}")
        if tool == "delete_file":
            w = self.check_write(args.get("path", ""), "delete")
            if w.level == BLOCK:
                return w
            return Verdict(ASK, "moves the item to the Recycle Bin (you can restore it)", "",
                           f"Delete (to Recycle Bin) {args.get('path')}")
        if tool == "run_command":
            return self.check_command(args.get("command", ""))
        if tool == "open_path":
            p = resolve_path(args.get("path", ""))
            if p.suffix.lower() in (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".com", ".scr",
                                    ".lnk", ".reg", ".hta", ".jar", ".py"):
                return Verdict(EXPLICIT, "this opens a program or script, which runs code", "", f"Run {p}")
            return self.check_read(p)
        if tool == "open_url":
            url = str(args.get("url", "")).strip().lower()
            if not url.startswith(("http://", "https://")):
                return Verdict(BLOCK, "only http and https links can be opened")
            return Verdict(AUTO, "opens a web page")
        if tool in ("open_app", "take_screenshot", "list_windows", "read_window", "focus_window",
                    "search_memory", "set_plan", "wait", "browser_open", "browser_read", "browser_screenshot",
                    "browser_back", "browser_close", "browser_scroll"):
            if tool == "browser_open":
                url = str(args.get("url", "")).strip().lower()
                if not url.startswith(("http://", "https://")):
                    return Verdict(BLOCK, "only http and https links can be opened")
            return Verdict(AUTO, "safe action")
        if tool == "press_keys" and re.search(r"\b(win|cmd|command|super)\b", str(args.get("keys", "")).lower()):
            return Verdict(ASK, "Windows-key shortcuts can open Run, Settings or other system screens", "",
                           f"Press {args.get('keys')}")
        if tool in ("click_element", "type_text", "press_keys", "mouse_click", "scroll"):
            text = str(args.get("text", ""))
            return Verdict(ASK, "controls your mouse or keyboard", "desktop_input",
                           f"{tool.replace('_', ' ')} {text[:120] if text else ''} "
                           f"{args.get('name', '') or args.get('keys', '') or ''}".strip())
        if tool in ("browser_click", "browser_type", "browser_press", "browser_select"):
            return self.check_browser_action(tool, ctx)
        if tool == "learn_from_correction":
            return Verdict(EXPLICIT, "KIRO wants to save a lesson. Check it, edit it if needed, then save.",
                           "", "Save a lesson")
        if tool == "remember_preference":
            return Verdict(EXPLICIT, "KIRO wants to remember a preference.", "", "Save a preference")
        if tool == "save_skill":
            return Verdict(EXPLICIT, "KIRO wants to save a reusable skill.", "", "Save a skill")
        return Verdict(BLOCK, f"unknown tool '{tool}'")
