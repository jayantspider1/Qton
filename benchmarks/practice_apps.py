"""Opens and closes the practice windows (practice/Practice.cs) and reads the display of the Windows Calculator."""
import hashlib
import os
import subprocess
import tempfile
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "practice" / "Practice.cs"
COMPILER = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = "Practice |Calculator"            # the only windows the test may control


def program() -> Path:
    """Compile the practice program once per version of its source."""
    folder = Path(tempfile.gettempdir()) / "kiro_practice"
    exe = folder / f"Practice_{hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:12]}.exe"
    if not exe.exists():
        folder.mkdir(exist_ok=True)
        r = subprocess.run([str(COMPILER), "/nologo", "/target:winexe", f"/out:{exe}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                            "/r:System.Core.dll", str(SOURCE)], capture_output=True, text=True, creationflags=NO_WINDOW)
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
            self.process = subprocess.Popen([str(program()), app, str(self.file)])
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
