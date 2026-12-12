"""EXPERIMENT, not part of KIRO: start one program in a Windows AppContainer inside a Job Object.

What is used (all of it is part of Windows 11, no administrator needed):
  AppContainer           the program runs under its own very weak identity. It may open only what is given to that identity.
  no capabilities        not even the internet or the home network.
  no child processes     the program cannot start other programs.
  Job Object             memory, processor time, number of processes; closing the job ends everything in it.
  clean environment      no variables of your account, so no paths or keys in them.
"""
import ctypes as C
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as W
from pathlib import Path

k32, adv, userenv = C.WinDLL("kernel32", use_last_error=True), C.WinDLL("advapi32", use_last_error=True), C.WinDLL("userenv")
EXTENDED, SUSPENDED, UNICODE_ENV, NO_WINDOW, NO_CONSOLE = 0x80000, 0x4, 0x400, 0x08000000, 0x8
SECURITY_CAPABILITIES_ATTR, CHILD_PROCESS_ATTR, HANDLE_LIST_ATTR = 0x20009, 0x2000E, 0x20002


class STARTUPINFO(C.Structure):
    _fields_ = [("cb", W.DWORD), ("r1", W.LPWSTR), ("desktop", W.LPWSTR), ("title", W.LPWSTR), ("x", W.DWORD), ("y", W.DWORD), ("w", W.DWORD), ("h", W.DWORD),
                ("cx", W.DWORD), ("cy", W.DWORD), ("fill", W.DWORD), ("flags", W.DWORD), ("show", W.WORD), ("r2", W.WORD), ("r3", C.c_void_p), ("stdin", W.HANDLE),
                ("stdout", W.HANDLE), ("stderr", W.HANDLE)]


class STARTUPINFOEX(C.Structure):
    _fields_ = [("info", STARTUPINFO), ("attributes", C.c_void_p)]


class PROCESS_INFORMATION(C.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]


class SECURITY_CAPABILITIES(C.Structure):
    _fields_ = [("sid", C.c_void_p), ("capabilities", C.c_void_p), ("count", W.DWORD), ("reserved", W.DWORD)]


class BASIC(C.Structure):
    _fields_ = [("process_time", C.c_int64), ("job_time", C.c_int64), ("flags", W.DWORD), ("min_ws", C.c_size_t), ("max_ws", C.c_size_t), ("processes", W.DWORD),
                ("affinity", C.c_size_t), ("priority", W.DWORD), ("scheduling", W.DWORD)]


class LIMITS(C.Structure):
    _fields_ = [("basic", BASIC), ("io", C.c_uint64 * 6), ("process_memory", C.c_size_t), ("job_memory", C.c_size_t), ("peak1", C.c_size_t), ("peak2", C.c_size_t)]


class CPU(C.Structure):
    _fields_ = [("flags", W.DWORD), ("rate", W.DWORD)]


for lib, name, args, res in (
        (userenv, "CreateAppContainerProfile", [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.POINTER(C.c_void_p)], C.c_long),
        (userenv, "DeriveAppContainerSidFromAppContainerName", [W.LPCWSTR, C.POINTER(C.c_void_p)], C.c_long),
        (userenv, "DeleteAppContainerProfile", [W.LPCWSTR], C.c_long),
        (adv, "ConvertSidToStringSidW", [C.c_void_p, C.POINTER(W.LPWSTR)], W.BOOL),
        (k32, "CreateJobObjectW", [C.c_void_p, W.LPCWSTR], W.HANDLE), (k32, "SetInformationJobObject", [W.HANDLE, C.c_int, C.c_void_p, W.DWORD], W.BOOL),
        (k32, "AssignProcessToJobObject", [W.HANDLE, W.HANDLE], W.BOOL), (k32, "TerminateJobObject", [W.HANDLE, W.UINT], W.BOOL),
        (k32, "InitializeProcThreadAttributeList", [C.c_void_p, W.DWORD, W.DWORD, C.POINTER(C.c_size_t)], W.BOOL),
        (k32, "UpdateProcThreadAttribute", [C.c_void_p, W.DWORD, C.c_size_t, C.c_void_p, C.c_size_t, C.c_void_p, C.c_void_p], W.BOOL),
        (k32, "CreateProcessW", [W.LPCWSTR, W.LPWSTR, C.c_void_p, C.c_void_p, W.BOOL, W.DWORD, C.c_void_p, W.LPCWSTR, C.c_void_p, C.c_void_p], W.BOOL),
        (k32, "ResumeThread", [W.HANDLE], W.DWORD), (k32, "WaitForSingleObject", [W.HANDLE, W.DWORD], W.DWORD),
        (k32, "GetExitCodeProcess", [W.HANDLE, C.POINTER(W.DWORD)], W.BOOL), (k32, "CloseHandle", [W.HANDLE], W.BOOL)):
    f = getattr(lib, name)
    f.argtypes, f.restype = args, res


def need(ok, what):
    if not ok:
        raise OSError(f"{what}: {C.WinError(C.get_last_error())}")


class Box:
    def __init__(self, name: str, folder: Path, memory_mb=256, cpu_percent=50, seconds=20):
        """folder: the only place the program may use. It gets a private copy of Python in it."""
        self.name, self.folder, self.memory, self.cpu, self.seconds = name, folder.resolve(), memory_mb, cpu_percent, seconds
        self.sid = C.c_void_p()
        r = userenv.CreateAppContainerProfile(name, name, "KIRO isolation experiment", None, 0, C.byref(self.sid))
        if r & 0xFFFFFFFF == 0x800700B7:                    # it is there already
            r = userenv.DeriveAppContainerSidFromAppContainerName(name, C.byref(self.sid))
        if r:
            raise OSError(f"AppContainer: {r & 0xFFFFFFFF:08x}")
        text = W.LPWSTR()
        need(adv.ConvertSidToStringSidW(self.sid, C.byref(text)), "identity")
        self.identity = text.value

    def prepare(self):
        self.python = self.folder / "python"
        base = Path(sys.base_prefix)
        skip = shutil.ignore_patterns("test", "tests", "idlelib", "tkinter", "site-packages", "__pycache__", "ensurepip", "tcl*", "_tkinter*", "lib2to3", "turtledemo")
        shutil.copytree(base / "Lib", self.python / "Lib", ignore=skip)
        shutil.copytree(base / "DLLs", self.python / "DLLs", ignore=skip)
        for f in (*base.glob("python*.exe"), *base.glob("*.dll")):
            shutil.copy2(f, self.python)
        (self.folder / "work").mkdir()
        for place, right in ((self.python, "RX"), (self.folder / "work", "M")):         # Python: read only. work: read and write.
            subprocess.run(["icacls", str(place), "/grant", f"*{self.identity}:(OI)(CI){right}", "/T", "/Q"], check=True, capture_output=True, creationflags=NO_WINDOW)

    def run(self, script: str, args=(), seconds=None) -> dict:
        """script: text of a Python program. It is put next to the work folder, where it cannot change itself."""
        file = self.python / "task.py"
        file.write_text(script, encoding="utf-8")
        subprocess.run(["icacls", str(file), "/grant", f"*{self.identity}:RX", "/Q"], check=True, capture_output=True, creationflags=NO_WINDOW)
        work = self.folder / "work"
        caps = SECURITY_CAPABILITIES(self.sid, None, 0, 0)
        no_children = W.DWORD(1)
        size = C.c_size_t()
        k32.InitializeProcThreadAttributeList(None, 2, 0, C.byref(size))
        attributes = C.create_string_buffer(size.value)
        need(k32.InitializeProcThreadAttributeList(attributes, 2, 0, C.byref(size)), "attributes")
        need(k32.UpdateProcThreadAttribute(attributes, 0, SECURITY_CAPABILITIES_ATTR, C.byref(caps), C.sizeof(caps), None, None), "AppContainer")
        need(k32.UpdateProcThreadAttribute(attributes, 0, CHILD_PROCESS_ATTR, C.byref(no_children), C.sizeof(no_children), None, None), "no child processes")
        start = STARTUPINFOEX()
        start.info.cb, start.attributes = C.sizeof(start), C.cast(attributes, C.c_void_p)
        env = {"SystemRoot": os.environ["SystemRoot"], "PATH": str(self.python), "TEMP": str(work), "TMP": str(work), "LOCALAPPDATA": str(work), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        block = C.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in env.items()) + "\0")
        line = C.create_unicode_buffer(subprocess.list2cmdline([str(self.python / "python.exe"), "-I", str(file), str(work), *args]))
        pi = PROCESS_INFORMATION()
        need(k32.CreateProcessW(str(self.python / "python.exe"), line, None, None, False, EXTENDED | SUSPENDED | UNICODE_ENV | NO_CONSOLE, block, str(work),
                                C.byref(start), C.byref(pi)), "start")
        job = k32.CreateJobObjectW(None, None)
        limits = LIMITS()
        limits.basic.flags = 0x8 | 0x100 | 0x200 | 0x2000 | 0x400 | 0x2      # processes, process memory, job memory, end with the job, no error window, process time
        limits.basic.processes, limits.basic.process_time = 1, int((seconds or self.seconds) * 1e7)
        limits.process_memory = limits.job_memory = self.memory * 1024 * 1024
        need(k32.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)), "limits")
        need(k32.SetInformationJobObject(job, 15, C.byref(CPU(0x1 | 0x4, self.cpu * 100)), C.sizeof(CPU)), "processor limit")
        ui = W.DWORD(0xFF)                                                  # no clipboard, no handles of other windows, no settings, no desktop, no sign-out
        need(k32.SetInformationJobObject(job, 4, C.byref(ui), C.sizeof(ui)), "window limits")
        need(k32.AssignProcessToJobObject(job, pi.process), "job")
        began = time.time()
        k32.ResumeThread(pi.thread)
        timeout = k32.WaitForSingleObject(pi.process, int((seconds or self.seconds) * 1000)) != 0
        if timeout:
            k32.TerminateJobObject(job, 99)
            k32.WaitForSingleObject(pi.process, 5000)
        code = W.DWORD()
        k32.GetExitCodeProcess(pi.process, C.byref(code))
        for h in (pi.thread, pi.process, job):
            k32.CloseHandle(h)
        return {"exit": code.value, "timeout": timeout, "seconds": round(time.time() - began, 2)}

    def close(self):
        userenv.DeleteAppContainerProfile(self.name)
        shutil.rmtree(self.folder, ignore_errors=True)
