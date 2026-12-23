"""File-movement steps of a job: copy in, decode-check, safe replace.

The original file on the (possibly NAS) source is only ever touched in the
final replace step, and only after the new file has been fully written next to
it AND verified byte for byte. The original is then moved to a trash folder on
the same share (instant rename) rather than deleted, so a replacement can be
undone. A crash at any point never leaves a partial file in its place.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from ..config import TRASH_DIRNAME
from ..oscompat import long_path, spawn_kwargs
from ..oscompat.files import drop_file_cache, flush_chunk, flush_to_disk

_TIME_RE = re.compile(r"time=(\d+):(\d\d):(\d\d(?:\.\d+)?)")

# Chunk size for the cancellable copy (8 MiB balances syscalls vs. cancel latency).
_COPY_CHUNK = 8 * 1024 * 1024


class CopyCancelled(Exception):
    """Raised by :func:`copy_into` when the cancel event fires mid-copy."""


def copy_into(
    src: Path, dst_dir: Path, cancel_event: threading.Event | None = None
) -> Path:
    """Copy ``src`` into ``dst_dir`` keeping its name; return the new path.

    The copy runs in chunks and checks ``cancel_event`` between chunks, so a
    cancellation during a large (NAS) copy aborts promptly. On cancel the
    partial destination is removed and :class:`CopyCancelled` is raised.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    s, d = long_path(src), long_path(dst)
    try:
        with open(s, "rb", buffering=0) as fsrc, open(d, "wb", buffering=0) as fdst:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CopyCancelled()
                buf = fsrc.read(_COPY_CHUNK)
                if not buf:
                    break
                fdst.write(buf)
    except CopyCancelled:
        _silent_remove(d)
        raise
    shutil.copystat(s, d)  # preserve mtime/permissions like copy2
    return dst


def _silent_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def final_output_path(original_path: Path, final_stem: str | None = None) -> Path:
    """Where the re-encoded file belongs in the original folder (always .mkv).

    ``final_stem`` overrides the filename stem (for an appended tag / rewritten
    codec token); otherwise the original name is kept.
    """
    if final_stem:
        return original_path.with_name(f"{final_stem}.mkv")
    return original_path.with_suffix(".mkv")


# --- source fingerprint ------------------------------------------------------
def fingerprint(path: Path) -> tuple[int, int]:
    """(size, mtime in ns) of a file — cheap identity check over a network share."""
    st = os.stat(long_path(path))
    return st.st_size, st.st_mtime_ns


class SourceChangedError(RuntimeError):
    """The original changed (or vanished) after it was copied for encoding."""


def ensure_unchanged(path: Path, size: int | None, mtime_ns: int | None) -> None:
    """Raise :class:`SourceChangedError` if ``path`` no longer matches its fingerprint."""
    if size is None or mtime_ns is None:
        return  # job predates fingerprinting: nothing to compare with
    try:
        cur = fingerprint(path)
    except FileNotFoundError as exc:
        raise SourceChangedError("l'original a disparu depuis l'encodage") from exc
    if cur != (size, mtime_ns):
        raise SourceChangedError(
            "l'original a été modifié depuis l'encodage (remplacé par Radarr/Sonarr ?) : "
            "rien n'a été touché, relance l'encodage sur la nouvelle version"
        )


# --- verified copy -----------------------------------------------------------
class IntegrityError(OSError):
    """The copy on the destination does not match the source byte for byte."""


def _hash_file(path: str, *, drop_cache: bool = False) -> str:
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb", buffering=0) as f:
        if drop_cache:
            drop_file_cache(f.fileno())
        while True:
            buf = f.read(_COPY_CHUNK)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def copy_verified(src: Path, dst: Path) -> str:
    """Copy ``src`` to ``dst`` and prove the destination is identical.

    The source is hashed while it is copied; the destination is then flushed to
    the storage, its cached pages dropped, and read back to compute its own
    hash. A mismatch (flaky Wi-Fi, NAS hiccup...) deletes ``dst`` and raises
    :class:`IntegrityError`. Returns the hex digest.
    """
    s, d = long_path(src), long_path(dst)
    h = hashlib.blake2b(digest_size=32)
    try:
        with open(s, "rb", buffering=0) as fsrc, open(d, "wb", buffering=0) as fdst:
            while True:
                buf = fsrc.read(_COPY_CHUNK)
                if not buf:
                    break
                h.update(buf)
                fdst.write(buf)
                flush_chunk(fdst.fileno())  # keeps ffmpeg launches from hanging
            flush_to_disk(fdst.fileno())
            drop_file_cache(fdst.fileno())
        shutil.copystat(s, d)
        expected = h.hexdigest()
        actual = _hash_file(d, drop_cache=True)
    except BaseException:
        _silent_remove(d)
        raise
    if actual != expected:
        _silent_remove(d)
        raise IntegrityError("la copie vers le NAS est corrompue (vérification échouée)")
    return expected


# --- trash -------------------------------------------------------------------


def trash_path_for(original: Path, root: Path | None, stamp: str) -> Path:
    """Where ``original`` goes in the trash.

    The trash lives at the top of the scanned library folder (same share, so the
    move is an instant rename) and mirrors the relative path, under a
    timestamped folder so a later replacement of the same file never collides.
    Without a known root, it falls back to a trash next to the file.
    """
    if root is not None:
        try:
            rel = original.relative_to(root)
            return root / TRASH_DIRNAME / stamp / rel
        except ValueError:
            pass
    return original.parent / TRASH_DIRNAME / stamp / original.name


def move(src: Path, dst: Path) -> None:
    """Move a file, creating the destination folder. Same share = atomic rename."""
    os.makedirs(long_path(dst.parent), exist_ok=True)
    os.replace(long_path(src), long_path(dst))


def remove_empty_dirs(path: Path, stop: Path) -> None:
    """Remove ``path`` and its empty parents up to (excluding) ``stop``."""
    cur = path
    while cur != stop and stop in cur.parents:
        try:
            os.rmdir(long_path(cur))
        except OSError:
            return
        cur = cur.parent


def safe_replace(local_out: Path, original_path: Path, final_stem: str | None = None) -> Path:
    """Place ``local_out`` into the original folder, deleting the original.

    Low-level variant without trash (used when the trash is disabled). The copy
    is verified before the original is touched.
    """
    final = final_output_path(original_path, final_stem)
    tmp = final.with_name(final.stem + ".vlo-tmp.mkv")
    copy_verified(local_out, tmp)
    os.replace(long_path(tmp), long_path(final))  # atomic; overwrites a same-named .mkv
    # If the source had a different container (e.g. .mp4), drop the old file.
    if original_path != final and original_path.exists():
        os.remove(long_path(original_path))
    return final


async def decode_check(ffmpeg_bin: str, path: Path, *, timeout: float = 1800.0) -> bool:
    """Decode the output's re-encoded video to a null muxer to detect corruption.

    Runs synchronously in a worker thread (not via asyncio subprocess) so it
    works under any event loop, including the SelectorEventLoop used by uvicorn
    in --reload mode on Windows. Only the video is checked: audio and subtitles
    are stream-copied bit-for-bit, so a decode error there is inherited from the
    source (not something the re-encode introduced) and must not fail the job.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _decode_check_blocking, ffmpeg_bin, str(path), timeout)


async def audio_end_seconds(ffmpeg_bin: str, path: Path, *, timeout: float = 1800.0) -> float:
    """Decode all audio streams and return the last timestamp reached (seconds).

    Used to detect a *truncated* audio track: a decode error isn't raised when
    the audio simply stops early while the video runs to the end, so we compare
    this against the output duration. Returns 0.0 on error/timeout.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _audio_end_blocking, ffmpeg_bin, str(path), timeout)


def _audio_end_blocking(ffmpeg_bin: str, path: str, timeout: float) -> float:
    args = [
        ffmpeg_bin, "-hide_banner", "-nostdin",
        "-i", path, "-map", "0:a?", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
            **spawn_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return 0.0
    last = 0.0
    for m in _TIME_RE.finditer(proc.stderr or ""):
        last = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return last


def _decode_check_blocking(ffmpeg_bin: str, path: str, timeout: float) -> bool:
    # Only the *video* is integrity-checked: it's the single stream we re-encode.
    # Audio and subtitles are stream-copied bit-for-bit from the source, so any
    # decode error there is inherited from the source (identical to the file the
    # user already has) — failing the encode for it would be a false positive.
    args = [
        ffmpeg_bin, "-v", "error", "-hide_banner",
        "-i", path, "-map", "0:v?", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
            **spawn_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0 and not proc.stderr.strip()
