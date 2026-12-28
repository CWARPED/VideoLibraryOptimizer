"""API smoke tests with a temporary DB (no ffmpeg needed)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vlo.config import Settings
from vlo.core.enums import MediaKind
from vlo.core.models import Classification, MediaFile, ProbeResult, ScoreResult
from vlo.deps import build_app_state
from vlo.main import create_app


@pytest.fixture
def client(tmp_path: Path):
    # Starlette's TestClient connects as host "testclient": treat it like the PC.
    settings = Settings(queue_manual_start=False, db_path=tmp_path / "api.db", work_dir=tmp_path / "work",
                        trusted_hosts=["testclient"])
    state = build_app_state(settings)
    app = create_app(state)
    with TestClient(app) as c:
        yield c, state
    state.db.close()


def _add_movie(state, path="/lib/Big.Movie.1080p.mkv", excluded=None, reencoded=False) -> int:
    probe = ProbeResult(
        path=path, size_bytes=8_000_000_000, duration_s=3600.0, width=1920, height=1080,
        fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
        video_bitrate_bps=15_000_000, overall_bitrate_bps=15_000_000, raw_json="{}",
    )
    mf = MediaFile(
        id=None, path=path, size_bytes=8_000_000_000, mtime=1.0, probe=probe,
        classification=Classification(kind=MediaKind.MOVIE, title="Big Movie"),
        score=ScoreResult(bpp_real=0.3, bpp_target=0.045, overhead_ratio=6.0,
                          est_out_bytes=4_000_000_000, est_gain_bytes=4_000_000_000,
                          score=85.0, excluded_reason=excluded),
        reencoded_at=123.0 if reencoded else None,
    )
    return state.scan_repo.upsert(mf, 1.0)


def test_health(client):
    c, _ = client
    assert c.get("/api/health").json() == {"status": "ok"}


def test_default_profiles_present(client):
    c, _ = client
    names = {p["name"] for p in c.get("/api/profiles").json()["profiles"]}
    assert names == {"Archive", "Light", "Balanced", "Compact", "Mini", "Extreme"}


def test_settings_roundtrip(client):
    c, _ = client
    assert c.get("/api/settings").json()["scoring"]["weight_gain"] == 0.5
    r = c.put("/api/settings", json={"weight_gain": 0.7})
    assert r.status_code == 200
    assert c.get("/api/settings").json()["scoring"]["weight_gain"] == 0.7


def test_movies_listing_and_candidate_filter(client):
    c, state = client
    _add_movie(state, "/lib/Good.mkv")
    _add_movie(state, "/lib/Eff.mkv", excluded="already efficient")
    candidates = c.get("/api/movies").json()["movies"]
    assert len(candidates) == 1
    all_movies = c.get("/api/movies?only_candidates=false").json()["movies"]
    assert len(all_movies) == 2


def test_scan_invalid_dir(client):
    c, _ = client
    r = c.post("/api/scan", json={"root_path": "/does/not/exist", "force": False})
    assert r.status_code == 400


def test_scan_status_lists_sessions(client):
    c, state = client
    assert c.get("/api/scan/status").json() == {"scans": []}
    from vlo.deps import ScanSession
    state.scans["abc123"] = ScanSession(id="abc123", root="/lib", total=10, done=4)
    scans = c.get("/api/scan/status").json()["scans"]
    assert scans[0]["scan_id"] == "abc123"
    assert scans[0]["root"] == "/lib"
    assert scans[0]["running"] is True


def test_scan_cancel_by_id(client):
    c, state = client
    from vlo.deps import ScanSession
    state.scans["abc123"] = ScanSession(id="abc123", root="/lib")
    assert c.post("/api/scan/cancel/abc123").status_code == 200
    assert state.scans["abc123"].cancel is True
    assert c.post("/api/scan/cancel/nope").status_code == 404


def _lib(*parts: str) -> str:
    """Absolute library path in the host OS's native form (D:\\... or /srv/...)."""
    base = "D:\\" if os.name == "nt" else "/srv/"
    return base + os.sep.join(parts)


def test_files_flat_listing_with_categories_and_roots(client):
    c, state = client
    _add_movie(state, _lib("Films", "Candidate.mkv"))
    _add_movie(state, _lib("Films", "Efficient.mkv"), excluded="already efficient")
    _add_movie(state, _lib("Films", "DoVi.mkv"), excluded="dolby vision source")
    _add_movie(state, _lib("Autre", "Done.mkv"), reencoded=True)
    state.scan_repo.record_scan_root(_lib("Films"), now=1.0, total=3)

    files = {f["path"]: f for f in c.get("/api/files").json()["files"]}
    assert len(files) == 4
    assert files[_lib("Films", "Candidate.mkv")]["category"] == "candidate"
    assert files[_lib("Films", "Efficient.mkv")]["category"] == "efficient"
    assert files[_lib("Films", "DoVi.mkv")]["category"] == "excluded"
    assert files[_lib("Autre", "Done.mkv")]["category"] == "reencoded"
    # Root matching: files under the recorded root get its display path.
    assert files[_lib("Films", "Candidate.mkv")]["root"] == _lib("Films")
    assert files[_lib("Autre", "Done.mkv")]["root"] is None


def test_scans_lists_persisted_roots(client):
    c, state = client
    assert c.get("/api/scans").json() == {"scans": []}
    state.scan_repo.record_scan_root(_lib("Films"), now=1.0, total=10)
    state.scan_repo.record_scan_root(_lib("Films"), now=2.0, total=12)  # upsert
    scans = c.get("/api/scans").json()["scans"]
    assert len(scans) == 1
    assert scans[0]["display_path"] == _lib("Films")
    assert scans[0]["last_total"] == 12
    assert scans[0]["last_scanned_at"] == 2.0
    assert scans[0]["first_scanned_at"] == 1.0


def test_batch_requires_eligible_files(client):
    c, _ = client
    r = c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light",
                                        "file_ids": [999]})
    assert r.status_code == 400


def test_batch_creates_jobs(client):
    c, state = client
    fid = _add_movie(state, "/lib/Big.Movie.1080p.mkv")
    r = c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light",
                                        "file_ids": [fid]})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    jobs = c.get("/api/jobs").json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["codec"] == "X265"
    assert jobs[0]["crf"] == 20  # Light x265


def test_unknown_profile_rejected(client):
    c, state = client
    fid = _add_movie(state)
    r = c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Nope",
                                        "file_ids": [fid]})
    assert r.status_code == 400


def test_estimate_depends_on_codec_and_profile(client):
    c, state = client
    _add_movie(state, "/lib/Big.Movie.1080p.mkv")
    # Same codec, two profiles: Mini (CRF 28, compressed) must estimate a smaller
    # output -> a larger gain than Archive (CRF 18, high quality).
    archive = c.get("/api/movies?codec=X265&profile=Archive").json()["movies"][0]
    mini = c.get("/api/movies?codec=X265&profile=Mini").json()["movies"][0]
    assert mini["est_gain_bytes"] > archive["est_gain_bytes"]
    assert mini["est_out_bytes"] < archive["est_out_bytes"]


def test_work_dir_setting_roundtrip(client, tmp_path):
    c, state = client
    new_wd = tmp_path / "custom_work"
    r = c.put("/api/settings", json={"work_dir": str(new_wd)})
    assert r.status_code == 200
    assert new_wd.exists()  # directory was created
    assert c.get("/api/settings").json()["work_dir"] == str(new_wd)
    # The manager picks it up dynamically.
    assert state.job_manager._work_dir() == new_wd


def test_exclusion_category():
    from vlo.api.schemas import exclusion_category
    assert exclusion_category("probe failed: boom") == "unreadable"
    assert exclusion_category("scan error: X") == "unreadable"
    assert exclusion_category("unreadable video stream") == "unreadable"
    assert exclusion_category("unknown bitrate/resolution") == "unreadable"
    assert exclusion_category("Dolby Vision (excluded by default)") == "dolby_vision"
    assert exclusion_category("HDR10+ (excluded by default)") == "hdr10_plus"
    assert exclusion_category("already efficient") == "efficient"
    assert exclusion_category("no estimated gain") == "efficient"
    assert exclusion_category(None) == "other"


def test_excluded_endpoint_lists_skipped_with_categories(client):
    c, state = client
    _add_movie(state, "/lib/Good.mkv")  # candidate, not excluded
    _add_movie(state, "/lib/Corrupt.mkv", excluded="probe failed: EBML")
    _add_movie(state, "/lib/DV.mkv", excluded="Dolby Vision (excluded by default)")
    _add_movie(state, "/lib/Eff.mkv", excluded="already efficient")

    excluded = c.get("/api/excluded").json()["excluded"]
    by_name = {e["filename"]: e for e in excluded}
    assert "Good.mkv" not in by_name  # candidates are not in the excluded list
    assert by_name["Corrupt.mkv"]["category"] == "unreadable"
    assert by_name["DV.mkv"]["category"] == "dolby_vision"
    assert by_name["Eff.mkv"]["category"] == "efficient"
    assert by_name["Corrupt.mkv"]["reason"] == "probe failed: EBML"


def test_content_type_override_rescore(client):
    c, state = client
    fid = _add_movie(state, "/lib/Mystery.1080p.mkv")
    before = c.get("/api/movies?only_candidates=false").json()["movies"][0]
    assert before["content_type"] == "live_action"

    r = c.post(f"/api/media/{fid}/content_type",
               json={"content_type": "animation", "is_anime": True})
    assert r.status_code == 200
    body = r.json()
    assert body["content_type"] == "animation"
    assert body["is_anime"] is True
    # Lower animation target -> overhead recomputed higher than before.
    assert body["overhead_ratio"] > before["overhead_ratio"]


def test_content_type_manual_override_persists_after_rescore(client):
    c, state = client
    fid = _add_movie(state)
    c.post(f"/api/media/{fid}/content_type", json={"content_type": "animation"})
    mf = state.scan_repo.get_by_id(fid)
    assert mf.classification.content_source == "manual"
    assert mf.classification.content_type == "animation"


def test_settings_exposes_animation_bands_and_tmdb(client):
    c, _ = client
    s = c.get("/api/settings").json()
    assert len(s["animation_bands"]) == 6
    assert len(s["reference_bands"]) == 6
    assert s["animation_bands"][2]["bpp_target"] < s["reference_bands"][2]["bpp_target"]
    assert "tmdb_api_key" in s["content_detection"]


def test_settings_update_tmdb_and_bands(client):
    c, _ = client
    r = c.put("/api/settings", json={
        "tmdb_api_key": "abc123", "tmdb_enabled": True,
        "animation_bands": [[0, 1080, 0.02], [1081, 100000, 0.015]],
    })
    assert r.status_code == 200
    s = c.get("/api/settings").json()
    assert s["content_detection"]["tmdb_api_key"] == "abc123"
    assert len(s["animation_bands"]) == 2


def test_queue_clear_and_delete(client):
    c, state = client
    from vlo.core.enums import Codec, JobState
    from vlo.core.models import Job
    jid_done = state.jobs_repo.create(Job(
        id=None, media_file_id=None, source_path="/x/a.mkv", codec=Codec.X265,
        profile_name="Light", crf=20, preset="slow", state=JobState.QUEUED,
        created_at=1.0))
    state.jobs_repo.update(jid_done, state=JobState.DONE)
    jid_active = state.jobs_repo.create(Job(
        id=None, media_file_id=None, source_path="/x/b.mkv", codec=Codec.X265,
        profile_name="Light", crf=20, preset="slow", state=JobState.QUEUED,
        created_at=2.0))

    # Cannot delete an active (queued) job.
    assert c.request("DELETE", f"/api/jobs/{jid_active}").status_code == 409
    # Can delete a terminal job.
    assert c.request("DELETE", f"/api/jobs/{jid_done}").status_code == 200
    assert c.get(f"/api/jobs/{jid_done}").status_code == 404

    # Clear removes terminal jobs only.
    state.jobs_repo.update(jid_active, state=JobState.FAILED)
    cleared = c.post("/api/jobs/clear").json()
    assert cleared["removed"] == 1
    assert len(c.get("/api/jobs").json()["jobs"]) == 0


def test_content_resolver_respects_manual_and_keyword(client):
    _c, state = client
    from vlo.core.models import Classification
    # Manual override on an existing row must be preserved (no TMDB key set).
    fid = _add_movie(state, "/lib/Forced.mkv")
    state.scan_repo.set_content_type(fid, "animation", is_anime=True, source="manual")
    resolve = state.make_content_resolver()
    ct, anime, src = resolve("/lib/Forced.mkv", Classification(kind=MediaKind.MOVIE, title="Forced"))
    assert (ct, anime, src) == ("animation", True, "manual")

    # Keyword fallback when path looks like animation and no TMDB.
    ct2, _, src2 = resolve(
        "/lib/Anime/New Show.mkv", Classification(kind=MediaKind.MOVIE, title="New Show")
    )
    assert ct2 == "animation" and src2 == "keyword"

    # Default otherwise.
    ct3, _, src3 = resolve(
        "/lib/Films/Plain.mkv", Classification(kind=MediaKind.MOVIE, title="Plain")
    )
    assert ct3 == "live_action" and src3 == "default"


def test_clear_movies_cache_removes_movie_rows(client):
    c, state = client
    fid = _add_movie(state, "/lib/Wipe.mkv")
    r = c.delete("/api/movies")
    assert r.status_code == 200
    assert r.json()["removed"] == 1
    assert state.scan_repo.get_by_id(fid) is None
    assert c.get("/api/movies").json()["movies"] == []


def test_reencoded_not_proposed_but_indicated(client):
    c, state = client
    _add_movie(state, "/lib/Fresh.mkv")  # candidate
    fid = _add_movie(state, "/lib/Done.mkv", reencoded=True)  # already re-encoded

    # Not proposed among candidates.
    cands = c.get("/api/movies").json()["movies"]
    assert {m["filename"] for m in cands} == {"Fresh.mkv"}

    # Visible (with the flag) when listing everything.
    allm = {m["filename"]: m for m in c.get("/api/movies?only_candidates=false").json()["movies"]}
    assert allm["Done.mkv"]["reencoded"] is True
    assert allm["Fresh.mkv"]["reencoded"] is False

    # Surfaced in the excluded list under the 'reencoded' category.
    ex = c.get("/api/excluded").json()["excluded"]
    done = next(e for e in ex if e["filename"] == "Done.mkv")
    assert done["category"] == "reencoded"

    # Cannot be enqueued again.
    r = c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light",
                                        "file_ids": [fid]})
    assert r.status_code == 400


def test_stats_endpoint(client):
    c, state = client
    assert c.get("/api/stats").json() == {"total_gain_bytes": 0, "total_encodes_done": 0}
    # Simulate two completed encodes accumulating persistent gain.
    state.settings_repo.set("total_gain_bytes", 5_000_000_000)
    state.settings_repo.set("total_encodes_done", 2)
    s = c.get("/api/stats").json()
    assert s["total_gain_bytes"] == 5_000_000_000
    assert s["total_encodes_done"] == 2


def test_logs_endpoint(client):
    c, _ = client
    import logging
    logging.getLogger("vlo.test").warning("hello-from-test")
    logs = c.get("/api/logs?level=WARNING").json()["logs"]
    assert any("hello-from-test" in r["message"] for r in logs)


def test_ffmpeg_info(client, monkeypatch):
    c, _ = client
    from vlo import ffmpeg_dist
    from vlo.api import routes_settings
    monkeypatch.setattr(routes_settings, "_FFMPEG_UPDATE_SUPPORTED", True)
    monkeypatch.setattr(ffmpeg_dist, "current_info", lambda p: {"version": "n7.1", "build_date": "20260101"})
    monkeypatch.setattr(ffmpeg_dist, "latest_release", lambda: {"published_at": "2026-06-04T00:00:00Z", "tag": "latest"})
    monkeypatch.setattr(ffmpeg_dist, "update_available", lambda p: True)
    d = c.get("/api/ffmpeg").json()
    assert d["version"] == "n7.1"
    assert d["update_available"] is True
    assert d["latest_published_at"].startswith("2026-06-04")


def test_ffmpeg_update_refused_while_encoding(client, monkeypatch):
    c, state = client
    from vlo.api import routes_settings
    monkeypatch.setattr(routes_settings, "_FFMPEG_UPDATE_SUPPORTED", True)
    monkeypatch.setattr(state.job_manager, "has_active", lambda: True)
    r = c.post("/api/ffmpeg/update")
    assert r.status_code == 409


def test_ffmpeg_system_managed_off_windows(client, monkeypatch):
    """Outside Windows ffmpeg comes from the system: no remote check, no update."""
    c, _ = client
    from vlo import ffmpeg_dist
    from vlo.api import routes_settings
    monkeypatch.setattr(routes_settings, "_FFMPEG_UPDATE_SUPPORTED", False)
    monkeypatch.setattr(ffmpeg_dist, "current_info", lambda p: {"version": "7.1", "build_date": None})

    def no_network():
        raise AssertionError("must not query BtbN off Windows")

    monkeypatch.setattr(ffmpeg_dist, "latest_release", no_network)
    d = c.get("/api/ffmpeg").json()
    assert d["update_supported"] is False
    assert d["update_available"] is None
    assert c.post("/api/ffmpeg/update").status_code == 400


def test_pause_resume_invalid_state_returns_409(client):
    c, _ = client
    # Unknown / non-encoding job cannot be paused or resumed.
    assert c.post("/api/jobs/999999/pause").status_code == 409
    assert c.post("/api/jobs/999999/resume").status_code == 409


def test_global_job_controls_smoke(client):
    c, _ = client
    assert c.post("/api/jobs/pause-all").json() == {"ok": True, "paused": 0}
    assert c.post("/api/jobs/resume-all").json() == {"ok": True, "resumed": 0}
    assert c.post("/api/jobs/stop-all").json() == {"ok": True, "stopped": 0}


def test_confirm_queues_for_send_back_and_can_be_withdrawn(client):
    from vlo.core.enums import Codec, JobState
    from vlo.core.models import Job

    c, state = client
    state.job_manager._sendback_hold = True  # observe CONFIRMED before the worker runs
    jid = state.jobs_repo.create(Job(
        id=None, media_file_id=None, source_path="/lib/Film.mkv", codec=Codec.X265,
        profile_name="Light", crf=20, preset="slow",
    ))
    state.jobs_repo.update(jid, state=JobState.AWAITING_CONFIRMATION)
    r = c.post(f"/api/jobs/{jid}/confirm")
    assert r.status_code == 200 and r.json()["state"] == "CONFIRMED"
    assert c.post(f"/api/jobs/{jid}/confirm").status_code == 409
    assert c.post(f"/api/jobs/{jid}/unconfirm").status_code == 200
    assert state.jobs_repo.get(jid).state is JobState.AWAITING_CONFIRMATION
    assert c.post(f"/api/jobs/{jid}/unconfirm").status_code == 409


def test_estimate_endpoint_and_queue_estimate(client):
    c, state = client
    fid = _add_movie(state)
    r = c.post("/api/jobs/estimate", json={"codec": "X265", "profile_name": "Light", "file_ids": [fid]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["count"] == 1 and d["lot_s"] > 0 and d["approx"] is True
    assert d["files"][0]["id"] == fid
    excluded = _add_movie(state, path="/lib/Other.mkv", excluded="already efficient")
    r = c.post("/api/jobs/estimate", json={"codec": "X265", "profile_name": "Light", "file_ids": [excluded]})
    assert r.json()["count"] == 0
    q = c.get("/api/jobs").json()
    assert q["estimate"]["finish_in_s"] == 0 and "parallel" in q["estimate"]


def _add_episode(state, series, season, ep, *, excluded=None):
    path = f"/lib/{series}/S{season:02d}E{ep:02d}.mkv"
    probe = ProbeResult(
        path=path, size_bytes=1_000_000_000, duration_s=1300.0, width=1920, height=1080,
        fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
        video_bitrate_bps=8_000_000, overall_bitrate_bps=8_000_000, raw_json="{}",
    )
    mf = MediaFile(
        id=None, path=path, size_bytes=1_000_000_000, mtime=1.0, probe=probe,
        classification=Classification(kind=MediaKind.EPISODE, title=series, series_slug=series.lower(),
                                      series_title=series, season=season, episode=ep),
        score=ScoreResult(bpp_real=0.2, bpp_target=0.05, overhead_ratio=4.0,
                          est_out_bytes=300_000_000, est_gain_bytes=700_000_000,
                          score=60.0, excluded_reason=excluded),
    )
    return state.scan_repo.upsert(mf, 1.0)


def test_encode_whole_series_skips_queued_and_ineligible(client):
    c, state = client
    state.job_manager.stop_after_current()  # keep jobs QUEUED, nothing starts
    for ep in (1, 2):
        _add_episode(state, "Alpha", 1, ep)
    _add_episode(state, "Alpha", 2, 1, excluded="already efficient")
    _add_episode(state, "Beta", 1, 1)
    # One episode already queued on its own.
    first = state.scan_repo.list_episodes("alpha")[0].id
    assert c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light",
                                           "file_ids": [first]}).json()["count"] == 1

    body = {"codec": "X265", "profile_name": "Light", "series_slugs": ["alpha", "beta"]}
    assert c.post("/api/jobs/estimate", json=body).json()["count"] == 2
    assert c.post("/api/jobs/batch", json=body).json()["count"] == 2
    assert c.post("/api/jobs/batch", json=body).status_code == 400  # all queued now

    s = c.get("/api/series/alpha").json()
    s1 = s["seasons"][0]
    assert s1["n_queued"] == 2 and s1["n_candidates"] == 0 and s1["size_bytes"] == 2_000_000_000
    assert all(e["in_queue"] for e in s1["episodes"])
    listing = {x["series_slug"]: x for x in c.get("/api/series").json()["series"]}
    assert listing["alpha"]["n_queued"] == 2 and listing["alpha"]["n_candidates"] == 0
    assert listing["beta"]["n_queued"] == 1 and listing["beta"]["est_gain_bytes"] == 0
    rescored = {x["series_slug"]: x for x in
                c.get("/api/series?codec=X265&profile=Light").json()["series"]}
    assert rescored["alpha"]["n_queued"] == 2  # (rescoring may revive the excluded one)
    assert rescored["beta"]["est_gain_bytes"] == 0 and rescored["beta"]["est_s"] == 0


def test_series_carry_time_estimates(client):
    c, state = client
    for ep in (1, 2, 3):
        _add_episode(state, "Gamma", 1, ep)
    _add_episode(state, "Gamma", 2, 1)
    d = c.get("/api/series/gamma?codec=X265&profile=Light").json()
    s1, s2 = d["seasons"]
    assert s1["est_s"] > s2["est_s"] > 0 and s1["est_approx"] is True
    assert d["est_s"] >= s1["est_s"]
    listing = {x["series_slug"]: x for x in
               c.get("/api/series?codec=X265&profile=Light").json()["series"]}
    assert listing["gamma"]["est_s"] == d["est_s"]
    assert "est_s" not in c.get("/api/series/gamma").json()["seasons"][0]


def test_movies_carry_time_estimates(client):
    c, state = client
    for name, dur in (("Short", 3000.0), ("Long", 9000.0)):
        path = f"/lib/{name}.mkv"
        state.scan_repo.upsert(MediaFile(
            id=None, path=path, size_bytes=9_000_000_000, mtime=1.0,
            probe=ProbeResult(
                path=path, size_bytes=9_000_000_000, duration_s=dur, width=1920, height=1080,
                fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
                video_bitrate_bps=20_000_000, overall_bitrate_bps=20_000_000, raw_json="{}",
            ),
            classification=Classification(kind=MediaKind.MOVIE, title=name),
            score=ScoreResult(bpp_real=0.4, bpp_target=0.05, overhead_ratio=8.0,
                              est_out_bytes=2_000_000_000, est_gain_bytes=7_000_000_000,
                              score=80.0),
        ), 1.0)
    movies = {m["title"]: m for m in
              c.get("/api/movies?codec=X265&profile=Light").json()["movies"]}
    assert movies["Long"]["est_s"] == pytest.approx(3 * movies["Short"]["est_s"], abs=3)
    assert movies["Short"]["est_s"] > 0 and movies["Short"]["est_approx"] is True
    assert all("est_s" not in m for m in c.get("/api/movies").json()["movies"])


def test_movies_list_is_not_capped(client):
    c, state = client
    n = 620
    for i in range(n):
        path = f"/lib/M{i}.mkv"
        state.scan_repo.upsert(MediaFile(
            id=None, path=path, size_bytes=9_000_000_000, mtime=1.0,
            probe=ProbeResult(
                path=path, size_bytes=9_000_000_000, duration_s=6000.0, width=1920, height=1080,
                fps=24.0, vcodec="h264", pix_fmt="yuv420p", is_hdr=False, is_dolby_vision=False,
                video_bitrate_bps=20_000_000, overall_bitrate_bps=20_000_000, raw_json="{}",
            ),
            classification=Classification(kind=MediaKind.MOVIE, title=f"M{i}"),
            score=ScoreResult(bpp_real=0.4, bpp_target=0.05, overhead_ratio=8.0,
                              est_out_bytes=2_000_000_000, est_gain_bytes=7_000_000_000,
                              score=80.0),
        ), 1.0)
    assert len(c.get("/api/movies").json()["movies"]) == n
    assert len(c.get("/api/movies?codec=X265&profile=Light").json()["movies"]) == n
    page = c.get("/api/movies?codec=X265&profile=Light&limit=50&offset=600").json()["movies"]
    assert len(page) == 20


def test_copy_to_work_setting_roundtrip(client):
    c, _ = client
    assert c.get("/api/settings").json()["encoding"]["copy_to_work"] is True
    assert c.put("/api/settings", json={"copy_to_work": False}).status_code == 200
    assert c.get("/api/settings").json()["encoding"]["copy_to_work"] is False


def test_onboarding_flag(client):
    c, _ = client
    assert c.get("/api/settings").json()["onboarding_done"] is False  # fresh install
    assert c.put("/api/settings", json={"onboarding_done": True}).status_code == 200
    assert c.get("/api/settings").json()["onboarding_done"] is True


def test_onboarding_skipped_for_existing_installs(client, tmp_path):
    c, state = client
    lib = tmp_path / "lib"
    lib.mkdir()
    state.scan_repo.record_scan_root(str(lib), 1.0, 3)
    assert c.get("/api/settings").json()["onboarding_done"] is True


def test_ffmpeg_download_installs_our_copy_and_rebinds(client, tmp_path, monkeypatch):
    from vlo import config, ffmpeg_dist
    from vlo.api import routes_settings
    from vlo.oscompat import exe_name

    c, state = client
    bundled = tmp_path / "ff" / "bin"
    monkeypatch.setattr(routes_settings, "BUNDLED_FFMPEG_DIR", bundled)
    monkeypatch.setattr(config, "BUNDLED_FFMPEG_DIR", bundled)
    monkeypatch.setattr(routes_settings, "_FFMPEG_UPDATE_SUPPORTED", True)
    state.settings.ffmpeg_path, state.settings.ffprobe_path = "ffmpeg-absent-x", "ffprobe-absent-x"

    def fake_download(dest, force=False):
        dest.mkdir(parents=True, exist_ok=True)
        for n in ("ffmpeg", "ffprobe"):
            (dest / exe_name(n)).write_text("bin")
        return dest / exe_name("ffmpeg")
    monkeypatch.setattr(ffmpeg_dist, "download_latest", fake_download)
    monkeypatch.setattr(ffmpeg_dist, "current_info", lambda p: {"version": "7.1", "build_date": None})
    r = c.post("/api/ffmpeg/update")
    assert r.status_code == 200, r.text
    assert state.job_manager._ffmpeg == str(bundled / exe_name("ffmpeg"))
    assert state.probe_service._ffprobe == str(bundled / exe_name("ffprobe"))
    assert state.preview.ffmpeg == str(bundled / exe_name("ffmpeg"))


def test_bundled_ffmpeg_found_when_not_on_path(tmp_path, monkeypatch):
    from vlo import config
    from vlo.config import Settings
    from vlo.oscompat import exe_name

    bundled = tmp_path / "bin"
    bundled.mkdir()
    for n in ("ffmpeg", "ffprobe"):
        (bundled / exe_name(n)).write_text("x")
    monkeypatch.setattr(config, "BUNDLED_FFMPEG_DIR", bundled)
    monkeypatch.setattr(config.shutil, "which", lambda _p: None)
    assert Settings().resolve_binaries() == (str(bundled / exe_name("ffmpeg")),
                                             str(bundled / exe_name("ffprobe")))


def test_tmdb_test_endpoint(client, monkeypatch):
    from vlo.metadata import tmdb

    c, _ = client
    monkeypatch.setattr(tmdb.TmdbClient, "check_key", lambda self: self._api_key == "good")
    assert c.post("/api/tmdb/test", json={"api_key": " good "}).json() == {"ok": True}
    assert c.post("/api/tmdb/test", json={"api_key": "bad"}).json() == {"ok": False}


def test_ffmpeg_install_hint_per_distro(tmp_path):
    import pytest

    from vlo.oscompat import IS_LINUX
    from vlo.oscompat.install import ffmpeg_install_hint
    if not IS_LINUX:
        pytest.skip("Linux distributions only")
    f = tmp_path / "os-release"
    f.write_text('ID=bazzite\nID_LIKE="fedora"\n')
    assert "dnf" in ffmpeg_install_hint(f)
    f.write_text("ID=linuxmint\nID_LIKE=\"ubuntu debian\"\n")
    assert "apt" in ffmpeg_install_hint(f)


# --- simple mode, automation settings, integrations ------------------------
def test_plan_picks_best_yield_within_budget(client):
    c, state = client
    big = _add_movie(state, path="/lib/Big.Movie.1080p.mkv")
    _add_movie(state, path="/lib/Done.Movie.1080p.mkv", reencoded=True)
    r = c.post("/api/plan", json={"goal": "quality", "budget_s": 30 * 86400})
    assert r.status_code == 200
    plan = r.json()
    assert plan["profile"] == "Light" and plan["codec"] == "X265"
    assert plan["file_ids"] == [big] and plan["count"] == 1
    assert plan["n_movies"] == 1 and plan["n_episodes"] == 0
    assert plan["gain_bytes"] > 0 and plan["est_s"] > 0
    assert "media" not in plan
    # More compression -> another profile and a bigger gain for the same file.
    space = c.post("/api/plan", json={"goal": "space", "budget_s": 30 * 86400}).json()
    assert space["profile"] == "Compact" and space["gain_bytes"] > plan["gain_bytes"]
    # A budget shorter than the file: nothing fits, and nothing was queued.
    tiny = c.post("/api/plan", json={"goal": "quality", "budget_s": 60}).json()
    assert tiny["count"] == 0 and tiny["candidates"] == 1
    assert c.get("/api/jobs").json()["jobs"] == []


def test_plan_ignores_files_already_in_the_queue(client):
    c, state = client
    fid = _add_movie(state)
    c.post("/api/jobs/stop-after-current")
    assert c.post("/api/jobs/batch", json={
        "codec": "X265", "profile_name": "Light", "file_ids": [fid]}).status_code == 200
    plan = c.post("/api/plan", json={"goal": "quality", "budget_s": 30 * 86400}).json()
    assert plan["count"] == 0 and plan["candidates"] == 0
    assert plan["queue_s"] > 0


def test_plan_rejects_bad_requests(client):
    c, _ = client
    assert c.post("/api/plan", json={"goal": "fast", "budget_s": 60}).status_code == 422
    assert c.post("/api/plan", json={"goal": "space", "budget_s": 0}).status_code == 422


def test_automation_settings_roundtrip_and_validation(client):
    c, _ = client
    s = c.get("/api/settings").json()
    assert s["automation"] == {
        "auto_confirm": False, "schedule_enabled": False, "schedule_start": "23:00",
        "schedule_end": "07:00", "pause_when_busy": False, "busy_sensitivity": "normal"}
    assert s["language"] is None
    r = c.put("/api/settings", json={
        "schedule_enabled": True, "schedule_start": "22:30", "schedule_end": "06:00",
        "pause_when_busy": True, "busy_sensitivity": "high", "language": "en"})
    assert r.status_code == 200
    s = c.get("/api/settings").json()
    assert s["automation"]["schedule_start"] == "22:30"
    assert s["automation"]["busy_sensitivity"] == "high"
    assert s["language"] == "en"
    assert c.put("/api/settings", json={"schedule_start": "25:00"}).status_code == 422
    assert c.put("/api/settings", json={"busy_sensitivity": "max"}).status_code == 422
    assert c.put("/api/settings", json={"language": "de"}).status_code == 422


def test_schedule_setting_applies_at_once(client):
    c, state = client
    mgr = state.job_manager
    mgr.clock_minutes = lambda: 15 * 60
    c.put("/api/settings", json={"schedule_enabled": True})
    jobs = c.get("/api/jobs").json()
    assert jobs["auto"] == {"hold": "schedule", "override": False, "resume_at": "23:00"}
    assert c.post("/api/jobs/run-now").json() == {"ok": True}
    assert c.get("/api/jobs").json()["auto"]["override"] is True
    c.put("/api/settings", json={"schedule_enabled": False})
    assert c.get("/api/jobs").json()["auto"]["hold"] is None


def test_auto_confirm_needs_a_trash(client):
    c, _ = client
    assert c.put("/api/settings", json={"auto_confirm": True}).status_code == 200
    r = c.put("/api/settings", json={"trash_days": 0})
    assert r.status_code == 400 and "corbeille" in r.json()["detail"]
    assert c.put("/api/settings", json={"auto_confirm": False, "trash_days": 0}).status_code == 200
    assert c.put("/api/settings", json={"auto_confirm": True}).status_code == 400
    assert c.get("/api/settings").json()["automation"]["auto_confirm"] is False


def test_integration_settings_and_test_endpoint(client):
    c, _ = client
    s = c.get("/api/settings").json()["integrations"]
    assert s["plex_url"] == "" and s["notify_on_done"] is True
    c.put("/api/settings", json={"plex_url": " http://nas:32400 ", "plex_token": "t",
                                 "notify_on_failure": False})
    s = c.get("/api/settings").json()["integrations"]
    assert s["plex_url"] == "http://nas:32400" and s["notify_on_failure"] is False
    r = c.post("/api/integrations/test", json={"target": "sonarr", "values": {}})
    assert r.json() == {"ok": False, "error": "missing", "detail": ""}
    r = c.post("/api/integrations/test", json={
        "target": "radarr", "values": {"radarr_url": "nas:7878", "radarr_api_key": "k"}})
    assert r.json()["ok"] is False and r.json()["error"] == "invalid_url"
    assert c.post("/api/integrations/test", json={"target": "kodi"}).status_code == 422


def test_frontend_files_are_always_revalidated(client):
    c, _ = client
    for path in ("/", "/app.js", "/styles.css", "/i18n-en.js"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert r.headers["cache-control"] == "no-cache", path
    etag = c.get("/app.js").headers["etag"]
    assert c.get("/app.js", headers={"If-None-Match": etag}).status_code == 304


def test_exclude_and_reinclude_files_series_and_seasons(client):
    c, state = client
    state.job_manager.stop_after_current()
    movie = _add_movie(state)
    for ep in (1, 2):
        _add_episode(state, "Alpha", 1, ep)
    _add_episode(state, "Alpha", 2, 1)
    _add_episode(state, "Beta", 1, 1)
    _add_episode(state, "Beta", 1, 2, excluded="already efficient")

    r = c.post("/api/media/exclude", json={"file_ids": [movie]}).json()
    assert r["count"] == 1 and r["file_ids"] == [movie]
    assert c.get("/api/movies").json()["movies"] == []
    assert c.get("/api/movies?codec=X265&profile=Light").json()["movies"] == []
    plan = c.post("/api/plan", json={"goal": "quality", "budget_s": 30 * 86400}).json()
    assert movie not in plan["file_ids"]
    assert c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light",
                                           "file_ids": [movie]}).status_code == 400
    excl = {x["id"]: x for x in c.get("/api/excluded").json()["excluded"]}
    assert excl[movie]["category"] == "user" and excl[movie]["user_excluded"] == "manual"
    files = {f["id"]: f for f in c.get("/api/files").json()["files"]}
    assert files[movie]["category"] == "excluded"

    # A season, then a whole series list (counts follow, with or without codec).
    assert c.post("/api/media/exclude", json={"series_slug": "alpha", "season": 1}).json()["count"] == 2
    for q in ("", "?codec=X265&profile=Light"):
        s = {x["series_slug"]: x for x in c.get(f"/api/series{q}").json()["series"]}
        assert s["alpha"]["n_candidates"] == 1, q
    detail = c.get("/api/series/alpha").json()
    assert detail["seasons"][0]["n_candidates"] == 0
    assert all(e["user_excluded"] == "manual" for e in detail["seasons"][0]["episodes"])
    # Beta E02 is already skipped by the scoring: it keeps its own reason.
    assert c.post("/api/media/exclude", json={"series_slugs": ["alpha", "beta"]}).json()["count"] == 2
    excl = {x["path"]: x["category"] for x in c.get("/api/excluded").json()["excluded"]}
    assert excl["/lib/Beta/S01E02.mkv"] == "efficient"
    assert list(excl.values()).count("user") == 5

    # Re-include: everything comes back, already-included files are not counted.
    back = c.post("/api/media/exclude", json={"excluded": False, "series_slugs": ["alpha", "beta"]})
    assert back.json()["count"] == 4
    back = c.post("/api/media/exclude", json={"excluded": False, "file_ids": [movie]})
    assert back.json()["count"] == 1
    assert len(c.get("/api/movies").json()["movies"]) == 1
    s = {x["series_slug"]: x for x in c.get("/api/series").json()["series"]}
    assert s["alpha"]["n_candidates"] == 3 and s["beta"]["n_candidates"] == 1


def test_exclusion_survives_a_rescan_upsert(client):
    c, state = client
    fid = _add_movie(state)
    c.post("/api/media/exclude", json={"file_ids": [fid]})
    _add_movie(state)  # the scanner writes the row again
    assert state.scan_repo.get_by_id(fid).user_excluded == "manual"
    assert c.get("/api/movies").json()["movies"] == []


def test_jobs_report_whether_their_file_is_excluded(client):
    c, state = client
    fid = _add_movie(state)
    c.post("/api/jobs/stop-after-current")
    c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light", "file_ids": [fid]})
    assert c.get("/api/jobs").json()["jobs"][0]["media_excluded"] is False
    c.post("/api/media/exclude", json={"file_ids": [fid]})
    assert c.get("/api/jobs").json()["jobs"][0]["media_excluded"] is True


def test_retry_all_leaves_excluded_files_alone(client, tmp_path):
    c, state = client
    paths = [tmp_path / "A.1080p.mkv", tmp_path / "B.1080p.mkv"]
    for p in paths:
        p.write_bytes(b"x")
    keep, drop = (_add_movie(state, str(p)) for p in paths)
    c.post("/api/jobs/stop-after-current")
    c.post("/api/jobs/batch", json={"codec": "X265", "profile_name": "Light", "file_ids": [keep, drop]})
    for j in c.get("/api/jobs").json()["jobs"]:
        state.job_manager.cancel(j["id"])
    c.post("/api/media/exclude", json={"file_ids": [drop]})
    state.job_manager.retry_all()
    states = {j["media_file_id"]: j["state"] for j in c.get("/api/jobs").json()["jobs"]}
    assert states == {keep: "QUEUED", drop: "CANCELLED"}
