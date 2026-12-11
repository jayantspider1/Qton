"""PowerShell commands and opening apps, files and links."""
import os
import subprocess
import time
import webbrowser

from .. import paths
from ..security.permissions import resolve_path
from .base import Tool, ToolContext, ToolError, clip, schema, untrusted

OUTPUT_LIMIT = 15000


def run_command(ctx: ToolContext, command: str, working_folder: str = "", timeout_seconds: int = 120):
    if not working_folder:
        paths.WORKSPACE.mkdir(parents=True, exist_ok=True)
    cwd = resolve_path(working_folder) if working_folder else paths.WORKSPACE
    if not cwd.is_dir():
        raise ToolError(f"Working folder not found: {cwd}")
    timeout = max(5, min(int(timeout_seconds), 600))
    wrapped = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + command
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", wrapped],
            cwd=str(cwd), capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ToolError(f"The command did not finish within {timeout} seconds and was stopped.")
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    text = f"exit code: {proc.returncode}\n--- output ---\n{out.strip()}"
    if err.strip():
        text += f"\n--- errors ---\n{err.strip()}"
    result = untrusted("command output", clip(text, OUTPUT_LIMIT))
    if proc.returncode != 0:
        raise ToolError(result)
    return result


def open_path(ctx: ToolContext, path: str):
    p = resolve_path(path)
    if not p.exists():
        raise ToolError(f"Not found: {p}")
    os.startfile(str(p))
    return f"Opened {p} with its default program."


def open_app(ctx: ToolContext, name: str):
    try:
        os.startfile(name)
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", name], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            raise ToolError(f"Could not open '{name}': {e}")
    time.sleep(1.5)
    return f"Asked Windows to open '{name}'. Use list_windows or take_screenshot to confirm it opened."


def open_url(ctx: ToolContext, url: str):
    webbrowser.open(url)
    return f"Opened {url} in the default browser (use the browser_* tools if you need to read or click the page)."


def wait(ctx: ToolContext, seconds: int):
    s = max(1, min(int(seconds), 30))
    time.sleep(s)
    return f"Waited {s} seconds."


TOOLS = [
    Tool("run_command", "Run a Windows PowerShell command and get its output. Read-only commands run at once; "
         "others need the user's approval. Admin, security-setting and system commands are always blocked. "
         "Prefer the file tools for file work.",
         schema({"command": {"type": "string"},
                 "working_folder": {"type": "string", "description": "Default: KIRO's workspace"},
                 "timeout_seconds": {"type": "integer"}}, ["command"]),
         run_command),
    Tool("open_path", "Open a file or folder with its default Windows program (e.g. a PDF in the PDF reader, "
         "a folder in Explorer).", schema({"path": {"type": "string"}}, ["path"]), open_path),
    Tool("open_app", "Start a Windows app by name, e.g. notepad, calc, excel, winword, mspaint, explorer, msedge.",
         schema({"name": {"type": "string"}}, ["name"]), open_app),
    Tool("open_url", "Open a web link in the user's default browser for them to look at.",
         schema({"url": {"type": "string"}}, ["url"]), open_url),
    Tool("wait", "Wait a few seconds (max 30), e.g. for an app or page to load.",
         schema({"seconds": {"type": "integer"}}, ["seconds"]), wait),
]
