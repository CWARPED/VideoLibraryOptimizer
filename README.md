# VideoLibraryOptimizer

[![CI](https://github.com/CWARPED/VideoLibraryOptimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/CWARPED/VideoLibraryOptimizer/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/LICENSE)

**English** · [Français](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/README.fr.md)

Frees disk space in a movie and series library. VLO scans your folders, finds
the files that are too heavy for their resolution and length, and re-encodes
them in HEVC (x265) or AV1. You check the result before it replaces the
original.

It runs on your own machine (Windows, Linux or Docker) and is used from a
browser, on a computer or a phone.

![Movie list, sorted by space freed per hour of encoding](https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/docs/images/movies.png)

## What it does

- **Ranks files by yield**: gigabytes freed per hour of encoding, so the most
  useful encodes come first.
- **Simple mode**: choose quality or space, and how long the PC may work. VLO
  picks the files.
- **Touches only the video**: same resolution; every audio track, subtitle and
  chapter is copied as is. Output is MKV.
- **Checks before replacing**: length, tracks and readability are verified, you
  can compare before/after, and the original goes to a trash for 14 days.
- **Stays out of the way**: encode only at night, or pause while you use the PC.
- **Works with your setup**: tells Plex, Jellyfin/Emby, Sonarr and Radarr about
  replaced files; notifies through ntfy, Discord or Telegram.

<p>
  <img src="https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/docs/images/simple-mode.png" alt="Simple mode" width="68%">
  <img src="https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/docs/images/phone.png" alt="On a phone" width="21%">
</p>

## Good to know first

- Encoding uses the **processor only** (no NVENC, Quick Sync or AMF), for
  quality. Expect hours per movie, and plan for days on a large library.
- Re-encoding is **lossy**. The Archive and Light profiles aim for a picture you
  cannot tell apart; the smaller profiles trade quality for space.
- Space is only freed **once the trash is emptied** (14 days by default,
  adjustable). A NAS with its own recycle bin may keep the files even longer.
- Dolby Vision and HDR10+ files are skipped by default, because re-encoding
  loses that metadata. Plain HDR10 is kept. **0.2.0-rc1 does not detect HDR10+
  yet**: do not select those files.
- VLO modifies your library. Try it on a few files first, and keep a backup of
  anything you cannot replace.

## Install

The current version is a pre-release, **0.2.0-rc1**.

### Windows

1. Download `VideoLibraryOptimizer-setup.exe` from the
   [0.2.0-rc1 release](https://github.com/CWARPED/VideoLibraryOptimizer/releases/tag/v0.2.0-rc1).
2. Run it. The installer is not signed: if Windows shows "Windows protected your
   PC", choose **More info → Run anyway**.

No administrator rights needed. Python is included and ffmpeg is downloaded on
first launch. To avoid installing, take `VideoLibraryOptimizer-portable.zip` on
the same page, extract it and double-click `start.bat`.

### Docker (NAS, server)

```bash
docker run -d --name vlo --restart unless-stopped -p 8077:8077 \
  -e PUID=1000 -e PGID=1000 \
  -v /path/to/config:/config \
  -v /path/to/work:/work \
  -v /path/to/Movies:/media/Movies \
  -v /path/to/Series:/media/Series \
  ghcr.io/cwarped/videolibraryoptimizer:0.2.0-rc1
```

- `/config`: the database, to keep.
- `/work`: temporary files. Use a fast disk with room for twice your biggest movie.
- `PUID` / `PGID`: owner of the replaced files (see `id -u` and `id -g`).

The image contains everything, for amd64 and arm64. There is also a
[Compose file](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/packaging/docker/docker-compose.yml).

### Linux

Needs Python 3.11 or later, [pipx](https://pipx.pypa.io), git, and an ffmpeg with
x265 and SVT-AV1 (on Fedora, the one from RPM Fusion).

```bash
pipx install git+https://github.com/CWARPED/VideoLibraryOptimizer.git
vlo --open-browser
```

## First steps

1. Open **http://localhost:8077** (or `http://<server-address>:8077` with
   Docker). An assistant asks for the basics.
2. **Scan** your movie or series folder. With Docker, it is under `/media`.
3. Click **Simple mode**, set a goal and a duration, then **Add to queue**. Or
   tick files yourself in **Movies** and **Series**.
4. Press **Start the queue**.
5. When a file is ready, look at the **Preview**, then **Confirm and replace**.
   Changed your mind? **Restore the original** from the queue.

## Learn more

- [User guide](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/docs/guide.md): phone access, autostart, profiles, HEVC or AV1,
  automation, trash, troubleshooting.
- [Contributing](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/CONTRIBUTING.md): run from source, tests, architecture.
- [Report a problem](https://github.com/CWARPED/VideoLibraryOptimizer/issues)

## License

[AGPL-3.0](https://github.com/CWARPED/VideoLibraryOptimizer/blob/main/LICENSE). If you offer a modified version over a network, you must
also offer its source code.
