# SPDX-License-Identifier: GPL-2.0-or-later
"""`tools/perf/procmem.py`: process memory for the benchmark and the stress test, also on Windows (where
`resource` does not exist)."""

from __future__ import annotations

import ctypes
import importlib.util
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "tools" / "perf" / "procmem.py"


def load():
    spec = importlib.util.spec_from_file_location("procmem", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_peak_and_current_memory_are_positive_megabytes():
    procmem = load()
    assert 1 < procmem.peak_mb() < 1_000_000
    assert 1 < procmem.rss_mb() <= procmem.peak_mb() + 1


def test_the_module_never_imports_resource_at_the_top():
    source = PATH.read_text(encoding="utf-8")
    assert "\nimport resource" not in source  # on Windows that import stops the benchmark


def test_the_windows_call_declares_its_signature():
    """Without argtypes, ctypes passes the 64-bit HANDLE as a 32-bit int and Windows rejects the call
    (OSError on 64-bit Windows)."""
    source = PATH.read_text(encoding="utf-8")
    assert (
        "query.argtypes = [wintypes.HANDLE" in source
        and "GetCurrentProcess.restype = wintypes.HANDLE" in source
    )
    procmem = load()
    if ctypes.sizeof(ctypes.c_size_t) == 8:  # 64-bit PROCESS_MEMORY_COUNTERS: 72 bytes
        assert ctypes.sizeof(procmem._Counters) == 72 and procmem._Counters.PeakWorkingSetSize.offset == 8


@pytest.mark.skipif(sys.platform != "win32", reason="Windows counters")
def test_windows_counters():
    procmem = load()
    counters = procmem._windows()
    assert counters.PeakWorkingSetSize >= counters.WorkingSetSize > 0


def test_the_bench_the_stress_and_the_verifier_run_without_pytest():
    """They run with QGIS's own Python (OSGeo4W on Windows has no pytest)."""
    perf = PATH.parent
    for script in (perf / "bench.py", perf / "stress.py", perf.parent / "verify_env.py"):
        source = script.read_text(encoding="utf-8")
        assert "tests.qgis.conftest" not in source and "import pytest" not in source
    fake = (perf.parents[1] / "tests" / "qgis" / "fake_iface.py").read_text(encoding="utf-8")
    assert "pytest" not in fake.split('"""', 2)[2]  # the docstring names it; the code does not
