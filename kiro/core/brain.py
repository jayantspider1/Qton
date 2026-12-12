"""KIRO's brain: Claude through the official Claude Agent SDK, signed in with the user's own
Claude subscription (Pro/Max). No API key and no API credits are used.

How it fits together
- The SDK runs the Claude Code program that ships inside the `claude-agent-sdk` package.
  It gets its OWN settings folder (paths.CLAUDE_CONFIG_DIR), so KIRO's sign-in is separate
  from any other Claude Code on this PC. KIRO never reads or stores the sign-in itself:
  the user signs in in a window running that program (`claude auth login --claudeai`).
- Claude Code's own tools (shell, file editing, ...) are switched off. Claude can only use
  KIRO's tools (served in-process as the "kiro" tool server) plus WebSearch/WebFetch.
  Every KIRO tool call still goes through KIRO's permission engine, approvals and audit log.
- The SDK is async; KIRO's tools must run on KIRO's single worker thread (Playwright and
  UI Automation need a stable thread). So the SDK runs on its own event-loop thread and
  each tool call is handed back to the worker thread through a queue.
- Each chat is one saved Claude conversation (session id). use_session() reopens an old one;
  if it is gone, run() starts a fresh conversation and gives Claude the chat's recap.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

from .. import paths

# Environment variables that would make Claude Code bill an API account instead of the
# user's subscription. KIRO removes them from its own process at start.
_API_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "CLAUDE_CODE_OAUTH_TOKEN",
            "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")

EFFORTS = ["low", "medium", "high", "xhigh", "max"]
MODELS = [
    {"id": "claude-opus-5-5", "name": "Claude Opus 5.5", "efforts": EFFORTS,
     "note": "recommended: strong, uses more of your plan's limit"},
    {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5", "efforts": EFFORTS,
     "note": "fast, uses less of your plan's limit"},
    {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5", "efforts": EFFORTS,
     "note": "fastest, uses the least, for simple tasks"},
    {"id": "claude-fable-5-2", "name": "Claude Fable 5.2", "efforts": EFFORTS,
     "note": "most capable, uses the most (only if your plan includes it)"},
]
WEB_TOOLS = ["WebSearch", "WebFetch"]
SERVER = "kiro"
PREFIX = f"mcp__{SERVER}__"
# Claude Code deletes saved conversations after 30 days by default; KIRO's chats should stay continuable.
KEEP_SESSIONS = '{"cleanupPeriodDays": 3650}'
LOST_SESSION = "no conversation found"
STOP_GRACE = 8          # seconds Claude gets to react to Stop before KIRO closes the connection


class BrainError(Exception):
    """A problem the user should see in plain words."""


class _HiddenStart:
    """`anyio` as the SDK sees it, but programs start without a window.

    The SDK starts claude.exe without saying "no window". KIRO itself has no console, so Windows opened a black
    terminal window for every chat and every check, and closing it by hand ended the work (exit code 129)."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def open_process(self, *args, **kw):
        kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return self._real.open_process(*args, **kw)


def hide_claude_window():
    from claude_agent_sdk._internal.transport import subprocess_cli
    if not isinstance(subprocess_cli.anyio, _HiddenStart):
        subprocess_cli.anyio = _HiddenStart(subprocess_cli.anyio)


def broke_off(e: Exception) -> bool:
    """The Claude program ended in the middle. Not meant: Claude itself reported an error, such as a used-up limit."""
    from claude_agent_sdk import ProcessError, ResultError
    return isinstance(e, ProcessError) and not isinstance(e, ResultError)


def cli_path() -> Path:
    import claude_agent_sdk
    return Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude.exe"


def clean_process_env():
    for k in _API_ENV:
        os.environ.pop(k, None)


def cli_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _API_ENV}
    env["CLAUDE_CONFIG_DIR"] = str(paths.CLAUDE_CONFIG_DIR)
    env["DISABLE_AUTOUPDATER"] = "1"          # the program is updated with the Python package
    env["MCP_TOOL_TIMEOUT"] = str(6 * 3600 * 1000)  # approvals can take a while
    return env


def to_mcp_content(content) -> list[dict]:
    """KIRO tool output (text, or Anthropic-style blocks) -> MCP content blocks."""
    if isinstance(content, str):
        return [{"type": "text", "text": content or "(no output)"}]
    out = []
    for b in content or []:
        if not isinstance(b, dict):
            out.append({"type": "text", "text": str(b)})
        elif b.get("type") == "text":
            out.append({"type": "text", "text": b.get("text", "")})
        elif b.get("type") == "image":
            src = b.get("source") or {}
            if src.get("type") == "base64":
                out.append({"type": "image", "data": src["data"], "mimeType": src.get("media_type", "image/png")})
    return out or [{"type": "text", "text": "(no output)"}]


def _plain_text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(str(x.get("text", "")) for x in content or [] if isinstance(x, dict) and x.get("type") == "text")


def friendly_error(kind: str | None, text: str = "") -> str:
    low = (text or "").lower()
    if kind == "authentication_failed" or "not logged in" in low or "/login" in low or "auth login" in low:
        return ("I am not signed in to Claude. Open Settings, click 'Sign in with Claude', finish the sign-in in "
                "the browser with your Claude Pro account, then send the task again.")
    if kind == "rate_limit" or re.search(r"(usage|rate) limit|hit your .{0,20}limit", low):
        when = re.search(r"resets (?:at )?([^()\n]{3,40})", text or "")           # "... · resets 9:20pm (Asia/Kolkata)"
        when = f"It resets at {when.group(1).strip()}" if when else "It resets after a few hours"
        return (f"Your Claude plan's usage limit is reached for now. {when}; "
                "try again later, or pick a lighter model (Haiku or Sonnet) at the top of the chat.")
    if kind == "billing_error" or "credit balance" in low:
        return ("Claude reported a billing problem. KIRO should be using your Claude subscription; open Settings "
                "and check that the sign-in says 'Claude subscription'.")
    if "model" in low and ("not available" in low or "not found" in low or "invalid" in low or "access" in low):
        return "The selected model is not available on your plan. Pick another model at the top of the chat."
    return f"The AI request failed: {text or kind or 'unknown error'}"


def _set_result(fut, value):
    if not fut.done():
        fut.set_result(value)


class ClaudeBrain:
    """One Claude conversation at a time; new_chat() starts a fresh one."""

    name = "Claude (subscription)"

    def __init__(self, settings):
        clean_process_env()
        self.settings = settings
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="kiro-claude", daemon=True)
        self._thread.start()
        self._loop.call_soon_threadsafe(hide_claude_window)     # before the first request on this thread
        self._client = None
        self._client_key = None
        self._session_id: str | None = None
        self._calls: queue.Queue | None = None
        self.last_stderr: list[str] = []
        self.paid_extra = False             # True when Claude reported paid "extra usage" beyond the plan
        self._used: list[dict] = []             # what Claude reported for each request, until KIRO saves it

    # ---------- helpers ----------
    def _submit(self, coro, timeout=None):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def _note_usage(self, result) -> dict:
        """ResultMessage.usage counts this one request only (model_usage is the running total of the chat)."""
        u = result.usage or {}
        usage = {"input": u.get("input_tokens", 0) or 0, "output": u.get("output_tokens", 0) or 0,
                 "cache_read": u.get("cache_read_input_tokens", 0) or 0,
                 "cache_write": u.get("cache_creation_input_tokens", 0) or 0, "requests": result.num_turns or 0}
        self._used.append({"usage": usage, "seconds": (result.duration_ms or 0) / 1000,
                           "model": self.settings.get("model", "")})
        return usage

    def take_usage(self) -> list[dict]:
        used, self._used = self._used, []
        return used

    @property
    def has_history(self) -> bool:
        return self._session_id is not None

    @property
    def session_id(self) -> str | None:
        """Id of Claude's saved conversation for the current chat (None until the first answer)."""
        return self._session_id

    def use_session(self, session_id: str | None):
        """Continue an earlier chat: the next message resumes that saved conversation."""
        self.new_chat()
        self._session_id = session_id or None

    def list_models(self, force: bool = False) -> list[dict]:
        return [dict(m) for m in MODELS]

    def _stderr(self, line: str):
        self.last_stderr = (self.last_stderr + [line])[-40:]

    def _mcp_tool(self, t):
        from claude_agent_sdk import SdkMcpTool

        async def handler(args, _name=t.name):
            calls = self._calls
            if calls is None:
                return {"content": [{"type": "text", "text": "KIRO is not running a task now."}], "is_error": True}
            fut = self._loop.create_future()
            calls.put(("tool", _name, dict(args or {}), fut))
            content, ok = await fut
            return {"content": to_mcp_content(content), "is_error": not ok}

        return SdkMcpTool(name=t.name, description=t.description, input_schema=t.schema, handler=handler)

    def build_options(self, *, system: str, tools: list, web: bool, max_turns: int, resume: str | None = None):
        from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server
        from claude_agent_sdk.types import PermissionResultAllow, PermissionResultDeny

        builtin = list(WEB_TOOLS) if web else []
        allowed = {PREFIX + t.name for t in tools} | set(builtin)

        async def gate(tool_name, tool_input, context):
            # KIRO's tools pass here; KIRO's own permission engine and approvals run inside each of them.
            if tool_name in allowed:
                return PermissionResultAllow()
            return PermissionResultDeny(message=f"{tool_name} is not available in KIRO.", interrupt=False)

        return ClaudeAgentOptions(
            system_prompt=system,
            tools=builtin,                       # Claude Code's own tools: only web search/fetch (or none)
            mcp_servers={SERVER: create_sdk_mcp_server(SERVER, "1.0.0", tools=[self._mcp_tool(t) for t in tools])},
            strict_mcp_config=True,
            setting_sources=[],                  # ignore any Claude Code settings / CLAUDE.md files
            can_use_tool=gate,
            model=self.settings.get("model", "claude-opus-5-5"),
            effort=self.settings.get("effort", "high"),
            max_turns=max_turns,
            cwd=str(paths.WORKSPACE),
            env=cli_env(),
            cli_path=str(cli_path()),
            resume=resume,
            settings=KEEP_SESSIONS,
            stderr=self._stderr,
        )

    # ---------- conversation ----------
    def new_chat(self):
        try:
            self._submit(self._close_client(), timeout=30)
        except Exception:
            pass
        self._session_id = None

    def close(self):
        self.new_chat()

    async def _close_client(self):
        c, self._client, self._client_key = self._client, None, None
        if c is not None:
            try:
                await c.disconnect()
            except Exception:
                pass

    async def _interrupt(self):
        if self._client is not None:
            try:
                await self._client.interrupt()
            except Exception:
                pass

    def run(self, prompt: str, *, system: str, tools: list, web: bool, max_turns: int,
            tool_runner, on_event, stop_event, recap: str = "") -> dict:
        """Send one user message and let Claude work until it answers. Tool calls are run by
        tool_runner(name, args) -> (content, ok) ON THE CALLING THREAD. Returns a result dict.
        recap: summary of the chat so far, used only if its saved conversation cannot be reopened."""
        calls: queue.Queue = queue.Queue()
        self._calls = calls
        fut = asyncio.run_coroutine_threadsafe(
            self._run_async(prompt, system, tools, web, max_turns, calls, recap), self._loop)
        interrupted = 0.0

        def handle(item):
            if item[0] == "tool":
                _, name, args, afut = item
                if stop_event.is_set():
                    res = ("Stopped by the user before this ran.", False)
                else:
                    try:
                        res = tool_runner(name, args)
                    except Exception as e:  # never leave Claude waiting
                        res = (f"{type(e).__name__}: {e}", False)
                self._loop.call_soon_threadsafe(_set_result, afut, res)
            elif item[0] == "event":
                on_event(item[1], item[2])

        try:
            while True:
                try:
                    handle(calls.get(timeout=0.15))
                    continue
                except queue.Empty:
                    pass
                if fut.done():
                    break
                if stop_event.is_set() and not interrupted:
                    interrupted = time.monotonic()
                    asyncio.run_coroutine_threadsafe(self._interrupt(), self._loop)
                elif interrupted and time.monotonic() - interrupted > STOP_GRACE:
                    fut.cancel()                    # no reaction: close the connection instead of waiting
                    try:
                        self._submit(self._close_client(), timeout=10)
                    except Exception:
                        pass
                    return {"stopped": True, "text": "", "usage": {}}
            while not calls.empty():
                handle(calls.get_nowait())
            return fut.result()
        finally:
            self._calls = None

    async def _run_async(self, prompt, system, tools, web, max_turns, calls, recap="") -> dict:
        self.last_stderr = []          # only this run's messages count when explaining an error
        resuming = self._session_id is not None
        if recap and not resuming:     # an older chat without a saved conversation: start with its summary
            prompt, recap = f"{recap}\n\n{prompt}", ""
        out = await self._run_once(prompt, system, tools, web, max_turns, calls)
        if out.get("lost_session") and resuming:
            # The chat's saved conversation is gone (deleted or moved): start a fresh one with a summary.
            await self._close_client()
            self._session_id = None
            calls.put(("event", "notice", {"text": "This chat's saved conversation could not be reopened, so KIRO "
                                                   "started a fresh one and gave Claude a summary of the chat."}))
            out = await self._run_once(f"{recap}\n\n{prompt}" if recap else prompt, system, tools, web, max_turns,
                                       calls)
        if out.pop("lost_session", None):
            return {"error": "Claude could not find this conversation. Please start a new chat."}
        return out

    def _is_lost_session(self, text: str) -> bool:
        return LOST_SESSION in f"{text} {' '.join(self.last_stderr[-5:])}".lower()

    async def _run_once(self, prompt, system, tools, web, max_turns, calls) -> dict:
        from claude_agent_sdk import (AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock, ThinkingBlock,
                                      ToolResultBlock, ToolUseBlock, UserMessage)
        from claude_agent_sdk.types import RateLimitEvent

        def event(kind, data):
            calls.put(("event", kind, data))

        key = (self.settings.get("model"), self.settings.get("effort"), system, tuple(t.name for t in tools), web,
               max_turns)
        try:
            if self._client is None or self._client_key != key:
                await self._close_client()
                client = ClaudeSDKClient(options=self.build_options(system=system, tools=tools, web=web,
                                                                    max_turns=max_turns, resume=self._session_id))
                await client.connect()
                self._client, self._client_key = client, key
            await self._client.query(prompt)
        except Exception as e:
            await self._close_client()
            if self._is_lost_session(str(e)):
                return {"lost_session": True}
            return {"error": self._explain_exception(e)}

        last_text, error_kind, result = "", None, None
        web_calls: dict = {}            # WebSearch/WebFetch run inside Claude Code: KIRO logs them from here

        def web_done(call_id, ok, content):
            name, args = web_calls.pop(call_id)
            event("web_tool", {"name": name, "args": args, "ok": ok, "result": _plain_text(content)[:2000]})

        try:
            async for msg in self._client.receive_response():
                if isinstance(msg, AssistantMessage):
                    if msg.error:
                        error_kind = msg.error
                    texts = []
                    for b in msg.content:
                        if isinstance(b, ThinkingBlock) and b.thinking:
                            event("thinking", {"text": b.thinking})
                        elif isinstance(b, ToolUseBlock) and not b.name.startswith(PREFIX):
                            web_calls[b.id] = (b.name, dict(b.input or {}))
                            event("tool", {"phase": "server", "name": b.name,
                                           "title": f"{b.name}: {json.dumps(b.input, ensure_ascii=False)[:200]}"})
                        elif isinstance(b, TextBlock) and b.text.strip():
                            texts.append(b.text)
                    if texts:
                        last_text = "\n".join(texts)
                elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                    for b in msg.content:
                        if isinstance(b, ToolResultBlock) and b.tool_use_id in web_calls:
                            web_done(b.tool_use_id, not b.is_error, b.content)
                elif isinstance(msg, RateLimitEvent):
                    info = msg.rate_limit_info
                    raw = getattr(info, "raw", None) or {}
                    if (raw.get("isUsingOverage") or raw.get("overageInUse")) and not self.paid_extra:
                        self.paid_extra = True          # only possible when you turned on "extra usage" at claude.ai yourself
                        event("notice", {"text": "Your plan's limit is used up and Claude now counts PAID extra usage. Press Stop if you "
                                                 "do not want that. You turn it off at claude.ai, Settings, Usage."})
                    if getattr(info, "status", "") in ("allowed_warning", "rejected"):
                        used = getattr(info, "utilization", None)
                        pct = f" ({round(used * 100)}% used)" if isinstance(used, (int, float)) else ""
                        event("notice", {"text": "Your Claude plan's usage limit is "
                                                 f"{'reached' if info.status == 'rejected' else 'nearly used up'}{pct}."})
                elif isinstance(msg, ResultMessage):
                    result = msg
        except Exception as e:
            await self._close_client()
            if self._is_lost_session(str(e)):
                return {"lost_session": True}
            return {"error": self._explain_exception(e)}
        finally:
            for call_id in list(web_calls):
                web_done(call_id, False, "(no result seen)")

        if result is None:
            await self._close_client()
            return {"error": "The connection to Claude ended without an answer. Please try again."}
        if result.is_error and self._is_lost_session(" ".join(result.errors or []) + " " + (result.result or "")):
            await self._close_client()
            return {"lost_session": True}
        self._session_id = result.session_id or self._session_id
        usage = self._note_usage(result)
        out = {"text": (result.result or last_text or "").strip(), "usage": usage,
               "stopped": (result.terminal_reason or "").startswith("aborted"),
               "max_turns": result.subtype == "error_max_turns" or result.terminal_reason == "max_turns",
               "refused": result.stop_reason == "refusal"}
        if result.is_error and not out["stopped"] and not out["max_turns"]:
            detail = "; ".join(result.errors or []) or (result.result or "")
            out["error"] = friendly_error(error_kind, detail)
        elif error_kind in ("authentication_failed", "rate_limit", "billing_error"):
            out["error"] = friendly_error(error_kind, out["text"])
        return out

    def _explain_exception(self, e: Exception) -> str:
        err = " ".join(self.last_stderr[-5:])
        text = f"{e} {err}".strip()
        if not cli_path().exists():
            return "The Claude program is missing. Run setup.ps1 again (it installs claude-agent-sdk)."
        return friendly_error(None, text)

    # ---------- one-shot JSON answers (checker, learning engine) ----------
    def structured(self, *, system: str, prompt: str, json_schema: dict, effort: str | None = None,
                   stop_event=None, timeout: float = 600) -> dict | None:
        """None when Claude gave no usable answer, or when the user pressed Stop.
        If the Claude program breaks off, the same question is asked once more."""
        end = time.monotonic() + timeout
        for last in (False, True):
            try:
                return self._structured_once(system, prompt, json_schema, effort, stop_event, end, timeout)
            except Exception as e:
                if not broke_off(e):
                    raise
                if stop_event is not None and stop_event.is_set():
                    return None
                if last:
                    raise BrainError("the Claude program broke off twice "
                                     f"(exit code {getattr(e, 'exit_code', None)})") from e

    def _structured_once(self, system, prompt, json_schema, effort, stop_event, end, timeout):
        fut = asyncio.run_coroutine_threadsafe(self._structured_async(system, prompt, json_schema, effort), self._loop)
        while True:
            try:
                return fut.result(0.2)
            except concurrent.futures.TimeoutError:
                if fut.done():
                    return fut.result()
            if stop_event is not None and stop_event.is_set():
                fut.cancel()                        # also ends the Claude program of this request
                return None
            if time.monotonic() > end:
                fut.cancel()
                raise TimeoutError(f"no answer within {int(timeout)} seconds")

    async def _structured_async(self, system, prompt, json_schema, effort):
        from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

        opts = ClaudeAgentOptions(
            system_prompt=system, tools=[], strict_mcp_config=True, setting_sources=[],
            model=self.settings.get("model", "claude-opus-5-5"),
            effort=effort or self.settings.get("check_effort", "low"),
            output_format={"type": "json_schema", "schema": json_schema},
            max_turns=4, cwd=str(paths.WORKSPACE), env=cli_env(), cli_path=str(cli_path()), settings=KEEP_SESSIONS,
            extra_args={"no-session-persistence": None},        # a check is never reopened, so it is not kept on the disk
            stderr=self._stderr)
        result = None
        async for msg in query(prompt=prompt, options=opts):
            if isinstance(msg, ResultMessage):
                result = msg
        if result is not None:
            self._note_usage(result)
        if result is None or result.is_error:
            return None
        if isinstance(result.structured_output, dict):
            return result.structured_output
        try:
            return json.loads(result.result or "")
        except (json.JSONDecodeError, TypeError):
            return None

    # ---------- sign-in ----------
    def status(self) -> dict:
        """Sign-in state of KIRO's own Claude settings folder (no request to Claude)."""
        exe = cli_path()
        if not exe.exists():
            return {"signed_in": False, "text": "The Claude program is missing. Run setup.ps1 again."}
        try:
            p = subprocess.run([str(exe), "auth", "status", "--json"], capture_output=True, text=True, timeout=30,
                               env=cli_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(p.stdout or "{}")
        except Exception as e:
            return {"signed_in": False, "text": f"Could not read the sign-in state: {type(e).__name__}: {e}"}
        method = str(data.get("authMethod") or "none")
        signed = bool(data.get("loggedIn"))
        low = method.lower()
        subscription = signed and not any(w in low for w in ("console", "api_key", "apikey", "api key", "bedrock",
                                                              "vertex", "foundry"))
        plan = data.get("subscriptionType") or data.get("subscription") or ""
        who = data.get("email") or data.get("account") or ""
        if not signed:
            text = "Not signed in. Click 'Sign in with Claude' and use your Claude Pro account."
        else:
            text = f"Signed in ({method}{', ' + str(plan) if plan else ''})" + (f" as {who}" if who else "")
            if not subscription:
                text += ("\nNote: this does not look like a Claude subscription sign-in. "
                         "Click 'Sign out', then 'Sign in with Claude' and choose your Claude account.")
        return {"signed_in": signed, "subscription": subscription, "method": method, "plan": plan,
                "text": text, "raw": {k: v for k, v in data.items() if k not in ("projectsDirectory",)}}

    def open_sign_in_window(self, logout: bool = False) -> None:
        exe = cli_path()
        if not exe.exists():
            raise BrainError("The Claude program is missing. Run setup.ps1 again.")
        paths.CLAUDE_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        action = "logout" if logout else "login --claudeai"
        title = "KIRO Pro - sign out of Claude" if logout else "KIRO Pro - sign in with Claude"
        ps = (f"$Host.UI.RawUI.WindowTitle = '{title}'; & '{exe}' auth {action}; "
              "Write-Host ''; Write-Host 'You can close this window now.'")
        subprocess.Popen(["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps], env=cli_env(),
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        self.new_chat()

    def check_connection(self) -> tuple[bool, str]:
        st = self.status()
        if not st["signed_in"]:
            return False, st["text"]
        if not st.get("subscription"):
            return False, st["text"]
        try:
            r = self._submit(self._ping(), timeout=180)
        except Exception as e:
            return False, self._explain_exception(e)
        return r

    async def _ping(self):
        from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

        opts = ClaudeAgentOptions(system_prompt="Reply with the single word OK.", tools=[], strict_mcp_config=True,
                                  setting_sources=[], model="claude-haiku-5-5", effort="low", max_turns=1,
                                  cwd=str(paths.WORKSPACE), env=cli_env(), cli_path=str(cli_path()),
                                  settings=KEEP_SESSIONS, stderr=self._stderr)
        result = None
        async for msg in query(prompt="ping", options=opts):
            if isinstance(msg, ResultMessage):
                result = msg
        if result is None:
            return False, "No answer from Claude."
        if result.is_error:
            return False, friendly_error(None, "; ".join(result.errors or []) or (result.result or ""))
        return True, "Connected: KIRO is using your Claude subscription."
