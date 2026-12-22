"""How to get ffmpeg on this OS (first-run assistant)."""

from __future__ import annotations

from pathlib import Path

from . import IS_LINUX, IS_WINDOWS


def platform_name() -> str:
    return "windows" if IS_WINDOWS else "linux" if IS_LINUX else "other"


def _os_release(path: Path = Path("/etc/os-release")) -> set[str]:
    """IDs of this Linux distribution and its parents (ID + ID_LIKE)."""
    ids: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, val = line.partition("=")
            if key in ("ID", "ID_LIKE"):
                ids.update(val.strip().strip('"').lower().split())
    except OSError:
        pass
    return ids


def ffmpeg_install_hint(os_release: Path = Path("/etc/os-release")) -> str | None:
    """Shell command installing ffmpeg with x265 + SVT-AV1, or None (Windows:
    the app downloads it itself)."""
    if IS_WINDOWS:
        return None
    ids = _os_release(os_release)
    if "fedora" in ids or "rhel" in ids:
        return "sudo dnf install ffmpeg   # dépôt RPM Fusion (ffmpeg complet)"
    if "debian" in ids or "ubuntu" in ids:
        return "sudo apt install ffmpeg"
    if "arch" in ids:
        return "sudo pacman -S ffmpeg"
    if "opensuse" in ids or "suse" in ids:
        return "sudo zypper install ffmpeg   # dépôt Packman (ffmpeg complet)"
    if not IS_LINUX:
        return "brew install ffmpeg"
    return "Installe « ffmpeg » avec le gestionnaire de paquets de ta distribution"
