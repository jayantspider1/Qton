"""The gaps found on 11 December 2026 (docs/PLAN_V1.1_V1.2.md, problems A-D) must stay closed.
Nothing is executed here: these tests only ask the permission engine for its answer."""
from pathlib import Path

import pytest

from kiro import paths
from kiro.security.permissions import ASK, AUTO, BLOCK, EXPLICIT, PermissionEngine

HOME = Path.home()
NOTEPAD = {"hwnd": 11, "window": "note - Notepad", "exe": "notepad.exe", "kind": "Document"}      # kind: what has the keyboard (since 2.1)
POWERSHELL = {"hwnd": 22, "window": "Windows PowerShell", "exe": "windowsterminal.exe"}


@pytest.fixture()
def e(settings, policy, tmp_root):
    return PermissionEngine(settings, policy)


def cmd(e, command, folder=""):
    return e.check("run_command", {"command": command, **({"working_folder": folder} if folder else {})})


# ---------- A: opening apps ----------
def test_open_app_is_for_app_names_only(e):
    script = str(paths.WORKSPACE / "helper.bat")
    assert e.check("write_file", {"path": script, "content": "echo hi"}).level == AUTO
    assert e.check("open_app", {"name": script}).level == EXPLICIT
    assert e.check("open_path", {"path": script}).level == EXPLICIT
    for name in ("helper.bat", "..\\x.exe", "a & b", "calc\npowershell", "https://example.com", ""):
        assert e.check("open_app", {"name": name}).level == BLOCK, name
    for name in ("notepad", "calc", "mspaint", "msedge"):
        assert e.check("open_app", {"name": name}).level == AUTO, name
    assert e.check("open_app", {"name": "ms-settings:privacy"}).level == EXPLICIT
    assert e.check("open_app", {"name": "regedit"}).level == BLOCK


@pytest.mark.parametrize("name", ["powershell", "PowerShell.exe", "cmd", "wt", "bash", "python"])
def test_command_windows_always_ask(e, name):
    v = e.check("open_app", {"name": name})
    assert v.level == ASK and not v.category


# ---------- B: files named inside commands follow the file rules ----------
def test_kiro_private_folder_is_closed_to_commands(e):
    real = "$env:LOCALAPPDATA\\KIRO_Pro"
    for c in (f"Get-Content {real}\\data\\kiro.db", f"Get-ChildItem -Force {real}\\claude_config\\.cred*",
              f"Get-ChildItem -Force {real}\\claude_conf*\\*", "Get-ChildItem %LOCALAPPDATA%\\KIRO_Pro\\browser_profile",
              f"Get-Content {paths.DATA_DIR}\\kiro.db", f"Get-Content {paths.CLAUDE_CONFIG_DIR}\\*"):
        assert cmd(e, c).level == BLOCK, c
    assert cmd(e, "Get-Content kiro.db", str(paths.DATA_DIR)).level == BLOCK


def test_command_reads_follow_the_file_tool(e, tmp_root):
    outside = tmp_root / "outside" / "notes.txt"
    outside.parent.mkdir(exist_ok=True)
    outside.write_text("x", encoding="utf-8")
    assert e.check("read_file", {"path": str(outside)}).level == ASK
    assert cmd(e, f"Get-Content {outside}").level == ASK
    assert cmd(e, f"Get-Content '{outside}'").level == ASK
    assert cmd(e, "Get-Content notes.txt", str(outside.parent)).level == ASK
    assert cmd(e, "Get-Content ..\\outside\\notes.txt", str(paths.WORKSPACE)).level == ASK
    assert cmd(e, f"Get-Content {HOME}\\Documents\\my_passwords.txt").level == ASK
    (paths.WORKSPACE / "my_password.txt").write_text("x", encoding="utf-8")
    assert cmd(e, "Get-Content *.txt").level == ASK            # the wildcard would open it
    (paths.WORKSPACE / "my_password.txt").unlink()
    assert cmd(e, "Get-Content \\\\otherpc\\share\\a.txt").level == ASK
    assert cmd(e, "Get-Content \\\\?\\C:\\Windows\\win.ini").level == BLOCK


@pytest.mark.parametrize("c", [
    "Get-Date", "Get-ChildItem", "Get-Process | Sort-Object CPU | Select-Object -First 5", "ipconfig /all", "whoami",
    "Get-ChildItem | Where-Object { $_.Length -gt 1MB }", "python --version",
    "Get-Process | Where-Object { $_.Name -like '*edge*' -and $_.CPU -gt 5 }"])
def test_plain_looking_stays_automatic(e, c):
    assert cmd(e, c).level == AUTO


@pytest.mark.parametrize("c", [
    "Get-Date\npython evil.py", "git log --output=a.txt", "Get-ChildItem env:", "ipconfig /release",
    "Get-ChildItem $x", "Get-ChildItem (python x.py)", "Get-ChildItem | Where-Object { $_.CopyTo('a') }",
    "Get-ChildItem | Where-Object { python x.py }", "Get-Date & python x.py", "& python x.py", "python calc.py",
    "Get-ChildItem > out.txt", "Invoke-WebRequest https://example.com/a.exe -OutFile a.exe",
    "Get-Process -ComputerName other", "Get-ChildItem | Get-Content"])
def test_everything_not_understood_asks(e, c):
    assert cmd(e, c).level == ASK


@pytest.mark.parametrize("c", [
    "[IO.File]::Delete('C:\\Temp\\a.txt')", "Get-Item a.txt | ForEach-Object { $_.Delete() }",
    "python -c \"import os; os.remove('a')\"", "robocopy a b /MIR", "git clean -fd", "Remove-Item a.txt"])
def test_hidden_deletes_need_the_strong_question(e, c):
    assert cmd(e, c).level == EXPLICIT


@pytest.mark.parametrize("path", ["credentials.json", "credentials.json.", "credentials.json::$DATA", ".env::$DATA"])
def test_secret_names_in_disguise(e, path):
    assert e.check("read_file", {"path": str(HOME / "Documents" / path)}).level == BLOCK


def test_encoded_and_oversized_commands(e):
    assert cmd(e, "powershell -e SQBFAFgA x").level == BLOCK
    assert cmd(e, "powershell.exe -NoProfile -ec SQBFAFgA x").level == BLOCK
    assert cmd(e, "Get-Content a.txt -Encoding utf8 | Measure-Object").level == AUTO
    assert cmd(e, "echo " + "a" * 5000).level == BLOCK


# ---------- KIRO's own code ----------
def test_kiro_code_cannot_be_changed_by_commands(e):
    app = paths.APP_DIR
    for c, folder in (("Set-Content kiro\\core\\prompts.py x", str(app)), ("python x.py", str(app / "kiro")),
                      (f"Set-Content {app}\\kiro\\core\\prompts.py x", ""),
                      (f"Copy-Item a.py '{app}\\main.py'", ""),
                      (f"Remove-Item {app} -Recurse", ""), (f"Remove-Item {app.parent} -Recurse", "")):
        assert cmd(e, c, folder).level == BLOCK, c
    assert e.check("delete_file", {"path": str(app.parent)}).level == BLOCK
    assert e.check("move_file", {"source": str(app.parent), "destination": "C:/x"}).level == BLOCK
    assert e.check("browser_open", {"url": app.joinpath("main.py").as_uri()}).level == BLOCK


# ---------- C: one approval is for one thing ----------
def test_command_approval_covers_one_script_in_one_folder(e):
    ws = paths.WORKSPACE
    (ws / "calc.py").write_text("print(1)", encoding="utf-8")
    v = cmd(e, "python calc.py")
    assert v.level == ASK and v.category == "command" and "calc.py" in v.grant_label
    e.grant(v.category, v.scope)
    assert cmd(e, "python calc.py").level == AUTO
    for c, level in (("python other.py", ASK), ("python -c \"print(1)\"", ASK), ("git status", ASK),
                     ("Invoke-WebRequest https://example.com/a.exe -OutFile a.exe", ASK),
                     ("Set-Content x.txt 1", ASK), ("Remove-Item a.txt", EXPLICIT)):
        assert cmd(e, c).level == level, c
    (ws / "calc.py").write_text("print(2)", encoding="utf-8")       # KIRO changed the script: ask again
    assert cmd(e, "python calc.py").level == ASK
    (ws / "calc.py").unlink()


def test_read_approval_covers_one_folder(e, tmp_root):
    a, b = tmp_root / "folder_a", tmp_root / "folder_b"
    v = e.check("read_file", {"path": str(a / "x.txt")})
    e.grant(v.category, v.scope)
    assert e.check("read_file", {"path": str(a / "sub" / "y.txt")}).level == AUTO
    assert e.check("read_file", {"path": str(b / "x.txt")}).level == ASK
    assert e.check("read_file", {"path": str(a / "my password.txt")}).level == ASK
    assert e.check("read_file", {"path": str(a / "server.pem")}).level == BLOCK
    assert not e.check("read_file", {"path": "C:/x.txt"}).category        # never a whole drive
    assert not e.check("list_folder", {"path": str(HOME.parent)}).category


# ---------- D: mouse and keyboard ----------
def test_desktop_approval_covers_one_window(e):
    v = e.check("type_text", {"text": "hi"}, NOTEPAD)
    assert v.level == ASK and "Notepad" in v.grant_label
    e.grant(v.category, v.scope)
    assert e.check("type_text", {"text": "more"}, NOTEPAD).level == AUTO
    assert e.check("type_text", {"text": "more"}, {**NOTEPAD, "hwnd": 12}).level == ASK
    assert e.check("type_text", {"text": "dir"}, POWERSHELL).level == EXPLICIT
    assert e.check("press_keys", {"keys": "win+r"}, {}).level == ASK
    assert e.check("click_element", {"index": 1}, {**NOTEPAD, "label": "Pay now"}).level == EXPLICIT
    assert e.check("click_element", {"index": 1}, {**NOTEPAD, "label": "Send"}).level == ASK
    e.reset_grants()
    assert e.check("type_text", {"text": "more"}, NOTEPAD).level == ASK


def test_protected_windows(e):
    own = {"hwnd": 5, "window": "KIRO Pro", "exe": "pythonw.exe", "own": True}
    assert e.check("mouse_click", {"x": 1, "y": 1}, own).level == BLOCK
    assert e.check("type_text", {"text": "x"}, {"hwnd": 1, "exe": "regedit.exe"}).level == BLOCK
    assert e.check("type_text", {"text": "x"}, {"hwnd": 1, "exe": "systemsettings.exe"}).level == EXPLICIT
    assert e.check("type_text", {"text": "Set-ExecutionPolicy Bypass"}, POWERSHELL).level == BLOCK
    run_box = {"hwnd": 1, "exe": "explorer.exe", "window": "Run", "run_box": True}
    assert e.check("type_text", {"text": "calc"}, run_box).level == EXPLICIT
    edge = e.check("type_text", {"text": "x"}, {"hwnd": 1, "exe": "msedge.exe", "window": "Mail"})
    assert edge.level == ASK and not edge.category                       # one browser window = many websites
