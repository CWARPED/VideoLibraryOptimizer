"""Application configuration (environment + defaults)."""

from __future__ import annotations

import shutil
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .oscompat import user_data_dir

# Video container extensions we consider part of a library.
VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".ts", ".m2ts", ".mpg", ".mpeg", ".webm"}
)

# Folder (at the top of a scanned library) holding originals after a replacement.
TRASH_DIRNAME = ".vlo-corbeille"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_root(project_root: Path = _PROJECT_ROOT) -> Path:
    """Folder holding data/, work/ and ffmpeg/: the app's own tree when run from
    source or the portable bundle (frontend/ sits at its root), the user's data
    folder when installed as a package (pip/pipx: site-packages is not a place
    for a database)."""
    if (project_root / "frontend").is_dir():
        return project_root
    return user_data_dir()


_DATA_ROOT = data_root()
# Where the app downloads its own ffmpeg when none is installed (Windows).
BUNDLED_FFMPEG_DIR = _DATA_ROOT / "ffmpeg" / "bin"


class Settings(BaseSettings):
    """Runtime settings, overridable via VLO_* environment variables or .env."""

    model_config = SettingsConfigDict(env_prefix="VLO_", env_file=".env", extra="ignore")

    db_path: Path = Field(default=_DATA_ROOT / "data" / "vlo.db")
    work_dir: Path = Field(default=_DATA_ROOT / "work")

    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"

    # Scoring weights / references (also persisted in DB settings; env is the boot default).
    weight_overhead: float = 0.5
    weight_gain: float = 0.5
    gain_ref_gb: float = 10.0
    min_overhead_ratio: float = 1.1  # below this, a file is not worth re-encoding

    # Scan throughput: parallel ffprobe workers per scan (also a DB setting).
    scan_workers: int = 8

    # Content-type detection (TMDB). Key/enabled also overridable via DB settings.
    tmdb_api_key: str = ""
    tmdb_enabled: bool = True

    # Safety / behaviour.
    exclude_dolby_vision: bool = True
    exclude_hdr10_plus: bool = True
    disk_space_margin_bytes: int = 5 * 1024**3  # 5 GiB headroom in work_dir
    duration_tolerance_pct: float = 0.5  # |out-src| must be within this % of source duration
    # Days an original stays in the trash after a replacement (0 = delete at once).
    trash_days: float = 14

    # Encoding throughput / output naming.
    max_parallel_encodes: int = 2  # one 1080p encode under-uses a 16c/32t CPU
    # The queue only runs when the user starts it ("Lancer la file"): adding
    # files never starts an encode, and the queue stops by itself once empty.
    queue_manual_start: bool = True
    # Copy each source into work_dir before encoding (NAS / network library:
    # ffmpeg then reads a local file). Off for a library on a local disk:
    # ffmpeg reads the original in place, saving a copy and its disk space.
    copy_to_work: bool = True
    filename_tag: str = ""  # appended to the output filename stem, e.g. " x265"
    rewrite_codec_tags: bool = False  # replace codec tokens in name/title (x264->x265…)

    # Server.
    host: str = "127.0.0.1"
    port: int = 8077

    # Access control. Requests from these client addresses skip the password
    # (the PC itself); everyone else must log in once a password is set.
    trusted_hosts: list[str] = ["127.0.0.1", "::1"]
    session_days: int = 90  # how long a login stays valid on a device

    def resolve_binaries(self) -> tuple[str, str]:
        """Return (ffmpeg, ffprobe) absolute paths, resolving via PATH if needed."""
        from .oscompat import exe_name

        def find(path: str, name: str) -> str:
            found = shutil.which(path)
            if found:
                return found
            bundled = BUNDLED_FFMPEG_DIR / exe_name(name)
            if path == name and bundled.is_file():  # default name: try our own copy
                return str(bundled)
            return path

        return find(self.ffmpeg_path, "ffmpeg"), find(self.ffprobe_path, "ffprobe")


_settings: Settings | None = None


def get_settings() -> Settings:
    """Cached settings singleton."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
