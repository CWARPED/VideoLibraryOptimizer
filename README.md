# VideoLibraryOptimizer

![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)

**English** · [Français](README.fr.md)

Scans a video library (movies and series), spots the files that are **too heavy
for their resolution and length**, ranks them by how much disk space they free
per hour of encoding, and re-encodes them **smaller with no visible loss**,
safely.

- **Resolution kept**, **every audio track kept** (bit-perfect copy, audio is
  **never** re-encoded), **every subtitle kept**, chapters and metadata
  preserved, **MKV** output.
- Codec of your choice: **HEVC x265** or **SVT-AV1**, **10-bit** (default) or
  **8-bit** (plays on more devices), set **per job**.
- Preset **CRF** quality profiles, from best quality to smallest file:
  **Archive → Light → Balanced → Compact → Mini → Extreme** (all editable).
- **Simple mode**: pick **quality or space saved** and a **duration**
  ("tonight · 8 h"); the app picks the files that free the most space per hour
  of encoding.
- **Automation**: time window, pause while the PC is in use, automatic
  confirmation, notifications, and Plex / Jellyfin / Sonarr / Radarr told after
  each replacement.
- **Library map** in the style of *WinDirStat*: a treemap where area = file size
  and colour = priority score, with the estimated saving drawn in each tile.
- **Animation / anime detection** (TMDB, with a keyword fallback) and a dedicated
  bits-per-pixel target: an anime is judged "well encoded" by animation standards.
- Explicit selection of movies, **whole seasons** or **single episodes**.
- **Parallel encodes** (adjustable) to use many-core CPUs.
- Safe workflow: the file (often on a NAS) is **copied locally**, re-encoded,
  **validated** (duration, tracks, readability, saving), then, after **your
  confirmation**, put back in its folder (atomic replacement). The original
  goes to a **trash** and can be restored.
- Interface in **English and French**, usable from a phone.

> Local, single-user web interface, meant to run on the machine that encodes.
> Works on **Windows** and **Linux**.

## Features

- **Recursive scan** of a path (NAS: UNC path `\\server\share` on Windows, a
  mounted folder, SMB/NFS, on Linux) with a cache (an unchanged file is not
  analysed again). **Several folders in parallel**, **multi-threaded ffprobe
  analysis** (useful on a NAS).
- **Simple mode** (button on the Scan, Movies and Series pages): one goal,
  **Quality** (Light profile) or **Space saved** (Compact profile), and an
  encode time, set with a slider that goes up to 3 days and shows the coming days and nights and the end time. The app takes movies and
  episodes by decreasing **yield** (estimated saving ÷ estimated encode time)
  until that time is full, current queue included, and shows the total before
  adding anything.
- **Movies**: sortable table (yield / saving / overhead / size / time),
  responsive, multi-selection.
- **Series**: list sorted by yield; per-season detail with single-episode
  selection, "check all" per season, several whole series at once.
- **Time estimates** per file and per batch, measured on your own previous
  encodes (pauses excluded).
- **Library map**: nested treemap by folder, zoom and drill-down, details panel,
  filters by scan and by category (candidate / already efficient / excluded /
  re-encoded).
- **Priority score**: overhead (real bits per pixel vs the target for that
  resolution **and content type**) + estimated saving, recomputed on the fly for
  the chosen codec and profile.
- **Content type**: **Movie / Animation / Anime** badge per file, fixed in one
  click (and locked against re-scans).
- **Queue**: live progress (WebSocket), **pause / resume / stop** globally or per
  job, files prefetched locally while the current encode runs, episodes grouped
  by series and season, retry after a stop / cancel / failure, recovery after a
  crash. Adding files never starts an encode: **you** start the queue.
- **Before/after preview** of an encode before you confirm it.
- **Automation** (Settings):
  - **time window**: the queue only encodes between two times (e.g. 23:00 → 07:00);
  - **pause while the PC is in use**: encodes are frozen as soon as other
    programs load the CPU or the graphics card (a game, video editing…), then
    resume by themselves; adjustable sensitivity. The graphics-card load is read
    on Linux (AMD, NVIDIA) and on Windows with an NVIDIA card; elsewhere only
    the CPU load counts;
  - **automatic confirmation**: a successful encode replaces the original
    without waiting (only with a trash, so the original can still be restored);
  - "**Start now**" overrides the time window or the pause until the queue stops.
- **Plex, Jellyfin/Emby, Sonarr, Radarr**: after a replacement they are told to
  re-read the file (new size, new codec, new name). No path mapping to set up: a
  library folder is recognised by its name, even when mounted elsewhere (NAS,
  container). The replacements of one season make a single refresh.
- **Notifications** through ntfy, Discord or Telegram: queue finished (files
  encoded, space saved, failures, files to confirm) and failed encode. A "Test"
  button for each service.
- **Risk-free replacement**: the re-encoded file is first copied next to the
  original, then **read back and compared byte for byte** (BLAKE2 fingerprint);
  the app checks that **the original has not changed since the encode** (e.g.
  replaced by Radarr/Sonarr); the original then goes to a **trash**
  (`.vlo-corbeille` at the root of the scanned folder, 14 days by default) and
  can be **restored** in one click from the queue. A hard stop during a
  replacement is repaired at the next start.
- **Already processed**: files re-encoded by the app are marked, no longer
  proposed, and the **total space saved** is shown in the top bar.
- **Output name**: optional tag added to the file name and optional rewrite of
  codec tokens (x264 → x265…).
- **Protected access**: from another device (a phone…) a password is asked; the
  PC itself never needs one.
- **Autostart** with the PC and **automatic restart** if the server crashes or
  stops answering (built-in supervisor, Windows and Linux).
- **Logs** in the app (with the full ffmpeg stderr on failure).

## Requirements

- **Python ≥ 3.11**
- **ffmpeg / ffprobe** built with `libx265` **and** `libsvtav1`, on the `PATH`
  (or set with `VLO_FFMPEG_PATH` / `VLO_FFPROBE_PATH`).
  Check: `ffmpeg -hide_banner -encoders | findstr "libx265 libsvtav1"` (Windows)
  or `| grep -E "libx265|libsvtav1"` (Linux).
  - Windows: [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) "full" builds or
    [BtbN](https://github.com/BtbN/FFmpeg-Builds).
  - Linux: the distribution's `ffmpeg` package (Fedora: RPM Fusion; most
    distributions ship it with x265 and SVT-AV1).
- **Optional**: a free **TMDB** API key ([themoviedb.org](https://www.themoviedb.org/))
  for automatic animation/anime detection.

The Windows installer and the Docker image need none of this: Python and ffmpeg
come with them.

## Install & run

On first launch an **assistant** walks through the basics (password, ffmpeg,
TMDB key, first scan).

### Windows

Download **`VideoLibraryOptimizer-setup.exe`** from the
[latest release](https://github.com/CWARPED/VideoLibraryOptimizer/releases/latest)
and run it: Start-menu shortcut, optional start with Windows, clean uninstall.
No administrator rights, Python is included, ffmpeg is downloaded by the
assistant.

> Windows shows "Windows protected your PC" (the installer is not signed):
> **More info → Run anyway**.

Without installing: the **`VideoLibraryOptimizer-portable.zip`** on the same
page (extract, double-click `start.bat`).

### Docker (NAS, server)

```bash
docker run -d --name vlo --restart unless-stopped -p 8077:8077 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/config:/config -v /path/work:/work \
  -v /path/to/Movies:/media/Movies \
  ghcr.io/cwarped/videolibraryoptimizer:latest
```

Then open `http://<server-address>:8077`: the first device chooses the password,
and the library is under `/media/...`. The image (amd64 and arm64) contains
Python and a full ffmpeg (x265 + SVT-AV1). `PUID`/`PGID` = owner given to the
replaced files (`id -u` / `id -g`). `/work` receives the temporary files: a fast
disk, with room for twice your biggest movie. `docker compose` example:
[`packaging/docker/docker-compose.yml`](packaging/docker/docker-compose.yml).

### Linux with pipx

```bash
pipx install videolibraryoptimizer     # needs Python 3.11+ and ffmpeg (x265 + SVT-AV1)
vlo --open-browser                     # http://127.0.0.1:8077
```

Data goes to `~/.local/share/videolibraryoptimizer`. Autostart (systemd user
service):

```bash
curl -fsSL https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/packaging/linux/install-service.sh | bash
```

### From the sources

`start.bat` (Windows) or `./start.sh` (Linux): creates the Python environment on
first launch, installs the dependencies, starts the server and opens the browser.

By hand:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"        # Windows: .\.venv\Scripts\python.exe
.venv/bin/python -m vlo.main --open-browser         # http://127.0.0.1:8077
```

The launchers (`start.bat`, `start.sh`, portable bundle) only prepare the
environment: the start-up itself (ffmpeg check, browser, server) is the same
Python code on every system (`vlo.main:run`).

### From a phone

The interface adapts to a phone (bottom navigation, lists as cards, touch
gestures on the map) and can be added to the home screen like an app. By
default the server only listens on the machine itself (`127.0.0.1`); to reach
it from a phone on the local network:

```bash
VLO_HOST=0.0.0.0 ./start.sh        # then http://<pc-ip>:8077 on the phone
```

**Password**: the first device that connects (other than the PC) chooses the
password; after that each device signs in once (90-day session). The PC itself
never needs it. Change it in **Settings → Access from other devices** or on the
command line (`python -m vlo.main --set-password`); forgotten password:
`python -m vlo.main --reset-password`. Do not expose the app on the Internet
(no built-in HTTPS).

### Autostart

Starts VLO with the PC and restarts it if it crashes or stops answering
(supervisor `python -m vlo.main --supervise`, same code on Windows and Linux).
Interrupted encodes go back to the queue, an interrupted replacement is rolled
back cleanly.

```bash
packaging/linux/install-service.sh            # Linux (systemd user service)
#   settings: ~/.config/vlo/vlo.env — logs: journalctl --user -u vlo -f
#   uninstall: packaging/linux/install-service.sh --remove
```

```powershell
# Windows (scheduled task at logon, no window); -Lan = access from a phone
powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1 -Lan
```

## Usage

1. **Scan**: type the root path and start. (Tick **"Re-scan everything"** to
   re-evaluate files already in the cache, needed after changing the TMDB key
   or the bits-per-pixel tables.)
2. The easy way: **Simple mode**, pick quality or space and a duration, then
   "Add and start".
   Or by hand: **Movies / Series**, where candidates are sorted by yield (space
   saved per hour of encoding). Tick the files, seasons or episodes you want,
   choose the **codec** and the **profile**, "Add".
3. **Start** the queue (button at the top of every page): nothing encodes before.
4. **Queue**: follow the progress. Each re-encoded job waits for your
   **confirmation** (report: saving, tracks, duration…) before the replacement,
   unless automatic confirmation is on. The original is untouched until then,
   and stays in the trash afterwards.

## How the priority is computed

For each file: `real_bpp = video_bitrate / (width × height × fps)`, compared with
a **bits-per-pixel target** per resolution band (editable table, separate for
live action and animation). The **overhead** (`real_bpp / target_bpp`) and the
**estimated saving** are combined into one score (adjustable weights). Files
that are already efficient (overhead < 1.1) and, by default, **Dolby Vision**
files are excluded.

Lists are sorted by **yield**: estimated saving divided by the estimated encode
time of that file on your machine. A short file with a big saving comes before a
long one with the same saving.

**Content type detection**: TMDB (Animation genre for movies and series,
Japanese original language → anime). Without a key, falls back to **keywords**
in the path (anime, animation, cartoon, manga…). Always fixable by hand.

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

## Development & tests

```bash
.venv/bin/python -m pytest                       # everything (unit + integration)
.venv/bin/python -m pytest -m "not integration"  # without ffmpeg
.venv/bin/ruff check backend tests               # lint
python tools/i18n_check.py                       # UI strings without a translation
```

(Windows: `.\.venv\Scripts\python.exe` / `.\.venv\Scripts\ruff.exe`.) Tests
specific to one system (Windows Job Object, Linux `SIGSTOP`/`PR_SET_PDEATHSIG`)
are skipped automatically on the other.

**Translations**: UI texts are written in French inside `t("…")`; English lives
in `frontend/i18n-en*.js`. Messages written by the server are translated on
display (`frontend/i18n-en-server.js`).

**Maintenance rule**: never test `os.name` / `sys.platform` outside
`vlo/oscompat/`. When a behaviour has to differ, add a function to `oscompat`
with both implementations side by side.

Integration tests generate real clips with `ffmpeg lavfi` and run the whole
pipeline (x265 **and** AV1 encode, validation, replacement).

**Releases** are built by GitHub Actions (`.github/workflows/release.yml`) when
a `vX.Y.Z` tag is pushed with the same version in `pyproject.toml`: portable zip
and Windows installer (Inno Setup, `packaging/windows/installer.iss`) in the
GitHub release, Docker image on ghcr.io, package on PyPI.

## Notes & warnings

- **Software (CPU) encoding only**: x265/AV1 with slow presets, for quality (no
  Quick Sync / NVENC / AMF). The number of **simultaneous encodes** is
  adjustable: a single 1080p encode under-uses a 16-core CPU, several in
  parallel fill the cores better.
- **AV1 and playback / transcoding**: AV1 files are smaller but **harder to
  play**. Many devices and servers (e.g. a NAS with an old iGPU) **cannot decode
  AV1 in hardware**, which makes server-side transcoding (Jellyfin/Plex) fail or
  stutter. For a library that may be **transcoded by the server**, prefer
  **HEVC x265** (hardware decoding nearly everywhere); **8-bit** improves
  playback compatibility further.
- **HDR10**: colour metadata is copied over. **Dolby Vision** is excluded by
  default (a CPU re-encode usually breaks the DV metadata); can be enabled in
  the settings.
- **Sonarr / Radarr** are asked to re-read the folder after a replacement. If
  their quality profile still wants a "better" release, they may download one
  again, exactly as before the re-encode: adjust the profile's cutoff if needed.
- After confirmation the original is kept in the **trash** (`.vlo-corbeille`, at
  the root of the scanned folder, same share → instant move) for the delay set
  in the settings (0 = deleted at once). Exclude that folder from Jellyfin/Plex
  if it shows up in the library. **Use the tool at your own risk**: it modifies
  and replaces files of your library.

## License

Distributed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**, see
[`LICENSE`](LICENSE). In particular, if you host a modified version reachable
over a network, you must offer its source code.
