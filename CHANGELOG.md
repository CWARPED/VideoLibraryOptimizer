# Changelog

## 0.2.0

First version for Linux and Docker, with a Windows installer and an interface in
English and French.

### Choosing files
- Simple mode: set a goal (quality or space) and a duration, VLO picks the files.
- Lists sorted by space freed per hour of encoding, with time estimates.
- Saving and time estimates learn from your finished encodes.
- Select whole seasons or several series; exclude files you never want proposed.
- Library overview: what takes space and what can be recovered.
- HDR10+ and incomplete (cut short) files are detected and left out.

### Encoding
- The queue starts only when you ask, with pause, stop and retry for each job.
- An encode that would save too little is stopped after a few minutes (15% by
  default, adjustable).
- Time window, and pause while the PC is in use.
- Local libraries can be encoded in place, without a copy to the work folder.
- Fixed: some MP4 files came out twice as long.

### Replacing
- Before/after preview.
- Originals go to a trash and can be restored; the copy is verified first.
- Optional automatic confirmation.

### Around the app
- Interface redesigned for phones, password for other devices.
- Plex, Jellyfin/Emby, Sonarr and Radarr refresh; ntfy, Discord and Telegram
  notifications.
- First-run assistant, start with the computer, restart after a crash.

[All changes since 0.1.8](https://github.com/CWARPED/VideoLibraryOptimizer/compare/v0.1.8...v0.2.0)
