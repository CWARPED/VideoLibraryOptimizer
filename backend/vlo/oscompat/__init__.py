"""Everything that depends on the operating system lives in this package.

The rest of ``vlo`` is OS-neutral and imports only the names below, so a new
feature or a fix is written once for Windows and Linux. When behaviour has to
differ, add a function here (with both implementations side by side) rather than
testing ``os.name`` elsewhere.

- :mod:`.suspend`   pause/resume a process (ntdll on Windows, SIGSTOP/SIGCONT on POSIX)
- :mod:`.lifetime`  kill ffmpeg if the app dies (Job Object / PR_SET_PDEATHSIG)
- :mod:`.paths`     long-path prefix (Windows only, no-op elsewhere)
- :mod:`.sensors`   CPU temperature (WMI HardwareMonitor / Linux hwmon)
"""

from __future__ import annotations

import os
import sys

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")

# The in-app ffmpeg download fetches Windows builds; elsewhere ffmpeg comes from
# the system package manager.
FFMPEG_DOWNLOAD_SUPPORTED = IS_WINDOWS

from .install import ffmpeg_install_hint, platform_name
from .lifetime import bind_process_lifetime, spawn_kwargs
from .paths import exe_name, long_path, user_data_dir
from .suspend import resume_process, suspend_process

__all__ = [
    "FFMPEG_DOWNLOAD_SUPPORTED",
    "IS_LINUX",
    "IS_WINDOWS",
    "bind_process_lifetime",
    "exe_name",
    "ffmpeg_install_hint",
    "long_path",
    "platform_name",
    "resume_process",
    "spawn_kwargs",
    "suspend_process",
    "user_data_dir",
]
