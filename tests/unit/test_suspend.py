"""Process suspend/resume behaviour (Windows: ntdll, POSIX: SIGSTOP/SIGCONT)."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from vlo.oscompat import resume_process, suspend_process

windows_only = pytest.mark.skipif(os.name != "nt", reason="NtSuspend/ResumeProcess is Windows-only")
linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="reads /proc/<pid>/stat"
)

# The venv python.exe is a launcher stub that spawns the real interpreter as a
# child; suspend it and the child keeps running. Use the base interpreter (a real
# exe with no stub) so we suspend the process actually doing the work — exactly
# like ffmpeg.exe in production.
_EXE = getattr(sys, "_base_executable", None) or sys.executable


def _cpu_ticks(pid: int) -> int:
    """Total kernel+user CPU time of ``pid`` in 100ns ticks (frozen when suspended)."""
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_INFORMATION = 0x0400
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    h = k.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    assert h, "OpenProcess failed"

    class FT(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    creation, exit_, kernel, user = FT(), FT(), FT(), FT()
    try:
        k.GetProcessTimes(h, ctypes.byref(creation), ctypes.byref(exit_),
                          ctypes.byref(kernel), ctypes.byref(user))
    finally:
        k.CloseHandle(h)
    return ((kernel.high << 32) | kernel.low) + ((user.high << 32) | user.low)


@windows_only
def test_suspend_freezes_then_resume_continues():
    proc = subprocess.Popen([_EXE, "-c", "while True: pass"])  # CPU-bound
    try:
        time.sleep(0.2)
        assert suspend_process(proc.pid)
        t1 = _cpu_ticks(proc.pid)
        time.sleep(0.3)
        t2 = _cpu_ticks(proc.pid)
        # Suspended -> burns ~no CPU (0.1s tolerance in 100ns ticks).
        assert (t2 - t1) < 1_000_000

        assert resume_process(proc.pid)
        time.sleep(0.3)
        t3 = _cpu_ticks(proc.pid)
        assert (t3 - t2) > 1_000_000  # running again -> CPU advances
    finally:
        proc.kill()


def _proc_state(pid: int) -> str:
    """Linux scheduler state letter of ``pid`` (``T`` = stopped)."""
    with open(f"/proc/{pid}/stat") as f:
        return f.read().rsplit(")", 1)[1].split()[0]


@linux_only
def test_posix_suspend_stops_then_resume_continues():
    proc = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    try:
        time.sleep(0.2)
        assert suspend_process(proc.pid)
        time.sleep(0.1)
        assert _proc_state(proc.pid) == "T"
        assert resume_process(proc.pid)
        time.sleep(0.1)
        assert _proc_state(proc.pid) in ("R", "S")
    finally:
        proc.kill()
        proc.wait()


def test_suspend_unknown_pid_returns_false():
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    assert suspend_process(dead.pid) is False
    assert resume_process(dead.pid) is False
