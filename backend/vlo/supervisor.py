"""Keep the server running: restart it if it crashes or stops answering.

``python -m vlo.main --supervise`` starts this small watchdog instead of the
server itself. It runs the real server as a child process and:

* restarts it when it exits with an error (crash, killed...), with a growing
  pause between attempts (2 s -> 60 s) so a persistent problem (port already
  in use, NAS missing...) does not spin the CPU;
* polls ``/api/health`` and restarts the child if it stops answering for
  ``hang_after_s`` seconds (deadlock, frozen network mount...);
* stops for good when the child exits cleanly (code 0) or when the watchdog
  itself is asked to stop (Ctrl+C, systemd stop, Windows logoff).

The same code runs on Windows and Linux. A restart never loses work: jobs that
were running are re-queued at startup and a half-done file replacement is
rolled back (see ``JobManager.start``). ffmpeg dies with the server it belongs
to (see ``vlo.oscompat.lifetime``), so no orphan encoder is left behind.
"""

from __future__ import annotations

import logging
import signal
import subprocess
import sys
import threading
import time
import urllib.request

logger = logging.getLogger("vlo.supervisor")

_BACKOFF = (2, 5, 10, 30, 60)
_STABLE_AFTER_S = 120  # a child that ran this long resets the backoff


def _healthy(url: str, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


class Supervisor:
    def __init__(
        self,
        cmd: list[str],
        health_url: str,
        *,
        poll_s: float = 15.0,
        hang_after_s: float = 90.0,
        startup_grace_s: float = 60.0,
    ) -> None:
        self.cmd = cmd
        self.health_url = health_url
        self.poll_s = poll_s
        self.hang_after_s = hang_after_s
        self.startup_grace_s = startup_grace_s
        self._stop = threading.Event()
        self._child: subprocess.Popen | None = None
        self.restarts = 0

    def request_stop(self, *_args) -> None:
        self._stop.set()

    def run(self) -> int:
        attempt = 0
        while not self._stop.is_set():
            started = time.monotonic()
            code = self._run_child_once()
            if self._stop.is_set():
                return 0
            if code == 0:
                logger.info("server exited cleanly; supervisor stops")
                return 0
            if time.monotonic() - started > _STABLE_AFTER_S:
                attempt = 0
            delay = _BACKOFF[min(attempt, len(_BACKOFF) - 1)]
            attempt += 1
            self.restarts += 1
            logger.warning("server stopped (code %s); restart #%d in %ss", code, self.restarts, delay)
            if self._stop.wait(delay):
                return 0
        return 0

    def _run_child_once(self) -> int | None:
        self._child = subprocess.Popen(self.cmd)
        child = self._child
        started = time.monotonic()
        last_ok = started
        next_check = started + min(self.poll_s, 5.0)
        try:
            while True:
                # A crash is noticed within a second; health is polled less often.
                if self._stop.wait(min(1.0, self.poll_s)):
                    self._terminate(child)
                    return None
                code = child.poll()
                if code is not None:
                    return code
                now = time.monotonic()
                if now < next_check:
                    continue
                next_check = now + self.poll_s
                if _healthy(self.health_url):
                    last_ok = now
                elif now - started > self.startup_grace_s and now - last_ok > self.hang_after_s:
                    logger.error("server not answering for %ds: killing it", int(now - last_ok))
                    child.kill()
                    child.wait()
                    return -9
        finally:
            self._child = None

    @staticmethod
    def _terminate(child: subprocess.Popen, timeout: float = 20.0) -> None:
        if child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def supervise(host: str, port: int) -> int:
    logging.basicConfig(level=logging.INFO, format="[VLO] %(asctime)s %(message)s")
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    sup = Supervisor(
        [sys.executable, "-m", "vlo.main"],
        f"http://{probe_host}:{port}/api/health",
    )
    signal.signal(signal.SIGINT, sup.request_stop)
    signal.signal(signal.SIGTERM, sup.request_stop)
    logger.info("supervisor started (server restarted automatically if it crashes or hangs)")
    return sup.run()
