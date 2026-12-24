"""Translate a path of this machine into the path another program sees.

The same library is rarely mounted at the same place everywhere: this app reads
``/home/me/mnt/nas/Plex/Film/Dune (2021)/Dune.mkv`` while Plex, on the NAS,
knows ``/volume1/Plex/Film/Dune (2021)/Dune.mkv`` (or ``/data/movies/...`` in a
container, or ``D:\\Media\\Film\\...`` on Windows). No setting is needed: the
other program tells us its library folders, and a folder whose *name* appears
in our path is the same folder.
"""

from __future__ import annotations

import re

_SPLIT = re.compile(r"[\\/]+")


def split_path(path: str) -> list[str]:
    return [p for p in _SPLIT.split(path or "") if p]


def _join(root: str, rest: list[str]) -> str:
    sep = "\\" if ("\\" in root and "/" not in root) else "/"
    return sep.join([root.rstrip("\\/"), *rest]) if rest else root.rstrip("\\/") or root


def remap(local_path: str, remote_roots: list[str]) -> str | None:
    """``local_path`` as seen by a program whose library folders are
    ``remote_roots`` (``None`` when none of them matches).

    A root matches when its last folder name is one of the folders of
    ``local_path`` (case-insensitive). The deepest match wins, so
    ``/data/tv/Anime`` is preferred to ``/data/tv`` for a file under ``.../tv/Anime/``.
    """
    parts = split_path(local_path)
    lowered = [p.lower() for p in parts]
    best: tuple[int, str] | None = None
    for root in remote_roots:
        segs = split_path(root)
        if not segs:
            continue
        name = segs[-1].lower()
        # Folders only: the last part of local_path is the file (or the folder) itself.
        idx = max((i for i, p in enumerate(lowered[:-1]) if p == name), default=-1)
        if idx < 0:
            continue
        if best is None or idx > best[0]:
            best = (idx, _join(root, parts[idx + 1:]))
    return best[1] if best else None


def remap_dir(local_dir: str, remote_roots: list[str]) -> str | None:
    """Same as :func:`remap` for a folder (which may be a library folder itself)."""
    mapped = remap(local_dir.rstrip("\\/") + "/_", remote_roots)
    return None if mapped is None else mapped[:-2]


def folder_names(local_path: str) -> list[str]:
    """Names of the folders containing ``local_path``, nearest first (lower-case)."""
    return [p.lower() for p in reversed(split_path(local_path)[:-1])]
