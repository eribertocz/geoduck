# SPDX-License-Identifier: GPL-2.0-or-later
"""F-130: GeoDuck opens even if `pyarrow.parquet` does not load.

In Windows QGIS (OSGeo4W 3.44) the `pyarrow._parquet` DLL failed on import and GeoDuck never started:
`initGui` imported `pyarrow.parquet` when loading the send to DuckDB. Now it is only imported when checking
whether a layer is GeoParquet, and without it the layer takes the general path.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from geoduck.qgis_bridge import importer

pytestmark = pytest.mark.qgis


def test_geoduck_starts_without_pyarrow_parquet():
    """In another process, unable to import `pyarrow.parquet`: the plugin starts and unloads."""
    script = """
import os, sys
sys.modules["pyarrow.parquet"] = None  # importing it raises ImportError, like the broken DLL
from qgis.core import QgsApplication
app = QgsApplication([], False); app.initQgis()
import geoduck
from tests.qgis.conftest import FakeIface
plugin = geoduck.classFactory(FakeIface()); plugin.initGui()
assert plugin.content is not None
plugin.unload()
print("OK", flush=True)
os._exit(0)
"""
    root = str(Path(__file__).resolve().parents[2])
    paths = os.pathsep.join([root, os.environ.get("PYTHONPATH", ""), *sys.path])
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": paths},
    )
    assert done.stdout.strip().endswith("OK"), done.stderr[-2000:]


def test_without_pyarrow_parquet_a_parquet_is_not_taken_as_geoparquet(tmp_path, monkeypatch):
    path = tmp_path / "layer.parquet"
    path.write_bytes(b"PAR1")
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    assert importer._parquet_metadata(str(path)) is None
