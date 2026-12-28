"""Library (movies / series) endpoints.

When ``codec`` and ``profile`` query params are supplied, the estimated output
size, gain and priority score are recomputed on the fly using that profile's
per-codec floor ratio — so the numbers reflect the encode the user is about to
launch. Without them, the cached default estimate is returned.
"""

from __future__ import annotations

import os
import time
from collections import defaultdict

from fastapi import APIRouter, HTTPException, Query, Request

from ..core.enums import Codec, MediaKind
from ..core.models import MediaFile
from ..scoring.score import compute_score
from .common import get_state
from .schemas import (
    ContentTypeUpdate,
    ExcludeRequest,
    PlanRequest,
    exclusion_category,
    media_to_dict,
)

router = APIRouter(prefix="/api", tags=["library"])


def _is_candidate(media_dict: dict) -> bool:
    """A file proposed for re-encode: not excluded and not already re-encoded."""
    return media_dict.get("excluded_reason") is None and not media_dict.get("reencoded")


def pending_media_ids(state) -> set[int]:
    """Files that already have a job in progress (queued … awaiting/confirmed)."""
    return {
        j.media_file_id for j in state.jobs_repo.list()
        if j.media_file_id is not None and not j.state.is_terminal
    }


def selection_media(repo, sel) -> list[MediaFile]:
    """Files named by a selection: ``file_ids``, a series (``series_slug``,
    optionally one ``season``) or several whole series (``series_slugs``)."""
    media: list[MediaFile] = []
    if sel.file_ids:
        for fid in sel.file_ids:
            mf = repo.get_by_id(fid)
            if mf is not None:
                media.append(mf)
    elif sel.series_slug is not None:
        if sel.season is not None:
            media = repo.list_season_episodes(sel.series_slug, sel.season)
        else:
            media = repo.list_episodes(sel.series_slug)
    elif sel.series_slugs:
        for slug in sel.series_slugs:
            media += sorted(
                repo.list_episodes(slug),
                key=lambda m: ((m.classification.season or 0) if m.classification else 0,
                               (m.classification.episode or 0) if m.classification else 0),
            )
    return media


def _annotate_queue(summary: list[dict], state, *, adjust: bool = True) -> None:
    """Add n_queued per series. With ``adjust``, n_candidates / est_gain_bytes
    drop the files already queued (\"à traiter\" = still to enqueue)."""
    queued: dict[str, int] = defaultdict(int)
    queued_cand: dict[str, int] = defaultdict(int)
    queued_gain: dict[str, int] = defaultdict(int)
    for fid in pending_media_ids(state):
        mf = state.scan_repo.get_by_id(fid)
        slug = mf.classification.series_slug if mf and mf.classification else None
        if not slug:
            continue
        queued[slug] += 1
        if mf.is_candidate:
            queued_cand[slug] += 1
            queued_gain[slug] += mf.score.est_gain_bytes if mf.score else 0
    for s in summary:
        slug = s["series_slug"]
        s["n_queued"] = queued.get(slug, 0)
        if adjust:
            s["n_candidates"] = max(0, (s.get("n_candidates") or 0) - queued_cand.get(slug, 0))
            s["est_gain_bytes"] = max(0, (s.get("est_gain_bytes") or 0) - queued_gain.get(slug, 0))


def _est_fields(state, media, codec, profile, samples) -> dict:
    """Encode time of ``media`` on its own ({} without codec/profile)."""
    if not (codec and profile):
        return {}
    secs, approx = state.job_manager.lot_estimate(media, codec, profile, samples)
    return {"est_s": round(secs), "est_approx": approx}


def _parse_codec(value: str | None) -> Codec | None:
    if value is None:
        return None
    try:
        return Codec(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid codec: {value}") from exc


def _rescore(state, media: list[MediaFile], codec: Codec | None, profile: str | None) -> None:
    """Recompute each item's score in place for the chosen codec+profile."""
    if codec is None or not profile:
        return
    cfg = state.scoring_config_for(codec, profile)
    for mf in media:
        if mf.probe is not None:
            mf.score = compute_score(mf.probe, mf.classification, cfg)


@router.get("/movies")
async def list_movies(
    request: Request,
    only_candidates: bool = Query(True),
    limit: int | None = Query(None, ge=1),  # default: the whole library
    offset: int = Query(0, ge=0),
    codec: str | None = Query(None),
    profile: str | None = Query(None),
):
    state = get_state(request)
    cd = _parse_codec(codec)

    if cd and profile:
        # Recompute against the chosen codec/profile, then filter + sort here.
        movies = state.scan_repo.list_movies(only_candidates=False)
        _rescore(state, movies, cd, profile)
        if only_candidates:
            movies = [m for m in movies if m.score and m.is_candidate]
        movies.sort(key=lambda m: (m.score.score if m.score else 0), reverse=True)
        movies = movies[offset:None if limit is None else offset + limit]
    else:
        movies = state.scan_repo.list_movies(
            only_candidates=only_candidates, limit=limit, offset=offset
        )
    samples = state.job_manager.samples()
    return {"movies": [
        {**media_to_dict(m), **_est_fields(state, [m], cd, profile, samples)} for m in movies
    ]}


def _file_category(d: dict) -> str:
    """Map a serialised media file to a map category."""
    if d.get("reencoded"):
        return "reencoded"
    reason = d.get("excluded_reason")
    if reason is None:
        return "candidate"
    return "efficient" if exclusion_category(reason) == "efficient" else "excluded"


def _root_matcher(roots: list[dict]):
    """Return path -> scan root display_path (longest-prefix match), or None."""
    # Longest normalised path first so nested roots win over their parents.
    norm_roots = sorted(
        ((r["path"], r["display_path"]) for r in roots),
        key=lambda t: len(t[0]), reverse=True,
    )

    def match(path: str) -> str | None:
        p = os.path.normcase(os.path.abspath(path))
        for norm, display in norm_roots:
            if p == norm or p.startswith(norm + os.sep):
                return display
        return None

    return match


@router.get("/files")
async def list_all_files(
    request: Request,
    codec: str | None = Query(None),
    profile: str | None = Query(None),
):
    """Every scanned file, flat — for the library map (treemap) view."""
    state = get_state(request)
    media = state.scan_repo.list_all()
    _rescore(state, media, _parse_codec(codec), profile)
    match_root = _root_matcher(state.scan_repo.list_scan_roots())
    files = []
    for mf in media:
        d = media_to_dict(mf)
        d["category"] = _file_category(d)
        d["root"] = match_root(mf.path)
        files.append(d)
    model = state.scoring_config().compress
    # gain_samples: finished encodes the gains are calibrated on (0 = table only).
    return {"files": files, "gain_samples": model.samples if model else 0}


@router.get("/scans")
async def list_scan_roots(request: Request):
    """Scanned root folders persisted across restarts (for map filters)."""
    return {"scans": get_state(request).scan_repo.list_scan_roots()}


@router.get("/excluded")
async def list_excluded(request: Request):
    """Files skipped during scan, with their reason and a UI category."""
    media = get_state(request).scan_repo.list_excluded()
    out = []
    for mf in media:
        if mf.reencoded_at is not None:
            reason, category = "déjà réencodé par l'application", "reencoded"
        else:
            reason = mf.excluded_reason
            category = exclusion_category(reason)
        out.append({
            "id": mf.id,
            "user_excluded": mf.user_excluded,
            "filename": media_to_dict(mf)["filename"],
            "path": mf.path,
            "reason": reason,
            "category": category,
        })
    return {"excluded": out}


@router.post("/media/exclude")
async def exclude_media(req: ExcludeRequest, request: Request):
    """Take files out of the proposals (``excluded``) or put them back. Files
    already re-encoded are left alone; queued jobs are not touched."""
    repo = get_state(request).scan_repo
    media = selection_media(repo, req)
    if req.excluded:
        # Only what is proposed now: files the scoring already skips keep their reason.
        ids = [m.id for m in media if m.is_candidate]
    else:
        ids = [m.id for m in media if m.user_excluded is not None]
    repo.set_user_excluded(ids, "manual" if req.excluded else None)
    return {"ok": True, "count": len(ids), "file_ids": ids}


@router.get("/series")
async def list_series(
    request: Request,
    codec: str | None = Query(None),
    profile: str | None = Query(None),
):
    state = get_state(request)
    cd = _parse_codec(codec)
    if not (cd and profile):
        summary = state.scan_repo.list_series_summary()
        _annotate_queue(summary, state)
        return {"series": summary}

    # Codec/profile-aware aggregation, computed in Python from all episodes.
    episodes = state.scan_repo.list_all_episodes()
    _rescore(state, episodes, cd, profile)
    by_slug: dict[str, list[MediaFile]] = defaultdict(list)
    for ep in episodes:
        slug = ep.classification.series_slug if ep.classification else None
        if slug:
            by_slug[slug].append(ep)

    pending = pending_media_ids(state)
    samples = state.job_manager.samples()
    summary = []
    for slug, eps in by_slug.items():
        candidates = [e for e in eps if e.score and e.is_candidate and e.id not in pending]
        title = next((e.classification.series_title for e in eps if e.classification), slug)
        is_animation = any(
            e.classification and e.classification.content_type == "animation" for e in eps
        )
        is_anime = any(e.classification and e.classification.is_anime for e in eps)
        summary.append({
            "series_slug": slug,
            "series_title": title,
            "n_episodes": len(eps),
            "n_candidates": len(candidates),
            "est_gain_bytes": sum(e.score.est_gain_bytes for e in candidates),
            "top_score": max((e.score.score for e in eps if e.score), default=0),
            "n_done": sum(1 for e in eps if e.reencoded_at is not None),
            "size_bytes": sum(e.size_bytes for e in eps),
            **_est_fields(state, candidates, cd, profile, samples),
            "content_type": "animation" if is_animation else "live_action",
            "is_anime": is_anime,
        })
    summary.sort(key=lambda s: s["est_gain_bytes"], reverse=True)
    _annotate_queue(summary, state, adjust=False)
    return {"series": summary}


# Simple mode: the user picks a goal, the profile follows.
PLAN_PROFILES = {"quality": "Light", "space": "Compact"}


@router.post("/plan")
async def plan_encodes(req: PlanRequest, request: Request):
    """Simple mode: the files that free the most space within a time budget
    (films and episodes together, best yield first). Nothing is queued: the
    answer's ``file_ids`` go to ``POST /api/jobs/batch``."""
    state = get_state(request)
    profile = PLAN_PROFILES[req.goal]
    media = [*state.scan_repo.list_movies(only_candidates=False),
             *state.scan_repo.list_all_episodes()]
    _rescore(state, media, req.codec, profile)
    pending = pending_media_ids(state)
    eligible = [m for m in media if m.score and m.is_candidate and m.id not in pending]
    try:
        plan = state.job_manager.plan(eligible, req.codec, profile, req.budget_s)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    chosen = plan.pop("media")
    kinds = [m.classification.kind if m.classification else None for m in chosen]
    plan["n_movies"] = sum(1 for k in kinds if k is MediaKind.MOVIE)
    plan["n_episodes"] = sum(1 for k in kinds if k is MediaKind.EPISODE)
    plan["goal"] = req.goal
    return plan


@router.delete("/movies")
async def clear_movies(request: Request):
    """Clear the cached movie rows (files on disk are untouched; a rescan repopulates)."""
    removed = get_state(request).scan_repo.delete_by_kind(MediaKind.MOVIE)
    return {"ok": True, "removed": removed}


@router.delete("/series")
async def clear_series(request: Request):
    """Clear the cached series/episode rows (files on disk are untouched)."""
    removed = get_state(request).scan_repo.delete_by_kind(MediaKind.EPISODE)
    return {"ok": True, "removed": removed}


@router.post("/media/{file_id}/content_type")
async def set_content_type(file_id: int, update: ContentTypeUpdate, request: Request):
    """Manually override a file's content type (locked from re-scan) + rescore."""
    state = get_state(request)
    repo = state.scan_repo
    mf = repo.get_by_id(file_id)
    if mf is None:
        raise HTTPException(status_code=404, detail="media not found")
    ct = update.content_type
    if ct not in ("animation", "live_action"):
        raise HTTPException(status_code=400, detail="invalid content_type")
    is_anime = update.is_anime and ct == "animation"

    repo.set_content_type(file_id, ct, is_anime=is_anime, source="manual")
    # Recompute the score against the new content type.
    mf = repo.get_by_id(file_id)
    if mf and mf.probe is not None:
        mf.score = compute_score(mf.probe, mf.classification, state.scoring_config())
        repo.upsert(mf, time.time())
    return media_to_dict(repo.get_by_id(file_id))


@router.get("/series/{slug}")
async def get_series(
    slug: str,
    request: Request,
    codec: str | None = Query(None),
    profile: str | None = Query(None),
):
    state = get_state(request)
    episodes = state.scan_repo.list_episodes(slug)
    if not episodes:
        raise HTTPException(status_code=404, detail=f"no series '{slug}'")
    _rescore(state, episodes, _parse_codec(codec), profile)

    pending = pending_media_ids(state)
    cd, samples = _parse_codec(codec), state.job_manager.samples()
    seasons: dict[int, list] = {}
    todo: dict[int, list[MediaFile]] = defaultdict(list)  # still to enqueue, per season
    for ep in episodes:
        season = ep.classification.season if ep.classification else None
        key = season if season is not None else -1
        d = media_to_dict(ep)
        d["in_queue"] = ep.id in pending
        seasons.setdefault(key, []).append(d)
        if _is_candidate(d) and not d["in_queue"]:
            todo[key].append(ep)

    series_title = next(
        (e.classification.series_title for e in episodes if e.classification), slug
    )
    return {
        "slug": slug,
        "series_title": series_title,
        "seasons": [
            {
                "season": season if season != -1 else None,
                "episodes": eps,
                # "à traiter": proposed for re-encode and not queued yet.
                "n_candidates": sum(1 for e in eps if _is_candidate(e) and not e["in_queue"]),
                "est_gain_bytes": sum(e["est_gain_bytes"] or 0 for e in eps
                                      if _is_candidate(e) and not e["in_queue"]),
                "n_queued": sum(1 for e in eps if e["in_queue"]),
                "n_done": sum(1 for e in eps if e["reencoded"]),
                "size_bytes": sum(e["size_bytes"] or 0 for e in eps),
                **_est_fields(state, todo[season], cd, profile, samples),
            }
            for season, eps in sorted(seasons.items())
        ],
        **_est_fields(state, [m for ms in todo.values() for m in ms], cd, profile, samples),
    }
