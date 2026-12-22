"""Job queue endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from ..core.enums import JobState
from .common import get_state
from .routes_library import pending_media_ids
from .schemas import BatchRequest, job_to_dict

router = APIRouter(prefix="/api", tags=["jobs"])


def _eligible(req: BatchRequest, request: Request):
    """Files of a selection that would actually be enqueued."""
    repo = get_state(request).scan_repo
    media = []
    if req.file_ids:
        for fid in req.file_ids:
            mf = repo.get_by_id(fid)
            if mf is not None:
                media.append(mf)
    elif req.series_slug is not None:
        if req.season is not None:
            media = repo.list_season_episodes(req.series_slug, req.season)
        else:
            media = repo.list_episodes(req.series_slug)
    elif req.series_slugs:
        for slug in req.series_slugs:
            media += sorted(
                repo.list_episodes(slug),
                key=lambda m: ((m.classification.season or 0) if m.classification else 0,
                               (m.classification.episode or 0) if m.classification else 0),
            )
    # Only actual candidates: not excluded, not already re-encoded, not already
    # in the queue (selecting a whole series again must not double-enqueue).
    pending = pending_media_ids(get_state(request))
    return [
        m for m in media
        if (m.score is None or m.score.excluded_reason is None) and m.reencoded_at is None
        and m.id not in pending
    ]


@router.post("/jobs/batch")
async def create_batch(req: BatchRequest, request: Request):
    state = get_state(request)
    media = _eligible(req, request)
    if not media:
        raise HTTPException(status_code=400, detail="no eligible files in selection")

    try:
        batch_id = state.job_manager.enqueue(
            media, req.codec, req.profile_name, eight_bit=req.eight_bit
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"batch_id": batch_id, "count": len(media)}


@router.post("/jobs/estimate")
async def estimate_batch(req: BatchRequest, request: Request):
    """How long this selection would take to encode, and when it would end."""
    media = _eligible(req, request)
    try:
        return get_state(request).job_manager.estimate_selection(
            media, req.codec, req.profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/jobs")
async def list_jobs(
    request: Request,
    state_filter: str | None = Query(None, alias="state"),
    batch_id: str | None = Query(None),
):
    repo = get_state(request).jobs_repo
    js: JobState | None = None
    if state_filter:
        try:
            js = JobState(state_filter)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid state") from exc
    jobs = repo.list(state=js, batch_id=batch_id)
    mgr = get_state(request).job_manager
    restorable = mgr.restorable_job_ids()
    estimate = mgr.queue_estimate()
    return {
        "jobs": [{**job_to_dict(j), "restorable": j.id in restorable,
                  **({"est": estimate["jobs"][j.id]} if j.id in estimate["jobs"] else {})}
                 for j in jobs],
        "estimate": {k: v for k, v in estimate.items() if k != "jobs"},
        "paused": mgr.is_paused(),
        "stopped": mgr.is_stopped(),
        "auto": mgr.auto_status(),
    }


@router.get("/jobs/{job_id}")
async def get_job(job_id: int, request: Request):
    job = get_state(request).jobs_repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job_to_dict(job)


@router.post("/jobs/pause-all")
async def pause_all_jobs(request: Request):
    """Pause every currently-encoding job."""
    return {"ok": True, "paused": get_state(request).job_manager.pause_all()}


@router.post("/jobs/stop-after-current")
async def stop_after_current(request: Request):
    """Running work finishes; nothing new starts until resume-all."""
    get_state(request).job_manager.stop_after_current()
    return {"ok": True}


@router.post("/jobs/retry-all")
async def retry_all(request: Request):
    """Put every stopped or cancelled job back in the queue."""
    return {"ok": True, "retried": get_state(request).job_manager.retry_all()}


@router.post("/jobs/{job_id}/stop")
async def stop_job(job_id: int, request: Request):
    """Stop one job now (progress lost); it can then be retried or cancelled."""
    state = get_state(request)
    try:
        state.job_manager.stop_job(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: int, request: Request):
    try:
        get_state(request).job_manager.retry(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/stop-now")
async def stop_now(request: Request):
    """Kill running encodes now; their jobs go back to the queue."""
    return {"ok": True, "interrupted": get_state(request).job_manager.stop_now()}


@router.post("/jobs/resume-all")
async def resume_all_jobs(request: Request):
    """Resume every paused job."""
    return {"ok": True, "resumed": get_state(request).job_manager.resume_all()}


@router.post("/jobs/run-now")
async def run_now(request: Request):
    """Start the queue now, ignoring the time window / PC load until it stops."""
    get_state(request).job_manager.run_now()
    return {"ok": True}


@router.post("/jobs/stop-all")
async def stop_all_jobs(request: Request):
    """Force-stop every queued/active/paused job."""
    return {"ok": True, "stopped": get_state(request).job_manager.cancel_all()}


@router.post("/jobs/{job_id}/confirm")
async def confirm_job(job_id: int, request: Request):
    state = get_state(request)
    mgr = state.job_manager
    state.preview.stop_job(job_id)  # release the files before they move
    # Validated: the server's send-back worker replaces the original (one file
    # at a time, even with the browser closed) and refreshes the library cache.
    try:
        job = mgr.request_confirm(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return job_to_dict(job)


@router.post("/jobs/{job_id}/unconfirm")
async def unconfirm_job(job_id: int, request: Request):
    """Withdraw a validation that has not been sent back yet."""
    try:
        get_state(request).job_manager.unconfirm(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/{job_id}/restore")
async def restore_job(job_id: int, request: Request):
    """Undo a replacement: the original comes back from the trash."""
    state = get_state(request)
    try:
        job = await state.job_manager.restore(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"restauration impossible : {exc}") from exc
    if job.media_file_id is not None:
        await state.refresh_media_file(job.media_file_id, reencoded=False)
    return job_to_dict(job)


@router.get("/trash")
async def get_trash(request: Request):
    mgr = get_state(request).job_manager
    return {**mgr.trash_summary(), "items": [e.to_dict() for e in mgr.trash_entries()]}


@router.post("/trash/{entry_id}/restore")
async def restore_trash_entry(entry_id: int, request: Request):
    state = get_state(request)
    entry = state.job_manager._trash.get(entry_id)
    try:
        await state.job_manager.restore_entry(entry_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"restauration impossible : {exc}") from exc
    if entry is not None and entry.media_file_id is not None:
        await state.refresh_media_file(entry.media_file_id, reencoded=False)
    return {"ok": True}


@router.post("/trash/empty")
async def empty_trash(request: Request):
    """Delete every original in the trash now (irreversible)."""
    n, freed = await get_state(request).job_manager.purge_trash(all_items=True)
    return {"ok": True, "deleted": n, "freed_bytes": freed}


@router.post("/jobs/{job_id}/reject")
async def reject_job(job_id: int, request: Request):
    state = get_state(request)
    mgr = state.job_manager
    state.preview.stop_job(job_id)  # release the files before they are deleted
    try:
        mgr.reject(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: int, request: Request):
    get_state(request).preview.stop_job(job_id)
    get_state(request).job_manager.cancel(job_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/pause")
async def pause_job(job_id: int, request: Request):
    try:
        get_state(request).job_manager.pause(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/{job_id}/resume")
async def resume_job(job_id: int, request: Request):
    try:
        get_state(request).job_manager.resume(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/stats")
async def get_stats(request: Request):
    """Cumulative space saved across all completed re-encodes (persistent)."""
    repo = get_state(request).settings_repo
    return {
        "total_gain_bytes": repo.get("total_gain_bytes", 0) or 0,
        "total_encodes_done": repo.get("total_encodes_done", 0) or 0,
    }


@router.post("/jobs/clear")
async def clear_jobs(request: Request):
    """Remove all terminal jobs (done/failed/rejected/cancelled) from the queue."""
    removed = get_state(request).jobs_repo.delete_terminal()
    return {"ok": True, "removed": removed}


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: int, request: Request):
    """Delete a single terminal job. Active jobs must be cancelled first."""
    repo = get_state(request).jobs_repo
    job = repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if not repo.delete(job_id):
        raise HTTPException(status_code=409, detail="job is active; cancel it first")
    return {"ok": True}
