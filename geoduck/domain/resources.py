# SPDX-License-Identifier: GPL-2.0-or-later
"""Memory and disk of the session (#172, performance-spec §4, GD-PERF-003).

- **Own temporary folder:** DuckDB uses disk when a query does not fit in memory. If it is not set, an
  in-memory database writes to `.tmp` inside the QGIS working folder (often read-only on Windows) and the
  query fails «out of memory» when it could go on. The GeoDuck session is its own (ADR-0011 only protects
  what belongs to others): one folder per session in the system temporary folder, deleted when it closes.
- **Disk limit:** 20 GB or half the free space, whichever is lower (also the saved result, #170).
- **Budget of a Copy to QGIS:** half the free memory. If it does not fit, the user is told beforehand and
  offered «Connected» or «Export»; nothing is ever loaded without a limit.
"""

from __future__ import annotations

import itertools
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable

from geoduck.domain.i18n import decimal

#: Disk limit of DuckDB's temporary files (20 GB or 50 % of free space).
DISK_CAP = 20 * 1024**3
_SESSIONS = itertools.count(1)


def session_temp_dir(base: str | None = None) -> str:
    """A new folder per session: `<temp>/geoduck/duckdb-<process>-<n>` (two QGIS or two sessions in a row
    never share files)."""
    root = os.path.join(base or tempfile.gettempdir(), "geoduck")
    return os.path.join(root, f"duckdb-{os.getpid()}-{next(_SESSIONS)}")


_OWNED = re.compile(r"^(?:duckdb|icons|iconos)-(\d+)(?:-\d+)?$")


def process_alive(pid: int) -> bool:
    """Whether process `pid` is still running. When in doubt, yes: what belongs to an open QGIS is never
    deleted."""
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415

        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel.GetLastError() == 5  # ERROR_ACCESS_DENIED: it exists, another user's
        code = ctypes.c_ulong()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return not ok or code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)  # signal 0: only asks, does not touch the process
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def sweep_stale(base: str | None = None, alive: Callable[[int], bool] = process_alive) -> list[str]:
    """Removes from `<temp>/geoduck` the session and icon folders of a QGIS that no longer exists (it closed
    suddenly and could not remove them). Only those named `duckdb-<process>-<n>` or `icons-<process>`
    (`iconos-<process>` before 0.13)."""
    root = os.path.join(base or tempfile.gettempdir(), "geoduck")
    removed: list[str] = []
    try:
        names = os.listdir(root)
    except OSError:
        return removed
    for name in names:
        match = _OWNED.match(name)
        path = os.path.join(root, name)
        if match and os.path.isdir(path) and not os.path.islink(path) and not alive(int(match.group(1))):
            shutil.rmtree(path, ignore_errors=True)
            removed.append(name)
    return removed


def temp_limit(free_bytes: int) -> int:
    """The disk limit: 20 GB or half the free space, whichever is lower (at least 1 GB: DuckDB never gets
    nothing)."""
    return max(1024**3, min(DISK_CAP, free_bytes // 2))


def size_text(size: int) -> str:
    """«20 GB», «1.5 GB» or «640 MB», depending on the language."""
    gb = size / 1024**3
    if gb >= 1:
        return f"{decimal(gb) if gb < 10 else round(gb)} GB"
    return f"{max(1, round(size / 1024**2))} MB"


def available_memory() -> int | None:
    """The memory the system can give now (bytes), or None if unknown (no budget)."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="ascii") as info:
                for line in info:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) * 1024
        elif sys.platform == "win32":
            return _windows_available()
        elif sys.platform == "darwin":
            return _mac_available()
    except (OSError, ValueError):
        return None
    return None


def copy_budget(available: int | None) -> int | None:
    """How much a Copy to QGIS can take: half the free memory."""
    return None if available is None else available // 2


def _windows_available() -> int | None:
    import ctypes  # noqa: PLC0415 - Windows only

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    return int(status.ullAvailPhys)


def _mac_available() -> int | None:
    """Free pages on macOS (`sysctl vm.page_free_count`), without starting processes (ADR-0011). It is a
    cautious figure: it does not count the inactive memory the system could free."""
    import ctypes  # noqa: PLC0415 - macOS only

    libc = ctypes.CDLL(None)
    values = []
    for name in (b"vm.page_free_count", b"hw.pagesize"):
        value = ctypes.c_uint64(0)
        size = ctypes.c_size_t(ctypes.sizeof(value))
        if libc.sysctlbyname(name, ctypes.byref(value), ctypes.byref(size), None, 0) != 0:
            return None
        values.append(value.value)
    return int(values[0] * values[1]) or None
