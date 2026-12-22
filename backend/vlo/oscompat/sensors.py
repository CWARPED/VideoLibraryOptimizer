"""Best-effort CPU temperature, per OS.

- Linux: ``psutil.sensors_temperatures()`` (hwmon: ``k10temp`` on AMD,
  ``coretemp`` on Intel).
- Windows: psutil exposes nothing and the ACPI thermal zone is usually denied or
  meaningless (especially on Ryzen), so the value is read from a
  **LibreHardwareMonitor / OpenHardwareMonitor** WMI namespace -- available only
  while one of those tools is running.

Every reader returns ``(None, None)`` when no source is available; it never
raises.
"""

from __future__ import annotations

import logging
import subprocess

import psutil

from . import IS_LINUX, IS_WINDOWS

logger = logging.getLogger("vlo.sys")

_PS_TEMP = r"""
$ErrorActionPreference='SilentlyContinue'
foreach ($ns in @('LibreHardwareMonitor','OpenHardwareMonitor')) {
  $s = Get-CimInstance -Namespace "root/$ns" -ClassName Sensor |
       Where-Object { $_.SensorType -eq 'Temperature' -and $_.Name -like '*CPU*' }
  if ($s) {
    $v = $s | Where-Object { $_.Name -match 'Package|Tctl|Tdie' } | Select-Object -First 1
    if (-not $v) { $v = $s | Sort-Object Value -Descending | Select-Object -First 1 }
    Write-Output ('{0}|{1}' -f [math]::Round($v.Value,1), $ns)
    break
  }
}
"""


# hwmon drivers that report the CPU package, most specific first.
_LINUX_CPU_SENSORS = ("k10temp", "zenpower", "coretemp", "cpu_thermal", "acpitz")
_LINUX_PACKAGE_LABELS = ("tctl", "tdie", "package id 0")


def _read_temp_linux() -> tuple[float | None, str | None]:
    """CPU temperature from hwmon via psutil (or None)."""
    try:
        sensors = psutil.sensors_temperatures()
    except Exception as exc:  # noqa: BLE001 - monitoring must never crash the app
        logger.debug("temperature read failed: %s", exc)
        return None, None
    for driver in _LINUX_CPU_SENSORS:
        entries = sensors.get(driver) or []
        if not entries:
            continue
        pkg = [e for e in entries if (e.label or "").lower() in _LINUX_PACKAGE_LABELS]
        best = pkg[0] if pkg else max(entries, key=lambda e: e.current)
        return round(best.current, 1), driver
    return None, None


def read_cpu_temperature() -> tuple[float | None, str | None]:
    """Best-effort CPU temperature in °C and its source name (or ``(None, None)``)."""
    if IS_LINUX:
        return _read_temp_linux()
    if IS_WINDOWS:
        return _read_temp_windows()
    return None, None


def _read_temp_windows() -> tuple[float | None, str | None]:
    """Query a HardwareMonitor WMI namespace for a CPU temperature (or None)."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TEMP],
            check=False, capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
        if lines:
            val, _, src = lines[-1].partition("|")
            return float(val), (src or "hwmonitor")
    except Exception as exc:  # noqa: BLE001 - monitoring must never crash the app
        logger.debug("temperature read failed: %s", exc)
    return None, None
