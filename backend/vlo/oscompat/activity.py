"""Graphics-card load, per OS (best effort; ``None`` when it cannot be read).

Used with the CPU load to tell that the PC is in use (a game barely loads a
16-core CPU but keeps the GPU busy).

- Linux, AMD: ``gpu_busy_percent`` in sysfs (amdgpu driver).
- NVIDIA, Windows and Linux: ``nvidia-smi``.
- Windows with an AMD/Intel card: no cheap source, ``None`` (the CPU load of
  the other programs is then the only signal).

Never raises.
"""

from __future__ import annotations

import glob
import logging
import shutil
import subprocess

from . import IS_LINUX

logger = logging.getLogger("vlo.sys")

_SYSFS_GLOB = "/sys/class/drm/card*/device/gpu_busy_percent"
_nvidia_smi: str | None | bool = False  # False = not looked up yet


def _read_sysfs() -> float | None:
    best: float | None = None
    for path in glob.glob(_SYSFS_GLOB):
        try:
            with open(path, encoding="ascii") as fh:
                val = float(fh.read().strip())
        except (OSError, ValueError):
            continue
        best = val if best is None else max(best, val)
    return best


def _read_nvidia() -> float | None:
    global _nvidia_smi
    if _nvidia_smi is False:
        _nvidia_smi = shutil.which("nvidia-smi")
    if not _nvidia_smi:
        return None
    try:
        out = subprocess.run(
            [_nvidia_smi, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            check=False, capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        vals = [float(ln) for ln in (out.stdout or "").split() if ln.strip()]
        return max(vals) if vals else None
    except Exception as exc:  # noqa: BLE001 - monitoring must never crash the app
        logger.debug("nvidia-smi read failed: %s", exc)
        return None


def gpu_busy_percent() -> float | None:
    """Load of the busiest graphics card, 0-100 (``None`` when unknown)."""
    if IS_LINUX:
        val = _read_sysfs()
        if val is not None:
            return val
    return _read_nvidia()
