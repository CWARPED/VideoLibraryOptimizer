# User guide

[Français](guide.fr.md) · [Back to the README](../README.md)

This guide follows the `main` branch. Not in 0.2.0-rc1 yet: excluding files, HDR10+
and incomplete-file detection, the map overview, stopping low-saving encodes, and
saving estimates that learn from your encodes.

- [Access from a phone](#access-from-a-phone)
- [Start with the computer](#start-with-the-computer)
- [Choosing what to encode](#choosing-what-to-encode)
- [Profiles and codecs](#profiles-and-codecs)
- [The queue](#the-queue)
- [Replacement and trash](#replacement-and-trash)
- [Automation](#automation)
- [Plex, Jellyfin, Sonarr, Radarr](#plex-jellyfin-sonarr-radarr)
- [Settings outside the app](#settings-outside-the-app)
- [Troubleshooting](#troubleshooting)

## Access from a phone

By default VLO only answers on the computer it runs on. To open it to your local
network, set `VLO_HOST=0.0.0.0` (see [below](#settings-outside-the-app)), then
visit `http://<computer-address>:8077`. Docker and the Linux service already do
this.

The first other device to connect chooses the password; each device then signs
in once every 90 days. The computer itself never needs it. To change it:
**Settings → Access from other devices**. Forgotten: run `vlo --reset-password`,
or with Docker:

```bash
docker exec -u 1000:1000 vlo vlo --reset-password    # your PUID:PGID
```

Do not expose VLO to the Internet: it has no HTTPS.

## Start with the computer

**Windows**: tick the option in the installer. From the sources:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\install-autostart.ps1 -Lan
```

`-Lan` opens access to other devices, `-Remove` uninstalls.

**Linux** (systemd user service), once `vlo` is installed:

```bash
curl -fsSL https://raw.githubusercontent.com/CWARPED/VideoLibraryOptimizer/main/packaging/linux/install-service.sh | bash
```

It listens on the local network. Settings: `~/.config/vlo/vlo.env`. Log:
`journalctl --user -u vlo -f`. From a copy of the repository, run
`packaging/linux/install-service.sh`, with `--remove` to uninstall.

In both cases VLO is restarted if it crashes. Interrupted encodes go back to the
queue and an interrupted replacement is repaired.

## Choosing what to encode

VLO compares each file's bits per pixel with a target for its resolution. The
ratio is the **overhead**: at 3×, the file uses three times what it should need.
Files under 1.1× count as already efficient.

Lists are sorted by **yield**, the estimated saving divided by the estimated
encode time. Both estimates start from reference tables and improve with your
own finished encodes.

Animation compresses better and has its own targets. It is detected with a free
[TMDB](https://www.themoviedb.org/) key, or else from words in the path (anime,
cartoon…). Click a file's type badge to correct it.

**Exclude** removes files you never want proposed; you can include them again.
The **Map** shows where the space goes.

After changing the TMDB key, the targets or the exclusions, scan again with
**Re-scan everything**.

![Library overview](images/map.png)

## Profiles and codecs

A lower CRF means better quality and a bigger file. All values can be edited in
the settings.

| Profile | CRF x265 | CRF AV1 | For |
|---|---|---|---|
| Archive | 18 | 24 | best quality |
| Light | 20 | 28 | Simple mode, "Quality" |
| Balanced | 22 | 30 | a compromise |
| Compact | 26 | 36 | Simple mode, "Space saved" |
| Mini | 28 | 42 | small files |
| Extreme | 32 | 46 | smallest files, visible loss |

**HEVC or AV1?** AV1 files are smaller but harder to play: many TVs, boxes and
NAS cannot decode them in hardware, and a Plex or Jellyfin server that has to
convert them may stutter. If in doubt, take HEVC. 8-bit plays on more old
devices; 10-bit is the default.

## The queue

Adding files never starts anything: press **Start the queue** (or **Add and
start** in Simple mode). You can pause, stop and retry each job or the whole
queue.

- Files are first copied to the work folder, which helps when the library is on
  a NAS. If it is on a disk of this computer, turn the copy off in the settings.
- Two encodes run at once by default. More can help on a processor with many
  cores.
- After 3 minutes of encoded video, a file that would save less than 15% is
  stopped and no longer proposed. **Encode anyway** overrides this; the limit is
  in the settings.

## Replacement and trash

Nothing is replaced until you confirm, unless automatic confirmation is on. Then
VLO:

1. checks that the original has not changed since the encode;
2. copies the new file next to it, then reads it back to compare;
3. moves the original to `.vlo-corbeille`, at the root of the scanned folder.

Originals stay there for 14 days, **still taking up space**. The delay is in the
settings, along with a button to empty the trash now. With 0 days, the original
is deleted on confirmation and cannot be restored.

If `.vlo-corbeille` shows up in Plex or Jellyfin, exclude it there.

## Automation

In **Settings → Automation**:

- **Time window**: encode only between two times, for example 23:00 to 07:00.
- **Pause while the PC is in use**: encodes freeze when other programs load the
  processor or graphics card, then resume. Graphics load is read on Linux (AMD,
  NVIDIA) and on Windows with NVIDIA; elsewhere only the processor counts.
- **Automatic confirmation**: successful encodes replace the original without
  asking. Requires the trash.

**Start now** overrides the window and the pause until the queue stops.

## Plex, Jellyfin, Sonarr, Radarr

Enter their address and key in the settings, then press **Test**. After each
replacement, VLO asks them to re-read the folder. Folders are matched by name, so
different mount paths need no configuration.

Sonarr and Radarr may download a release again if their quality profile still
wants a better one. Adjust the profile's cutoff if that happens.

## Settings outside the app

Almost everything is in **Settings**. These environment variables are read at
startup:

| Variable | Default | Role |
|---|---|---|
| `VLO_HOST` | `127.0.0.1` | `0.0.0.0` to allow other devices |
| `VLO_PORT` | `8077` | port |
| `VLO_DB_PATH` | in the data folder | database file |
| `VLO_WORK_DIR` | in the data folder | temporary files |
| `VLO_FFMPEG_PATH`, `VLO_FFPROBE_PATH` | found on the `PATH` | another ffmpeg |

Example: `VLO_HOST=0.0.0.0 vlo`. With pipx on Linux, the data folder is
`~/.local/share/videolibraryoptimizer`.

## Troubleshooting

- **ffmpeg is missing or incomplete**: `ffmpeg -hide_banner -encoders` must list
  `libx265` and `libsvtav1`.
- **The disk is no emptier**: empty VLO's trash, then the NAS's own recycle bin
  if it has one.
- **A file is not proposed**: it is already efficient, excluded, Dolby Vision,
  HDR10+ or incomplete.
- **An encode failed**: its card in the queue says why; **Logs** has the full
  ffmpeg output. Attach it if you
  [open an issue](https://github.com/CWARPED/VideoLibraryOptimizer/issues).
