"""Path helpers that differ per OS."""

from __future__ import annotations

import os
from pathlib import Path

from . import IS_WINDOWS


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
