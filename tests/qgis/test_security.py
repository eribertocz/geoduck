# SPDX-License-Identifier: GPL-2.0-or-later
"""AT-SEC-001 (G11, GD-SEC-001; spec/docs/security.md §2, §4 and §7): what GeoDuck does on its own with
extensions, read-only databases and logs. Real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import hashlib
import logging

import duckdb
import pytest

from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
from geoduck.domain.export import ExportFormat, ExportRequest
from geoduck.domain.session import SessionState
from tests.qgis import test_pro_workspace as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_spatial_index import _spatial_available
from tests.qgis.test_pro_workspace import has, run, start

pytestmark = pytest.mark.qgis

coordinator = base.coordinator
delete_widgets_in_the_main_thread = base.delete_widgets_in_the_main_thread


def ask(coordinator, sql):
    """A read on GeoDuck's connection, without going through the interface."""
    handle = coordinator._engine.submit(lambda h, _t: h.execute(sql, max_rows=1000).rows)
    return handle.future.result(30)


def loaded_by_default():
    con = duckdb.connect()
    try:
        return {
            r[0]
            for r in con.execute("SELECT extension_name FROM duckdb_extensions() WHERE loaded").fetchall()
        }
    finally:
        con.close()


def ready(coordinator):
    assert wait_for(lambda: coordinator.state is SessionState.READY)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(not _spatial_available(), reason="without the spatial extension")
def test_geoduck_only_loads_spatial_and_never_unsigned_extensions(coordinator, tmp_path, monkeypatch):
    monkeypatch.setenv("GEODUCK_SPATIAL", "1")  # as in QGIS: spatial is loaded at start (#193)
    start(coordinator)
    assert [tuple(r) for r in ask(coordinator, "SELECT current_setting('allow_unsigned_extensions')")] == [
        (False,)
    ]
    run(
        coordinator,
        "CREATE TABLE points AS SELECT range AS id, ST_Point(range, range) AS geom FROM range(20)",
        has("points"),
    )
    for fmt, name in (
        (ExportFormat.PARQUET, "p.parquet"),
        (ExportFormat.CSV, "p.csv"),
        (ExportFormat.GPKG, "p.gpkg"),
    ):
        coordinator.export(
            ExportRequest("SELECT * FROM points", str(tmp_path / name), fmt, allow_spatial=True)
        )
        ready(coordinator)
        assert (tmp_path / name).exists()
    run(
        coordinator,
        f"CREATE TABLE back AS SELECT * FROM read_parquet('{tmp_path / 'p.parquet'}')",
        has("back"),
    )
    loaded = {r[0] for r in ask(coordinator, "SELECT extension_name FROM duckdb_extensions() WHERE loaded")}
    assert "spatial" in loaded
    assert loaded - loaded_by_default() <= {"spatial"}, loaded - loaded_by_default()


def test_nothing_geoduck_does_writes_to_a_read_only_database(coordinator, tmp_path):
    path = tmp_path / "census.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE blocks AS SELECT range AS id FROM range(50)")
    con.close()
    before = digest(path)
    start(coordinator)
    run(coordinator, f"ATTACH '{path}' AS census (READ_ONLY)", has("blocks"))
    events = []
    coordinator.subscribe(lambda e: events.append(type(e).__name__))
    coordinator.drop_object(("census", "main", "blocks"), False)
    ready(coordinator)
    assert "DropFailed" in events
    coordinator.export(
        ExportRequest("SELECT * FROM census.blocks", str(tmp_path / "copy.parquet"), ExportFormat.PARQUET)
    )
    ready(coordinator)  # reading and exporting do work: it writes another file, not the database
    run(coordinator, "DETACH census")
    assert digest(path) == before


def test_user_sql_and_its_values_are_not_written_to_the_log(coordinator, caplog, tmp_path):
    secret = "S3CR3T-7731"
    start(coordinator)
    with caplog.at_level(logging.DEBUG, logger="geoduck"):
        run(coordinator, f"CREATE TABLE clients AS SELECT '{secret}' AS key")
        run(coordinator, f"SELECT * FROM tbl_that_no_exists WHERE key = '{secret}'")
        missing = tmp_path / f"{secret}.duckdb"
        coordinator.attach_database(
            AttachRequest(str(missing), AccessMode.READ_ONLY, OpenAction.OPEN_EXISTING)
        )
        ready(coordinator)
    assert caplog.records  # GeoDuck does log what happens (states, codes)…
    assert all(secret not in r.getMessage() for r in caplog.records)  # …but never the SQL or its values
