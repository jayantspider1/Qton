"""PowerShell commands and opening apps, files and links."""
import os
import subprocess
import webbrowser

from .. import paths
from ..security.permissions import resolve_path
from . import proc
from .base import STOPPED, Cancelled, NotSure, Tool, ToolContext, ToolError, clip, schema, untrusted

OUTPUT_LIMIT = 15000


def run_command(ctx: ToolContext, command: str, working_folder: str = "", timeout_seconds: int = 120):
    if not working_folder:
        paths.WORKSPACE.mkdir(parents=True, exist_ok=True)
    cwd = resolve_path(working_folder) if working_folder else paths.WORKSPACE
    if not cwd.is_dir():
        raise ToolError(f"Working folder not found: {cwd}")
    timeout = max(5, min(int(timeout_seconds), 600))
    wrapped = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + command
    r = proc.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", wrapped],
                 cwd=str(cwd), timeout=timeout, stop=ctx.stop)
    text = f"exit code: {r.code}\n--- output ---\n{r.out.strip()}"
    if r.err.strip():
        text += f"\n--- errors ---\n{r.err.strip()}"
    if r.left_running:
        text += "\n--- still open ---\n" + ", ".join(f"{name} (process {pid})" for pid, name in r.left_running)
    result = untrusted("command output", clip(text, OUTPUT_LIMIT))
    if r.ended == "stopped":
        raise Cancelled(f"{STOPPED} The command and everything it started were ended.\n{result}")
    if r.ended == "timeout":
        raise NotSure(f"The command did not finish within {timeout} seconds. It and everything it started were "
                      f"ended. A part of it may be done already: check that before you run it again.\n{result}")
    if r.code != 0:
        raise ToolError(result)
    return result


def open_path(ctx: ToolContext, path: str):
    p = resolve_path(path)
    if not p.exists():
        raise ToolError(f"Not found: {p}")
    os.startfile(str(p))
    return f"Opened {p} with its default program."


def open_app(ctx: ToolContext, name: str):
    """name is an app name (the permission engine refuses scripts, command lines and links here)."""
    name = name.strip().strip('"')
    try:
        os.startfile(name)
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", name], cwd=os.environ.get("SystemRoot", "C:\\Windows"),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            raise ToolError(f"Could not open '{name}': {e}")
    ctx.stop.wait(1.5)
    return f"Asked Windows to open '{name}'. Use list_windows or take_screenshot to confirm it opened."


def open_url(ctx: ToolContext, url: str):
    webbrowser.open(url)
    return f"Opened {url} in the default browser (use the browser_* tools if you need to read or click the page)."


def wait(ctx: ToolContext, seconds: int):
    s = max(1, min(int(seconds), 30))
    if ctx.stop.wait(s):
        raise Cancelled(STOPPED)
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
    Tool("open_app", "Start an installed Windows app by its name, e.g. notepad, calc, excel, winword, mspaint, explorer, "
         "msedge. Only the name, no path and no options. Use open_path for files.",
         schema({"name": {"type": "string"}}, ["name"]), open_app),
    Tool("open_url", "Open a web link in the user's default browser for them to look at.",
         schema({"url": {"type": "string"}}, ["url"]), open_url),
    Tool("wait", "Wait a few seconds (max 30), e.g. for an app or page to load.",
         schema({"seconds": {"type": "integer"}}, ["seconds"]), wait),
]
