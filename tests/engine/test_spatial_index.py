# SPDX-License-Identifier: GPL-2.0-or-later
"""R-tree spatial index from GeoDuck (#154): create it, drop it and see it in the catalog."""

from __future__ import annotations

import duckdb
import pytest

from geoduck.engine.catalog import _single_column
from geoduck.engine.worker import SessionWorker

TIMEOUT = 120


def _spatial_available() -> bool:
    con = duckdb.connect()
    try:
        con.execute("LOAD spatial")
        return True
    except duckdb.Error:
        return False
    finally:
        con.close()


@pytest.mark.parametrize(
    ("expressions", "column"),
    [("[g]", ["g"]), ("['\"Geom col\"']", ["Geom col"]), (["g"], ["g"]), ("[a, b]", []), ("", [])],
)
def test_the_column_of_an_index_as_duckdb_lists_it(expressions, column):
    assert _single_column(expressions) == column


@pytest.fixture
def worker():
    w = SessionWorker(":memory:", spatial=True)
    w.start().result(TIMEOUT)
    yield w
    w.close().result(TIMEOUT)


def sql(worker, text):
    return worker.submit(lambda h, t: h.execute(text)).future.result(TIMEOUT)


@pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")
def test_create_and_remove_a_spatial_index_with_any_names(worker):
    sql(worker, 'CREATE SCHEMA "My schema"')
    sql(worker, 'CREATE TABLE "My schema"."My parcels" (id INTEGER, "Geom col" GEOMETRY)')
    source = ("memory", "My schema", "My parcels")
    catalog = worker.spatial_index(source, "Geom col", None).future.result(TIMEOUT)
    index = catalog.spatial_index("MEMORY", "my schema", "my parcels", "geom col")
    assert index is not None and index.column == "Geom col"
    assert catalog.spatial_index(*source, "id") is None
    catalog = worker.spatial_index(source, "Geom col", index.name).future.result(TIMEOUT)
    assert catalog.spatial_indexes == ()
