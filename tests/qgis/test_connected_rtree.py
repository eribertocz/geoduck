# SPDX-License-Identifier: GPL-2.0-or-later
"""Connected layers on tables with an R-tree spatial index (#154)."""

from __future__ import annotations

import duckdb
import pytest
from qgis.core import QgsFeatureRequest, QgsProject, QgsRectangle

from tests.qgis.test_lifecycle_connected import attach
from tests.qgis.test_load_connected import Session

pytestmark = pytest.mark.qgis

ROWS = 1_000_000


def _spatial_available() -> bool:
    con = duckdb.connect()
    try:
        con.execute("LOAD spatial")
        return True
    except duckdb.Error:
        return False
    finally:
        con.close()


needs_spatial = pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")


@pytest.fixture
def session(qgis_app, monkeypatch):
    monkeypatch.setenv("GEODUCK_SPATIAL", "1")
    s = Session()
    yield s
    s.close()
    QgsProject.instance().removeAllMapLayers()


def make_db(path, key, index=True):
    con = duckdb.connect(str(path))
    if index:
        con.execute("LOAD spatial")
    pk = "id INTEGER PRIMARY KEY" if key else "id INTEGER"
    con.execute(
        f"CREATE TABLE t ({pk}, g GEOMETRY); "
        "INSERT INTO t SELECT range, ('POINT(' || (range % 1000) || ' ' || (range // 1000) || ')')::GEOMETRY "
        f"FROM range({ROWS})" + ("; CREATE INDEX r ON t USING RTREE (g)" if index else "")
    )
    con.close()
    return path


@needs_spatial
@pytest.mark.parametrize("key", [True, False], ids=["with-key", "without-key"])
def test_a_view_over_an_rtree_table_reads_every_feature(session, tmp_path, key):
    attach(session, make_db(tmp_path / "rtree.duckdb", key))
    _, layer = session.load('SELECT * FROM "d"."main"."t"', name="t", source=("d", "main", "t"))
    # 60,000 of 1,000,000 points: DuckDB uses the index and the view takes two pages
    request = QgsFeatureRequest().setFilterRect(QgsRectangle(0, 0, 999, 59))
    provider = layer.dataProvider()
    assert sum(1 for _ in layer.getFeatures(request)) == 60_000, provider.last_error
    assert not provider.unavailable


@pytest.mark.parametrize("key", [True, False], ids=["with-key", "without-key"])
def test_a_view_over_a_large_reopened_file_reads_every_feature(session, tmp_path, key):
    """DuckDB 1.5.0–1.5.3 skipped the rows in the rectangle when a large file database was reopened (that is
    why the minimum is 1.5.4)."""
    attach(session, make_db(tmp_path / "big.duckdb", key, index=False))
    _, layer = session.load('SELECT * FROM "d"."main"."t"', name="t", source=("d", "main", "t"))
    request = QgsFeatureRequest().setFilterRect(QgsRectangle(0, 0, 999, 59))
    assert sum(1 for _ in layer.getFeatures(request)) == 60_000, layer.dataProvider().last_error
