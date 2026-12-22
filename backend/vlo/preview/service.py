"""Run the preview's ffmpeg processes (streams, subtitles, frames).

Streams are long-lived (as long as the browser plays), so they are tracked:
starting a new one beyond :data:`MAX_STREAMS` kills the oldest (a seek or a
track change in the player starts a new stream), and :meth:`stop_job` kills
those reading a job's files before the job's work dir is replaced or deleted
(Windows refuses to delete a file another process has open).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import subprocess
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ..oscompat import bind_process_lifetime, spawn_kwargs

logger = logging.getLogger("vlo.preview")

MAX_STREAMS = 3
CHUNK = 256 * 1024


class PreviewError(RuntimeError):
    pass


@dataclass
class _Stream:
    job_id: int
    proc: subprocess.Popen
    handle: object | None = None
    killed: bool = field(default=False)

    def kill(self) -> None:
        self.killed = True
        if self.proc.poll() is None:
            with contextlib.suppress(OSError):
                self.proc.kill()


class PreviewService:
    def __init__(self, ffmpeg_bin: str, ffprobe_bin: str) -> None:
        self.ffmpeg = ffmpeg_bin
        self.ffprobe = ffprobe_bin
        self._streams: list[_Stream] = []
        self._lock = threading.Lock()
        self._filters: set[str] | None = None

    # --- capabilities ---------------------------------------------------
    def has_filters(self, *names: str) -> bool:
        """Whether this ffmpeg build has every filter in ``names`` (cached)."""
        if self._filters is None:
            try:
                out = subprocess.run(
                    [self.ffmpeg, "-hide_banner", "-filters"],
                    capture_output=True, text=True, timeout=20, check=False,
                ).stdout
            except (OSError, subprocess.SubprocessError):
                out = ""
            found: set[str] = set()
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 3 and "->" in parts[2]:
                    found.add(parts[1])
            self._filters = found
        return all(n in self._filters for n in names)

    def can_tonemap(self) -> bool:
        return self.has_filters("zscale", "tonemap")

    # --- long-lived streams ----------------------------------------------
    async def stream(self, job_id: int, args: list[str]) -> AsyncIterator[bytes]:
        """Yield ffmpeg's stdout; the process dies when the client goes away.

        Spawned from the event-loop thread (which lives as long as the app), so
        the Linux parent-death signal is tied to the app, not to a pool thread.
        """
        proc = subprocess.Popen(  # noqa: ASYNC220 - deliberate, see docstring
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, **spawn_kwargs(),
        )
        st = _Stream(job_id, proc, bind_process_lifetime(proc.pid))
        with self._lock:
            self._streams.append(st)
            extra = self._streams[:-MAX_STREAMS]
        for old in extra:
            old.kill()
        # Drain stderr so a chatty ffmpeg never blocks on a full pipe.
        err_tail: list[bytes] = []
        threading.Thread(target=_drain, args=(proc.stderr, err_tail), daemon=True).start()
        loop = asyncio.get_running_loop()
        sent = 0
        try:
            while True:
                chunk = await loop.run_in_executor(None, proc.stdout.read1, CHUNK)  # type: ignore[union-attr]
                if not chunk:
                    break
                sent += len(chunk)
                yield chunk
            rc = await loop.run_in_executor(None, proc.wait)
            if rc != 0 and not st.killed:
                logger.warning("preview stream exit %s: %s", rc, b"".join(err_tail)[-500:].decode(errors="replace"))
        finally:
            st.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
            with self._lock:
                if st in self._streams:
                    self._streams.remove(st)
            close = getattr(st.handle, "close", None)
            if close:
                close()
            logger.debug("preview stream job %s ended (%d bytes)", job_id, sent)

    def stop_job(self, job_id: int) -> int:
        """Kill every stream reading this job's files; returns how many."""
        with self._lock:
            hits = [s for s in self._streams if s.job_id == job_id]
        for s in hits:
            s.kill()
            with contextlib.suppress(Exception):
                s.proc.wait(timeout=5)
        return len(hits)

    def active_streams(self) -> int:
        with self._lock:
            return sum(1 for s in self._streams if s.proc.poll() is None)

    # --- short commands -----------------------------------------------------
    async def run(self, args: list[str], *, timeout: float = 60.0) -> bytes:
        """Run a short command (frame, subtitles, keyframe lookup) -> stdout."""
        def _run() -> bytes:
            try:
                proc = subprocess.run(
                    args, stdin=subprocess.DEVNULL, capture_output=True,
                    timeout=timeout, check=False, **spawn_kwargs(),
                )
            except subprocess.TimeoutExpired as exc:
                raise PreviewError("ffmpeg a mis trop de temps") from exc
            except OSError as exc:
                raise PreviewError(f"ffmpeg introuvable : {exc}") from exc
            if proc.returncode != 0:
                msg = proc.stderr.decode(errors="replace").strip()[-300:]
                raise PreviewError(msg or f"ffmpeg exit {proc.returncode}")
            return proc.stdout

        return await asyncio.to_thread(_run)


def _drain(pipe, tail: list[bytes]) -> None:
    try:
        for line in pipe:
            tail.append(line)
            del tail[:-20]
    except (OSError, ValueError):
        pass
