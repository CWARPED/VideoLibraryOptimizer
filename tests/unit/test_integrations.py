"""Plex / Jellyfin / Sonarr / Radarr refresh, notifications, path mapping.

The clients are exercised against a real local HTTP server (so the URL
building, headers and JSON handling are the real ones), not a mocked function.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

import pytest

from vlo.integrations import notify
from vlo.integrations.arr import ArrClient
from vlo.integrations.http import IntegrationError, join_url, request_json
from vlo.integrations.mediaservers import JellyfinClient, PlexClient
from vlo.integrations.paths import folder_names, remap, remap_dir
from vlo.integrations.service import IntegrationService


# --- path mapping ---------------------------------------------------------
def test_remap_by_folder_name():
    local = "/home/me/mnt/nas/public/Plex/Film/Dune (2021)/Dune.mkv"
    assert remap(local, ["/volume1/Plex/Film"]) == "/volume1/Plex/Film/Dune (2021)/Dune.mkv"
    assert remap(local, ["/data/Series", "/data/film"]) == "/data/film/Dune (2021)/Dune.mkv"
    assert remap(local, ["/data/Series"]) is None


def test_remap_windows_local_and_windows_remote():
    local = r"D:\Media\Series\Lost\Season 01\Lost - S01E01.mkv"
    assert remap(local, ["/tv/Series"]) == "/tv/Series/Lost/Season 01/Lost - S01E01.mkv"
    assert remap("/mnt/nas/Series/Lost/S01/e.mkv", [r"E:\Plex\Series"]) == \
        r"E:\Plex\Series\Lost\S01\e.mkv"


def test_remap_prefers_the_deepest_library_folder():
    local = "/mnt/tv/Anime/Bleach/Season 1/e.mkv"
    assert remap(local, ["/data/tv", "/data2/Anime"]) == "/data2/Anime/Bleach/Season 1/e.mkv"


def test_remap_never_matches_the_file_name_itself():
    assert remap("/mnt/x/Film", ["/data/Film"]) is None


def test_remap_dir_accepts_the_library_folder_itself():
    assert remap_dir("/mnt/nas/Film", ["/volume1/Film"]) == "/volume1/Film"
    assert remap_dir("/mnt/nas/Film/Dune (2021)/", ["/volume1/Film"]) == "/volume1/Film/Dune (2021)"
    assert remap_dir("/mnt/nas/Other", ["/volume1/Film"]) is None


def test_folder_names_nearest_first():
    assert folder_names("/a/Lost/Season 01/e.mkv") == ["season 01", "lost", "a"]


def test_join_url_keeps_sub_path_and_rejects_garbage():
    assert join_url("http://nas:8989/sonarr/", "/api/v3/series") == \
        "http://nas:8989/sonarr/api/v3/series"
    assert join_url("http://nas:32400", "/a", {"path": "/x y"}) == "http://nas:32400/a?path=%2Fx+y"
    for bad in ("", "nas:32400", "ftp://nas"):
        with pytest.raises(IntegrationError) as e:
            join_url(bad, "/a")
        assert e.value.code == "invalid_url"


# --- a fake Plex + Jellyfin + Sonarr + Radarr + ntfy/Discord in one server ----
class _Fake(BaseHTTPRequestHandler):
    calls: ClassVar[list] = []
    token = "secret"

    def log_message(self, *a):  # silence
        pass

    def _send(self, code: int, payload=None):
        raw = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, method: str):
        url = urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        key = (self.headers.get("X-Plex-Token") or self.headers.get("X-Emby-Token")
               or self.headers.get("X-Api-Key"))
        open_paths = ("/", "/hook", "/boom")
        if key != self.token and not (method == "POST" and url.path in open_paths):
            return self._send(401, {"error": "nope"})
        type(self).calls.append((method, url.path, parse_qs(url.query), body))
        routes = {
            ("GET", "/"): {"MediaContainer": {"friendlyName": "MonPlex"}},
            ("GET", "/library/sections"): {"MediaContainer": {"Directory": [
                {"key": "1", "Location": [{"path": "/volume1/Plex/Film"}]},
                {"key": "2", "Location": [{"path": "/volume1/Plex/Series"}]},
            ]}},
            ("GET", "/System/Info"): {"ServerName": "MonJellyfin"},
            ("GET", "/Library/VirtualFolders"): [{"Locations": ["/media/Film"]},
                                                 {"Locations": ["/media/Series"]}],
            ("GET", "/sonarr/api/v3/system/status"): {"appName": "Sonarr", "version": "4.0.9"},
            ("GET", "/sonarr/api/v3/series"): [{"id": 7, "path": "/tv/Lost"},
                                               {"id": 8, "path": "/tv/Dark"}],
            ("GET", "/radarr/api/v3/system/status"): {"appName": "Radarr", "version": "5.1"},
            ("GET", "/radarr/api/v3/movie"): [{"id": 3, "path": "/movies/Dune (2021)"}],
        }
        if (method, url.path) in routes:
            return self._send(200, routes[(method, url.path)])
        if url.path == "/boom":
            return self._send(500, {"error": "x"})
        if url.path.startswith(("/library/sections/", "/Library/", "/sonarr/api/v3/command",
                                "/radarr/api/v3/command")) or url.path in ("/", "/hook"):
            return self._send(204 if url.path == "/hook" else 200, None)
        return self._send(404, {"error": "unknown"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


@pytest.fixture
def fake():
    _Fake.calls = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", _Fake.calls
    srv.shutdown()
    srv.server_close()


def test_http_errors_are_classified(fake):
    base, _ = fake
    with pytest.raises(IntegrationError) as e:
        request_json("GET", base + "/library/sections", headers={"X-Plex-Token": "wrong"})
    assert e.value.code == "unauthorized"
    with pytest.raises(IntegrationError) as e:
        request_json("GET", base + "/nothing", headers={"X-Api-Key": "secret"})
    assert e.value.code == "not_found"
    with pytest.raises(IntegrationError) as e:
        request_json("POST", base + "/boom", body={})
    assert e.value.code == "http_error"
    with pytest.raises(IntegrationError) as e:
        request_json("GET", "http://127.0.0.1:9/", timeout=2)  # nothing listens there
    assert e.value.code == "unreachable"


def test_plex_check_and_partial_refresh(fake):
    base, calls = fake
    plex = PlexClient(base + "/", " secret ")
    assert plex.check() == "MonPlex"
    out = plex.refresh(["/home/me/mnt/nas/public/Plex/Film/Dune (2021)",
                        "/home/me/mnt/nas/public/Plex/Film/Dune (2021)"])  # twice: one scan
    assert out == {"partial": 1, "full": 0}
    refreshes = [c for c in calls if c[1].endswith("/refresh")]
    assert refreshes == [("GET", "/library/sections/1/refresh",
                          {"path": ["/volume1/Plex/Film/Dune (2021)"]}, None)]


def test_plex_unknown_folder_scans_every_library(fake):
    base, calls = fake
    out = PlexClient(base, "secret").refresh(["/somewhere/else/Movie"])
    assert out == {"partial": 0, "full": 2}
    assert [c[1] for c in calls if c[1].endswith("/refresh")] == [
        "/library/sections/1/refresh", "/library/sections/2/refresh"]


def test_jellyfin_reports_modified_and_renamed_files(fake):
    base, calls = fake
    jf = JellyfinClient(base, "secret")
    assert jf.check() == "MonJellyfin"
    out = jf.refresh([
        ("/mnt/Film/A/A.mkv", "/mnt/Film/A/A.mkv"),
        ("/mnt/Series/Lost/S01/e x264.mkv", "/mnt/Series/Lost/S01/e x265.mkv"),
    ])
    assert out == {"partial": 3, "full": 0}
    body = next(c[3] for c in calls if c[1] == "/Library/Media/Updated")
    assert body == {"Updates": [
        {"Path": "/media/Film/A/A.mkv", "UpdateType": "Modified"},
        {"Path": "/media/Series/Lost/S01/e x264.mkv", "UpdateType": "Deleted"},
        {"Path": "/media/Series/Lost/S01/e x265.mkv", "UpdateType": "Created"},
    ]}


def test_jellyfin_unknown_folder_refreshes_the_library(fake):
    base, calls = fake
    assert JellyfinClient(base, "secret").refresh([("/x/y.mkv", "/x/y.mkv")]) == \
        {"partial": 0, "full": 1}
    assert ("POST", "/Library/Refresh", {}, None) in calls


def test_sonarr_rescans_each_series_once(fake):
    base, calls = fake
    sonarr = ArrClient("sonarr", base + "/sonarr", "secret")
    assert sonarr.check() == "Sonarr 4.0.9"
    out = sonarr.rescan(["/mnt/Series/Lost/Season 01/e1.mkv", "/mnt/Series/Lost/Season 01/e2.mkv",
                         "/mnt/Series/Unknown/e.mkv"])
    assert out == {"rescanned": 1, "unmatched": 1}
    assert [c[3] for c in calls if c[1].endswith("/command")] == [
        {"name": "RescanSeries", "seriesId": 7}]


def test_radarr_rescan_and_wrong_app_detected(fake):
    base, calls = fake
    assert ArrClient("radarr", base + "/radarr", "secret").rescan(
        ["/mnt/Film/Dune (2021)/Dune.mkv"]) == {"rescanned": 1, "unmatched": 0}
    assert [c[3] for c in calls if c[1].endswith("/command")] == [
        {"name": "RescanMovie", "movieId": 3}]
    with pytest.raises(IntegrationError) as e:  # Sonarr URL typed in the Radarr field
        ArrClient("radarr", base + "/sonarr", "secret").check()
    assert e.value.code == "bad_response"


# --- notifications -------------------------------------------------------------
def test_messages_fr_en():
    d = {"ok": 12, "failed": 1, "gain": 34_200_000_000, "awaiting": 12, "auto_confirm": False}
    assert notify.build_message("queue_done", d, "fr") == (
        "File terminée", "12 fichiers encodés (−34.2 Go) · 1 échec · 12 à valider")
    assert notify.build_message("queue_done", d, "en") == (
        "Queue finished", "12 files encoded (−34.2 GB) · 1 failure · 12 to confirm")
    auto = {"ok": 1, "failed": 0, "gain": 500_000_000, "awaiting": 0, "auto_confirm": True}
    assert notify.build_message("queue_done", auto, "fr")[1] == \
        "1 fichier encodé (−500 Mo) · remplacement automatique"
    assert notify.build_message("queue_done", {"ok": 0, "failed": 0}, "fr") is None
    assert notify.build_message("job_failed", {"name": "a.mkv", "reason": "boom"}, "en") == (
        "An encode failed", "a.mkv\nboom")


def test_ntfy_and_discord_are_really_posted(fake):
    base, calls = fake
    notify.send_ntfy(base + "/mon-sujet", "File terminée", "12 fichiers")
    notify.send_discord(base + "/hook", "Titre", "texte")
    assert calls[0] == ("POST", "/", {}, {
        "topic": "mon-sujet", "title": "VideoLibraryOptimizer — File terminée",
        "message": "12 fichiers"})
    assert calls[1][1] == "/hook" and calls[1][3]["content"] == "**Titre**\ntexte"
    for bad in ("", "ntfy.sh/topic", "https://ntfy.sh/", "https://ntfy.sh/a/b"):
        with pytest.raises(IntegrationError):
            notify.send_ntfy(bad, "t", "m")


def test_telegram_request_shape():
    sent = []

    def fake_request(method, url, **kw):
        sent.append((method, url, kw.get("body")))
        return {"ok": True}

    notify.send_telegram("123:abc", "42", "Titre", "texte", fake_request)
    assert sent == [("POST", "https://api.telegram.org/bot123:abc/sendMessage",
                     {"chat_id": "42", "text": "VideoLibraryOptimizer — Titre\ntexte"})]
    with pytest.raises(IntegrationError):
        notify.send_telegram("123:abc", "42", "t", "m", lambda *a, **k: {"ok": False})
    with pytest.raises(IntegrationError):
        notify.send_telegram("", "42", "t", "m", fake_request)


# --- the service ------------------------------------------------------------------
def _service(base: str, **extra) -> IntegrationService:
    cfg = {
        "plex_url": base, "plex_token": "secret",
        "jellyfin_url": base, "jellyfin_api_key": "secret",
        "sonarr_url": base + "/sonarr", "sonarr_api_key": "secret",
        "radarr_url": base + "/radarr", "radarr_api_key": "secret",
        **extra,
    }
    return IntegrationService(lambda k, d=None: cfg.get(k, d), debounce_s=0.05)


@pytest.mark.asyncio
async def test_a_season_replaced_in_a_row_makes_one_refresh(fake):
    base, calls = fake
    svc = _service(base)
    for i in range(1, 4):
        p = f"/mnt/nas/Plex/Series/Lost/Season 01/Lost - S01E0{i}.mkv"
        svc.file_replaced(p, p, "episode")
        await asyncio.sleep(0.01)
    svc.file_replaced("/mnt/nas/Plex/Film/Dune (2021)/Dune.mkv",
                      "/mnt/nas/Plex/Film/Dune (2021)/Dune.mkv", "movie")
    await svc.drain()
    plex = [c[2]["path"][0] for c in calls if c[1].endswith("/refresh")]
    assert plex == ["/volume1/Plex/Series/Lost/Season 01", "/volume1/Plex/Film/Dune (2021)"]
    assert len([c for c in calls if c[1] == "/Library/Media/Updated"]) == 1
    commands = [c[3] for c in calls if c[1].endswith("/command")]
    assert commands == [{"name": "RescanSeries", "seriesId": 7},
                        {"name": "RescanMovie", "movieId": 3}]


@pytest.mark.asyncio
async def test_nothing_configured_nothing_called(fake):
    _, calls = fake
    svc = IntegrationService(lambda k, d=None: d, debounce_s=0)
    svc.file_replaced("/a/b.mkv", "/a/b.mkv", "movie")
    await svc.drain()
    assert svc.notify("queue_done", {"ok": 1, "gain": 1}) == {}
    assert calls == []


def test_one_broken_integration_does_not_stop_the_others(fake):
    base, _ = fake
    svc = _service(base, plex_token="wrong")
    out = svc.refresh_now([("/mnt/Film/Dune (2021)/Dune.mkv",
                            "/mnt/Film/Dune (2021)/Dune.mkv", "movie")])
    assert out["plex"] == {"error": "unauthorized"}
    assert out["radarr"] == {"rescanned": 1, "unmatched": 0}
    assert "sonarr" not in out  # a movie is none of Sonarr's business


def test_notify_respects_the_event_switches(fake):
    base, calls = fake
    svc = _service(base, notify_ntfy_url=base + "/sujet", notify_on_failure=False, language="en")
    assert svc.notify("job_failed", {"name": "a.mkv", "reason": "x"}) == {}
    assert svc.notify("queue_done", {"ok": 2, "gain": 3e9, "failed": 0, "awaiting": 2}) == \
        {"ntfy": None}
    assert calls[-1][3]["title"] == "VideoLibraryOptimizer — Queue finished"


def test_test_buttons(fake):
    base, _ = fake
    svc = IntegrationService(lambda k, d=None: d)
    assert svc.test("plex", {"plex_url": base, "plex_token": "secret"}) == \
        {"ok": True, "detail": "MonPlex"}
    assert svc.test("plex", {"plex_url": base, "plex_token": "bad"})["error"] == "unauthorized"
    assert svc.test("sonarr", {"sonarr_url": base + "/sonarr", "sonarr_api_key": "secret"}) == \
        {"ok": True, "detail": "Sonarr 4.0.9"}
    assert svc.test("jellyfin", {"jellyfin_url": "", "jellyfin_api_key": ""})["error"] == "missing"
    assert svc.test("discord", {"notify_discord_webhook": base + "/hook"}) == \
        {"ok": True, "detail": ""}
    assert svc.test("radarr", {"radarr_url": "http://127.0.0.1:9", "radarr_api_key": "k"})[
        "error"] == "unreachable"


def test_jellyfin_sends_the_authorization_scheme_recent_servers_require():
    # Jellyfin with legacy authorization off answers 401 to X-Emby-Token alone.
    from vlo.integrations.mediaservers import JellyfinClient
    seen = {}

    def request(method, url, *, headers=None, body=None, **_):
        seen.update(headers or {})
        return {"ServerName": "Nas"}

    assert JellyfinClient("http://nas:8096", " k3y ", request).check() == "Nas"
    assert seen["Authorization"] == 'MediaBrowser Token="k3y"'
    assert seen["X-Emby-Token"] == "k3y"        # Emby still reads this one


def test_a_program_that_does_not_answer_is_asked_again(monkeypatch):
    from vlo.integrations import service as svc_mod
    waits = []
    monkeypatch.setattr(svc_mod.time, "sleep", waits.append)
    calls = {"slow": 0, "refused": 0}

    def slow():
        calls["slow"] += 1
        if calls["slow"] < 3:
            raise IntegrationError("unreachable", "timed out")
        return {"rescanned": 1}

    def refused():
        calls["refused"] += 1
        raise IntegrationError("unauthorized", "HTTP 401")

    out = IntegrationService._run_all({"sonarr": slow, "jellyfin": refused}, (20.0, 120.0))
    assert out == {"sonarr": {"rescanned": 1}, "jellyfin": {"error": "unauthorized"}}
    assert calls == {"slow": 3, "refused": 1} and waits == [20.0, 120.0]
    # "Tester" answers at once: no retry without delays.
    calls["slow"] = 0
    assert IntegrationService._run_all({"sonarr": slow}) == {"sonarr": {"error": "unreachable"}}
    assert calls["slow"] == 1


@pytest.mark.asyncio
async def test_files_replaced_during_a_refresh_are_not_forgotten():
    import threading
    cfg = {"sonarr_url": "http://nas:8989", "sonarr_api_key": "k"}
    svc = IntegrationService(lambda k, d=None: cfg.get(k, d), debounce_s=0)
    gate, batches = threading.Event(), []

    def refresh(items):
        batches.append([new for _, new, _ in items])
        gate.wait(5)

    svc.refresh_now = refresh
    svc.file_replaced("/a/1.mkv", "/a/1.mkv", "episode")
    while not batches:
        await asyncio.sleep(0.01)
    svc.file_replaced("/a/2.mkv", "/a/2.mkv", "episode")    # the first refresh is still running
    gate.set()
    await svc.drain()
    assert batches == [["/a/1.mkv"], ["/a/2.mkv"]]
