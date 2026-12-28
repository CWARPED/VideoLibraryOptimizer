"""Concurrent job workers: copy in -> encode -> validate -> await -> replace.

Copying and encoding are decoupled into two pools so the CPU never idles on the
network. A single sequential *prefetcher* copies upcoming sources from the (NAS)
library into local work dirs, keeping up to ``max_parallel_encodes`` files
STAGED (READY) ahead. The encode pool (also ``max_parallel_encodes``) pulls the
oldest READY job and runs encode -> validate. So while N encodes run, the next N
files are already (or being) fetched locally and start instantly when a slot
frees. Jobs that finish encoding+validation wait in AWAITING_CONFIRMATION
(off-pool) until the user confirms/rejects them.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from .. import naming
from ..config import Settings
from ..core.enums import Codec, JobState, MediaKind
from ..core.errors import DiskSpaceError, EncodeError, ProbeError
from ..core.models import Job, MediaFile, ProbeResult
from ..encode.ffmpeg_cmd import (
    build_encode_command,
    build_subtitle_mux_command,
    source_input_options,
)
from ..encode.profiles import params_for, resolve_encode_params
from ..encode.runner import EncodeProgress, EncodeRunner
from ..encode.validate import validate_output
from ..oscompat import long_path, resume_process, suspend_process
from ..probe.ffprobe import has_repeated_edits
from ..scoring.compress import CompressSample, measure, season_key
from ..storage import repo_trash
from ..storage.repo_compress import CompressStatsRepo
from ..storage.repo_jobs import JobsRepo
from ..storage.repo_scan import ScanRepo
from ..storage.repo_settings import SettingsRepo
from ..storage.repo_stats import EncodeStatsRepo
from ..storage.repo_trash import TrashRepo
from ..ws.broadcaster import Broadcaster
from . import automation, gaincheck, pipeline, planner
from . import estimate as est
from .diskspace import ensure_space

logger = logging.getLogger("vlo.jobs")

ProbePathFn = Callable[[str], ProbeResult]
DecodeCheckFn = Callable[[str, Path], Awaitable[bool]]
AudioEndFn = Callable[[str, Path], Awaitable[float]]


class JobManager:
    def __init__(
        self,
        *,
        settings: Settings,
        jobs_repo: JobsRepo,
        scan_repo: ScanRepo,
        settings_repo: SettingsRepo,
        broadcaster: Broadcaster,
        probe_path: ProbePathFn,
        runner: EncodeRunner | None = None,
        decode_check: DecodeCheckFn | None = None,
        audio_end_check: AudioEndFn | None = None,
        now_fn: Callable[[], float] | None = None,
        trash_repo: TrashRepo | None = None,
        gain_measure: Callable[[str, str, float, ProbeResult],
                               gaincheck.GainProjection | None] | None = None,
    ) -> None:
        self._settings = settings
        # Early gain check (jobs/gaincheck.py): output seconds encoded per job,
        # and the jobs stopped because they would save too little.
        self._out_time: dict[int, float] = {}
        self._video_clock: dict[int, tuple[float, float]] = {}  # job -> (fps, duration)
        self._low_gain: dict[int, gaincheck.GainProjection] = {}
        self._gain_measure = gain_measure or (
            lambda src, out, until, probe: gaincheck.measure(self._ffprobe, src, out, until, probe))
        self.gain_check_at_s = gaincheck.CHECK_AT_S
        self.gain_min_duration_s = gaincheck.MIN_DURATION_S
        self.gain_poll_s = 5.0
        self.gain_retry_s = 30.0
        self._jobs = jobs_repo
        self._trash = trash_repo or TrashRepo(jobs_repo._db)
        self._stats = EncodeStatsRepo(jobs_repo._db)
        self._compress = CompressStatsRepo(jobs_repo._db)
        # Encode clocks (pauses excluded) and concurrency, for speed/ETA/estimates.
        self._mono = time.monotonic
        self._act_total: dict[int, float] = {}
        self._act_from: dict[int, float | None] = {}
        self._conc: dict[int, list[float]] = {}
        self._model_s: dict[int, float] = {}
        self._estimator_owner: object = None
        self._estimator: est.Estimator | None = None
        self._scan = scan_repo
        self._cfg_repo = settings_repo
        self._bus = broadcaster
        self._probe_path = probe_path
        self._runner = runner or EncodeRunner()
        self._ffmpeg, self._ffprobe = settings.resolve_binaries()
        self._decode_check = decode_check or (
            lambda _bin, p: pipeline.decode_check(self._ffmpeg, p)
        )
        self._audio_end_check = audio_end_check or (
            lambda _bin, p: pipeline.audio_end_seconds(self._ffmpeg, p)
        )
        self._now = now_fn or time.time

        self._wake = asyncio.Event()
        self._dispatcher: asyncio.Task | None = None
        self._stopping = False
        # Three pools: sequential prefetch copier, encode workers (ffmpeg slots),
        # and off-pool validators. A job moves encode -> validate freeing its
        # encode slot the moment ffmpeg exits, so the next encode starts at once.
        self._copying: dict[int, asyncio.Task] = {}     # job_id -> copy task (COPYING_IN)
        self._encoding: dict[int, asyncio.Task] = {}    # job_id -> ffmpeg-phase task
        self._validating: dict[int, asyncio.Task] = {}  # job_id -> validation task
        self._paused = False  # global queue pause: no new work starts until resumed
        # A job's cancel flag spans all phases (created at copy claim).
        self._cancel_events: dict[int, threading.Event] = {}
        self._pids: dict[int, int] = {}  # job_id -> ffmpeg pid (for pause/resume)
        self._last_progress: dict[int, float] = {}
        self._last_progress_t: dict[int, float] = {}
        self._trash_task: asyncio.Task | None = None
        self._requeue: set[int] = set()  # jobs stopped by stop_now: back to QUEUED
        self._to_stopped: set[int] = set()  # jobs stopped one by one: -> STOPPED
        # Send-back worker: replaces validated (CONFIRMED) jobs one at a time.
        self._sendback_wake = asyncio.Event()
        self._sendback_task: asyncio.Task | None = None
        self._sendback_hold = False  # tests: keep CONFIRMED jobs waiting
        # Called after each replacement (re-probe/re-score the new file).
        self.on_replaced: Callable[[Job], Awaitable[None]] | None = None
        # Called with the media id when a source turns out cut short (re-probe
        # it so the lists stop proposing it).
        self.on_source_incomplete: Callable[[int], Awaitable[None]] | None = None
        # Automation (jobs/automation.py): why the queue is held back right now
        # ("schedule" / "busy"), the encodes frozen for that reason, and the
        # user's "run now anyway" (lasts until the queue stops).
        self._auto_hold: str | None = None
        self._auto_paused: set[int] = set()
        self._auto_override = False
        self._auto_task: asyncio.Task | None = None
        self._busy = automation.BusyDetector()
        self.auto_interval_s = 10.0
        # () -> (CPU % used by other programs, GPU %); set by the app wiring.
        self.activity_sampler: Callable[[], tuple[float | None, float | None]] | None = None
        self.clock_minutes: Callable[[], int] = _local_minutes
        # Notifications: called with ("job_failed" | "queue_done", details).
        self.on_event: Callable[[str, dict], None] | None = None
        self._run = {"ok": 0, "failed": 0, "gain": 0}  # since the queue last emptied

    # --- lifecycle ------------------------------------------------------
    async def start(self) -> None:
        self._recover_replacements()
        # Outside the allowed hours nothing may start, not even for a second.
        self._auto_hold = automation.hold_reason(self._auto_config(), self.clock_minutes(), False)
        # Jobs stopped mid-validation keep their complete output: only re-check.
        revalidate = self._resumable_validations()
        requeued = self._jobs.reset_interrupted(exclude_ids=[j.id for j in revalidate])
        self._dispatcher = asyncio.create_task(self._run_dispatcher(), name="vlo-dispatcher")
        self._trash_task = asyncio.create_task(self._trash_loop(), name="vlo-trash")
        self._sendback_task = asyncio.create_task(self._sendback_loop(), name="vlo-sendback")
        self._auto_task = asyncio.create_task(self._automation_loop(), name="vlo-automation")
        for job in revalidate:
            logger.info("job %s: was validating at shutdown, checking the output again", job.id)
            self._start_revalidation(job)
        if requeued or self._jobs.next_queued() is not None:
            self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        for ev in list(self._cancel_events.values()):
            ev.set()
        for task in [
            *self._copying.values(), *self._encoding.values(), *self._validating.values(),
        ]:
            task.cancel()
        if self._trash_task is not None:
            self._trash_task.cancel()
        if self._auto_task is not None:
            self._auto_task.cancel()
        if self._sendback_task is not None:
            self._sendback_task.cancel()
            try:
                await self._sendback_task
            except asyncio.CancelledError:
                pass
        if self._dispatcher is not None:
            self._dispatcher.cancel()
            try:
                await self._dispatcher
            except asyncio.CancelledError:
                pass

    # --- config helpers -------------------------------------------------
    def _max_parallel(self) -> int:
        n = self._cfg_repo.get("max_parallel_encodes", self._settings.max_parallel_encodes)
        try:
            return max(1, int(n))
        except (TypeError, ValueError):
            return 1

    def _copy_enabled(self) -> bool:
        return bool(self._cfg_repo.get("copy_to_work", self._settings.copy_to_work))

    def _naming_settings(self) -> tuple[str, bool]:
        tag = self._cfg_repo.get("filename_tag", self._settings.filename_tag) or ""
        rewrite = self._cfg_repo.get("rewrite_codec_tags", self._settings.rewrite_codec_tags)
        return tag, bool(rewrite)

    def _output_naming(self, job: Job) -> tuple[str, str | None]:
        """Return (final_stem, title_override) for a job's output."""
        tag, rewrite = self._naming_settings()
        stem = naming.output_stem(Path(job.source_path).stem, job.codec, tag=tag, rewrite=rewrite)
        return stem, (stem if rewrite else None)

    # --- enqueue --------------------------------------------------------
    def enqueue(
        self, media_files: Sequence[MediaFile], codec: Codec, profile_name: str,
        *, eight_bit: bool = False,
    ) -> str:
        profile = self._cfg_repo.get_profile(profile_name)
        if profile is None:
            raise ValueError(f"unknown profile: {profile_name}")
        crf, preset = resolve_encode_params(profile, codec)
        batch_id = uuid.uuid4().hex
        now = self._now()
        for mf in media_files:
            job = Job(
                id=None,
                media_file_id=mf.id,
                source_path=mf.path,
                codec=codec,
                profile_name=profile_name,
                eight_bit=eight_bit,
                crf=crf,
                preset=preset,
                state=JobState.QUEUED,
                batch_id=batch_id,
                size_src_bytes=mf.size_bytes,
                created_at=now,
            )
            self._jobs.create(job)
        self._wake.set()
        self._broadcast_queue()
        return batch_id

    # --- user actions ---------------------------------------------------
    def request_confirm(self, job_id: int) -> Job:
        """User validated the encode: queue it for the send-back worker."""
        self._require(job_id, JobState.AWAITING_CONFIRMATION)
        self._set_state(job_id, JobState.CONFIRMED, error_message=None)
        self._sendback_wake.set()
        return self._jobs.get(job_id)  # type: ignore[return-value]

    def unconfirm(self, job_id: int) -> None:
        """Withdraw a validation whose send-back has not started yet."""
        self._require(job_id, JobState.CONFIRMED)
        self._set_state(job_id, JobState.AWAITING_CONFIRMATION)

    async def _sendback_loop(self) -> None:
        """Replace CONFIRMED jobs one after the other (oldest job first)."""
        while not self._stopping:
            self._sendback_wake.clear()
            pending = [] if self._sendback_hold else self._jobs.list(state=JobState.CONFIRMED)
            if not pending:
                await self._sendback_wake.wait()
                continue
            job = min(pending, key=lambda j: j.id or 0)
            assert job.id is not None
            try:
                done = await self.confirm(job.id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad job must not stop the queue
                logger.warning("job %s: send-back failed: %s", job.id, exc)
                cur = self._jobs.get(job.id)
                if cur is not None and cur.state is JobState.CONFIRMED:  # failed before starting
                    self._set_state(job.id, JobState.AWAITING_CONFIRMATION,
                                    error_message=f"Remplacement impossible : {exc}")
                continue
            if self.on_replaced is not None:
                try:
                    await self.on_replaced(done)
                except Exception:
                    logger.exception("job %s: post-replacement refresh failed", job.id)

    async def confirm(self, job_id: int) -> Job:
        """Replace the original by the validated output (verified copy + trash).

        Order of operations, each step reversible until the last:
        1. copy the output next to the original as ``*.vlo-tmp.mkv`` and verify it
           byte for byte (COPYING_BACK);
        2. check the original is still the file that was encoded;
        3. move the original to the trash (instant rename on the same share);
        4. rename the temp file to its final name.
        Any failure before step 4 leaves the library exactly as it was and puts
        the job back to AWAITING_CONFIRMATION so it can simply be retried.
        """
        job = self._jobs.get(job_id)
        if job is None or job.state not in (JobState.AWAITING_CONFIRMATION, JobState.CONFIRMED):
            job = self._require(job_id, JobState.CONFIRMED)  # raises the usual error
        loop = asyncio.get_running_loop()
        dest = Path(job.source_path)
        out_local = Path(job.out_path_local) if job.out_path_local else None
        if out_local is None or not out_local.exists():
            self._set_state(job_id, JobState.FAILED, error_message="local output missing")
            raise EncodeError("local output missing for confirmation")

        final_stem, _ = self._output_naming(job)
        final = pipeline.final_output_path(dest, final_stem)
        tmp = final.with_name(final.stem + ".vlo-tmp.mkv")
        self._set_state(job_id, JobState.COPYING_BACK, error_message=None)
        try:
            if final != dest and final.exists():
                raise OSError(f"« {final.name} » existe déjà à côté de l'original")
            ensure_space(
                dest.parent, out_local.stat().st_size,
                margin_bytes=self._settings.disk_space_margin_bytes,
            )
            await loop.run_in_executor(None, pipeline.copy_verified, out_local, tmp)
            self._set_state(job_id, JobState.REPLACING)
            await loop.run_in_executor(None, self._swap_blocking, job, tmp, dest, final)
        except pipeline.SourceChangedError as exc:
            self._cleanup_workdir(job)
            self._set_state(job_id, JobState.FAILED, error_message=str(exc),
                            finished_at=self._now())
            raise
        except (OSError, DiskSpaceError) as exc:
            logger.warning("job %s: replace aborted, library untouched: %s", job_id, exc)
            self._set_state(
                job_id, JobState.AWAITING_CONFIRMATION,
                error_message=f"Remplacement impossible, rien n'a été modifié : {exc}",
            )
            raise

        # Update the cache so the new file (possibly new name) is tracked.
        if job.media_file_id is not None:
            st = final.stat()
            self._scan.update_path(job.media_file_id, str(final), st.st_size, st.st_mtime)

        self._cleanup_workdir(job)
        self._set_state(job_id, JobState.DONE, finished_at=self._now())
        self._record_gain(job)
        return self._jobs.get(job_id)  # type: ignore[return-value]

    def _trash_days(self) -> float:
        v = self._cfg_repo.get("trash_days", self._settings.trash_days)
        try:
            return max(0.0, float(v))
        except (TypeError, ValueError):
            return float(self._settings.trash_days)

    def _library_root(self, path: Path) -> Path | None:
        """The scanned library folder containing ``path`` (deepest match)."""
        p = os.path.normcase(os.path.abspath(str(path)))
        best: str | None = None
        for r in self._scan.list_scan_roots():
            disp = r["display_path"]
            norm = os.path.normcase(os.path.abspath(disp)).rstrip("\\/")
            if (p.startswith(norm + os.sep)) and (best is None or len(disp) > len(best)):
                best = disp
        return Path(os.path.abspath(best)) if best else None

    def _swap_blocking(self, job: Job, tmp: Path, dest: Path, final: Path) -> None:
        """Steps 2-4 of :meth:`confirm` (runs in a worker thread)."""
        try:
            pipeline.ensure_unchanged(dest, job.size_src_bytes, job.src_mtime_ns)
        except pipeline.SourceChangedError:
            pipeline._silent_remove(str(tmp))
            raise
        if self._trash_days() <= 0:  # trash disabled: replace and delete
            os.replace(long_path(tmp), long_path(final))
            if dest != final and dest.exists():
                os.remove(long_path(dest))
            return
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self._now()))
        trash_path = pipeline.trash_path_for(dest, self._library_root(dest), stamp)
        # Journal first: a crash from here on is reconciled at next startup.
        entry = self._trash.add_pending(
            job_id=job.id, media_file_id=job.media_file_id, original_path=str(dest),
            trash_path=str(trash_path), final_path=str(final),
            size_bytes=job.size_src_bytes or 0, now=self._now(),
        )
        try:
            pipeline.move(dest, trash_path)
        except OSError:
            self._trash.delete(entry)
            pipeline._silent_remove(str(tmp))
            raise
        try:
            os.replace(long_path(tmp), long_path(final))
        except OSError:
            pipeline.move(trash_path, dest)  # put the original back
            self._trash.delete(entry)
            pipeline._silent_remove(str(tmp))
            raise
        self._trash.set_status(entry, repo_trash.DONE)
        logger.info("job %s: replaced; original kept in trash: %s", job.id, trash_path)

    async def restore(self, job_id: int) -> Job:
        """Undo a replacement: put the original back from the trash."""
        self._require(job_id, JobState.DONE)
        entry = self._trash.latest_for_job(job_id)
        if entry is None or entry.status != repo_trash.DONE:
            raise ValueError("aucun original en corbeille pour ce job")
        await self.restore_entry(entry.id)
        return self._jobs.get(job_id)  # type: ignore[return-value]

    async def restore_entry(self, entry_id: int) -> None:
        """Restore one trashed original (works even after the job was cleared)."""
        entry = self._trash.get(entry_id)
        if entry is None or entry.status != repo_trash.DONE:
            raise ValueError("cet original n'est plus dans la corbeille")
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._restore_blocking, entry)
        self._trash.set_status(entry.id, repo_trash.RESTORED, self._now())
        if entry.media_file_id is not None:
            st = os.stat(long_path(entry.original_path))
            self._scan.update_path(entry.media_file_id, entry.original_path,
                                   st.st_size, st.st_mtime)
            self._scan.clear_reencoded(entry.media_file_id)
        job = self._jobs.get(entry.job_id) if entry.job_id is not None else None
        if job is not None and job.state == JobState.DONE:
            self._record_gain(job, sign=-1)
            self._set_state(job.id, JobState.RESTORED, finished_at=self._now())  # type: ignore[arg-type]
        logger.info("trash %s: original restored to %s", entry.id, entry.original_path)

    def trash_entries(self) -> list[repo_trash.TrashEntry]:
        return self._trash.list(repo_trash.DONE)

    @staticmethod
    def _restore_blocking(entry: repo_trash.TrashEntry) -> None:
        trash_path, original = Path(entry.trash_path), Path(entry.original_path)
        final = Path(entry.final_path)
        if not trash_path.exists():
            raise ValueError("l'original n'est plus dans la corbeille")
        if original != final and original.exists():
            raise ValueError(f"« {original.name} » existe déjà : restauration annulée")
        aside = final.with_name(final.name + ".vlo-undo") if final.exists() else None
        if aside is not None:
            os.replace(long_path(final), long_path(aside))
        try:
            pipeline.move(trash_path, original)
        except OSError:
            if aside is not None:
                os.replace(long_path(aside), long_path(final))
            raise
        if aside is not None:
            os.remove(long_path(aside))
        _prune_trash_dirs(trash_path)

    # --- trash housekeeping ---------------------------------------------
    def trash_summary(self) -> dict:
        entries = self._trash.list(repo_trash.DONE)
        return {
            "days": self._trash_days(),
            "count": len(entries),
            "size_bytes": sum(e.size_bytes for e in entries),
            "oldest_at": entries[0].created_at if entries else None,
        }

    def restorable_job_ids(self) -> set[int]:
        return self._trash.restorable_job_ids()

    def _purge_blocking(self, older_than_s: float | None) -> tuple[int, int]:
        now = self._now()
        n = freed = 0
        for e in self._trash.list(repo_trash.DONE):
            if older_than_s is not None and now - e.created_at < older_than_s:
                continue
            path = Path(e.trash_path)
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as exc:  # NAS offline: retry on the next pass
                logger.warning("trash: could not delete %s: %s", path, exc)
                continue
            _prune_trash_dirs(path)
            self._trash.set_status(e.id, repo_trash.PURGED, now)
            n += 1
            freed += e.size_bytes
        if n:
            logger.info("trash: %d original(s) deleted, %d bytes freed", n, freed)
        return n, freed

    async def purge_trash(self, *, all_items: bool = False) -> tuple[int, int]:
        days = self._trash_days()
        older = None if all_items or days <= 0 else days * 86400
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._purge_blocking, older)

    async def _trash_loop(self) -> None:
        while not self._stopping:
            try:
                await self.purge_trash()
            except Exception as exc:  # noqa: BLE001 - housekeeping must never kill the app
                logger.warning("trash: purge failed: %s", exc)
            await asyncio.sleep(3600)

    def _recover_replacements(self) -> None:
        """Reconcile jobs that were mid-replacement when the app stopped."""
        for job in self._jobs.list_in_states([JobState.COPYING_BACK, JobState.REPLACING]):
            assert job.id is not None
            dest = Path(job.source_path)
            final_stem, _ = self._output_naming(job)
            final = pipeline.final_output_path(dest, final_stem)
            tmp = final.with_name(final.stem + ".vlo-tmp.mkv")
            entry = self._trash.latest_for_job(job.id)
            if entry is not None and entry.status == repo_trash.PENDING:
                trash_path = Path(entry.trash_path)
                if trash_path.exists():
                    if final.exists() and not tmp.exists():
                        # The swap completed just before the stop.
                        self._trash.set_status(entry.id, repo_trash.DONE)
                        if job.media_file_id is not None:
                            st = final.stat()
                            self._scan.update_path(job.media_file_id, str(final),
                                                   st.st_size, st.st_mtime)
                        self._cleanup_workdir(job)
                        self._jobs.update(job.id, state=JobState.DONE, finished_at=self._now())
                        self._record_gain(job)
                        logger.info("job %s: recovered a completed replacement", job.id)
                        continue
                    if dest.exists():
                        # Should not happen; never overwrite: keep the original in
                        # the trash (restorable) and let the user decide.
                        self._trash.set_status(entry.id, repo_trash.DONE)
                        pipeline._silent_remove(str(tmp))
                        self._jobs.update(job.id, state=JobState.FAILED, error_message=(
                            "Remplacement interrompu : l'original est en corbeille "
                            f"({trash_path})"))
                        continue
                    pipeline.move(trash_path, dest)  # undo the half-done swap
                    _prune_trash_dirs(trash_path)
                self._trash.delete(entry.id)
            pipeline._silent_remove(str(tmp))
            out_ok = bool(job.out_path_local) and Path(job.out_path_local).exists()
            # Already validated by the user: the send-back worker simply retries.
            self._jobs.update(
                job.id,
                state=(JobState.CONFIRMED if out_ok else JobState.FAILED),
                error_message=(None if out_ok
                               else "Remplacement interrompu et sortie locale perdue."),
            )
            logger.warning("job %s: interrupted replacement rolled back", job.id)

    def _record_gain(self, job: Job, sign: int = 1) -> None:
        """Accumulate persistent space-saved stats (survive queue cleanup)."""
        total = (self._cfg_repo.get("total_gain_bytes", 0) or 0) + sign * (job.gain_bytes or 0)
        done = (self._cfg_repo.get("total_encodes_done", 0) or 0) + sign
        total, done = max(0, total), max(0, done)
        self._cfg_repo.set("total_gain_bytes", total)
        self._cfg_repo.set("total_encodes_done", done)
        self._bus.publish({
            "type": "stats", "total_gain_bytes": total, "total_encodes_done": done,
        })

    def reject(self, job_id: int) -> None:
        job = self._require(job_id, JobState.AWAITING_CONFIRMATION)
        self._cleanup_workdir(job)
        self._set_state(job_id, JobState.REJECTED, finished_at=self._now())

    def _end_cancelled(self, job: Job) -> None:
        """A worker stopped on its cancel flag: cancelled, or back in the queue
        when it was stopped by :meth:`stop_now` (work lost, job kept)."""
        assert job.id is not None
        self._cleanup_workdir(job)
        if job.id in self._requeue:
            self._requeue.discard(job.id)
            self._set_state(job.id, JobState.QUEUED, progress=0.0, speed=None, eta_s=None,
                            error_message=None)
            return
        if job.id in self._to_stopped:
            self._to_stopped.discard(job.id)
            self._set_state(job.id, JobState.STOPPED, progress=0.0, speed=None, eta_s=None)
            return
        self._set_state(job.id, JobState.CANCELLED, finished_at=self._now())

    # States a job can be retried from (put back in the queue, from scratch).
    RETRYABLE = (JobState.STOPPED, JobState.CANCELLED, JobState.FAILED)

    def stop_job(self, job_id: int) -> None:
        """Stop one job now: its progress is lost, the job stays (STOPPED) so it
        can be retried or cancelled later."""
        job = self._jobs.get(job_id)
        if job is None or job.state not in (
            JobState.QUEUED, JobState.COPYING_IN, JobState.READY, JobState.ENCODING, JobState.PAUSED,
        ):
            raise ValueError("seul un job en attente ou en cours peut être arrêté")
        if self._worker_active(job):
            self._to_stopped.add(job_id)
            self._signal_cancel(job)
            return
        self._cancel_events.pop(job_id, None)
        self._cleanup_workdir(job)
        self._set_state(job_id, JobState.STOPPED, progress=0.0, speed=None, eta_s=None)

    def retry(self, job_id: int, *, force: bool = False) -> None:
        """Put a stopped/cancelled/failed job back in the queue (from scratch).
        ``force``: encode it whole even if the gain check finds it weak (the
        file is proposed again too)."""
        job = self._jobs.get(job_id)
        if job is None or job.state not in self.RETRYABLE:
            raise ValueError("seul un job arrêté, annulé ou en échec peut être relancé")
        if job.media_file_id is not None:
            mf = self._scan.get_by_id(job.media_file_id)
            if mf is not None and mf.reencoded_at is not None:
                raise ValueError("ce fichier a déjà été réencodé")
        if not Path(job.source_path).exists():
            raise ValueError("fichier source introuvable")
        self._cleanup_workdir(job)
        if force and job.media_file_id is not None:
            mf = self._scan.get_by_id(job.media_file_id)
            if mf is not None and mf.user_excluded == "no_gain":
                self._scan.set_user_excluded([job.media_file_id], None)
        self._set_state(
            job_id, JobState.QUEUED, progress=0.0, speed=None, eta_s=None,
            error_message=None, validation_json=None, out_path_local=None, work_dir=None,
            size_out_bytes=None, gain_bytes=None, started_at=None, finished_at=None,
            **({"gain_check": 0} if force else {}),
        )
        self._wake.set()

    def retry_all(self) -> int:
        """Retry every stopped or cancelled job (not failures, not excluded files).
        Returns the count."""
        n = 0
        excluded = self._scan.user_excluded_ids()
        for job in self._jobs.list():
            if job.state in (JobState.STOPPED, JobState.CANCELLED) \
                    and job.media_file_id not in excluded:
                try:
                    self.retry(job.id)  # type: ignore[arg-type]
                    n += 1
                except ValueError:
                    pass
        return n

    def cancel(self, job_id: int) -> None:
        job = self._jobs.get(job_id)
        if job is None or job.state.is_terminal:
            return
        # A job with a running copy / encode / validation task: signal its cancel
        # event and let the worker abort and finalise CANCELLED.
        if self._worker_active(job):
            self._signal_cancel(job)
            return
        # Off-pool jobs (QUEUED / READY / AWAITING_CONFIRMATION): finalise here.
        # READY still holds a staged local copy, so clean its work dir.
        self._cancel_events.pop(job_id, None)
        self._cleanup_workdir(job)
        self._set_state(job_id, JobState.CANCELLED, finished_at=self._now())

    def _worker_active(self, job: Job) -> bool:
        """True while a copy / encode / validation task is still working on
        the job and will react to its cancel event.

        A task that has finished stays registered until the next loop turn,
        with its job already back at rest (STOPPED, QUEUED, or READY once the
        copy is over): signalling it then would be lost, the caller must act
        on the job itself.
        """
        jid = job.id
        if not (jid in self._copying or jid in self._encoding or jid in self._validating):
            return False
        if job.state in (JobState.STOPPED, JobState.QUEUED):
            return False
        return not (job.state is JobState.READY and jid not in self._encoding)

    def _signal_cancel(self, job: Job) -> None:
        ev = self._cancel_events.get(job.id)  # type: ignore[arg-type]
        if ev is None:
            return
        # If suspended, resume first so the worker can observe the cancel
        # (a frozen ffmpeg emits no progress to react on).
        if job.state is JobState.PAUSED:
            pid = self._pids.get(job.id)  # type: ignore[arg-type]
            if pid is not None:
                resume_process(pid)
        ev.set()

    def pause(self, job_id: int) -> None:
        """Suspend a running encode (freezes the ffmpeg process)."""
        job = self._jobs.get(job_id)
        if job is None or job.state is not JobState.ENCODING:
            raise ValueError("seul un encodage en cours peut être mis en pause")
        pid = self._pids.get(job_id)
        if pid is None or not suspend_process(pid):
            raise ValueError("impossible de mettre l'encodage en pause")
        self._clock_pause(job_id)
        self._set_state(job_id, JobState.PAUSED)

    def resume(self, job_id: int) -> None:
        """Resume a paused encode."""
        job = self._jobs.get(job_id)
        if job is None or job.state is not JobState.PAUSED:
            raise ValueError("ce job n'est pas en pause")
        pid = self._pids.get(job_id)
        if pid is None or not resume_process(pid):
            raise ValueError("impossible de reprendre l'encodage")
        self._auto_paused.discard(job_id)
        self._clock_resume(job_id)
        self._set_state(job_id, JobState.ENCODING)

    # --- global controls (act on every matching job at once) ------------
    def is_paused(self) -> bool:
        return self._paused

    def is_stopped(self) -> bool:
        """Queue stopped: running work finishes, nothing new starts (persisted)."""
        default = bool(self._settings.queue_manual_start)
        return bool(self._cfg_repo.get("queue_stopped", default))

    def stop_after_current(self) -> None:
        """Let the running copies/encodes/validations finish, start nothing new.

        Unlike :meth:`pause_all` nothing is frozen, and unlike :meth:`cancel_all`
        the waiting jobs stay in the queue. Survives a restart, so the app can be
        restarted without any encode starting (or being lost).
        """
        self._cfg_repo.set("queue_stopped", True)
        self._auto_override = False
        self._broadcast_queue()

    def pause_all(self) -> int:
        """Pause the whole queue: suspend running encodes AND hold all future jobs
        (no new copy/encode starts until resumed). Returns how many were suspended.

        Also marks the queue stopped (persisted): frozen encodes can't survive a
        restart, so after one the queue waits instead of starting by itself."""
        self._paused = True
        self._cfg_repo.set("queue_stopped", True)
        # The user takes over: encodes frozen by the automation are now his.
        self._auto_override = False
        self._auto_paused.clear()
        n = 0
        for job in self._jobs.list(state=JobState.ENCODING):
            try:
                self.pause(job.id)
                n += 1
            except ValueError:
                pass
        self._broadcast_queue()
        return n

    def stop_now(self) -> int:
        """Stop the queue and kill running copies/encodes at once.

        Their progress is lost but the jobs go back to the queue (QUEUED), so
        :meth:`resume_all` starts them again. Validations finish: their encode is
        already complete. Returns how many were interrupted.
        """
        self.stop_after_current()
        n = 0
        for jid in [*self._copying.keys(), *self._encoding.keys()]:
            job = self._jobs.get(jid)
            if job is None or job.state.is_terminal or not self._worker_active(job):
                continue  # already at rest (e.g. just staged): nothing to kill
            self._requeue.add(jid)
            self._signal_cancel(job)
            n += 1
        return n

    def resume_all(self) -> int:
        """Lift the queue pause: resume suspended encodes and let work start again.
        Returns how many suspended encodes were resumed."""
        self._paused = False
        self._cfg_repo.set("queue_stopped", False)
        n = 0
        held = self._auto_held()
        for job in self._jobs.list(state=JobState.PAUSED):
            if held:  # outside the allowed hours / PC in use: they stay frozen
                self._auto_paused.add(job.id)  # type: ignore[arg-type]
                continue
            try:
                self.resume(job.id)
                n += 1
            except ValueError:
                pass
        self._wake.set()
        self._broadcast_queue()
        return n

    def cancel_all(self) -> int:
        """Cancel every queued/active/paused job (force-stop all). Returns the count."""
        stoppable = {
            JobState.QUEUED, JobState.COPYING_IN, JobState.READY,
            JobState.ENCODING, JobState.PAUSED, JobState.STOPPED,
        }
        ids = [j.id for j in self._jobs.list() if j.state in stoppable]
        for jid in ids:
            self.cancel(jid)
        return len(ids)

    # --- dispatcher -----------------------------------------------------
    async def _run_dispatcher(self) -> None:
        while not self._stopping:
            self._fill_pools()
            self._wake.clear()
            if self._fill_pools():  # a slot may have freed while filling -> refill
                continue
            self._stop_when_drained()
            self._notify_when_drained()
            await self._wake.wait()

    def _stop_when_drained(self) -> None:
        """Manual queue: once nothing is left to copy/encode, stop the queue so
        files added later wait for "Lancer la file"."""
        if not self._settings.queue_manual_start or self.is_stopped() or self._paused:
            return
        if self._copying or self._encoding or self._pending_jobs():
            return
        self._cfg_repo.set("queue_stopped", True)
        self._auto_override = False
        logger.info("queue: nothing left to encode, queue stopped")
        self._broadcast_queue()

    def _notify_when_drained(self) -> None:
        """Everything that was launched is encoded and checked: tell the user once."""
        if not (self._run["ok"] or self._run["failed"]):
            return
        if self._copying or self._encoding or self._validating or self._pending_jobs():
            return
        summary = {
            **self._run,
            "awaiting": len(self._jobs.list(state=JobState.AWAITING_CONFIRMATION)),
            "auto_confirm": self._auto_confirm(),
        }
        self._run = {"ok": 0, "failed": 0, "gain": 0}
        self._emit("queue_done", summary)

    def _emit(self, event: str, details: dict) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(event, details)
        except Exception:
            logger.exception("event hook failed (%s)", event)

    # --- automation: time window + "PC in use" ---------------------------
    def _auto_config(self) -> automation.AutoConfig:
        g = self._cfg_repo.get
        return automation.AutoConfig(
            schedule_enabled=bool(g("schedule_enabled", False)),
            schedule_start=str(g("schedule_start", "23:00")),
            schedule_end=str(g("schedule_end", "07:00")),
            pause_when_busy=bool(g("pause_when_busy", False)),
            busy_sensitivity=str(g("busy_sensitivity", "normal")),
        )

    def _auto_confirm(self) -> bool:
        """Replace originals without waiting for the user. Only with a trash:
        it is then the safety net (the original can still be restored)."""
        return bool(self._cfg_repo.get("auto_confirm", False)) and self._trash_days() > 0

    def _auto_held(self) -> bool:
        return self._auto_hold is not None and not self._auto_override

    def auto_status(self) -> dict:
        cfg = self._auto_config()
        return {
            "hold": self._auto_hold if self._auto_held() else None,
            "override": self._auto_override,
            "resume_at": cfg.schedule_start if self._auto_hold == automation.HOLD_SCHEDULE
            else None,
        }

    def set_auto_hold(self, reason: str | None) -> None:
        """Apply the automation's verdict: freeze the running encodes and hold
        the queue (``reason``), or let everything go again (``None``)."""
        was_held = self._auto_held()
        changed = reason != self._auto_hold
        self._auto_hold = reason
        held = self._auto_held()
        if held and not was_held:
            for job in self._jobs.list(state=JobState.ENCODING):
                try:
                    self.pause(job.id)  # type: ignore[arg-type]
                    self._auto_paused.add(job.id)  # type: ignore[arg-type]
                except ValueError:
                    pass
            logger.info("queue: held by the automation (%s)", reason)
        elif was_held and not held:
            self._release_auto_paused()
            logger.info("queue: automation hold lifted")
        if changed or held != was_held:
            self._broadcast_queue()

    def _release_auto_paused(self) -> None:
        ids, self._auto_paused = self._auto_paused, set()
        if not self._paused:  # a global pause by the user keeps them frozen
            for jid in ids:
                try:
                    self.resume(jid)
                except ValueError:
                    pass
        self._wake.set()

    def run_now(self) -> None:
        """"Run now anyway": ignore the time window / PC load until the queue
        stops (or empties), and start it."""
        self._auto_override = True
        self._release_auto_paused()
        self.resume_all()

    def automation_tick(self, load: tuple[float | None, float | None] | None = None) -> None:
        """One evaluation of the rules. ``load`` = (CPU % used by other
        programs, GPU %), sampled by the caller when "pause while the PC is in
        use" is on."""
        cfg = self._auto_config()
        if not cfg.pause_when_busy:
            self._busy.reset()
        elif load is not None:
            self._busy.update(load[0], load[1], self._mono(), cfg.busy_sensitivity)
        busy = self._busy.busy  # no new sample: keep the last verdict
        self.set_auto_hold(automation.hold_reason(cfg, self.clock_minutes(), busy))

    async def _automation_loop(self) -> None:
        while not self._stopping:
            try:
                load = None
                if self.activity_sampler is not None and self._auto_config().pause_when_busy:
                    # In a thread: it walks the process list and may call nvidia-smi.
                    load = await asyncio.to_thread(self.activity_sampler)
                self.automation_tick(load)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("automation tick failed")
            await asyncio.sleep(self.auto_interval_s)

    def _fill_pools(self) -> bool:
        """Start as much work as capacity/disk allow. True if anything started."""
        if self._paused or self.is_stopped() or self._auto_held():
            return False  # paused / stopped / outside the allowed hours: start nothing
        started = False
        mx = self._max_parallel()
        # Encode pool: pull staged (READY) jobs into free encode slots.
        while not self._stopping and len(self._encoding) < mx:
            job = self._claim_ready()
            if job is None:
                break
            self._start_encode(job)
            started = True
        # Prefetch: one copy at a time, keeping up to `mx` files staged ahead.
        if not self._stopping and not self._copying and self._staged_count() < mx:
            job = self._next_copy_candidate()
            if job is not None:
                self._start_copy(job)
                started = True
        return started

    def _staged_count(self) -> int:
        """Files local-and-waiting (not yet picked up for encode) or being copied."""
        waiting = sum(
            1 for j in self._jobs.list(state=JobState.READY) if j.id not in self._encoding
        )
        return waiting + len(self._copying)

    def _work_in_flight(self) -> bool:
        return bool(self._copying) or bool(self._encoding) or bool(
            self._jobs.list(state=JobState.READY)
        )

    def _space_for(self, job: Job) -> bool:
        try:
            ensure_space(
                self._work_dir(), self._space_needed(job),
                margin_bytes=self._settings.disk_space_margin_bytes,
            )
            return True
        except DiskSpaceError:
            return False

    def _next_copy_candidate(self) -> Job | None:
        """Next queued job to prefetch, deferring when the local disk is full."""
        job = self._jobs.next_queued()
        if job is None:
            return None
        # Not enough local space yet: if other jobs are in flight, wait for one to
        # finish (freeing space). If nothing else is running, let it through so the
        # copy fails cleanly with a disk-space error instead of stalling forever.
        if not self._space_for(job) and self._work_in_flight():
            return None
        return job

    def _claim_ready(self) -> Job | None:
        """Oldest staged job not already picked up by an encode task.

        The DB state stays READY until the encode phase flips it to ENCODING just
        before ffmpeg starts; the in-memory ``_encoding`` set prevents a second
        claim in the meantime.
        """
        for job in self._jobs.list(state=JobState.READY):
            if job.id not in self._encoding:
                return job
        return None

    def _start_copy(self, job: Job) -> None:
        ev = threading.Event()
        self._cancel_events[job.id] = ev
        self._set_state(job.id, JobState.COPYING_IN, started_at=self._now())
        task = asyncio.create_task(self._copy_phase_safe(job, ev), name=f"vlo-copy-{job.id}")
        self._copying[job.id] = task
        task.add_done_callback(self._make_copy_done_cb(job.id))

    def _start_encode(self, job: Job) -> None:
        ev = self._cancel_events.get(job.id) or threading.Event()
        self._cancel_events[job.id] = ev
        task = asyncio.create_task(self._encode_phase_safe(job, ev), name=f"vlo-encode-{job.id}")
        self._encoding[job.id] = task
        task.add_done_callback(self._make_encode_done_cb(job.id))

    def _make_copy_done_cb(self, job_id: int) -> Callable[[asyncio.Task], None]:
        def cb(_task: asyncio.Task) -> None:
            self._copying.pop(job_id, None)
            job = self._jobs.get(job_id)
            # Keep the cancel event for the encode phase (job is now READY); drop it
            # only if the copy phase ended the job (cancelled / failed).
            if job is None or job.state.is_terminal:
                self._cancel_events.pop(job_id, None)
            self._wake.set()
        return cb

    def _make_encode_done_cb(self, job_id: int) -> Callable[[asyncio.Task], None]:
        def cb(_task: asyncio.Task) -> None:
            # The task spans the ffmpeg phase then validation; it removes itself
            # from _encoding at ffmpeg exit, so clear both pools defensively.
            self._encoding.pop(job_id, None)
            self._validating.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            self._pids.pop(job_id, None)
            self._clock_drop(job_id)
            self._last_progress.pop(job_id, None)
            self._last_progress_t.pop(job_id, None)
            self._wake.set()
        return cb

    def _fail_job(self, job: Job, exc: Exception) -> None:
        logger.exception("job %s failed", job.id)
        msg = f"{type(exc).__name__}: {exc}".strip().rstrip(":").strip()
        self._cleanup_workdir(self._jobs.get(job.id) or job)
        self._set_state(
            job.id, JobState.FAILED,
            error_message=msg or type(exc).__name__, finished_at=self._now(),
        )
        self._count_failure(job, msg or type(exc).__name__)

    def _count_failure(self, job: Job, reason: str) -> None:
        self._run["failed"] += 1
        self._emit("job_failed", {"name": Path(job.source_path).name, "reason": reason})

    # --- phase 1: prefetch copy -----------------------------------------
    async def _copy_phase_safe(self, job: Job, cancel_event: threading.Event) -> None:
        try:
            await self._copy_phase(job, cancel_event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            self._fail_job(job, exc)

    async def _copy_phase(self, job: Job, cancel_event: threading.Event) -> None:
        assert job.id is not None
        loop = asyncio.get_running_loop()
        source = Path(job.source_path)
        work_root = self._work_dir()
        work = work_root / f"job_{job.id}"
        logger.info("job %s: prefetch copy (%s, %s/%s)", job.id, job.source_path,
                    job.codec.value, job.profile_name)

        self._set_state(job.id, JobState.COPYING_IN, work_dir=str(work))
        ensure_space(
            work_root, self._space_needed(job),
            margin_bytes=self._settings.disk_space_margin_bytes,
        )
        if not source.exists():
            raise EncodeError(f"source file not found: {source}")
        size_before, mtime_before = pipeline.fingerprint(source)
        if not self._copy_enabled():
            # Local library: ffmpeg reads the original in place. The fingerprint
            # taken now is what confirm() checks before swapping.
            work.mkdir(parents=True, exist_ok=True)
            self._jobs.update(job.id, size_src_bytes=size_before, src_mtime_ns=mtime_before)
            logger.info("job %s: no copy (local library), READY", job.id)
            self._set_state(job.id, JobState.READY)
            return
        try:
            local_src = await loop.run_in_executor(
                None, pipeline.copy_into, source, work, cancel_event
            )
        except pipeline.CopyCancelled:
            self._end_cancelled(job)
            return
        except OSError as exc:
            raise EncodeError(f"copy from source failed: {exc}") from exc
        if cancel_event.is_set():
            self._end_cancelled(job)
            return
        # The source must not have changed during the copy, and the local copy
        # must be complete (a NAS hiccup can end a read early without an error).
        if pipeline.fingerprint(source) != (size_before, mtime_before):
            self._cleanup_workdir(job)
            raise EncodeError("l'original a changé pendant la copie (Radarr/Sonarr ?) : réessaie")
        if local_src.stat().st_size != size_before:
            self._cleanup_workdir(job)
            raise EncodeError("copie locale incomplète (connexion au NAS interrompue ?)")
        self._jobs.update(job.id, size_src_bytes=size_before, src_mtime_ns=mtime_before)
        logger.info("job %s: staged locally, READY (%s)", job.id, local_src)
        self._set_state(job.id, JobState.READY)

    # --- phase 2: encode + validate -------------------------------------
    async def _encode_phase_safe(self, job: Job, cancel_event: threading.Event) -> None:
        try:
            await self._encode_phase(job, cancel_event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            self._fail_job(job, exc)

    async def _encode_phase(self, job: Job, cancel_event: threading.Event) -> None:
        assert job.id is not None
        loop = asyncio.get_running_loop()
        self._last_progress[job.id] = -1.0

        work = Path(job.work_dir) if job.work_dir else self._work_dir() / f"job_{job.id}"
        local_src = encode_input(job)
        if not local_src.exists():
            raise EncodeError("staged local copy missing" if local_src.parent == work
                              else f"source file not found: {local_src}")
        if cancel_event.is_set():
            self._end_cancelled(job)
            return

        # Re-probe the local copy for accurate stream/colour info.
        try:
            src_probe = await loop.run_in_executor(None, self._probe_path, str(local_src))
        except ProbeError as exc:
            raise EncodeError(f"could not probe local copy: {exc}") from exc
        if src_probe.is_truncated:
            # Cut-short source (interrupted download): the output would be
            # refused by the duration check after the whole encode.
            if self.on_source_incomplete is not None and job.media_file_id is not None:
                try:
                    await self.on_source_incomplete(job.media_file_id)
                except Exception:
                    logger.exception("job %s: could not refresh the incomplete source", job.id)
            raise EncodeError(
                f"incomplete source: video ends at {src_probe.content_end_s:.1f}s "
                f"of {src_probe.duration_s:.1f}s")
        repeated = await loop.run_in_executor(
            None, has_repeated_edits, self._ffprobe, str(local_src))
        if repeated:
            logger.warning("job %s: source edit list repeats a segment; "
                           "reading each frame once (-advanced_editlist 0)", job.id)
        in_opts = source_input_options(repeated_edits=repeated)

        # Encode. Phase 1 muxes video + audio only (no subtitles): muxing sparse
        # PGS subtitles with the slow encoder in one pass truncates the video.
        # If the source has subtitles, phase 1 writes an intermediate that phase 2
        # remuxes with the subtitles added (fast stream copy).
        out_local = work / "out.mkv"
        has_subs = bool(src_probe.subs)
        enc_target = (work / "video.mkv") if has_subs else out_local
        profile = self._cfg_repo.get_profile(job.profile_name)
        params = params_for(profile, job.codec) if profile else ""
        _, title = self._output_naming(job)
        args = build_encode_command(
            ffmpeg_bin=self._ffmpeg,
            input_path=str(local_src),
            output_path=str(enc_target),
            codec=job.codec,
            crf=job.crf,
            preset=job.preset,
            probe=src_probe,
            title=title,
            eight_bit=job.eight_bit,
            input_options=in_opts,
            **self._codec_param_kwarg(job.codec, params),
        )
        self._set_state(job.id, JobState.ENCODING, out_path_local=str(out_local))
        self._model_s[job.id] = self._job_seconds(job, src_probe)
        self._clock_start(job.id)
        logger.info("job %s: encoding -> %s", job.id, " ".join(args))
        self._out_time.pop(job.id, None)
        self._video_clock[job.id] = (src_probe.fps or 0.0, src_probe.duration_s or 0.0)
        watch = None
        if self._gain_check_wanted(job, src_probe):
            watch = asyncio.create_task(
                self._gain_watch(job, src_probe, local_src, enc_target, cancel_event))
        try:
            result = await self._runner.run(
                args,
                duration_s=src_probe.duration_s,
                on_progress=lambda p: self._on_progress(job.id, p),  # type: ignore[arg-type]
                cancel_event=cancel_event,
                on_spawn=lambda pid: self._pids.__setitem__(job.id, pid),
            )
        except FileNotFoundError as exc:
            raise EncodeError(f"ffmpeg not found ({self._ffmpeg}): {exc}") from exc
        finally:
            self._pids.pop(job.id, None)  # pid is stale once the encode returns
            if watch is not None:
                watch.cancel()
            self._out_time.pop(job.id, None)
            self._video_clock.pop(job.id, None)
        if result.cancelled:
            low = self._low_gain.pop(job.id, None)
            if low is not None:
                self._end_low_gain(job, src_probe, low)
                return
            self._end_cancelled(job)
            return
        if not enc_target.exists():
            raise EncodeError("encode produced no output file")
        self._record_speed(job, src_probe)

        # Phase 2: add the subtitles (and attachments) from the source via a fast
        # stream-copy remux, correctly interleaved for seeking.
        if has_subs:
            mux_args = build_subtitle_mux_command(
                ffmpeg_bin=self._ffmpeg,
                video_audio_path=str(enc_target),
                source_path=str(local_src),
                output_path=str(out_local),
                probe=src_probe,
                source_options=in_opts,
            )
            logger.info("job %s: adding subtitles -> %s", job.id, " ".join(mux_args))
            try:
                mux_result = await self._runner.run(
                    mux_args,
                    duration_s=src_probe.duration_s,
                    cancel_event=cancel_event,
                    on_spawn=lambda pid: self._pids.__setitem__(job.id, pid),
                )
            except FileNotFoundError as exc:
                raise EncodeError(f"ffmpeg not found ({self._ffmpeg}): {exc}") from exc
            finally:
                self._pids.pop(job.id, None)
            if mux_result.cancelled:
                self._end_cancelled(job)
                return
            if not out_local.exists():
                raise EncodeError("subtitle remux produced no output file")
            enc_target.unlink(missing_ok=True)  # drop the intermediate

        # ffmpeg is done: hand off to the (off-pool) validation phase and free the
        # encode slot NOW so the next queued encode can start immediately instead of
        # waiting for this output's full-decode validation.
        self._encoding.pop(job.id, None)
        self._validating[job.id] = asyncio.current_task()  # type: ignore[assignment]
        self._set_state(job.id, JobState.VALIDATING, progress=1.0)
        self._wake.set()

        await self._validate_phase(job, cancel_event, src_probe, out_local)

    async def _validate_phase(
        self, job: Job, cancel_event: threading.Event, src_probe: ProbeResult, out_local: Path,
    ) -> None:
        """Check the finished output, then wait for the user (or fail the job)."""
        assert job.id is not None
        loop = asyncio.get_running_loop()
        # Validate.
        try:
            out_probe = await loop.run_in_executor(None, self._probe_path, str(out_local))
        except ProbeError as exc:
            raise EncodeError(f"could not probe encoded output: {exc}") from exc
        decoded_ok = await self._decode_check(self._ffmpeg, out_local)
        audio_end_s = await self._audio_end_check(self._ffmpeg, out_local)
        report = validate_output(
            src_probe, out_probe,
            codec=job.codec,
            duration_tolerance_pct=self._settings.duration_tolerance_pct,
            is_vfr=False,
            decoded_ok=decoded_ok,
            eight_bit=job.eight_bit,
            audio_end_s=audio_end_s,
        )
        self._jobs.update(
            job.id,
            size_out_bytes=out_probe.size_bytes,
            gain_bytes=report.gain_bytes,
            validation_json=_json(report.to_dict()),
        )
        if not report.ok:
            failed = [c.name for c in report.checks if not c.passed]
            logger.warning("job %s: validation failed (%s)", job.id, ", ".join(failed))
            if "size_gain" in failed and job.media_file_id is not None:
                # Bigger than the original: stop proposing it (the simple mode
                # queued such a file again). "Réinclure" undoes it.
                self._scan.set_user_excluded([job.media_file_id], "no_gain")
            self._cleanup_workdir(job)
            self._set_state(
                job.id, JobState.FAILED,
                error_message=f"validation failed: {', '.join(failed)}",
                finished_at=self._now(),
            )
            self._count_failure(job, f"validation failed: {', '.join(failed)}")
            return

        if cancel_event.is_set():  # cancelled during validation
            self._end_cancelled(job)
            return
        self._record_compression(job, src_probe, out_probe)

        # Wait for the user. Output stays on local disk.
        logger.info("job %s: ready for confirmation (gain %d bytes)", job.id, report.gain_bytes)
        self._set_state(job.id, JobState.AWAITING_CONFIRMATION)
        self._run["ok"] += 1
        self._run["gain"] += max(0, report.gain_bytes or 0)
        if self._auto_confirm():
            logger.info("job %s: confirmed automatically", job.id)
            self.request_confirm(job.id)

    # --- restart: resume interrupted validations ---------------------------
    def _resumable_validations(self) -> list[Job]:
        """VALIDATING jobs whose staged source and finished output are on disk."""
        out: list[Job] = []
        for job in self._jobs.list_in_states([JobState.VALIDATING]):
            if not (job.work_dir and job.out_path_local):
                continue
            if Path(job.out_path_local).is_file() and encode_input(job).is_file():
                out.append(job)
        return out

    def _start_revalidation(self, job: Job) -> None:
        assert job.id is not None
        ev = threading.Event()
        self._cancel_events[job.id] = ev
        task = asyncio.create_task(self._revalidate_safe(job, ev), name=f"vlo-validate-{job.id}")
        self._validating[job.id] = task
        task.add_done_callback(self._make_encode_done_cb(job.id))

    async def _revalidate_safe(self, job: Job, cancel_event: threading.Event) -> None:
        try:
            loop = asyncio.get_running_loop()
            try:
                src_probe = await loop.run_in_executor(None, self._probe_path, str(encode_input(job)))
            except ProbeError as exc:
                raise EncodeError(f"could not probe local copy: {exc}") from exc
            self._set_state(job.id, JobState.VALIDATING, progress=1.0)  # type: ignore[arg-type]
            await self._validate_phase(job, cancel_event, src_probe, Path(job.out_path_local or ""))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            self._fail_job(job, exc)

    # --- helpers --------------------------------------------------------
    def _work_dir(self) -> Path:
        """Work directory: persisted setting overrides the env/default."""
        override = self._cfg_repo.get("work_dir")
        path = Path(override) if override else self._settings.work_dir
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _codec_param_kwarg(codec: Codec, params: str) -> dict[str, str]:
        if not params:
            return {}
        return {"x265_params": params} if codec is Codec.X265 else {"svtav1_params": params}

    def _estimated_output(self, job: Job) -> int:
        if job.media_file_id is not None:
            mf = self._scan.get_by_id(job.media_file_id)
            if mf and mf.score and mf.score.est_out_bytes:
                return mf.score.est_out_bytes
        return job.size_src_bytes or 0

    # --- encode clocks & time estimates ---------------------------------------
    def _clock_start(self, job_id: int) -> None:
        self._act_total[job_id] = 0.0
        self._act_from[job_id] = self._mono()
        self._conc[job_id] = [0.0, 0.0]

    def _clock_pause(self, job_id: int) -> None:
        start = self._act_from.get(job_id)
        if start is not None:
            self._act_total[job_id] = self._act_total.get(job_id, 0.0) + self._mono() - start
            self._act_from[job_id] = None

    def _clock_resume(self, job_id: int) -> None:
        if job_id in self._act_total and self._act_from.get(job_id) is None:
            self._act_from[job_id] = self._mono()

    def _active_s(self, job_id: int) -> float:
        start = self._act_from.get(job_id)
        return self._act_total.get(job_id, 0.0) + (self._mono() - start if start is not None else 0.0)

    def _clock_drop(self, job_id: int) -> None:
        for d in (self._act_total, self._act_from, self._conc, self._model_s):
            d.pop(job_id, None)

    def _sample_concurrency(self, job_id: int) -> None:
        acc = self._conc.get(job_id)
        if acc is not None:
            acc[0] += sum(1 for f in self._act_from.values() if f is not None)
            acc[1] += 1

    def _content_type(self, job: Job) -> str:
        if job.media_file_id is not None:
            mf = self._scan.get_by_id(job.media_file_id)
            if mf is not None and mf.classification is not None:
                return mf.classification.content_type
        return "live_action"

    def _record_speed(self, job: Job, src: ProbeResult) -> None:
        """Store this encode's measured speed (pauses excluded)."""
        assert job.id is not None
        active = self._active_s(job.id)
        units = est.work_units(src.width, src.height, src.fps, src.duration_s)
        acc = self._conc.get(job.id) or [0.0, 0.0]
        conc = max(1.0, acc[0] / acc[1]) if acc[1] else 1.0
        if active < 5 or units <= 0:
            return
        film, group = self._film_group(job)
        self._stats.add(est.Sample(
            codec=job.codec.value, profile=job.profile_name, preset=str(job.preset),
            content_type=self._content_type(job), height=src.height or 0,
            units=units, active_s=active, concurrency=conc, bpp=_probe_bpp(src),
            film=int(film), group=group,
        ), self._now())
        logger.info("job %s: encoded in %.0f s of active time (x%.1f in parallel)",
                    job.id, active, conc)

    # --- early gain check ------------------------------------------------
    def _min_saving_pct(self) -> float:
        try:
            return float(self._cfg_repo.get("min_saving_pct", gaincheck.DEFAULT_MIN_SAVING_PCT))
        except (TypeError, ValueError):
            return gaincheck.DEFAULT_MIN_SAVING_PCT

    def _gain_check_wanted(self, job: Job, src: ProbeResult) -> bool:
        return (job.gain_check and self._min_saving_pct() > 0
                and src.duration_s >= self.gain_min_duration_s)

    async def _gain_watch(self, job: Job, src: ProbeResult, src_path: Path, out_path: Path,
                          cancel_event: threading.Event) -> None:
        """Once a few minutes are encoded, project the saving; stop the encode
        when it is under the minimum (a weak file costs minutes, not hours)."""
        assert job.id is not None
        loop = asyncio.get_running_loop()
        while not cancel_event.is_set():
            await asyncio.sleep(self.gain_poll_s)
            done_s = self._out_time.get(job.id, 0.0)
            if done_s < self.gain_check_at_s:
                continue
            # The last seconds may still sit in the muxer: compare a bit less.
            until = max(1.0, done_s - 10.0)
            try:
                proj = await loop.run_in_executor(
                    None, self._gain_measure, str(src_path), str(out_path), until, src)
            except Exception:
                logger.exception("job %s: gain check failed", job.id)
                return
            if proj is None:
                # The output's video may still sit in the muxer (sources whose
                # audio runs ahead of their video): try again a bit later.
                if done_s < max(3 * self.gain_check_at_s, 0.15 * (src.duration_s or 0.0)):
                    await asyncio.sleep(self.gain_retry_s)
                    continue
                logger.info("job %s: gain check: could not measure, encode goes on", job.id)
                return
            minimum = self._min_saving_pct()
            logger.info("job %s: gain check at %.0f s: video kept %.0f %%, projected saving "
                        "%.0f %% (minimum %.0f %%)", job.id, until, 100 * proj.video_ratio,
                        100 * proj.saving, minimum)
            if proj.saving * 100 < minimum and not cancel_event.is_set():
                self._low_gain[job.id] = proj
                cancel_event.set()
            return

    def _end_low_gain(self, job: Job, src: ProbeResult, proj: gaincheck.GainProjection) -> None:
        """Stopped early: the file would have saved too little. Its measure
        feeds the size estimates (the rest of its season drops in the lists)."""
        assert job.id is not None
        pixels = (src.width or 0) * (src.height or 0) * (src.fps or 0.0) * (src.duration_s or 0.0)
        if pixels > 0 and proj.src_video_bytes > 0:
            src_bpp = proj.src_video_bytes * 8.0 / pixels
            self._add_compress_sample(job, src, src_bpp, src_bpp * proj.video_ratio)
        if job.media_file_id is not None:
            self._scan.set_user_excluded([job.media_file_id], "no_gain")
        self._cleanup_workdir(job)
        msg = (f"low gain: projected saving {round(proj.saving * 100)}% "
               f"(minimum {round(self._min_saving_pct())}%)")
        logger.warning("job %s: stopped early, %s", job.id, msg)
        self._set_state(job.id, JobState.FAILED, error_message=msg, finished_at=self._now(),
                        progress=0.0, speed=None, eta_s=None)
        self._count_failure(job, msg)

    def _record_compression(self, job: Job, src: ProbeResult, out: ProbeResult) -> None:
        """Store how much this encode really shrank its video (size estimates)."""
        assert job.id is not None
        m = measure(size_src=src.size_bytes, size_out=out.size_bytes,
                    out_video_bps=out.video_bitrate_bps, width=src.width, height=src.height,
                    fps=src.fps, duration_s=src.duration_s)
        if m is None:
            return
        self._add_compress_sample(job, src, m[0], m[1])

    def _add_compress_sample(self, job: Job, src: ProbeResult, src_bpp: float,
                             out_bpp: float) -> None:
        assert job.id is not None
        film, group = self._film_group(job)
        mf = self._scan.get_by_id(job.media_file_id) if job.media_file_id else None
        season = mf.classification.season if mf and mf.classification else None
        codec = (src.vcodec or "").lower()
        self._compress.add(job.id, CompressSample(
            codec=job.codec.value, crf=job.crf, content_type=self._content_type(job),
            film=film, group=group, height=src.height or 0, hdr=bool(src.is_hdr),
            src_bpp=src_bpp, out_bpp=out_bpp, src_codec=codec,
            sub=season_key(group, season, codec) if not film else "",
        ), self._now())

    def _estimator_for(self, samples: list[est.Sample]) -> est.Estimator:
        # The models are fitted once per sample list (a series list estimates
        # thousands of episodes in one request).
        if self._estimator is None or self._estimator_owner is not samples:
            self._estimator_owner, self._estimator = samples, est.Estimator(samples)
        return self._estimator

    def _job_seconds(self, job: Job, src: ProbeResult) -> float:
        """Model time of a job about to encode ``src``, at the current parallelism."""
        film, group = self._film_group(job)
        rate = self._estimator_for(self._stats.all()).rate(
            codec=job.codec.value, profile=job.profile_name, preset=str(job.preset),
            content_type=self._content_type(job), height=src.height,
            parallel=max(1, min(self._max_parallel(), len(self._pending_jobs()))),
            bpp=_probe_bpp(src), film=film, group=group,
        )
        return est.file_seconds(
            est.work_units(src.width, src.height, src.fps, src.duration_s), rate)

    def _film_group(self, job: Job) -> tuple[bool, str]:
        mf = self._scan.get_by_id(job.media_file_id) if job.media_file_id else None
        return _film_group(mf)

    def _file_estimate(self, mf: MediaFile | None, codec: str, profile: str, preset: str,
                       samples: list[est.Sample], parallel: int) -> tuple[float, bool]:
        if mf is None or mf.probe is None:
            return 0.0, True
        p = mf.probe
        ct = mf.classification.content_type if mf.classification else "live_action"
        film, group = _film_group(mf)
        rate = self._estimator_for(samples).rate(
            codec=codec, profile=profile, preset=preset, content_type=ct, height=p.height,
            parallel=parallel, bpp=_probe_bpp(p), film=film, group=group)
        units = est.work_units(p.width, p.height, p.fps, p.duration_s)
        return est.file_seconds(units, rate), rate.approx

    _PENDING = (JobState.ENCODING, JobState.PAUSED, JobState.COPYING_IN,
                JobState.READY, JobState.QUEUED)

    def _pending_jobs(self) -> list[Job]:
        return [j for j in sorted(self._jobs.list(), key=lambda j: j.id or 0)
                if j.state in self._PENDING]

    def _queue_plan(self, samples: list[est.Sample], extra: int = 0):
        """(running [(id, s)], waiting [(id, s)], approx) for the current queue.

        Files are timed at the parallelism they will really get: with 2 slots
        but a single file left, that file runs alone (faster).
        """
        pending = self._pending_jobs()
        par = max(1, min(self._max_parallel(), len(pending) + extra))
        running: list[tuple[int, float]] = []
        staged: list[tuple[int, float]] = []
        queued: list[tuple[int, float]] = []
        approx = False
        for job in pending:
            mf = self._scan.get_by_id(job.media_file_id) if job.media_file_id else None
            full, ap = self._file_estimate(mf, job.codec.value, job.profile_name,
                                           str(job.preset), samples, par)
            approx = approx or ap
            if job.state in (JobState.ENCODING, JobState.PAUSED):
                model = self._model_s.get(job.id) or full  # type: ignore[arg-type]
                left = est.remaining_live(model, job.progress or 0.0, self._active_s(job.id))  # type: ignore[arg-type]
                running.append((job.id, left))  # type: ignore[arg-type]
            elif job.state in (JobState.COPYING_IN, JobState.READY):
                staged.append((job.id, full))  # type: ignore[arg-type]
            else:
                queued.append((job.id, full))  # type: ignore[arg-type]
        return running, staged + queued, approx

    def queue_estimate(self) -> dict:
        """Time left for the whole queue and when each job should be done."""
        samples = self._stats.all()
        running, waiting, approx = self._queue_plan(samples)
        run_end, wait_end = est.schedule([s for _, s in running], [s for _, s in waiting],
                                         max(1, min(self._max_parallel(),
                                                    len(running) + len(waiting))))
        jobs = {jid: {"remaining_s": round(s), "end_in_s": round(e)}
                for (jid, s), e in zip([*running, *waiting], [*run_end, *wait_end], strict=True)}
        return {
            "finish_in_s": round(max([*run_end, *wait_end], default=0.0)),
            "approx": approx,
            "parallel": self._max_parallel(),
            "held": self._paused or self.is_stopped() or self._auto_held(),
            "jobs": jobs,
        }

    def samples(self) -> list[est.Sample]:
        return self._stats.all()

    def lot_estimate(self, media: Sequence[MediaFile], codec: Codec, profile_name: str,
                     samples: list[est.Sample] | None = None) -> tuple[float, bool]:
        """(seconds, approx) to encode ``media`` on its own (a season, a series)."""
        profile = self._cfg_repo.get_profile(profile_name)
        if profile is None or not media:
            return 0.0, False
        _, preset = resolve_encode_params(profile, codec)
        samples = self._stats.all() if samples is None else samples
        par = max(1, min(self._max_parallel(), len(media)))
        times, approx = [], False
        for mf in media:
            s, ap = self._file_estimate(mf, codec.value, profile_name, str(preset), samples, par)
            times.append(s)
            approx = approx or ap
        _, ends = est.schedule([], times, par)
        return max(ends, default=0.0), approx

    def estimate_selection(self, media: Sequence[MediaFile], codec: Codec,
                           profile_name: str) -> dict:
        """How long a new batch would take, file by file, and when it would end
        if added behind the current queue."""
        profile = self._cfg_repo.get_profile(profile_name)
        if profile is None:
            raise ValueError(f"unknown profile: {profile_name}")
        _, preset = resolve_encode_params(profile, codec)
        samples = self._stats.all()
        par = self._max_parallel()

        def timed(parallel: int) -> tuple[list[float], bool]:
            out, approx = [], False
            for mf in media:
                s, ap = self._file_estimate(mf, codec.value, profile_name, str(preset),
                                            samples, parallel)
                out.append(s)
                approx = approx or ap
            return out, approx

        alone_par = max(1, min(par, len(media)))
        lot, approx = timed(alone_par)
        files = [{"id": mf.id, "s": round(s)} for mf, s in zip(media, lot, strict=True)]
        _, alone = est.schedule([], lot, alone_par)
        running, waiting, ap_q = self._queue_plan(samples, extra=len(media))
        q_par = max(1, min(par, len(running) + len(waiting) + len(media)))
        lot_q, _ = timed(q_par)
        _, after = est.schedule([s for _, s in running], [s for _, s in waiting] + lot_q, q_par)
        return {
            "count": len(files),
            "lot_s": round(max(alone, default=0.0)),
            "work_s": round(sum(lot)),
            "finish_in_s": round(max(after[len(waiting):], default=0.0)),
            "queue_ahead": len(running) + len(waiting),
            "approx": approx or ap_q,
            "parallel": par,
            "held": self._paused or self.is_stopped() or self._auto_held(),
            "files": files,
        }

    def plan(self, media: Sequence[MediaFile], codec: Codec, profile_name: str,
             budget_s: float) -> dict:
        """Simple mode: the best-yield files of ``media`` (already scored for
        this codec/profile) that can be encoded within ``budget_s`` from now,
        the current queue included."""
        profile = self._cfg_repo.get_profile(profile_name)
        if profile is None:
            raise ValueError(f"unknown profile: {profile_name}")
        _, preset = resolve_encode_params(profile, codec)
        samples = self._stats.all()
        par = self._max_parallel()
        queue_s = float(self.queue_estimate()["finish_in_s"])
        by_id: dict[int, MediaFile] = {}
        items: list[planner.PlanItem] = []
        approx = False
        for mf in media:
            if mf.id is None or mf.score is None:
                continue
            secs, ap = self._file_estimate(mf, codec.value, profile_name, str(preset),
                                           samples, par)
            if secs <= 0 or mf.score.est_gain_bytes <= 0:
                continue
            approx = approx or ap
            by_id[mf.id] = mf
            items.append(planner.PlanItem(mf.id, mf.score.est_gain_bytes, secs))
        chosen = planner.pick(items, max(0.0, budget_s - queue_s), par)
        return {
            "codec": codec.value,
            "profile": profile_name,
            "budget_s": round(budget_s),
            "queue_s": round(queue_s),
            "parallel": par,
            "candidates": len(items),
            "count": len(chosen),
            "file_ids": [it.id for it in chosen],
            "est_s": round(planner.duration(chosen, par)),
            "gain_bytes": sum(it.gain_bytes for it in chosen),
            "approx": approx,
            "media": [by_id[it.id] for it in chosen],
        }

    def _on_progress(self, job_id: int, p: EncodeProgress) -> None:
        self._sample_concurrency(job_id)
        # Progress from the video frames encoded when known (out_time may run
        # ahead with the audio of a badly interleaved source).
        fps, duration = self._video_clock.get(job_id, (0.0, 0.0))
        if p.frame and fps > 0 and duration > 0:
            video_s = p.frame / fps
            p = EncodeProgress(progress=max(0.0, min(1.0, video_s / duration)), out_time_s=video_s,
                               speed=p.speed, eta_s=p.eta_s, frame=p.frame)
        self._out_time[job_id] = p.out_time_s
        # Emit on a >=0.5% change, or at least every 2s, so the bar/ETA stay live
        # on slow encodes (a long video crosses 0.5% only every few minutes).
        last = self._last_progress.get(job_id, -1.0)
        last_t = self._last_progress_t.get(job_id, 0.0)
        now = time.monotonic()
        if p.progress < 1.0 and (p.progress - last) < 0.005 and (now - last_t) < 2.0:
            return
        self._last_progress[job_id] = p.progress
        self._last_progress_t[job_id] = now
        # Speed and time left from our own clock, which stops during pauses
        # (ffmpeg's figures use wall time and are skewed after a pause).
        active = self._active_s(job_id)
        speed_x = p.out_time_s / active if active > 1 else p.speed
        speed = f"{speed_x:.2f}x" if speed_x else None
        model = self._model_s.get(job_id)
        eta = est.remaining_live(model, p.progress, active) if model else p.eta_s
        self._jobs.update(job_id, progress=p.progress, speed=speed, eta_s=eta)
        self._bus.publish({
            "type": "job_progress",
            "job_id": job_id,
            "state": JobState.ENCODING.value,
            "progress": round(p.progress, 4),
            "speed": speed,
            "eta_s": eta,
        })

    def _require(self, job_id: int, expected: JobState) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"job {job_id} not found")
        if job.state is not expected:
            raise ValueError(f"job {job_id} is {job.state.value}, expected {expected.value}")
        return job

    def _set_state(self, job_id: int, state: JobState, **fields) -> None:
        self._jobs.update(job_id, state=state, **fields)
        job = self._jobs.get(job_id)
        payload = {"type": "job_state", "job_id": job_id, "state": state.value}
        if job and job.validation_json and state == JobState.AWAITING_CONFIRMATION:
            payload["validation"] = job.validation_json
        if fields.get("error_message"):
            payload["error"] = fields["error_message"]
        self._bus.publish(payload)
        self._broadcast_queue()

    def has_active(self) -> bool:
        """True if ffmpeg is in use (encoding or full-decode validation)."""
        return bool(self._encoding) or bool(self._validating)

    def _broadcast_queue(self) -> None:
        self._bus.publish({
            "type": "queue",
            "paused": self._paused,
            "stopped": self.is_stopped(),
            "auto": self.auto_status(),
            "running": list(self._encoding.keys()),
            "copying": list(self._copying.keys()),
            "validating": list(self._validating.keys()),
            "staged": [j.id for j in self._jobs.list(state=JobState.READY)],
            "queued": [j.id for j in self._jobs.list(state=JobState.QUEUED)],
            "awaiting": [j.id for j in self._jobs.list(state=JobState.AWAITING_CONFIRMATION)],
        })

    def _space_needed(self, job: Job) -> int:
        """Bytes needed in work_dir: the copy (if any) plus the output."""
        copy = (job.size_src_bytes or 0) if self._copy_enabled() else 0
        return copy + self._estimated_output(job)

    def _cleanup_workdir(self, job: Job) -> None:
        if job.work_dir:
            shutil.rmtree(job.work_dir, ignore_errors=True)


def _probe_bpp(p: ProbeResult) -> float:
    return est.source_bpp(p.size_bytes, p.width, p.height, p.fps, p.duration_s)


def _film_group(mf: MediaFile | None) -> tuple[bool, str]:
    """(is a film, series slug) of a file, for the speed model."""
    c = mf.classification if mf is not None else None
    if c is None:
        return False, ""
    return c.kind is MediaKind.MOVIE, (c.series_slug or "") if c.kind is MediaKind.EPISODE else ""


def _local_minutes() -> int:
    """Minutes since midnight, local time (the schedule is in the user's time)."""
    lt = time.localtime()
    return lt.tm_hour * 60 + lt.tm_min


def encode_input(job: Job) -> Path:
    """The file ffmpeg reads: the copy staged in the work dir, or the original
    itself when the library is local (``copy_to_work`` off, no copy made)."""
    if job.work_dir:
        staged = Path(job.work_dir) / Path(job.source_path).name
        if staged.is_file():
            return staged
    return Path(job.source_path)


def _prune_trash_dirs(trash_file: Path) -> None:
    """Remove the now-empty trash folders above ``trash_file`` (keeps the library)."""
    for anc in trash_file.parents:
        if anc.name == pipeline.TRASH_DIRNAME:
            pipeline.remove_empty_dirs(trash_file.parent, anc.parent)
            return


def _json(obj) -> str:
    import json
    return json.dumps(obj)
