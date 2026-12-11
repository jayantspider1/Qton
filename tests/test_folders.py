"""KIRO must use the user's REAL Desktop / Documents folders (as Windows reports them), not guess OneDrive ones."""
import os
import winreg
from pathlib import Path

from kiro import paths
from kiro.core import prompts


def _registry_folder(value: str) -> Path:
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        raw, _ = winreg.QueryValueEx(k, value)
    return Path(os.path.expandvars(raw))


def _same(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def test_user_folders_match_windows():
    assert _same(paths.user_folder("Desktop"), _registry_folder("Desktop"))
    assert _same(paths.user_folder("Documents"), _registry_folder("Personal"))
    for name in ("Desktop", "Documents", "Downloads"):
        assert paths.user_folder(name).is_dir(), name


def test_fallback_when_windows_cannot_answer(monkeypatch):
    def broken(_guid):
        raise OSError("no answer")
    monkeypatch.setattr(paths, "_shell_folder", broken)
    assert paths.user_folder("Desktop") == Path.home() / "Desktop"


def test_system_prompt_names_the_real_folders():
    text = prompts.system_prompt()
    desktop = paths.user_folder("Desktop")
    assert f"Desktop (the one the user sees on screen): {desktop}" in text
    assert f"Documents: {paths.user_folder('Documents')}" in text
    assert "(OneDrive desktop)" not in text
    od = Path.home() / "OneDrive" / "Desktop"
    if od.is_dir() and not _same(od, desktop):
        assert f"Careful: {od}" in text          # the look-alike folder is named as a different folder


def test_no_warning_when_desktop_is_in_onedrive(monkeypatch):
    od = Path.home() / "OneDrive" / "Desktop"
    monkeypatch.setattr(paths, "user_folder",
                        lambda n: od if n == "Desktop" else Path.home() / "OneDrive" / n if n == "Documents"
                        else Path.home() / n)
    text = prompts.pc_folders()
    assert f"Desktop (the one the user sees on screen): {od}" in text
    assert "Careful:" not in text
