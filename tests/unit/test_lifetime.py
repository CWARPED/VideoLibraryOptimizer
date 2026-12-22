"""Child-lifetime binding: Windows Job Object, Linux PR_SET_PDEATHSIG."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from vlo.oscompat.lifetime import bind_process_lifetime, spawn_kwargs

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects only")
linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="prctl is Linux-only")


@windows_only
def test_closing_job_handle_kills_child():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        handle = bind_process_lifetime(proc.pid)
        assert handle is not None  # job object created and process assigned
        handle.close()  # releasing the job -> child is killed
        # Child should die promptly.
        for _ in range(50):
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        assert proc.poll() is not None  # process terminated by the job object
    finally:
        if proc.poll() is None:
            proc.kill()


_PARENT = """
import subprocess, sys, time
from vlo.oscompat.lifetime import spawn_kwargs
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **spawn_kwargs())
print(child.pid, flush=True)
time.sleep(60)
"""


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


@linux_only
def test_child_dies_with_its_parent():
    parent = subprocess.Popen([sys.executable, "-c", _PARENT], stdout=subprocess.PIPE, text=True)
    child_pid = int(parent.stdout.readline())
    try:
        assert _alive(child_pid)
        parent.kill()  # simulates a crash of the app
        parent.wait()
        for _ in range(50):
            if not _alive(child_pid):
                break
            time.sleep(0.1)
        assert not _alive(child_pid)  # no orphan ffmpeg left behind
    finally:
        if _alive(child_pid):
            os.kill(child_pid, 9)


@linux_only
def test_spawn_kwargs_installs_hook_on_linux():
    assert callable(spawn_kwargs().get("preexec_fn"))
