# SPDX-License-Identifier: GPL-2.0-or-later
"""«Send to DuckDB»: batches in one transaction, against real DuckDB (G8 · E1; AT-IMP-004, 006, 007).

Here a test thread produces the Arrow batches (in E2, a `QgsTask` that reads the layer). Without `spatial`.
"""

from __future__ import annotations

import json
import threading
import time

import pyarrow as pa
import pytest

from geoduck.domain.channel import BatchChannel, ConsumerGoneError
from geoduck.domain.errors import EngineError, GeoDuckError, OperationCancelledError, TransactionError
from geoduck.domain.importing import WKB_COLUMN, ImportColumn, ImportGeometry, ImportJob, ImportMode
from geoduck.engine.worker import SessionWorker

pytestmark = pytest.mark.engine

TIMEOUT = 60
#: POINT(-68.15 -16.5) as little-endian WKB.
LAPAZ = bytes.fromhex("01010000009a999999990951c000000000008030c0")
COLUMNS = (
    ImportColumn("id", "id", "BIGINT"),
    ImportColumn("name", "name", "VARCHAR"),
    ImportColumn("high", "high", "DATE"),
)
PROJJSON = json.dumps(
    {
        "type": "GeographicCRS",
        "name": "WGS 84 custom",
        "datum": {
            "type": "GeodeticReferenceFrame",
            "name": "WGS 84",
            "ellipsoid": {"name": "WGS 84", "semi_major_axis": 6378137, "inverse_flattening": 298.257223563},
        },
        "coordinate_system": {
            "subtype": "ellipsoidal",
            "axis": [
                {"name": "Longitude", "abbreviation": "lon", "direction": "east", "unit": "degree"},
                {"name": "Latitude", "abbreviation": "lat", "direction": "north", "unit": "degree"},
            ],
        },
    }
)


@pytest.fixture
def worker():
    w = SessionWorker()
    w.start().result(TIMEOUT)
    yield w
    w.close().result(TIMEOUT)


def sql(worker, text, max_rows=1000):
    return worker.submit(lambda h, t: h.execute(text, max_rows=max_rows)).future.result(TIMEOUT).rows


def batch(start, n, wkb=LAPAZ):
    import datetime as dt

    return pa.record_batch(
        {
            "id": pa.array(range(start, start + n), pa.int64()),
            "name": pa.array([f"N{i}" for i in range(start, start + n)]),
            "high": pa.array([dt.date(2025, 1, 1)] * n, pa.date32()),
            WKB_COLUMN: pa.array([wkb if i % 10 else None for i in range(start, start + n)], pa.binary()),
        }
    )


def job(table, mode=ImportMode.CREATE, crs="EPSG:4326", **kw):
    geometry = ImportGeometry("geom", crs) if crs is not False else None
    return ImportJob(kw.pop("layer", table), table, mode, COLUMNS, geometry, **kw)


def send(worker, jobs, batches, *, delay=0.0, fail_at=None):
    """Produces the batches in another thread; returns (result or error, producer ended without a hang)."""
    channel = BatchChannel(capacity=2)
    handle = worker.import_batches(jobs, channel)
    done = threading.Event()

    def produce():
        try:
            for k, item in enumerate(batches):
                if fail_at is not None and k == fail_at:
                    channel.fail(RuntimeError("failure to read the layer"))
                    return
                channel.put(item)
                time.sleep(delay)
            channel.finish()
        except ConsumerGoneError:
            pass
        finally:
            done.set()

    threading.Thread(target=produce, daemon=True).start()
    try:
        result = handle.future.result(TIMEOUT)
    except BaseException as exc:
        result = exc
    return result, done.wait(TIMEOUT), handle


def test_create_writes_every_batch_with_geometry_and_crs(worker):
    jobs = [job("points")]
    report, finished, _ = send(worker, jobs, [(0, batch(0, 50_000)), (0, batch(50_000, 50_000))])
    assert finished and not isinstance(report, BaseException), report
    assert [(t.display, t.rows, t.mode) for t in report.tables] == [
        ("memory.main.points", 100_000, ImportMode.CREATE)
    ]
    assert sql(worker, "SELECT count(*), count(geom), min(high) FROM points")[0][:2] == (100_000, 90_000)
    types = dict(
        sql(worker, "SELECT column_name, data_type FROM duckdb_columns() WHERE table_name = 'points'")
    )
    assert types == {"id": "BIGINT", "name": "VARCHAR", "high": "DATE", "geom": "GEOMETRY('EPSG:4326')"}
    assert sql(worker, "SELECT ST_AsText(geom) FROM points WHERE id = 1")[0][0] == "POINT (-68.15 -16.5)"


def test_custom_crs_as_projjson_and_no_crs(worker):
    report, _, _ = send(
        worker, [job("a", crs=PROJJSON), job("b", crs=None)], [(0, batch(0, 5)), (1, batch(0, 5))]
    )
    assert not isinstance(report, BaseException), report
    types = dict(sql(worker, "SELECT table_name, data_type FROM duckdb_columns() WHERE column_name = 'geom'"))
    assert types["a"].startswith("GEOMETRY('{") and "WGS 84 custom" in types["a"]
    assert types["b"] == "GEOMETRY"
    assert report.warnings == ("memory.main.b: the geometry has no CRS (the layer had none)",)


def test_layer_without_features_still_creates_its_table(worker):
    report, _, _ = send(worker, [job("empty")], [(0, batch(0, 0))])
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT count(*) FROM empty") == ((0,),)
    assert [c[0] for c in sql(worker, "DESCRIBE empty")] == ["id", "name", "high", "geom"]


def test_create_never_overwrites_an_existing_table(worker):
    sql(worker, "CREATE TABLE zones AS SELECT 1 AS x")
    result, finished, _ = send(worker, [job("zones")], [(0, batch(0, 10))])
    assert isinstance(result, GeoDuckError) and finished
    assert sql(worker, "SELECT * FROM zones") == ((1,),)


def test_replace_and_append(worker):
    send(worker, [job("t")], [(0, batch(0, 10))])
    report, _, _ = send(worker, [job("t", ImportMode.APPEND)], [(0, batch(10, 5))])
    assert not isinstance(report, BaseException), report
    assert report.tables[0].rows == 5
    assert sql(worker, "SELECT count(*), max(id) FROM t") == ((15, 14),)
    report, _, _ = send(worker, [job("t", ImportMode.REPLACE)], [(0, batch(100, 3))])
    assert sql(worker, "SELECT count(*), min(id) FROM t") == ((3, 100),)


def test_append_by_name_with_missing_columns(worker):
    sql(worker, "CREATE TABLE t (id BIGINT, name VARCHAR, high DATE, extra INTEGER, geom GEOMETRY)")
    report, _, _ = send(worker, [job("t", ImportMode.APPEND, crs=None)], [(0, batch(0, 4))])
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT count(*), count(extra) FROM t") == ((4, 0),)


def test_temporary_table(worker):
    report, _, _ = send(worker, [job("tmp", temporary=True)], [(0, batch(0, 7))])
    assert not isinstance(report, BaseException), report
    assert report.tables[0].display == "tmp (temporary)"
    assert sql(worker, "SELECT count(*) FROM temp.main.tmp") == ((7,),)


def test_other_database(worker, tmp_path):
    sql(worker, f"ATTACH '{tmp_path / 'other.duckdb'}' AS other (STORAGE_VERSION 'v1.5.0')")
    report, _, _ = send(worker, [job("t", database="other")], [(0, batch(0, 3))])
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT count(*) FROM other.main.t") == ((3,),)
    assert sql(worker, "SELECT data_type FROM duckdb_columns() WHERE column_name = 'geom'") == (
        ("GEOMETRY('EPSG:4326')",),
    )


def test_old_file_format_cannot_store_the_crs_and_nothing_is_written(worker, tmp_path):
    """F-120: a file with format v1.0.0+ (the default in DuckDB 1.5.x) does not keep the CRS."""
    sql(worker, f"ATTACH '{tmp_path / 'old.duckdb'}' AS old (STORAGE_VERSION 'v1.0.0')")
    result, finished, _ = send(worker, [job("t", database="old")], [(0, batch(0, 3))])
    assert isinstance(result, GeoDuckError) and finished
    assert "older file format" in result.message
    assert sql(worker, "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'old'") == ((0,),)
    report, _, _ = send(worker, [job("t", database="old", crs=None)], [(0, batch(0, 3))])  # no CRS, chosen
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT count(*) FROM old.main.t") == ((3,),)


def test_all_or_nothing_when_the_second_layer_fails(worker):
    sql(worker, "CREATE TABLE preview AS SELECT 1 AS id")
    jobs = [job("first"), job("preview", ImportMode.REPLACE), job("second")]
    bad = batch(0, 3, wkb=b"\x01\x02")  # unreadable WKB: DuckDB rejects it
    result, finished, _ = send(worker, jobs, [(0, batch(0, 10)), (1, batch(0, 10)), (2, bad)])
    assert isinstance(result, GeoDuckError) and finished
    tables = {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}
    assert "first" not in tables and "second" not in tables
    assert sql(worker, "SELECT * FROM preview") == ((1,),)  # the replacement was undone


def test_reader_failure_rolls_back(worker):
    result, finished, _ = send(worker, [job("t")], [(0, batch(0, 10)), (0, batch(10, 10))], fail_at=1)
    assert isinstance(result, BaseException) and finished
    assert "t" not in {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}


def test_cancel_rolls_back_and_stops_the_producer(worker):
    batches = [(0, batch(i * 10_000, 10_000)) for i in range(200)]
    channel = BatchChannel(capacity=2)
    handle = worker.import_batches([job("t")], channel)
    stopped = threading.Event()

    def produce():
        try:
            for item in batches:
                channel.put(item)
                time.sleep(0.01)
            channel.finish()
        except ConsumerGoneError:
            stopped.set()

    threading.Thread(target=produce, daemon=True).start()
    time.sleep(0.3)
    assert worker.cancel(handle.op_id)
    with pytest.raises(OperationCancelledError):
        handle.future.result(TIMEOUT)
    assert stopped.wait(TIMEOUT)  # the producer stops reading the layer
    assert "t" not in {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}
    assert sql(worker, "SELECT 1") == ((1,),)  # the session is still usable


def test_open_user_transaction_is_rejected_and_left_intact(worker):
    sql(worker, "BEGIN")
    sql(worker, "CREATE TABLE user_table AS SELECT 1 AS x")
    result, finished, _ = send(worker, [job("t")], [(0, batch(0, 3))])
    assert isinstance(result, TransactionError) and finished
    assert sql(worker, "SELECT * FROM user_table") == ((1,),)  # its transaction was not aborted
    sql(worker, "COMMIT")
    assert sql(worker, "SELECT count(*) FROM user_table") == ((1,),)


def test_types_are_cast_to_the_planned_duckdb_types(worker):
    columns = (
        ImportColumn("whole", "a", "INTEGER"),
        ImportColumn("list", "b", "VARCHAR[]"),
        ImportColumn("data", "c", "JSON"),
        ImportColumn("hour", "d", "TIMESTAMP"),
    )
    import datetime as dt

    data = pa.record_batch(
        {
            "a": pa.array([1, None], pa.int64()),
            "b": pa.array([["x", "y"], None], pa.list_(pa.string())),
            "c": pa.array(['{"k": 1}', None]),
            "d": pa.array([dt.datetime(2025, 5, 1, 10, 30), None], pa.timestamp("us")),
        }
    )
    jobs = [ImportJob("kinds", "kinds", ImportMode.CREATE, columns, None)]
    report, _, _ = send(worker, jobs, [(0, data)])
    assert not isinstance(report, BaseException), report
    types = dict(
        sql(worker, "SELECT column_name, data_type FROM duckdb_columns() WHERE table_name = 'kinds'")
    )
    assert types == {"whole": "INTEGER", "list": "VARCHAR[]", "data": "JSON", "hour": "TIMESTAMP"}
    assert sql(worker, "SELECT count(*), count(whole) FROM kinds") == ((2, 1),)


def test_a_layer_that_sent_nothing_is_an_error(worker):
    result, _, _ = send(worker, [job("a"), job("b")], [(0, batch(0, 3))])
    assert isinstance(result, EngineError) and "b" in result.message
    assert not {"a", "b"} & {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}


# -- SQL path (E2: Connected layers and GeoParquet, qgis-import-spec §5.1 and §5.2) ------------------------


def sql_job(table, source, **kw):
    return ImportJob(table, table, kw.pop("mode", ImportMode.CREATE), (), None, source_sql=source, **kw)


def test_sql_path_copies_inside_duckdb_with_the_crs(worker):
    sql(worker, "CREATE TABLE source AS SELECT range AS id, 'POINT(1 2)'::GEOMETRY AS g FROM range(10)")
    source = "SELECT id, ST_SetCRS(g, 'EPSG:4326') AS geom FROM source WHERE id < 7"
    geometry = ImportGeometry("geom", "EPSG:4326")
    jobs = [ImportJob("c", "copy", ImportMode.CREATE, (), geometry, source_sql=source)]
    report, _, _ = send(worker, jobs, [])
    assert not isinstance(report, BaseException), report
    assert report.tables[0].rows == 7
    types = sql(worker, "SELECT typeof(geom), count(*) FROM copy GROUP BY 1")
    assert types == (("GEOMETRY('EPSG:4326')", 7),)


def test_sql_path_selection_is_an_arrow_table_joined(worker):
    sql(worker, "CREATE TABLE source AS SELECT range AS __geoduck_fid, range * 10 AS v FROM range(1000)")
    selection = pa.table({"__geoduck_fid": pa.array([3, 5, 999], pa.int64())})
    source = "SELECT v FROM source SEMI JOIN __geoduck_import_selection USING (__geoduck_fid)"
    report, _, _ = send(worker, [sql_job("sel", source, selection=selection)], [])
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT list(v ORDER BY v) FROM sel") == (([30, 50, 9990],),)
    assert "__geoduck_import_selection" not in {r[0] for r in sql(worker, "SHOW ALL TABLES")}


def test_sql_path_view_and_append(worker):
    sql(worker, "CREATE TABLE source AS SELECT range AS id FROM range(4)")
    report, _, _ = send(worker, [sql_job("view", "SELECT id FROM source", as_view=True)], [])
    assert not isinstance(report, BaseException), report
    assert sql(worker, "SELECT count(*) FROM duckdb_views() WHERE view_name = 'view'") == ((1,),)
    sql(worker, "CREATE TABLE target AS SELECT 100 AS id")
    report, _, _ = send(worker, [sql_job("target", "SELECT id FROM source", mode=ImportMode.APPEND)], [])
    assert not isinstance(report, BaseException), report
    assert report.tables[0].rows == 4
    assert sql(worker, "SELECT count(*) FROM target") == ((5,),)


def test_sql_and_arrow_paths_share_the_transaction(worker):
    sql(worker, "CREATE TABLE source AS SELECT range AS id FROM range(4)")
    jobs = [sql_job("of_sql", "SELECT id FROM source"), job("of_qgis")]
    result, _, _ = send(worker, jobs, [(1, batch(0, 5)), (1, batch(5, 5))], fail_at=1)
    assert isinstance(result, BaseException)
    assert not {"of_sql", "of_qgis"} & {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}


# -- target and «Undo» (E3) ------------------------------------------------------------------------


def test_import_target_lists_tables_views_and_crs_support(worker, tmp_path):
    from geoduck.domain.importing import ImportTarget

    sql(worker, "CREATE TABLE Zones AS SELECT 1 AS id, 'POINT(1 2)'::GEOMETRY AS geom")
    sql(worker, "CREATE VIEW v AS SELECT 1 AS x")
    target = worker.import_target("memory", "main").result(TIMEOUT)
    assert isinstance(target, ImportTarget) and target.stores_crs
    assert target.tables == {"zones": (("id", "INTEGER"), ("geom", "GEOMETRY"))}
    assert target.views == frozenset({"v"})
    sql(worker, f"ATTACH '{tmp_path / 'old.duckdb'}' AS old (STORAGE_VERSION 'v1.0.0')")
    assert not worker.import_target("old", "main").result(TIMEOUT).stores_crs  # F-120
    assert worker.import_target("temp", "main").result(TIMEOUT).stores_crs


def test_undo_drops_only_new_tables_and_views(worker):
    sql(worker, "CREATE TABLE source AS SELECT range AS id FROM range(3)")
    report, _, _ = send(
        worker,
        [sql_job("new", "SELECT id FROM source"), sql_job("view", "SELECT id FROM source", as_view=True)],
        [],
    )
    assert not isinstance(report, BaseException), report
    worker.drop_imported(list(report.tables)).result(TIMEOUT)
    names = {
        r[0]
        for r in sql(
            worker,
            "SELECT table_name FROM duckdb_tables() "
            "UNION ALL SELECT view_name FROM duckdb_views() WHERE NOT internal",
        )
    }
    assert not {"new", "view"} & names and "source" in names
    replaced, _, _ = send(worker, [sql_job("source", "SELECT 1 AS id", mode=ImportMode.REPLACE)], [])
    with pytest.raises(GeoDuckError):
        worker.drop_imported(list(replaced.tables)).result(TIMEOUT)
    assert "source" in {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}


def test_a_late_interrupt_during_the_rollback_still_leaves_no_transaction(worker, monkeypatch):
    """When cancelling, `cancel()` marks the token and then interrupts DuckDB. If the worker already saw the
    token and is rolling back, the interrupt hits the ROLLBACK, which fails. That used to leave the
    transaction aborted and the session accepted nothing else (CI of #118); now the ROLLBACK is retried."""
    import duckdb

    from geoduck.engine import worker as worker_module

    original = worker_module.ConnectionHandle.execute
    calls = {"rollback": 0}

    def execute(self, text, *args, **kwargs):
        if text == "ROLLBACK":
            calls["rollback"] += 1
            if calls["rollback"] == 1:
                raise duckdb.InterruptException("INTERRUPT Error: Interrupted!")
        return original(self, text, *args, **kwargs)

    monkeypatch.setattr(worker_module.ConnectionHandle, "execute", execute)
    result, finished, _ = send(worker, [job("t")], [(0, batch(0, 10)), (0, batch(10, 10))], fail_at=1)
    assert isinstance(result, BaseException) and finished
    assert calls["rollback"] >= 2
    assert sql(worker, "SELECT 1") == ((1,),)  # no aborted transaction
    assert "t" not in {r[0] for r in sql(worker, "SELECT table_name FROM duckdb_tables()")}


def test_an_interrupt_that_lands_on_begin_leaves_no_transaction(worker, monkeypatch):
    """#157: «Cancel» right on the BEGIN. DuckDB opens the transaction and reports the interrupt; before,
    nobody rolled it back and the next query failed with TRANSACTION_ABORTED. Without relying on timing."""
    import duckdb

    from geoduck.engine import worker as worker_module

    original = worker_module.ConnectionHandle.execute

    def execute(self, text, *args, **kwargs):
        result = original(self, text, *args, **kwargs)
        if text == "BEGIN":
            raise duckdb.InterruptException("INTERRUPT Error: Interrupted!")  # after opening it
        return result

    monkeypatch.setattr(worker_module.ConnectionHandle, "execute", execute)
    result, finished, _ = send(worker, [job("t")], [(0, batch(0, 10))])
    assert isinstance(result, BaseException) and finished
    monkeypatch.undo()
    state = worker.transaction_state().result(TIMEOUT)
    assert not state.is_open  # nothing open or aborted
    assert sql(worker, "SELECT 1") == ((1,),)
