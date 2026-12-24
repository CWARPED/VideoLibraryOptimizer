"""Suspend/resume a running process to pause/resume an ffmpeg encode.

ffmpeg has no native pause, but freezing its OS process stops the encode (and
frees the CPU) and resuming continues it exactly where it left off.

- Windows: the undocumented-but-stable ``NtSuspendProcess`` / ``NtResumeProcess``
  (ntdll), which suspend/resume every thread of the target process atomically.
- POSIX (Linux, macOS): ``SIGSTOP`` / ``SIGCONT``, the kernel-level equivalent.

All calls are best-effort: any failure returns ``False`` and changes nothing.
A suspended encode only survives within the same app session (the frozen
process); restarting the app loses it and the job is requeued.
"""

from __future__ import annotations

import os
import signal

from . import IS_WINDOWS

_PROCESS_SUSPEND_RESUME = 0x0800


def _call_ntdll(pid: int, fn_name: str) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll")
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        handle = kernel32.OpenProcess(_PROCESS_SUSPEND_RESUME, False, pid)
        if not handle:
            return False
        try:
            status = getattr(ntdll, fn_name)(handle)  # NTSTATUS; 0 == success
            return status == 0
        finally:
            kernel32.CloseHandle(handle)
    except Exception:  # noqa: BLE001 - best-effort: a failed pause changes nothing
        return False


def _send_signal(pid: int, sig: int) -> bool:
    try:
        os.kill(pid, sig)
    except OSError:
        return False
    return True


def suspend_process(pid: int) -> bool:
    """Freeze every thread of ``pid``. Returns True on success."""
    if IS_WINDOWS:
        return _call_ntdll(pid, "NtSuspendProcess")
    return _send_signal(pid, signal.SIGSTOP)


def resume_process(pid: int) -> bool:
    """Resume every thread of ``pid``. Returns True on success."""
    if IS_WINDOWS:
        return _call_ntdll(pid, "NtResumeProcess")
    return _send_signal(pid, signal.SIGCONT)
