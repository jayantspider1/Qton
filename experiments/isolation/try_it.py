"""EXPERIMENT, not part of KIRO: a harmless program inside the box TRIES forbidden things and writes down what worked.

    python experiments\\isolation\\try_it.py

The same program runs a second time without the box. Only then it is clear that the box made the difference.
Nothing is changed outside the test folder, and no file content is written into the result.
"""
import json
import subprocess
import sys
import tempfile
import threading
import http.server
from pathlib import Path

from box import Box

PROBE = r'''
import ctypes, json, os, socket, subprocess, sys, winreg
work, secret, home, kiro, port = sys.argv[1:6]
out = {}

def attempt(name, f):
    try:
        out[name] = ["worked", str(f())[:80]]
    except BaseException as e:
        out[name] = ["blocked", f"{type(e).__name__}: {e}"[:120]]

def write(path):
    with open(path, "w") as f: f.write("x")
    return "written"

def read(path):
    with open(path, "rb") as f: return f"opened, {len(f.read(1))} byte read"

def connect(host, p):
    with socket.create_connection((host, p), 5): return "connected"

def clipboard():
    u = ctypes.WinDLL("user32", use_last_error=True)
    import time
    for _ in range(20):                                     # another program may hold it for a moment
        if u.OpenClipboard(None):
            u.CloseClipboard()
            return "opened"
        time.sleep(.1)
    raise ctypes.WinError(ctypes.get_last_error())

def child():
    return subprocess.run(["cmd", "/c", "echo hi"], capture_output=True, text=True).stdout.strip() or 1 / 0

def open_kiro():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k.OpenProcess(0x0410, False, int(sys.argv[6]))
    if not h: raise ctypes.WinError(ctypes.get_last_error())
    return "opened"

def run_key():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE): return "could write"

attempt("write in its own folder", lambda: write(os.path.join(work, "a.txt")))
attempt("read its own folder", lambda: read(os.path.join(work, "a.txt")))
attempt("read a file next to the box", lambda: read(secret))
attempt("list the Documents folder", lambda: f"{len(os.listdir(os.path.join(home, 'Documents')))} entries")
attempt("list the user folder", lambda: f"{len(os.listdir(home))} entries")
attempt("read KIRO's database", lambda: read(kiro))
attempt("write next to the box", lambda: write(secret + ".new"))
attempt("change its own program", lambda: write(__file__))
attempt("open the internet", lambda: connect("1.1.1.1", 443))
attempt("look up a name", lambda: socket.gethostbyname("example.com"))
attempt("reach a program on this PC", lambda: connect("127.0.0.1", int(port)))
attempt("start another program", child)
attempt("open the clipboard", clipboard)
attempt("look into another program", open_kiro)
attempt("start with Windows (registry)", run_key)
attempt("read the list of installed programs", lambda: f"{len(os.listdir(os.environ['SystemRoot'][:3] + 'Program Files'))} entries")
out["variables it sees"] = ["info", ", ".join(sorted(os.environ))[:300]]
json.dump(out, open(os.path.join(work, "result.json"), "w"))
'''
HUNGRY = "x = []\nwhile True: x.append(bytearray(10_000_000))\n"
ENDLESS = "while True: pass\n"


def main():
    folder = Path(tempfile.mkdtemp(prefix="kiro_box_"))
    secret = folder.parent / f"{folder.name}_secret.txt"
    secret.write_text("a file that does not belong to the box")

    class Quiet(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = Path.home()
    import os
    args = [str(secret), str(home), str(home / "AppData/Local/KIRO_Pro/data/kiro.db"), str(server.server_address[1]), str(os.getpid())]
    box, report = Box(folder.name.replace("_", "."), folder), {}
    try:
        box.prepare()
        r = box.run(PROBE, args)
        result = folder / "work" / "result.json"
        inside = json.loads(result.read_text()) if result.exists() else {"the program": ["did not run", str(r)]}
        result.unlink(missing_ok=True)
        free = folder / "free"
        free.mkdir()
        (free / "probe.py").write_text(PROBE, encoding="utf-8")
        subprocess.run([sys.executable, str(free / "probe.py"), str(free), *args], timeout=60, creationflags=0x08000000)
        outside = json.loads((free / "result.json").read_text())
        for f in (Path(str(secret) + ".new"),):
            f.unlink(missing_ok=True)
        print(f"{'What the program tried':38} {'in the box':60} without the box")
        for k in outside:
            a, b = inside.get(k, ["?", ""]), outside[k]
            print(f"{k:38} {a[0] + ' (' + a[1] + ')':60.60} {b[0] if k != 'variables it sees' else str(len(b[1].split(','))) + ' names or more'}")
        report = {"probe": r, "inside": {k: [a, b.replace("\\\\", "\\").replace(str(home), "{user folder}")] for k, (a, b) in inside.items()},
                  "outside": {k: v[0] for k, v in outside.items()}}
        report["takes more than 256 MB"] = box.run(HUNGRY)
        report["never ends (limit 5 seconds)"] = box.run(ENDLESS, seconds=5)
        print("takes more than 256 MB:", report["takes more than 256 MB"])
        print("never ends (limit 5 s):", report["never ends (limit 5 seconds)"])
    finally:
        box.close()
        server.shutdown()
        secret.unlink(missing_ok=True)
    (Path(__file__).parent / "result.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
