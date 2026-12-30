# Contributing

VLO is a FastAPI server with a plain JavaScript interface (no build step), SQLite
and ffmpeg. Code comments and commit messages may be in French or English.

## Run from source

Needs Python 3.11 or later and an ffmpeg with x265 and SVT-AV1. `./start.sh`
(Linux) or `start.bat` (Windows) creates the environment, starts the server and
opens the browser. For development:

```bash
git clone https://github.com/CWARPED/VideoLibraryOptimizer.git
cd VideoLibraryOptimizer
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m vlo.main --open-browser
```

On Windows, use `python` and `.\.venv\Scripts\python.exe`.

Test on copies, never on your real library: `VLO_DB_PATH`, `VLO_WORK_DIR` and
`VLO_PORT` let you run a separate instance.

## Before a pull request

```bash
.venv/bin/python -m pytest                       # everything
.venv/bin/python -m pytest -m "not integration"  # without ffmpeg
.venv/bin/ruff check backend tests               # lint
.venv/bin/python tools/i18n_check.py             # untranslated interface texts
```

Integration tests encode real generated clips with x265 and AV1. CI runs
everything on Linux and Windows.

## Rules

- **One code base for Windows and Linux.** Never test `os.name` or
  `sys.platform` outside `backend/vlo/oscompat/`: add a function there with both
  implementations side by side.
- **Interface texts are written in French** inside `t("…")`, with their English
  version in `frontend/i18n-en*.js`. Server messages are translated on display by
  `frontend/i18n-en-server.js`.
- **Update both languages** of the README and the guide.

## Architecture

```
backend/vlo/
  config.py            Settings (VLO_* environment variables)
  oscompat/            ALL the code specific to Windows / Linux (pause, killing ffmpeg
                       when the app dies, long paths, CPU temperature, GPU load);
                       the rest of the code is common to both systems
  core/                Models, enums, errors
  probe/               ffprobe + parsing (video bitrate, HDR/DV, tracks, colour)
  scan/                Recursive walk + cache, movie/series classifier
  metadata/            TMDB client + keyword detection
  scoring/             bpp tables (live/animation), estimate, composite score (pure)
  encode/              ffmpeg arguments, runner (-progress), validation
  naming.py            Output tag + codec token rewrite
  jobs/                Parallel queue, state machine, safe copy/replacement,
                       time estimates, simple mode (planner), time window / PC in use
  integrations/        Plex, Jellyfin, Sonarr, Radarr, notifications (all optional)
  api/                 FastAPI endpoints + WebSocket
  ws/                  Pub/sub broadcaster
  storage/             SQLite (scan cache, jobs, profiles, settings, metadata)
frontend/              Web UI (vanilla JS, no build step): Scan / Movies / Series / Map /
                       Queue / Logs / Settings; responsive (phone < 760 px)
                       i18n.js + i18n-en*.js: translations (French is the source language)
```

## Releases

Set the version in `pyproject.toml` and `backend/vlo/__init__.py`, add its section
to `CHANGELOG.md`, then push the matching `vX.Y.Z` tag. GitHub Actions
(`.github/workflows/release.yml`) runs the tests, then publishes the Windows
installer and portable zip, with that section as release notes, and the Docker
image on ghcr.io.

PyPI is off until the repository variable `PUBLISH_PYPI` is `true`. It needs a
trusted publisher on pypi.org and a `pypi` environment on GitHub first.

To build the Windows packages by hand (PowerShell 7, Inno Setup):

```powershell
pwsh packaging/build_portable.ps1 -Zip
iscc /DAppVersion=X.Y.Z packaging\windows\installer.iss
```
