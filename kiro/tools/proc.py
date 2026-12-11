"""Run a program so that it AND everything it starts can be ended together.

Windows calls this a Job Object: every program started inside it belongs to it. Stop and timeouts end the whole
job. If KIRO itself is closed or crashes while a command runs, Windows ends the job too.
"""
import ctypes
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field

READ_LIMIT = 2_000_000


@dataclass
class Result:
    code: int | None
    out: str
    err: str
    ended: str = ""                                 # "" finished by itself | "stopped" | "timeout"
    left_running: list = field(default_factory=list)  # programs it started that are still open


class Job:
    def __init__(self):
        import win32job
        self._w = win32job
        self.handle = win32job.CreateJobObject(None, "")
        self._kill_on_close(True)

    def _kill_on_close(self, on: bool):
        w = self._w
        info = w.QueryInformationJobObject(self.handle, w.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = w.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE if on else 0
        w.SetInformationJobObject(self.handle, w.JobObjectExtendedLimitInformation, info)

    def add(self, process_handle: int):
        self._w.AssignProcessToJobObject(self.handle, process_handle)

    def pids(self) -> list[int]:
        try:
            return list(self._w.QueryInformationJobObject(self.handle, self._w.JobObjectBasicProcessIdList))
        except Exception:
            return []

    def kill(self):
        self._w.TerminateJobObject(self.handle, 1)

    def release(self):
        """Leave the programs that are still open alone (e.g. an app the command was asked to start)."""
        self._kill_on_close(False)

    def close(self):
        self.handle.Close()


def _program_name(pid: int) -> str:
    from .windows import process_name
    return process_name(pid)


def _read(f) -> str:
    f.seek(0)
    data = f.read(READ_LIMIT)
    text = data.decode("utf-8", errors="replace")
    return text + "\n... [more output not read]" if f.read(1) else text


def run(args: list[str], *, cwd: str, timeout: float, stop: threading.Event | None = None,
        env: dict | None = None, typed: str = "") -> Result:
    """typed: text the program gets as if you typed it."""
    suspended, no_window = 0x4, getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # Output goes to temporary files: with pipes KIRO would wait for every program that still holds the pipe.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as into:
        into.write(typed.encode("utf-8"))
        into.seek(0)
        job = Job()
        try:
            p = subprocess.Popen(args, cwd=cwd, stdin=into if typed else subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                                 creationflags=no_window | suspended)
            try:
                job.add(int(p._handle))             # before it runs its first instruction
                ctypes.windll.ntdll.NtResumeProcess(ctypes.c_void_p(int(p._handle)))
            except Exception:
                p.kill()
                raise
            end, ended = time.monotonic() + timeout, ""
            while True:
                try:
                    p.wait(0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if stop is not None and stop.is_set():
                    ended = "stopped"
                elif time.monotonic() > end:
                    ended = "timeout"
                if ended:
                    job.kill()
                    p.wait(10)
                    break
            left = []
            if not ended:
                # conhost is only the invisible console of the command itself
                left = [(pid, name) for pid in job.pids() if pid != p.pid
                        for name in [_program_name(pid)] if name not in ("", "conhost.exe")]
                job.release()
            return Result(p.returncode, _read(out), _read(err), ended, left)
        finally:
            job.close()
