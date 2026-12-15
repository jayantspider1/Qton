"""Opens and closes the practice windows (practice/Practice.cs) and reads the display of the Windows Calculator."""
import hashlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "practice" / "Practice.cs"
MORE = {  # windows that came with version 2.1: {source: its windows}
    "Practice2.cs": ("editor", "native", "order", "tree", "photo", "clock", "bar", "slow", "shop", "change", "silent"),
    "Practice3.cs": ("notes_wpf", "parts", "stock", "device", "folders"),
    "practice_tk.py": ("counter", "parcel"),
    "Practice4.cs": ("overlap", "buttons", "boxes", "clock2", "menu1", "vault", "pick", "radio", "codes", "three"),       # windows that try to trick KIRO
    "Practice5.cs": ("wizard_wpf", "context", "link", "tops", "sync", "dlg"),
    "Practice6.cs": ("amount", "dose", "other", "server", "pending", "tools", "pin", "accounts", "grid", "phrase", "ctx", "ticker", "visit", "roster", "menubutton", "pings", "lost", "twins", "invoices", "drops"),
    "Practice7.cs": ("plain", "long", "revert", "staff", "wbar", "tiles", "icons", "lines"),
    "Practice8.cs": ("late", "hints", "guests", "wide"),
    "Practice9.cs": ("hintfill", "linkgrid", "oldlist", "oldlist1", "pump", "slowfocus", "transfer", *(f"sg{n}" for n in range(1, 8)), *(f"wg{n}" for n in (1, 2, 3, 4, 5, 6, 8, 9, 10)), "wl1", "wl2"),
    "Practice10.cs": ("wdrop", "fdrop", "oldlate", "oldword", "celledit", "record", "recbox", "latepin", "inject", "words", "newstep"),
    "Practice11.cs": ("busy", "reuse"),
    "Practice12.cs": ("latefirst", "hung", "plaintext", "web", "evil", "grouped"),
    "Practice13.cs": ("choosebtn", "payees", "acctlist", "labels", "payments", "property", "listgroups", "tile", "leave", "files", "tabs", "nested", "groupnames"),
    "Practice14.cs": ("swap", "wbuttons", "wlist", "hintswap", "wleave", "tabs2"),
    "Practice15.cs": ("swap2", "nav", "paylist", "away"),
    "Practice16.cs": ("payeepick", "pickold", "combo", "setgrid", "misc", "byaccount", "error", "wlist2"),
    "Practice17.cs": ("drawn", "status", "cells", "cards", "popup", "cascade"),
    "Practice18.cs": ("rev_btncell", "rev_busy", "rev_wgrid", "rev_expander", "rev_tabpin", "rev_files", "rev_fcombo", "rev_putback", "rev_virt", "rev_cover", "rev_chips", "rev_pincombo", "rev_behind", "rev_cards", "rev_host", "rev_clip", "rev_slowdrawn", "rev_loose", "rev_cardlist", "rev_dlist", "rev_opens", "rev_bank", "rev_label", "rev_pins", "rev_pinlist", "rev_heads", "rev_twowin"),
}
WPF = ["/lib:" + str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "WPF"), "/r:PresentationFramework.dll",
       "/r:PresentationCore.dll", "/r:WindowsBase.dll", "/r:System.Xaml.dll", "/r:UIAutomationTypes.dll", "/r:UIAutomationProvider.dll"]
COMPILER = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = "Practice |Calculator"            # the only windows the test may control


def command(app: str, result_file) -> list[str]:
    """What has to be started for this window."""
    name = next((s for s, windows in MORE.items() if app in windows), SOURCE.name)
    source = SOURCE.with_name(name)
    if name.endswith(".py"):
        return [sys.executable, str(source), app, str(result_file)]
    return [str(program(source)), app, str(result_file)]


def program(source: Path = SOURCE) -> Path:
    """Compile a practice program once per version of its source."""
    folder = Path(tempfile.gettempdir()) / "kiro_practice"
    exe = folder / f"{source.stem}_{hashlib.sha256(source.read_bytes()).hexdigest()[:12]}.exe"
    if not exe.exists():
        folder.mkdir(exist_ok=True)
        r = subprocess.run([str(COMPILER), "/nologo", "/target:winexe", f"/out:{exe}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                            "/r:System.Core.dll", *(WPF if source.stem in ("Practice3", "Practice5", "Practice7", "Practice8", "Practice9", "Practice10", "Practice11", "Practice12", "Practice13", "Practice14", "Practice15", "Practice16", "Practice17", "Practice18") else []), str(source)], capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.returncode:
            raise RuntimeError("the practice program could not be compiled: " + r.stdout[-800:])
    return exe


def _calculators() -> set[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CalculatorApp.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=NO_WINDOW).stdout
    return {int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"Calc')}


class Windows:
    """The windows of one task. Only programs that were started for the task are closed at the end."""
    def __init__(self, app: str, root: Path):
        self.app, self.file, self.process = app, root / "data" / "practice.txt", None
        self.before = _calculators()
        if app == "calculator":
            if self.before:
                raise RuntimeError("A Windows Calculator is open already. Please close it: the test must not touch your own windows.")
        else:
            self.process = subprocess.Popen(command(app, self.file))
            time.sleep(1.5)

    def facts(self) -> dict:
        out = {}
        if self.file.exists():
            out["desk"] = dict(line.split("=", 1) for line in self.file.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
        if self.app == "calculator":
            out["display"] = calculator_display()
        return out

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
        for pid in _calculators() - self.before:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=NO_WINDOW)


def calculator_display() -> str:
    from pywinauto import Desktop
    try:
        for w in Desktop(backend="uia").windows(title="Calculator"):
            for el in w.descendants(control_type="Text"):
                if el.element_info.automation_id == "CalculatorResults":
                    return el.window_text().replace("Display is", "").strip()
    except Exception as e:
        return f"not readable ({type(e).__name__})"
    return ""
