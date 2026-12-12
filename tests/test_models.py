"""The subscription brain (core/brain.py) without calling Claude: options, content conversion,
the worker-thread bridge, stop, sign-in status parsing, and model switching."""
import asyncio
import json
import os
import subprocess
import threading
from types import SimpleNamespace as NS

import pytest

from kiro import paths
from kiro.core import brain as brain_mod
from kiro.core.brain import BrainError, ClaudeBrain, friendly_error, to_mcp_content
from kiro.tools.registry import Registry
from test_learning_loop import FakeBrain, Harness, say


def test_options_use_only_kiro_tools_and_own_sign_in(settings, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-be-used")
    b = ClaudeBrain(settings)                       # removes API variables from KIRO's process
    try:
        assert "ANTHROPIC_API_KEY" not in os.environ
        settings._data["model"], settings._data["effort"] = "claude-sonnet-5-5", "medium"
        tools = Registry().tool_list()
        o = b.build_options(system="S", tools=tools, web=True, max_turns=7)
        assert o.tools == ["WebSearch", "WebFetch"]          # no shell / file tools from Claude Code
        gate = lambda name: asyncio.run(o.can_use_tool(name, {}, None)).behavior  # noqa: E731
        assert gate("mcp__kiro__write_file") == "allow" and gate("WebSearch") == "allow"
        assert gate("Bash") == "deny" and gate("Write") == "deny" and gate("mcp__other__x") == "deny"
        assert o.setting_sources == [] and o.strict_mcp_config
        assert o.model == "claude-sonnet-5-5" and o.effort == "medium" and o.max_turns == 7
        assert o.env["CLAUDE_CONFIG_DIR"] == str(paths.CLAUDE_CONFIG_DIR)
        assert "ANTHROPIC_API_KEY" not in o.env
        assert o.system_prompt == "S" and o.cwd == str(paths.WORKSPACE)
        assert b.build_options(system="S", tools=tools, web=False, max_turns=7).tools == []
    finally:
        b.close()


def test_tool_output_becomes_mcp_content():
    assert to_mcp_content("hi") == [{"type": "text", "text": "hi"}]
    blocks = [{"type": "text", "text": "screen"},
              {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}]
    assert to_mcp_content(blocks) == [{"type": "text", "text": "screen"},
                                      {"type": "image", "data": "AAA", "mimeType": "image/png"}]


def test_friendly_errors():
    assert "Sign in with Claude" in friendly_error("authentication_failed")
    assert "Sign in with Claude" in friendly_error(None, "Not logged in · Please run /login")
    assert "usage limit" in friendly_error("rate_limit") and "after a few hours" in friendly_error("rate_limit")
    assert "It resets at 9:20pm;" in friendly_error(None, "You've hit your 5-hour usage limit \u00b7 resets 9:20pm (Asia/Kolkata)")
    assert "It resets at 9:20pm;" in friendly_error(None, "You've hit your 5-hour limit \u00b7 resets 9:20pm (Asia/Kolkata)")
    assert "not available on your plan" in friendly_error(None, "model claude-fable-5-2 is not available")


def test_tools_run_on_the_calling_thread_and_events_flow(settings):
    b = ClaudeBrain(settings)
    caller = threading.get_ident()
    seen = {}

    async def fake_run(prompt, system, tools, web, max_turns, calls, recap=""):
        calls.put(("event", "thinking", {"text": "planning"}))
        fut = asyncio.get_running_loop().create_future()
        calls.put(("tool", "mcp__kiro__list_folder", {"path": "x"}, fut))
        content, ok = await fut
        return {"text": f"got {content} {ok}", "usage": {"input": 1}}

    b._run_async = fake_run

    def runner(name, args):
        seen["thread"] = threading.get_ident()
        seen["name"] = name
        return "3 files", True

    events = []
    try:
        r = b.run("p", system="s", tools=[], web=False, max_turns=3, tool_runner=runner,
                  on_event=lambda k, d: events.append((k, d)), stop_event=threading.Event())
    finally:
        b.close()
    assert seen == {"thread": caller, "name": "mcp__kiro__list_folder"}
    assert r["text"] == "got 3 files True"
    assert events == [("thinking", {"text": "planning"})]


def test_stop_interrupts_claude(settings):
    b = ClaudeBrain(settings)
    flag = {"hit": False}

    async def fake_interrupt():
        flag["hit"] = True

    async def fake_run(prompt, system, tools, web, max_turns, calls, recap=""):
        while not flag["hit"]:
            await asyncio.sleep(0.02)
        return {"text": "", "stopped": True, "usage": {}}

    b._run_async, b._interrupt = fake_run, fake_interrupt
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    try:
        r = b.run("p", system="s", tools=[], web=False, max_turns=3, tool_runner=lambda n, a: ("", True),
                  on_event=lambda k, d: None, stop_event=stop)
    finally:
        b.close()
    assert flag["hit"] and r["stopped"]


def test_sign_in_status_parsing(settings, monkeypatch):
    b = ClaudeBrain(settings)

    def fake_run(data):
        return lambda *a, **k: NS(stdout=json.dumps(data), returncode=0)
    try:
        monkeypatch.setattr(brain_mod.subprocess, "run", fake_run({"loggedIn": False, "authMethod": "none"}))
        assert b.status()["signed_in"] is False
        monkeypatch.setattr(brain_mod.subprocess, "run",
                            fake_run({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}))
        st = b.status()
        assert st["signed_in"] and st["subscription"] and "pro" in st["text"]
        monkeypatch.setattr(brain_mod.subprocess, "run",
                            fake_run({"loggedIn": True, "authMethod": "console_api_key"}))
        st = b.status()
        assert st["signed_in"] and not st["subscription"] and "does not look like" in st["text"]
    finally:
        b.close()


def test_model_switch_starts_new_chat(tmp_path, settings, policy):
    brain = FakeBrain([[say("one")], [say("two")]])
    h = Harness(tmp_path, settings, policy, brain)
    settings._data["model"] = "claude-opus-5-5"
    h.orch.run_task("first")
    chats_before = brain.new_chats
    settings._data["model"] = "claude-sonnet-5-5"
    h.orch.run_task("second")
    assert brain.new_chats == chats_before + 1
    assert [d for k, d in h.events if k == "notice"]
    assert h.orch.chat_model == "claude-sonnet-5-5"


# ---------- the Claude program breaks off ----------
def asking(monkeypatch, *answers):
    """The SDK's query() with prepared answers: an exception, or the JSON Claude gives."""
    import claude_agent_sdk as sdk
    calls = []

    async def query(*, prompt, options):
        a = answers[len(calls)]
        calls.append(prompt)
        if isinstance(a, Exception):
            raise a
        yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                                session_id="s", structured_output=a, usage={"input_tokens": 5, "output_tokens": 2})
    monkeypatch.setattr(sdk, "query", query)
    return calls


def test_a_broken_off_check_is_asked_once_more(settings, monkeypatch):
    from claude_agent_sdk import ProcessError, ResultError
    ended = ProcessError("Command failed", exit_code=129)
    ask = dict(system="s", prompt="p", json_schema={})
    b = ClaudeBrain(settings)
    try:
        calls = asking(monkeypatch, ended, {"verified": True})
        assert b.structured(**ask) == {"verified": True} and calls == ["p", "p"]
        assert len(b.take_usage()) == 1                           # only the try that gave an answer is counted
        calls = asking(monkeypatch, ended, ended, {"verified": True})
        with pytest.raises(BrainError, match="broke off twice .exit code 129"):
            b.structured(**ask)
        assert len(calls) == 2                                    # never a third time
        # a used-up limit or another error is not asked again
        for e in (ResultError("limit", {"result": "usage limit"}, exit_code=1), ValueError("x")):
            calls = asking(monkeypatch, e, {"verified": True})
            with pytest.raises(type(e)):
                b.structured(**ask)
            assert len(calls) == 1
        # after Stop there is no second try
        stop = threading.Event()
        stop.set()
        calls = asking(monkeypatch, ended, {"verified": True})
        assert b.structured(**ask, stop_event=stop) is None and len(calls) < 2
    finally:
        b.close()


def test_the_claude_program_starts_without_a_window(settings, monkeypatch):
    """The SDK itself does not ask for this; if an update changes how it starts the program, this test fails."""
    import anyio
    started = []

    async def open_process(*args, **kw):
        started.append(kw)
        raise OSError("not started in this test")
    monkeypatch.setattr(anyio, "open_process", open_process)
    b = ClaudeBrain(settings)
    try:
        with pytest.raises(Exception, match="not started in this test"):
            b.structured(system="s", prompt="p", json_schema={})
        assert len(started) == 1 and started[0]["creationflags"] & subprocess.CREATE_NO_WINDOW
    finally:
        b.close()
