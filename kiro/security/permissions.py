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
import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from .. import paths
from . import commands as cmdline
from . import words

AUTO, ASK, EXPLICIT, BLOCK = "auto", "ask", "explicit", "block"
_ORDER = [AUTO, ASK, EXPLICIT, BLOCK]

# Opening one of these runs code (a program, a script or a shortcut to one).
DETOUR = "this path goes around Windows' normal file rules (\\\\?\\, \\\\.\\, or this PC under a network name). Use the normal path, like C:\\..."
RUNNABLE = {".exe", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp",
            ".msix", ".appx", ".msixbundle", ".appxbundle", ".appinstaller", ".appref-ms", ".application", ".com",
            ".scr", ".pif", ".cpl", ".msc", ".lnk", ".url", ".reg", ".hta", ".jar", ".py", ".pyw", ".sct", ".inf"}
# Read commands that show what is INSIDE files (the others only list names, sizes, dates).
CONTENT_READERS = {"get-content", "gc", "type", "cat", "select-string", "sls", "get-filehash"}
MAX_COMMAND = 4000          # longer ones cannot be shown to you in full
FOLDER_GRANTS = {"modify_files", "read_outside"}


@dataclass
class Verdict:
    level: str
    reason: str
    category: str = ""        # non-empty -> "allow for the rest of this task" is offered...
    title: str = ""
    extra: dict = field(default_factory=dict)
    scope: str = ""           # ...but only for this folder, this window or this program
    grant_label: str = ""     # what the button says

    @property
    def needs_user(self) -> bool:
        return self.level in (ASK, EXPLICIT)


def _windows_name(part: str) -> str:
    """Windows ignores dots and spaces at the end of a name, and 'name:stream' opens the same file."""
    if part in (".", ".."):
        return part
    return part.split(":", 1)[0].rstrip(" .") or part


def resolve_path(p: str | os.PathLike, base: Path | None = None) -> Path:
    """Absolute, normalized path. Relative paths are taken inside KIRO's workspace."""
    raw = os.path.expandvars(str(p).strip().strip('"'))
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (base or paths.WORKSPACE) / path
    path = Path(path.anchor, *[_windows_name(x) for x in path.parts[1:]]) if path.anchor else path
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()


def _n(p: Path | str) -> str:
    return os.path.normcase(str(p)).rstrip("\\/")


def is_under(child: Path | str, parent: Path | str) -> bool:
    c, p = _n(child), _n(parent)
    return c == p or c.startswith(p + os.sep)


def network_or_device(raw) -> str:
    """'network' for \\\\server\\share, 'device' for \\\\?\\ and \\\\.\\ paths. Checked BEFORE anything touches the path,
    because only looking at a network path already contacts that computer."""
    s = os.path.expandvars(str(raw).strip().strip('"')).replace("/", "\\")
    if s.startswith(("\\\\?\\", "\\\\.\\")):
        return "device"
    if not s.startswith("\\\\"):
        return ""
    host, _, rest = s.lstrip("\\").partition("\\")
    return "device" if _this_pc(host) or re.match(r"^(?:[a-z]|admin|ipc)\$", rest.lstrip("\\").lower()) else "network"


def _this_pc(host: str) -> bool:
    """This PC under a network name, like \\\\localhost: its own files, but around the rules for them."""
    h = host.lower().split("@", 1)[0].strip("[] .")
    return h in ("localhost", "::1", "0--1.ipv6-literal.net", os.environ.get("COMPUTERNAME", "").lower() or "localhost") or \
        h.startswith(("127.", os.environ.get("COMPUTERNAME", "localhost").lower() + "."))


def code_digest(script: Path, limit: int = 300) -> str:
    """Fingerprint of a script AND the Python files next to it, because the script may import them. '' = too many."""
    h, n = hashlib.sha256(script.read_bytes()), 0
    for dirpath, dirs, names in os.walk(script.parent):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
        for name in sorted(names):
            if name.lower().endswith((".py", ".pyw", ".pyd", ".pth")):
                n += 1
                if n > limit:
                    return ""
                p = Path(dirpath) / name
                h.update(f"|{p.relative_to(script.parent)}|".encode())
                h.update(p.read_bytes())
    return h.hexdigest()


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
        self._grants: set[tuple[str, str]] = set()
        self._blocked_cmd = [re.compile(p, re.I) for p in policy.get("command_blocked_patterns", [])]
        self._delete_cmd = [re.compile(p, re.I) for p in policy.get("command_delete_patterns", [])]
        self._install_cmd = [re.compile(p, re.I) for p in policy.get("command_install_patterns", [])]
        self._readonly = {c.lower() for c in policy.get("command_readonly_commands", [])}
        self._native_args = {k.lower(): {a.lower() for a in v}
                             for k, v in policy.get("command_native_args", {}).items()}
        self._download_cmd = [re.compile(p, re.I) for p in policy.get("command_download_patterns", [])]
        self._no_grant_cmd = [re.compile(p, re.I) for p in policy.get("command_ask_every_time_patterns", [])]
        self._grant_programs = {k.lower(): [a.lower() for a in v]
                                for k, v in policy.get("command_grantable_programs", {}).items()}

    def _names(self, key: str) -> set[str]:
        return {n.lower() for n in self.policy.get(key, [])}

    # ----- per-task grants ("allow for the rest of this task") -----
    def reset_grants(self):
        self._grants.clear()

    def grant(self, category: str, scope: str = ""):
        """Remember one 'allow for the rest of this task'. It covers only this folder, window or program."""
        if category and scope:
            self._grants.add((category, scope))

    def _maybe_granted(self, v: Verdict) -> Verdict:
        if v.level != ASK or not v.category or not v.scope:
            return v
        for cat, scope in self._grants:
            if cat == v.category and (is_under(v.scope, scope) if cat in FOLDER_GRANTS else v.scope == scope):
                return Verdict(AUTO, f"allowed for this task: {v.reason}", v.category, v.title, scope=v.scope)
        return v

    def _folder_grant(self, category: str, folder: Path) -> dict:
        if folder == Path(folder.anchor) or is_under(Path.home(), folder):
            return {}                                   # a whole drive or all your files is too much for one click
        what = "changes" if category == "modify_files" else "reading"
        return {"category": category, "scope": str(folder),
                "grant_label": f"Allow {what} in '{folder.name or folder}' for this task"}

    # ----- path rules -----
    def allowed_folders(self) -> list[Path]:
        return [resolve_path(p) for p in self.settings.allowed_folders()]

    def _is_kiro_internal(self, p: Path) -> bool:
        if is_under(p, self.workspace):
            return False
        return is_under(p, self.app_dir) or self._is_private(p)

    def _is_private(self, p: Path) -> bool:
        """KIRO's database, logs, backups, browser profile and the Claude sign-ins: not even readable."""
        if is_under(p, self.workspace):
            return False
        return any(is_under(p, d) for d in (self.data_dir, self.local_base, self.claude_config, self.anthropic_dir,
                                            self.user_claude_dir))

    def _names_private_folder(self, text: str) -> bool:
        """KIRO's private folders written anywhere in a command, also inside a small program like python -c "..."."""
        t = re.sub(r"%(\w+)%|\$\{env:(\w+)\}|\$env:(\w+)", lambda m: os.environ.get(next(x for x in m.groups() if x), m.group()), text, flags=re.I)
        t = re.sub(r"\$home\b|(?<![\w~])~(?=[\\/])", lambda m: str(Path.home()), t, flags=re.I)         # not $_ : that is PowerShell's "this item"
        t = re.sub(r"\\+", r"\\", t.replace("/", "\\").lower())
        own = _n(self.workspace).lower()
        for d in {_n(x).lower() for x in (self.data_dir, self.local_base, self.claude_config, self.anthropic_dir, self.user_claude_dir)}:
            for m in re.finditer(re.escape(d) + r"(?![\w.-])", t):
                if not t.startswith(own, m.start()):
                    return True
        return False

    def hidden(self, p: Path) -> bool:
        """Files that a search or a recursive listing must skip (cheap: no disk access)."""
        return bool(self._secret_reason(p)) or self._is_private(p)

    def _contains_kiro(self, p: Path) -> bool:
        """True for a folder that has KIRO's own files somewhere inside it."""
        return any(is_under(d, p) for d in (self.app_dir, self.data_dir, self.local_base, self.claude_config,
                                            self.user_claude_dir))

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

    def _odd_place(self, raw_path, verb: str) -> Verdict | None:
        kind = network_or_device(raw_path)
        if kind == "device":
            return Verdict(BLOCK, DETOUR)
        if kind == "network":
            secret = self._secret_reason(PureWindowsPath(str(raw_path).strip().strip('"').replace("/", "\\")))
            if secret:
                return Verdict(BLOCK, f"Protected: {secret}.")
            return Verdict(ASK, "a folder on another computer", "", f"{verb} {raw_path}")
        return None

    def check_read(self, raw_path) -> Verdict:
        odd = self._odd_place(raw_path, "Read")
        if odd:
            return odd
        p = resolve_path(raw_path)
        secret = self._secret_reason(p)
        if secret:
            return Verdict(BLOCK, f"Protected: {secret}. Open it yourself if you need it.")
        if self._is_private(p):
            return Verdict(BLOCK, "KIRO's own database, logs and sign-in files are not readable by tools "
                                  "(use search_memory for lessons).")
        word = self._sensitive_word(p)
        if word:
            return Verdict(ASK, f"the name contains '{word}', it may hold private data", "",
                           f"Read {p}")
        if self._in_allowed(p) or is_under(p, self.app_dir):
            return Verdict(AUTO, "inside your allowed folders")
        return Verdict(ASK, "outside your allowed folders", title=f"Read {p}",
                       **self._folder_grant("read_outside", p if p.is_dir() else p.parent))

    def check_write(self, raw_path, action: str = "write") -> Verdict:
        odd = self._odd_place(raw_path, action.capitalize())
        if odd:
            return odd
        p = resolve_path(raw_path)
        secret = self._secret_reason(p)
        if secret:
            return Verdict(BLOCK, f"Protected: {secret}.")
        if self._is_kiro_internal(p):
            return Verdict(BLOCK, "KIRO cannot change its own code, settings, security policy, memory "
                                  "database or sign-in files. Only you can.")
        if action in ("delete", "move") and self._contains_kiro(p):
            return Verdict(BLOCK, "this folder has KIRO's own files inside it; KIRO cannot move or delete them.")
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
        return Verdict(ASK, "changes an existing file (a backup is kept so you can undo)",
                       title=f"{action.capitalize()} {p}", **self._folder_grant("modify_files", p.parent))

    # ----- commands -----
    def check_command(self, command: str, working_folder: str = "") -> Verdict:
        cmd = command.strip()
        low = cmd.lower()
        title = f"Run: {cmd[:300]}"
        if len(cmd) > MAX_COMMAND:
            return Verdict(BLOCK, f"the command is longer than {MAX_COMMAND} characters, so it cannot be shown to the "
                                  "user in full. Split it into smaller commands.", title=title)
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
        for pat in self.policy.get("secret_file_patterns", []):         # names with a space, like 'Login Data'
            if " " in pat and re.search(r"[\\/]" + re.escape(pat.lower()) + r"(?![\w.-])", low):
                return Verdict(BLOCK, f"the command touches a protected file ({pat})", title=title)
        for m in re.finditer(r"(?<![\w:\\/])[\\/]{2}[^\\/\s'\"]+[\\/][^\\/\s'\"]*", cmd):          # \\\\computer\\share anywhere in the text
            if network_or_device(m.group()) == "device":
                return Verdict(BLOCK, DETOUR, title=title)
        if self._names_private_folder(cmd):
            return Verdict(BLOCK, "the command touches KIRO's own database, logs, browser profile or sign-in files.", title=title)

        if working_folder and network_or_device(working_folder):
            return Verdict(ASK, "works in a folder on another computer", title=title)
        cwd = resolve_path(working_folder) if working_folder else self.workspace
        parsed = cmdline.parse(cmd)
        look = self._look_at_command(parsed, cwd)
        read_only = self._is_readonly(parsed, look)
        deletes = any(rx.search(low) for rx in self._delete_cmd)
        for p in [cwd, *look["paths"], *look["listed"]]:
            secret = self._secret_reason(p)
            if secret:
                return Verdict(BLOCK, f"the command touches a protected place: {secret}", title=title)
            if self._is_private(p):
                return Verdict(BLOCK, "the command touches KIRO's own database, logs, browser profile or sign-in "
                                      "files.", title=title)
            if not read_only and is_under(p, self.app_dir) and not is_under(p, self.workspace):
                return Verdict(BLOCK, "the command works in KIRO's own program folder. Only you can change KIRO; "
                                      "use read_file to look at its files.", title=title)
            if not read_only and p != cwd and deletes and self._contains_kiro(p):
                return Verdict(BLOCK, "this folder has KIRO's own files inside it.", title=title)
        if look["device"]:
            return Verdict(BLOCK, DETOUR, title=title)

        if deletes:
            return Verdict(EXPLICIT, "this command DELETES files permanently (no Recycle Bin)", title=title)
        if any(rx.search(low) for rx in self._install_cmd):
            return Verdict(EXPLICIT, "this command installs or removes software", title=title)
        if read_only:
            worst = Verdict(AUTO, "read-only command")
            for p in [cwd, *look["paths"]]:
                v = self.check_read(p)
                if _ORDER.index(v.level) > _ORDER.index(worst.level):
                    worst = v
            worst.title = title
            return worst
        if any(rx.search(low) for rx in self._download_cmd):
            return Verdict(ASK, "this command gets something from the internet or sends something to it", title=title)
        return Verdict(ASK, "runs a command on your PC", title=title, **self._command_grant(parsed, look, cwd, low))

    def _look_at_command(self, parsed, cwd: Path) -> dict:
        """Which files, folders and other places a command names."""
        out = {"paths": [], "listed": [], "unknown": False, "network": False, "device": False, "providers": set(),
               "complete": True}
        content = any(s[0].text.lower() in CONTENT_READERS for s in parsed.segments if s)
        tokens = [(i, tok) for s in parsed.segments for i, tok in enumerate(s)]
        for tok in [tok for _, tok in tokens if tok.quoted and " " in tok.text]:
            # text handed to another program, e.g. powershell -Command "...": look inside it as well
            tokens += [(1, x) for x in cmdline.parse(tok.text).tokens()]
        for i, tok in tokens:
            value = cmdline.operand(tok)
            if not value:
                continue
            text, known = cmdline.expand(value, cwd)
            if not known:
                out["unknown"] = True
                continue
            if "::" in text:
                text = text.split("::", 1)[1]
            kind = network_or_device(text)
            if kind:
                out[kind] = True
                continue
            if cmdline.is_url(text):
                continue
            provider = cmdline.provider_of(text)
            if provider:
                out["providers"].add(provider)
                continue
            path_like = cmdline.looks_like_path(text)
            if i == 0 and not path_like:
                continue                                        # the program's own name
            full = Path(text).expanduser()
            if not full.is_absolute():
                full = cwd / full
            try:
                if cmdline.has_wildcard(text):
                    root, found, complete = cmdline.glob_matches(full)
                    out["paths"].append(resolve_path(root))
                    out["complete"] &= complete
                    for m in found:
                        m = resolve_path(m)
                        out["paths" if content or m.is_dir() else "listed"].append(m)
                elif path_like or full.exists():
                    out["paths"].append(resolve_path(full))
            except (OSError, ValueError):
                out["unknown"] = True
        return out

    def _is_readonly(self, parsed, look: dict) -> bool:
        """Only true when every part of the command is understood and only looks at things."""
        if not parsed.simple or not parsed.segments or look["unknown"] or look["network"] or look["providers"] \
                or not look["complete"]:
            return False
        for seg, piped in zip(parsed.segments, parsed.piped):
            first = seg[0].text.lower()
            args = [tok.text.lower() for tok in seg[1:]]
            if seg[0].quoted:
                return False
            if first in self._native_args:
                if not args or not all(a in self._native_args[first] for a in args):
                    if args or "" not in self._native_args[first]:
                        return False
                continue
            if first not in self._readonly:
                return False
            if any(a.startswith(("-comp", "-cn", "-session", "-cimsession", "-cred")) for a in args):
                return False                                    # another computer, or a password
            if piped and first in CONTENT_READERS and any(
                    s[0].text.lower() in ("get-childitem", "gci", "dir", "ls", "get-item", "gi")
                    for s in parsed.segments):
                return False                                    # would open every file of a list
        return True

    def _command_grant(self, parsed, look: dict, cwd: Path, low: str) -> dict:
        """'Allow for this task' for a command: the same known program, in the same folder, on files in that folder."""
        none: dict = {}
        if not parsed.simple or len(parsed.segments) != 1 or look["unknown"] or look["network"] or look["device"] \
                or look["providers"] or any(rx.search(low) for rx in self._no_grant_cmd):
            return none
        seg = parsed.segments[0]
        prog = seg[0].text.lower().removesuffix(".exe")
        if seg[0].quoted or prog not in self._grant_programs or not self._in_allowed(cwd):
            return none
        files = look["paths"] + look["listed"]
        if any(not is_under(p, cwd) or self._sensitive_word(p) for p in files):
            return none
        args = [tok.text for tok in seg[1:]]
        kind = self._grant_programs[prog]
        if kind == ["script"]:
            # A script: the approval is for this exact file. If KIRO changes the script, it asks again.
            script = cwd / args[0] if args and not args[0].startswith("-") else None
            if script is None or not script.is_file():
                return none
            digest = code_digest(script)
            if not digest:
                return none
            return {"category": "command", "scope": f"{prog}|{_n(resolve_path(script))}|{digest}|{_n(cwd)}",
                    "grant_label": f"Allow '{script.name}' (unchanged) for this task"}
        sub_cmd = ""
        if kind:
            if not args or args[0].lower() not in kind:
                return none
            sub_cmd = " " + args[0].lower()
        return {"category": "command", "scope": f"{prog}{sub_cmd}|{_n(cwd)}",
                "grant_label": f"Allow '{prog}{sub_cmd}' in '{cwd.name}' for this task"}

    def check_test_code(self, args: dict) -> Verdict:
        """Runs a Python file, so it needs the same approval as 'python file.py': for exactly this file content."""
        raw = args.get("path", "")
        v = self.check_read(raw)
        p = resolve_path(raw)
        title = f"Test run: {p}"
        if v.level == BLOCK:
            return v
        if self._is_kiro_internal(p):
            return Verdict(BLOCK, "this is KIRO's own program code.", title=title)
        if p.suffix.lower() != ".py" or not p.is_file():
            return Verdict(BLOCK, "only an existing Python file (.py) can be tested", title=title)
        grant = {}
        if v.level == AUTO:
            digest = code_digest(p)
            grant = {"category": "command", "scope": f"test|{_n(p)}|{digest}",
                     "grant_label": f"Allow test runs of '{p.name}' (unchanged) for this task"} if digest else {}
        return Verdict(ASK, "runs this Python program on a copy in a temporary folder. Your files there are not "
                            "used, but the program itself can do what you can do: read its code first.",
                       title=title, **grant)

    # ----- opening files and apps -----
    def check_open(self, raw_path) -> Verdict:
        odd = self._odd_place(raw_path, "Open")
        if odd:
            return odd
        p = resolve_path(raw_path)
        v = self.check_read(p)
        if v.level == BLOCK:
            return v
        if p.name.lower() in self._names("protected_programs") or p.stem.lower() in self._names("protected_apps") or p.name.lower() in self._names("protected_apps"):
            return Verdict(BLOCK, "admin and security tools are never opened by KIRO", "", f"Run {p}")
        if p.suffix.lower() in RUNNABLE:
            return Verdict(EXPLICIT, "this opens a program or script, which runs code", "", f"Run {p}")
        return v

    def check_app(self, name: str) -> Verdict:
        raw = str(name).strip().strip('"').strip()
        low = raw.lower()
        title = f"Open app: {raw[:120]}"
        if not raw or len(raw) > 260 or re.search(r'[<>|&%^;`$*?"\r\n]', raw):
            return Verdict(BLOCK, "that is not an app name", title=title)
        if re.match(r"^https?:", low):
            return Verdict(BLOCK, "use open_url for web links", title=title)
        if "\\" in raw or "/" in raw or re.match(r"^[a-z]:", low):
            return self.check_open(raw) if os.path.isabs(raw) or network_or_device(raw) else \
                Verdict(BLOCK, "give the app's name, or use open_path with the full path", title=title)
        if ":" in raw:
            return Verdict(EXPLICIT, "this opens a Windows system page or another app's link", title=title)
        stem = low.removesuffix(".exe")
        if Path(stem).suffix in RUNNABLE:
            return Verdict(BLOCK, "that is a script or shortcut. Use open_path with its full path", title=title)
        if stem in self._names("protected_apps") or f"{stem}.exe" in self._names("protected_programs"):
            return Verdict(BLOCK, "admin and security tools are never opened by KIRO", title=title)
        if f"{stem}.exe" in self._names("terminal_programs") or stem in self._names("terminal_programs"):
            return Verdict(ASK, "this opens a command window, where typed text runs as a command", title=title)
        found = shutil.which(stem)
        if found:
            f = resolve_path(found)
            if is_under(f, self.workspace) or self._in_allowed(f):
                return Verdict(EXPLICIT, f"this runs a program from one of your own folders ({f})", title=title)
        return Verdict(AUTO, "opens an installed app", title=title)

    def stricter(self, tool: str, args: dict, info: dict, found: dict) -> str:
        """A tool found more than the question named, for example the hint 'Pay now' on the entry 'Extra'. '' = the yes from before counts:
        nothing is there that the rules would ask about and that was not there before."""
        then, now = self.check(tool, args, info), self.check(tool, args, {**info, **found})
        if now.level == AUTO or now.category:
            return ""
        order = [AUTO, ASK, EXPLICIT, BLOCK]
        higher = order.index(now.level) > order.index(then.level) or then.level == AUTO or bool(then.category)
        if found.get("exact"):                  # these words have to be the ones that the question showed: 'Delete Ben' is not 'Delete Anna'
            shown = {info.get("label"), *(info.get("names") or [])}
            higher = higher or bool(self._signs({"kind": found.get("kind"), "names": [n for n in found.get("names") or [] if n not in shown]}))
        return now.reason if higher or self._signs({**info, **found}) - self._signs(info) else ""

    def _signs(self, ctx: dict) -> set:
        """Everything about a target that makes the rules ask."""
        every, pay, act = self._judged(ctx)
        question = words.plain(str(ctx.get("context") or ctx.get("around") or ""))
        acts = words.all_found(every, pay) | words.all_found(every, act)
        if acts:                                # 'Delete' and 'Delete everything' have the same word, but not the same meaning
            acts |= words.all_found(every, words.HOW_MUCH) | set(re.findall(r"\d[\d.,]*|[$€£₹¥]", every))
        return acts | words.all_found(question, words.WARNING) | \
            {name for name, yes in (("unclear", ctx.get("unclear")), ("mixed", words.mixed(every)), ("format", words.FORMAT_DISK.search(every))) if yes}

    def _judged(self, ctx: dict) -> tuple[str, tuple, tuple]:
        """(all words of a target, the words that mean paying, the words that mean doing something for good)"""
        double = bool(ctx.get("double"))
        said = [str(x) for x in (ctx.get("label"), *(ctx.get("names") or []), ctx.get("context"), ctx.get("row") if double else "") if x]
        row = ctx.get("kind") in ("ListItem", "DataItem", "TreeItem") and not double                    # choosing 'Fax' in a list does nothing yet
        place = ctx.get("kind") in ("TabItem", "HeaderItem", "Edit", "Document") and not double
        more = () if place else words.ROW_ACT if row else words.PROGRAM_ACT
        return (words.every(said), (*self.policy.get("browser_payment_words", []), *words.PAY, *(() if row or place else words.PROGRAM_PAY)),
                (*self.policy.get("browser_ask_words", []), *words.ACT, *more))

    # ----- mouse and keyboard -----
    def check_input(self, tool: str, args: dict, ctx: dict) -> Verdict:
        """ctx comes from the tool's preview: which window would get the click or the keys."""
        text = str(args.get("text", ""))
        window, exe = str(ctx.get("window", "")), str(ctx.get("exe", "")).lower()
        what = f"{tool.replace('_', ' ')} {text[:120] if text else ''} {ctx.get('label') or args.get('name') or args.get('keys') or ''} {'(' + str(ctx['row'])[:160] + ')' if ctx.get('row') else ''}"
        title = " ".join(what.split()) + (f" in '{window[:80]}'" if window else "")
        if ctx.get("own"):
            return Verdict(BLOCK, "this is KIRO's own window. Only you can press its buttons or change its settings.",
                           title=title)
        if exe and exe in self._names("protected_programs"):
            return Verdict(BLOCK, f"{exe} is an admin, security or password program; KIRO never controls it.",
                           title=title)
        if exe in self._names("terminal_programs") or ctx.get("run_box"):
            if text:
                v = self.check_command(text)
                if v.level == BLOCK:
                    return Verdict(BLOCK, f"typing this into a command window: {v.reason}", title=title)
            return Verdict(EXPLICIT, "this is a command window: what is typed here runs as a command on your PC",
                           title=title)
        if exe in self._names("ask_every_time_programs"):
            return Verdict(EXPLICIT, "this window changes Windows settings or running programs", title=title)
        if tool == "press_keys" and re.search(r"\b(win|winleft|winright|cmd|command|super)\b",
                                              str(args.get("keys", "")).lower()):
            return Verdict(ASK, "Windows-key shortcuts can open Run, Settings or other system screens", "",
                           f"Press {args.get('keys')}")
        if ctx.get("types") or tool in ("fill_field", "type_text"):
            field = str(ctx.get("field") or ctx.get("label") or "")
            stop = self._private_field(words.plain(field), "password" if ctx.get("password") else "", "", title, field)
            if stop:
                return stop
        v = self._check_target(tool, {**ctx, "final": ctx.get("final") or bool(args.get("final"))}, title)
        if v:
            return v
        grant = {}
        if exe and ctx.get("hwnd") and exe not in self._names("no_task_grant_programs"):
            grant = {"category": "desktop_input", "scope": f"{exe}|{ctx['hwnd']}",
                     "grant_label": f"Allow mouse and keyboard in '{window[:40] or exe}' for this task"}
        return Verdict(ASK, "controls your mouse or keyboard", title=title, **grant)

    def _check_target(self, tool: str, ctx: dict, title: str) -> Verdict | None:
        """One set of rules for what gets pressed in a window, whatever way leads there: a click on an element, a click at a spot, a
        direct command, a key, or text that was recognised in a picture. None of these answers can be allowed for a whole task."""
        final = {"extra": {"final": True}}              # it may not be possible to take this back
        said = [str(x) for x in (ctx.get("label"), *(ctx.get("names") or []), ctx.get("context")) if x]
        every, pay, act = self._judged(ctx)
        shown = str(ctx.get("label") or (said[0] if said else ""))[:120]
        more_text = [n for n in map(str, ctx.get("names") or []) if words.plain(n) not in words.plain(shown)]
        pays = {n: words.found(words.every([n]), pay) for n in more_text}
        why = {n: pays[n] or words.found(words.every([n]), act) for n in more_text}
        more_text = sorted(more_text, key=lambda n: (not pays[n], not why[n]))[:3]  # the words that made the rule ask come first
        cut = {n: max(0, n.casefold().find(why[n]) - 15) if why[n] and len(n) > 60 else 0 for n in more_text}
        also = " (also written there: " + ", ".join(f"'{n[cut[n]:cut[n] + 60]}'" for n in more_text) + ")" if more_text else ""
        around = also + f" and its window says: \"{str(ctx['context'])[:200]}\"" if ctx.get("context") else also
        if words.found(every, pay):
            return Verdict(EXPLICIT, f"PAYMENT / PURCHASE: the button says '{shown}'"
                                     f"{around}. KIRO never pays without your explicit approval.",
                           title=title, **final)
        if words.found(every, act) or words.FORMAT_DISK.search(every) or \
                words.plain(shown) == "format" and ctx.get("kind") != "MenuItem" or \
                any(words.BOOK.match(words.plain(x)) for x in (shown, *map(str, ctx.get("names") or []))) and ctx.get("kind") in ("Button", "SplitButton", "Hyperlink", "Text"):
            return Verdict(ASK, f"the button says '{shown}'{around} - this may send, publish, delete, change the PC or agree to something", title=title, **final)
        question = str(ctx.get("context") or ctx.get("around") or "")
        if question and words.found(words.plain(question), words.WARNING):
            return Verdict(ASK, f"the button says '{shown}' and its window says: \"{question[:200]}\" - this may not be possible to undo", title=title, **final)
        if ctx.get("final"):
            return Verdict(ASK, f"'{shown or 'this step'}': Claude says that this cannot be undone, or that it sends, deletes or changes something for others", title=title, **final)
        if any(words.TURNED.search(x) for x in said):
            return Verdict(ASK, "the text on this button has hidden signs that turn its letters around", title=title, **final)
        if words.mixed(every):
            return Verdict(ASK, "the text on this button mixes look-alike letters of two alphabets", title=title, **final)
        if words.unreadable(words.plain(" ".join(said[:1]))):
            return Verdict(ASK, "KIRO's safety rules cannot read the writing on this button", title=title, **final)
        if tool == "scroll":
            return None
        unclear = ctx.get("unclear") or ("" if ctx.get("kind") else "KIRO does not know what this would press")
        if ctx.get("found_by") == "picture":
            unclear = unclear or "the text was only recognised in a picture, which can be wrong"
        if unclear:
            return Verdict(ASK, f"not sure what this does: {unclear}. KIRO asks every time", title=title, **final)
        return None

    @staticmethod
    def _private_field(said: str, kind: str, autocomplete: str, title: str, name: str = "") -> Verdict | None:
        """Fields that only you fill in: passwords, codes, bank data, numbers of identity papers. The same in the browser and in programs.
        'said' went through words.plain already."""
        if kind == "password":
            return Verdict(BLOCK, "Password fields are protected. Please type these yourself.", title=title)
        private = words.private(said, name, autocomplete)
        if private == "personal":
            return Verdict(BLOCK, "Numbers of personal documents are protected. Please type these yourself.", title=title)
        if private == "secret":
            return Verdict(BLOCK, "Password, OTP, PIN and card-security fields are protected. Please type these yourself.", title=title)
        if private == "bank":
            return Verdict(BLOCK, "Payment and bank details are protected. Please type these yourself.", title=title)
        return None

    # ----- looking at windows -----
    def check_look(self, tool: str, args: dict, ctx: dict) -> Verdict:
        """Reading a window or taking a picture of it. What KIRO sees goes to Claude."""
        window, exe = str(ctx.get("window", "")), str(ctx.get("exe", "")).lower()
        title = "Picture of the whole screen" if ctx.get("whole") else f"{tool.replace('_', ' ')}" + (f" '{window[:80]}'" if window else "")
        if ctx.get("own"):
            return Verdict(BLOCK, "this is KIRO's own window. It can show data that KIRO hides from Claude.", title=title)
        if exe and exe in self._names("protected_programs"):
            return Verdict(BLOCK, f"{exe} is an admin, security or password program; KIRO never looks into it.", title=title)
        if ctx.get("whole"):
            return Verdict(ASK, "a picture of the whole screen goes to Claude, with everything that is open on it", title=title)
        if ctx.get("unchecked"):
            return Verdict(ASK, "this PC cannot read text in pictures, so KIRO cannot cover private data in this picture before it goes to Claude", title=title)
        return Verdict(AUTO, "looking at one window", title=title)

    # ----- browser -----
    def check_browser_action(self, tool: str, ctx: dict) -> Verdict:
        label = (ctx.get("label") or "").lower()
        kind = (ctx.get("input_type") or "").lower()
        autocomplete = (ctx.get("autocomplete") or "").lower()
        title = f"{tool.replace('_', ' ')}: '{ctx.get('label', '')[:120]}' on {ctx.get('url', '')[:120]}"
        every = words.every((ctx.get("label"), *(ctx.get("names") or [])))
        key = str(ctx.get("key") or "").strip().lower()
        plain_key = re.sub(r"^(?:digit|numpad|key)(?=\w$)", "", key)
        if tool in ("browser_type", "browser_select") or (tool == "browser_press" and len(plain_key) == 1) or key in ("ctrl+v", "control+v", "shift+insert"):
            if tool == "browser_press" and kind == "password":
                return Verdict(BLOCK, "Password fields are protected. Please type these yourself.", title=title)
            stop = self._private_field(every, "", autocomplete, title, ctx.get("field_name", ""))
            if stop:
                return stop
        if tool == "browser_type":
            if kind == "password" or "one-time-code" in autocomplete or re.search(r"\b(otp|passcode|pin|cvv|cvc)\b", label):
                return Verdict(BLOCK, "Password, OTP, PIN and card-security fields are protected. "
                                      "Please type these yourself.", title=title)
            if re.search(r"card number|credit card|debit card|iban|account number", label):
                return Verdict(BLOCK, "Payment and bank details are protected. Please type these yourself.",
                               title=title)
            return Verdict(AUTO, "typing into a normal field")
        if tool == "browser_press":
            if key in ("enter", "return") and not ctx.get("is_search"):
                return Verdict(ASK, "pressing Enter may submit a form", "", title)
            return Verdict(AUTO, "key press")
        if words.found(every, (*self.policy.get("browser_payment_words", []), *words.PAY)):
            return Verdict(EXPLICIT, f"PAYMENT / PURCHASE: the button says '{ctx.get('label', '')}'. "
                                     "KIRO never pays without your explicit approval.", title=title)
        if ctx.get("is_submit"):
            return Verdict(ASK, "this submits a form", "", title)
        if words.found(every, (*self.policy.get("browser_ask_words", []), *words.ACT)):
            return Verdict(ASK, f"the button says '{ctx.get('label', '')}' - this may send, publish, "
                                "delete or agree to something", "", title)
        if words.mixed(every) or words.TURNED.search(" ".join(str(x) for x in (ctx.get("label"), *(ctx.get("names") or [])))):
            return Verdict(ASK, "the text on this button mixes look-alike letters of two alphabets, or has signs that turn it around", "", title)
        if words.unreadable(every) and not ctx.get("is_link"):
            return Verdict(ASK, "KIRO's safety rules cannot read the writing on this button", "", title)
        return Verdict(AUTO, "ordinary click")

    # ----- copy and move -----
    def _check_transfer(self, tool: str, args: dict) -> Verdict:
        source, destination = args.get("source", ""), args.get("destination", "")
        title = f"{'Copy' if tool == 'copy_file' else 'Move'} {source} -> {destination}"
        for raw in (source, destination):
            odd = self._odd_place(raw, "Use")
            if odd:
                odd.title = title
                return odd
        src_p = resolve_path(source)
        dest = resolve_path(destination)
        if dest.is_dir():
            dest = dest / src_p.name
        src = self.check_read(source) if tool == "copy_file" else self.check_write(source, "move")
        if src.level == BLOCK:
            return src
        dst = self.check_write(dest, "write")
        if dst.level == BLOCK:
            return dst
        if tool == "move_file":
            if is_under(src_p, self.workspace) and is_under(dest, self.workspace):
                return Verdict(AUTO, "inside KIRO's workspace")
            grant = {}
            if self._in_allowed(src_p) and self._in_allowed(dest):
                try:                                    # e.g. sorting Downloads: allow moves within Downloads
                    common = Path(os.path.commonpath([str(src_p.parent), str(dest.parent)]))
                except ValueError:
                    common = None
                if common and self._in_allowed(common):
                    grant = self._folder_grant("modify_files", common)
            return Verdict(ASK, "moves or renames a file (undo is available)", title=title, **grant)
        worst = max((src, dst), key=lambda v: _ORDER.index(v.level))
        if worst.level == AUTO:
            return worst
        if src.level == dst.level == ASK:               # two different questions: no shortcut for both
            return Verdict(ASK, f"{src.reason}; {dst.reason}", title=title)
        return Verdict(worst.level, worst.reason, worst.category, title, scope=worst.scope,
                       grant_label=worst.grant_label)

    # ----- main entry -----
    def check(self, tool: str, args: dict, ctx: dict | None = None) -> Verdict:
        ctx = ctx or {}
        v = self._check(tool, args, ctx)
        if not v.title:
            v.title = tool.replace("_", " ")
        return self._maybe_granted(v)

    def _check(self, tool: str, args: dict, ctx: dict) -> Verdict:
        if tool in ("read_file", "list_folder", "search_files", "file_info", "preview_file"):
            return self.check_read(args.get("path", ""))
        if tool == "write_file":
            return self.check_write(args.get("path", ""), "write")
        if tool == "make_folder":
            return self.check_write(args.get("path", ""), "mkdir")
        if tool in ("copy_file", "move_file"):
            return self._check_transfer(tool, args)
        if tool == "delete_file":
            w = self.check_write(args.get("path", ""), "delete")
            if w.level == BLOCK:
                return w
            return Verdict(ASK, "moves the item to the Recycle Bin (you can restore it)", "",
                           f"Delete (to Recycle Bin) {args.get('path')}")
        if tool == "run_command":
            return self.check_command(args.get("command", ""), args.get("working_folder", ""))
        if tool == "test_code":
            return self.check_test_code(args)
        if tool == "open_path":
            return self.check_open(args.get("path", ""))
        if tool == "open_app":
            return self.check_app(args.get("name", ""))
        if tool == "open_url":
            url = str(args.get("url", "")).strip().lower()
            if not url.startswith(("http://", "https://")):
                return Verdict(BLOCK, "only http and https links can be opened")
            return Verdict(AUTO, "opens a web page")
        if tool in ("take_screenshot", "read_window"):
            return self.check_look(tool, args, ctx)
        if tool in ("list_windows", "focus_window", "search_memory", "set_plan", "wait", "browser_open", "browser_read", "browser_screenshot",
                    "browser_back", "browser_close", "browser_scroll"):
            if tool == "browser_open":
                url = str(args.get("url", "")).strip().lower()
                if not url.startswith(("http://", "https://")):
                    return Verdict(BLOCK, "only http and https links can be opened")
            return Verdict(AUTO, "safe action")
        if tool in ("click_element", "type_text", "press_keys", "mouse_click", "scroll", "choose", "fill_field", "set_box"):
            return self.check_input(tool, args, ctx)
        if tool in ("browser_click", "browser_type", "browser_press", "browser_select"):
            return self.check_browser_action(tool, ctx)
        if tool == "learn_from_correction":
            marks = f" This also marks task #{ctx['wrong_task']} as wrong." if ctx.get("wrong_task") else ""
            return Verdict(EXPLICIT, "KIRO wants to save a lesson. Check it, edit it if needed, then save." + marks,
                           "", "Save a lesson")
        if tool == "remember_preference":
            return Verdict(EXPLICIT, "KIRO wants to remember a preference.", "", "Save a preference")
        if tool == "save_skill":
            return Verdict(EXPLICIT, "KIRO wants to save a reusable skill.", "", "Save a skill")
        return Verdict(BLOCK, f"unknown tool '{tool}'")
