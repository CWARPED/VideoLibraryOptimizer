"""Preview of a finished encode: play it in the browser, compare frames.

Only for jobs waiting for confirmation: both the local copy of the original and
the encode are still in the job's work dir (local disk, fast to read).
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse

from ..core.enums import JobState
from ..core.errors import ProbeError
from ..core.models import ProbeResult
from ..preview.commands import (
    build_frame_command,
    build_keyframe_command,
    build_stream_command,
    build_vtt_command,
    is_text_sub,
    parse_keyframe_output,
)
from ..preview.service import PreviewError
from .common import get_state

router = APIRouter(prefix="/api/jobs/{job_id}/preview", tags=["preview"])

Which = Literal["src", "out"]


def _paths(request: Request, job_id: int) -> dict[str, str]:
    job = get_state(request).jobs_repo.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    if job.state is not JobState.AWAITING_CONFIRMATION or not job.out_path_local:
        raise HTTPException(status_code=409, detail="aperçu disponible seulement avant validation")
    work = Path(job.work_dir) if job.work_dir else Path(job.out_path_local).parent
    paths = {"src": str(work / Path(job.source_path).name), "out": job.out_path_local}
    for p in paths.values():
        if not os.path.isfile(p):
            raise HTTPException(status_code=410, detail="fichiers de travail introuvables")
    return paths


def _probe(request: Request, path: str) -> ProbeResult:
    try:
        return get_state(request).probe_service.probe(path)
    except ProbeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _bit_depth(pix_fmt: str | None) -> int:
    pf = pix_fmt or ""
    for depth in (12, 10):
        if f"p{depth}" in pf or f"{depth}le" in pf or f"{depth}be" in pf:
            return depth
    return 8


def _describe(p: ProbeResult) -> dict:
    return {
        "size_bytes": p.size_bytes,
        "duration_s": p.duration_s,
        "video": {
            "codec": p.vcodec, "width": p.width, "height": p.height,
            "bit_depth": _bit_depth(p.pix_fmt), "hdr": p.is_hdr,
            "bitrate_bps": p.video_bitrate_bps,
        },
        "audio": [
            {"codec": a.codec, "channels": a.channels, "language": a.language,
             "title": a.title, "profile": a.profile}
            for a in p.audio
        ],
        "subs": [
            {"codec": s.codec, "language": s.language, "title": s.title,
             "forced": s.forced, "default": s.default, "text": is_text_sub(s.codec)}
            for s in p.subs
        ],
    }


@router.get("")
async def preview_info(job_id: int, request: Request):
    paths = _paths(request, job_id)
    src, out = await asyncio.gather(
        asyncio.to_thread(_probe, request, paths["src"]),
        asyncio.to_thread(_probe, request, paths["out"]),
    )
    svc = get_state(request).preview
    return {
        "job_id": job_id,
        "src": _describe(src),
        "out": _describe(out),
        "tonemap": await asyncio.to_thread(svc.can_tonemap),
    }


@router.get("/seek")
async def preview_seek(
    job_id: int, request: Request,
    which: Which = "out", t: float = Query(0.0, ge=0), mode: str = "copy",
):
    """Where a stream asked to start at ``t`` really starts.

    A copied video can only start on a keyframe: the player then starts audio
    and subtitles there too, so they stay in sync.
    """
    paths = _paths(request, job_id)
    if mode != "copy" or t <= 0:
        return {"start": t}
    svc = get_state(request).preview
    try:
        out = await svc.run(build_keyframe_command(ffprobe_bin=svc.ffprobe, path=paths[which], t=t))
    except PreviewError:
        return {"start": t}
    return {"start": parse_keyframe_output(out.decode(errors="replace"), t)}


@router.get("/stream")
async def preview_stream(
    job_id: int, request: Request,
    which: Which = "out",
    start: float = Query(0.0, ge=0),
    audio: int = Query(0, ge=-1),
    mode: Literal["copy", "h264"] = "copy",
    burn: int = Query(-1, ge=-1),
):
    paths = _paths(request, job_id)
    state = get_state(request)
    svc = state.preview
    probe = await _probe_async(request, paths[which])
    if burn >= 0 and burn >= len(probe.subs):
        raise HTTPException(status_code=400, detail="piste de sous-titres inconnue")
    if audio >= len(probe.audio):
        raise HTTPException(status_code=400, detail="piste audio inconnue")
    args = build_stream_command(
        ffmpeg_bin=svc.ffmpeg, path=paths[which], start=start,
        audio=audio if audio >= 0 and probe.audio else None,
        mode=mode, vcodec=probe.vcodec,
        burn_sub=burn if burn >= 0 else None,
        tonemap=probe.is_hdr and svc.can_tonemap(),
    )
    return StreamingResponse(
        svc.stream(job_id, args), media_type="video/mp4",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/subs")
async def preview_subs(
    job_id: int, request: Request,
    which: Which = "out", sub: int = Query(0, ge=0), start: float = Query(0.0, ge=0),
):
    paths = _paths(request, job_id)
    svc = get_state(request).preview
    try:
        vtt = await svc.run(build_vtt_command(ffmpeg_bin=svc.ffmpeg, path=paths[which], sub=sub, start=start))
    except PreviewError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(vtt, media_type="text/vtt; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/frame")
async def preview_frame(
    job_id: int, request: Request, which: Which = "out", t: float = Query(0.0, ge=0),
):
    paths = _paths(request, job_id)
    svc = get_state(request).preview
    probe = await _probe_async(request, paths[which])
    args = build_frame_command(
        ffmpeg_bin=svc.ffmpeg, path=paths[which], t=t,
        tonemap=probe.is_hdr and svc.can_tonemap(),
    )
    try:
        png = await svc.run(args, timeout=120)
    except PreviewError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not png:
        raise HTTPException(status_code=416, detail="aucune image à cet instant")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})


async def _probe_async(request: Request, path: str) -> ProbeResult:
    return await asyncio.to_thread(_probe, request, path)
