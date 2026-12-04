# SPDX-License-Identifier: GPL-2.0-or-later
"""Process memory for the benchmark and the stress test, on Linux, macOS and Windows.

`resource` does not exist on Windows: there it asks `GetProcessMemoryInfo` (psapi) through ctypes, with no
new dependencies.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

MB = 1024 * 1024


class _Counters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),  # DWORD
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _windows() -> _Counters:
    """The process memory counters. With argtypes and restype declared: without them ctypes passes the
    64-bit HANDLE as a 32-bit int and Windows rejects the call."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.argtypes = []
    query = kernel32.K32GetProcessMemoryInfo
    query.restype = wintypes.BOOL
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    if not query(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
    return counters


def peak_mb() -> float:
    """Peak resident memory of the process (QGIS + worker), in MB."""
    if sys.platform == "win32":
        return _windows().PeakWorkingSetSize / MB
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / MB if sys.platform == "darwin" else peak / 1024


def rss_mb() -> float:
    """The memory the process uses now (not the peak): `/proc` on Linux, the working set on Windows; on
    macOS, the peak."""
    if sys.platform == "win32":
        return _windows().WorkingSetSize / MB
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return peak_mb()
