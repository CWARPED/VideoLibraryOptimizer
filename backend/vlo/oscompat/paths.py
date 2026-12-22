"""Path helpers that differ per OS."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import IS_WINDOWS


def user_data_dir() -> Path:
    """Per-user folder for the database, work files and downloaded ffmpeg when
    the app is installed as a package (pip/pipx) rather than run from its tree."""
    home = Path.home()
    if IS_WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "VideoLibraryOptimizer"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "VideoLibraryOptimizer"
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "videolibraryoptimizer"


def exe_name(name: str) -> str:
    """Executable file name: ``ffmpeg.exe`` on Windows, ``ffmpeg`` elsewhere."""
    return f"{name}.exe" if IS_WINDOWS else name


def long_path(path: Path | str) -> str:
    r"""Path string safe for shutil/os operations on very long paths.

    Windows (without the LongPathsEnabled policy) rejects paths of 260+
    characters unless they carry the ``\\?\`` prefix -- common with deep series
    folders on a NAS. Other OSes have no such limit: the path is returned as is.
    """
    s = str(path)
    if not IS_WINDOWS or s.startswith("\\\\?\\"):
        return s
    absolute = os.path.abspath(s)
    if len(absolute) < 240:
        return s
    if absolute.startswith("\\\\"):  # UNC \\server\share -> \\?\UNC\server\share
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute
