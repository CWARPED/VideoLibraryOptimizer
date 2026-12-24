"""Supervisor: restarts a crashed or hung server, stops on clean exit."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

from vlo import supervisor
from vlo.supervisor import Supervisor


def _script(tmp_path: Path, body: str) -> list[str]:
    p = tmp_path / "child.py"
    p.write_text(
        "import sys, time, pathlib\n"
        f"c = pathlib.Path({str(tmp_path / 'count')!r})\n"
        "n = int(c.read_text()) + 1 if c.exists() else 1\n"
        "c.write_text(str(n))\n" + body
    )
    return [sys.executable, str(p)]


def test_restarts_after_crash_then_stops_on_clean_exit(tmp_path, monkeypatch):
    monkeypatch.setattr(supervisor, "_BACKOFF", (0,))
    cmd = _script(tmp_path, "sys.exit(0 if n >= 3 else 3)\n")
    sup = Supervisor(cmd, "http://127.0.0.1:9/none", poll_s=0.05)
    assert sup.run() == 0
    assert (tmp_path / "count").read_text() == "3"
    assert sup.restarts == 2


def test_hung_server_is_killed_and_restarted(tmp_path, monkeypatch):
    monkeypatch.setattr(supervisor, "_BACKOFF", (0,))
    # Run 1 hangs forever (never answers health); run 2 exits cleanly.
    cmd = _script(tmp_path, "time.sleep(3600) if n == 1 else sys.exit(0)\n")
    sup = Supervisor(cmd, "http://127.0.0.1:9/none", poll_s=0.05,
                     hang_after_s=0.3, startup_grace_s=0.3)
    t0 = time.monotonic()
    assert sup.run() == 0
    assert time.monotonic() - t0 < 20
    assert (tmp_path / "count").read_text() == "2"
    assert sup.restarts == 1


def test_stop_request_terminates_child(tmp_path):
    cmd = _script(tmp_path, "time.sleep(3600)\n")
    sup = Supervisor(cmd, "http://127.0.0.1:9/none", poll_s=0.05,
                     hang_after_s=1e9, startup_grace_s=1e9)
    threading.Timer(0.5, sup.request_stop).start()
    t0 = time.monotonic()
    assert sup.run() == 0
    assert time.monotonic() - t0 < 15
    assert sup.restarts == 0
