"""Settings and encode-profile endpoints."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import ffmpeg_dist
from ..config import BUNDLED_FFMPEG_DIR
from ..core.models import EncodeProfile
from ..integrations import service as integration_service
from ..jobs.gaincheck import DEFAULT_MIN_SAVING_PCT
from ..metadata.keywords import DEFAULT_ANIMATION_KEYWORDS
from ..metadata.tmdb import TmdbClient
from ..oscompat import FFMPEG_DOWNLOAD_SUPPORTED, exe_name, ffmpeg_install_hint, platform_name
from .common import get_state
from .schemas import IntegrationTest, ProfileUpdate, SettingsUpdate

router = APIRouter(prefix="/api", tags=["settings"])

_SCORING_KEYS = (
    "weight_overhead", "weight_gain", "gain_ref_gb",
    "min_overhead_ratio", "exclude_dolby_vision", "exclude_hdr10_plus",
)
_KV_KEYS = (
    "tmdb_api_key", "tmdb_enabled", "animation_keywords",
    "max_parallel_encodes", "filename_tag", "rewrite_codec_tags",
    "scan_workers", "trash_days", "copy_to_work", "onboarding_done",
    "language", "auto_confirm", "schedule_enabled", "schedule_start", "schedule_end",
    "pause_when_busy", "busy_sensitivity", "min_saving_pct",
    *integration_service.KEYS, *integration_service.BOOL_KEYS,
)


def _bands_json(repo, content_type: str) -> list[dict]:
    return [
        {"height_min": a, "height_max": b, "bpp_target": c}
        for a, b, c in repo.reference_bands(content_type)
    ]


def _onboarding_done(state) -> bool:
    done = state.settings_repo.get("onboarding_done", None)
    return bool(done) if done is not None else bool(state.scan_repo.list_scan_roots())


@router.get("/settings")
async def get_settings_endpoint(request: Request):
    state = get_state(request)
    repo = state.settings_repo
    s = state.settings
    return {
        "scoring": {
            "weight_overhead": repo.get("weight_overhead", s.weight_overhead),
            "weight_gain": repo.get("weight_gain", s.weight_gain),
            "gain_ref_gb": repo.get("gain_ref_gb", s.gain_ref_gb),
            "min_overhead_ratio": repo.get("min_overhead_ratio", s.min_overhead_ratio),
            "exclude_dolby_vision": repo.get("exclude_dolby_vision", s.exclude_dolby_vision),
            "exclude_hdr10_plus": repo.get("exclude_hdr10_plus", s.exclude_hdr10_plus),
        },
        "reference_bands": _bands_json(repo, "live_action"),
        "animation_bands": _bands_json(repo, "animation"),
        "content_detection": {
            "tmdb_api_key": repo.get("tmdb_api_key", s.tmdb_api_key),
            "tmdb_enabled": repo.get("tmdb_enabled", s.tmdb_enabled),
            "animation_keywords": repo.get("animation_keywords", DEFAULT_ANIMATION_KEYWORDS),
        },
        "encoding": {
            "max_parallel_encodes": repo.get("max_parallel_encodes", s.max_parallel_encodes),
            "filename_tag": repo.get("filename_tag", s.filename_tag),
            "rewrite_codec_tags": repo.get("rewrite_codec_tags", s.rewrite_codec_tags),
            "scan_workers": repo.get("scan_workers", s.scan_workers),
            "copy_to_work": repo.get("copy_to_work", s.copy_to_work),
            "min_saving_pct": repo.get("min_saving_pct", DEFAULT_MIN_SAVING_PCT),
        },
        "trash_days": repo.get("trash_days", s.trash_days),
        "language": repo.get("language", None),
        "automation": {
            "auto_confirm": bool(repo.get("auto_confirm", False)),
            "schedule_enabled": bool(repo.get("schedule_enabled", False)),
            "schedule_start": repo.get("schedule_start", "23:00"),
            "schedule_end": repo.get("schedule_end", "07:00"),
            "pause_when_busy": bool(repo.get("pause_when_busy", False)),
            "busy_sensitivity": repo.get("busy_sensitivity", "normal"),
        },
        "integrations": state.integrations.config(),
        # First-run assistant: done once finished/skipped. Installs that already
        # scanned a library (before the assistant existed) never see it.
        "onboarding_done": _onboarding_done(state),
        "work_dir": repo.get("work_dir", str(s.work_dir)),
        "duration_tolerance_pct": s.duration_tolerance_pct,
    }


@router.put("/settings")
async def update_settings(update: SettingsUpdate, request: Request):
    state = get_state(request)
    repo = state.settings_repo
    data = update.model_dump(exclude_none=True)
    # Replacing without asking is only allowed with a trash to restore from.
    trash_days = data.get("trash_days", repo.get("trash_days", state.settings.trash_days))
    auto = data.get("auto_confirm", repo.get("auto_confirm", False))
    if auto and not trash_days and ("auto_confirm" in data or "trash_days" in data):
        raise HTTPException(
            status_code=400,
            detail="La validation automatique a besoin de la corbeille (au moins 1 jour).",
        )
    for key in (*_SCORING_KEYS, *_KV_KEYS):
        if key in data:
            repo.set(key, data[key])
    if "work_dir" in data:
        wd = Path(data["work_dir"]).expanduser()
        try:
            wd.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(
                status_code=400, detail=f"répertoire de travail invalide: {exc}"
            ) from exc
        repo.set("work_dir", str(wd))
    if "reference_bands" in data:
        repo.replace_reference_bands(
            [(int(a), int(b), float(c)) for a, b, c in data["reference_bands"]], "live_action"
        )
    if "animation_bands" in data:
        repo.replace_reference_bands(
            [(int(a), int(b), float(c)) for a, b, c in data["animation_bands"]], "animation"
        )
    if any(k.startswith(("schedule_", "pause_when_busy", "busy_")) for k in data):
        state.job_manager.automation_tick()  # the new window applies at once
    return {"ok": True, "updated": list(data.keys())}


@router.post("/integrations/test")
async def integration_test(body: IntegrationTest, request: Request):
    """Try to reach Plex / Jellyfin / Sonarr / Radarr, or send a test notification."""
    svc = get_state(request).integrations
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, svc.test, body.target, body.values)


@router.get("/profiles")
async def list_profiles(request: Request):
    repo = get_state(request).settings_repo
    return {
        "profiles": [
            {
                "name": p.name,
                "crf_x265": p.crf_x265, "crf_av1": p.crf_av1,
                "preset_x265": p.preset_x265, "preset_av1": p.preset_av1,
                "floor_x265": p.floor_x265, "floor_av1": p.floor_av1,
                "x265_params": p.x265_params, "svtav1_params": p.svtav1_params,
            }
            for p in repo.list_profiles()
        ]
    }


@router.put("/profiles/{name}")
async def update_profile(name: str, update: ProfileUpdate, request: Request):
    repo = get_state(request).settings_repo
    if repo.get_profile(name) is None:
        raise HTTPException(status_code=404, detail=f"unknown profile: {name}")
    repo.upsert_profile(EncodeProfile(name=name, **update.model_dump()))
    return {"ok": True}


_FFMPEG_UPDATE_SUPPORTED = FFMPEG_DOWNLOAD_SUPPORTED


def _ffmpeg_info_blocking(ffmpeg: str, ffprobe: str | None = None) -> dict:
    """Gather ffmpeg version + remote release info (blocking subprocess/network)."""
    info = ffmpeg_dist.current_info(ffmpeg)
    probe_ok = ffprobe is None or bool(shutil.which(ffprobe) or Path(ffprobe).is_file())
    rel = ffmpeg_dist.latest_release() if _FFMPEG_UPDATE_SUPPORTED else None
    update = None
    if info and info.get("build_date") and rel and rel.get("published_at"):
        remote = rel["published_at"][:10].replace("-", "")
        if remote.isdigit():
            update = remote > info["build_date"]
    return {
        "path": ffmpeg,
        "bundled": Path(ffmpeg).is_file() and Path(ffmpeg).is_absolute(),
        "version": info["version"] if info else None,
        "build_date": info["build_date"] if info else None,
        "latest_published_at": rel["published_at"] if rel else None,
        "update_available": update,
        "update_supported": _FFMPEG_UPDATE_SUPPORTED,
        # found = ffmpeg AND ffprobe usable; encoders_ok = x265 + SVT-AV1 built in.
        "found": bool(info) and probe_ok,
        "encoders_ok": bool(info) and ffmpeg_dist.has_required_encoders(ffmpeg),
        "platform": platform_name(),
        "install_hint": ffmpeg_install_hint(),
    }


@router.get("/ffmpeg")
async def ffmpeg_info(request: Request):
    """Current ffmpeg version + whether a newer build is available."""
    ffmpeg, ffprobe = get_state(request).settings.resolve_binaries()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _ffmpeg_info_blocking, ffmpeg, ffprobe)


@router.post("/ffmpeg/update")
async def ffmpeg_update(request: Request):
    """Download the latest ffmpeg build (refused while an encode is running)."""
    if not _FFMPEG_UPDATE_SUPPORTED:
        raise HTTPException(
            status_code=400,
            detail="Sous Linux, ffmpeg vient du système : mets-le à jour avec ton "
            "gestionnaire de paquets.",
        )
    state = get_state(request)
    if state.job_manager.has_active():
        raise HTTPException(
            status_code=409,
            detail="Un encodage est en cours ; impossible de mettre à jour ffmpeg maintenant.",
        )
    ffmpeg, _ = state.settings.resolve_binaries()
    # Update the copy in use, or (none installed yet) download our own.
    dest = Path(ffmpeg).parent if Path(ffmpeg).is_file() else BUNDLED_FFMPEG_DIR
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(
            None, lambda: ffmpeg_dist.download_latest(dest, force=True)
        )
    except ffmpeg_dist.FfmpegFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    new_ffmpeg = dest / exe_name("ffmpeg")
    state.set_ffmpeg(str(new_ffmpeg), str(dest / exe_name("ffprobe")))
    info = ffmpeg_dist.current_info(str(new_ffmpeg))
    return {"ok": True, "version": info["version"] if info else None}


class TmdbTest(BaseModel):
    api_key: str


@router.post("/tmdb/test")
async def tmdb_test(body: TmdbTest):
    """Check a TMDB API key: {ok: true|false|null} (null = TMDB unreachable)."""
    loop = asyncio.get_running_loop()
    ok = await loop.run_in_executor(None, TmdbClient(body.api_key.strip()).check_key)
    return {"ok": ok}
