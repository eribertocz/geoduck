# SPDX-License-Identifier: GPL-2.0-or-later
"""Send QGIS layers to DuckDB: the batched write on the worker (G8 · E1; qgis-import-spec §4, §5.3).

A serial worker operation receives Arrow batches from a `BatchChannel` (in E2 a `QgsTask` that reads the
layers produces them) and writes them in **one transaction**:

1. checks that the session has no open user transaction (a `BEGIN` inside another one aborts it: F-30) and
   runs `BEGIN`;
2. the first batch of each layer creates the table with `CREATE [OR REPLACE] TABLE … AS SELECT` (without
   `spatial`, `GEOMETRY('EPSG:…')` cannot be declared, but `ST_SetCRS` works: F-115) or, when appending,
   `INSERT … BY NAME`; the other batches, `INSERT … BY NAME`;
3. checks that each table has exactly the rows sent (when appending: those from before plus those sent);
4. `COMMIT`. On any error, cancellation or producer giving up: `ROLLBACK` and nothing changes.

Each batch of the channel is `(layer index, pyarrow.RecordBatch)`. Every layer sends at least one batch
(empty if it has no features), so its table is created with its columns.
"""

from __future__ import annotations

import queue
import re
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from geoduck.domain.bridge_types import is_geometry_type
from geoduck.domain.errors import (
    EngineError,
    ErrorCode,
    GeoDuckError,
    InvalidArgumentError,
    OperationCancelledError,
    TransactionError,
)
from geoduck.domain.files import ARROW_VIEW
from geoduck.domain.i18n import tr
from geoduck.domain.importing import (
    BATCH_VIEW,
    SELECTION_VIEW,
    ImportedTable,
    ImportJob,
    ImportMode,
    ImportReport,
    ImportTarget,
)
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.engine.files import arrow_dataset
from geoduck.engine.sql import run_in_database
from geoduck.engine.transactions import probe_transaction, roll_back_own

if TYPE_CHECKING:
    from geoduck.domain.channel import BatchChannel
    from geoduck.engine.worker import CancelToken, ConnectionHandle

_WAIT = 0.05


def stores_geometry_crs(handle: ConnectionHandle, database: str) -> bool:
    """The database stores the CRS of a geometry. A file in format `v1.0.0+` (the one DuckDB 1.5.x creates by
    default) cannot (F-120): «GEOMETRY columns with coordinate reference system identifiers are not
    supported in storage versions prior v1.5.0». In-memory and temporary databases can."""
    rows = handle.execute(
        "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = "  # nosec B608
        + quote_string_literal(database),
        max_rows=1,
    ).rows
    version = str(rows[0][0]) if rows and rows[0][0] is not None else ""
    match = re.match(r"v(\d+)\.(\d+)", version)
    return match is None or (int(match.group(1)), int(match.group(2))) >= (1, 5)


def _write_from_sql(handle: ConnectionHandle, job: ImportJob) -> int:
    """Writes an SQL-path layer into its query's database; returns the query rows."""
    if job.source_sql is None:
        raise RuntimeError("job.source_sql is not set")
    source = job.source_sql

    def write() -> int:
        rows = handle.execute(f"SELECT count(*) FROM ({source}) AS __geoduck_src", max_rows=1).rows  # nosec B608
        count = int(str(rows[0][0]))
        if job.expected_rows is not None and count != job.expected_rows:
            # The QGIS filter read by DuckDB gives other rows: nothing is written (§5.4)
            raise GeoDuckError(
                tr("The layer filter gives {0} rows in GeoDuck and {1} in QGIS").format(
                    count, job.expected_rows
                ),
                code=ErrorCode.FILTER_MISMATCH,
            )
        handle.execute(job.source_write_sql(), max_rows=1)
        return count

    if job.source_arrow is not None:  # Arrow/Feather: PyArrow hands it to DuckDB as a stream (§10)
        with handle.registered(ARROW_VIEW, arrow_dataset(job.source_arrow)):
            return run_in_database(handle, job.source_database, write)

    if job.selection is not None:  # the selection, as an Arrow table joined with `JOIN` (F-119)
        with handle.registered(SELECTION_VIEW, job.selection):
            return run_in_database(handle, job.source_database, write)

    return run_in_database(handle, job.source_database, write)


def _count(handle: ConnectionHandle, job: ImportJob) -> int:
    rows = handle.execute(f"SELECT count(*) FROM {job.qualified}", max_rows=1).rows  # nosec B608
    return int(str(rows[0][0]))


def import_batches(  # noqa: PLR0912, PLR0915 - one transaction, step by step (module docstring)
    handle: ConnectionHandle,
    token: CancelToken,
    jobs: list[ImportJob],
    channel: BatchChannel[Any],
) -> ImportReport:
    if probe_transaction(handle).is_open:
        channel.abandon()
        raise TransactionError(
            tr("The session has an open transaction: commit or roll it back before sending layers")
        )
    # Before writing anything: a CRS the database cannot store is the user's decision (F-120)
    for job in jobs:
        has_crs = job.geometry is not None and bool(job.geometry.crs)
        if has_crs and not job.temporary and not stores_geometry_crs(handle, job.database):
            channel.abandon()
            raise InvalidArgumentError(
                tr(
                    "The database «{0}» uses an older file format that cannot store the CRS of a "
                    "geometry: send the layer without CRS or choose another database"
                ).format(job.database)
            )
    try:
        # #157: BEGIN goes inside: if «Cancel» lands right on it, DuckDB can open the transaction and
        # report the interruption afterwards; without this nobody rolled it back and the session was left with
        # an open (aborted) transaction the user did not open. Checked above: there was none of theirs.
        handle.execute("BEGIN")
        before = {i: _count(handle, job) for i, job in enumerate(jobs) if job.mode is ImportMode.APPEND}
        sent = dict.fromkeys(range(len(jobs)), 0)
        started: set[int] = set()
        for i, job in enumerate(jobs):  # SQL path: DuckDB copies without going through QGIS (§5.1, §5.2)
            if job.by_sql:
                token.raise_if_cancelled()
                sent[i] = _write_from_sql(handle, job)
                started.add(i)
        while True:
            token.raise_if_cancelled()
            try:
                more, item = channel.get(timeout=_WAIT)
            except queue.Empty:
                continue
            if not more:
                break
            if item is None:
                raise RuntimeError("item is not set")
            index, batch = item
            job = jobs[index]
            table = pa.Table.from_batches([batch]) if isinstance(batch, pa.RecordBatch) else batch
            sql = job.next_batch_sql() if index in started else job.first_batch_sql()
            with handle.registered(BATCH_VIEW, table):
                handle.execute(sql, max_rows=1)
            started.add(index)
            sent[index] += table.num_rows
        missing = [job.layer_name for i, job in enumerate(jobs) if i not in started]
        if missing:
            raise EngineError(tr("No data arrived for: {0}").format(", ".join(missing)))
        tables = []
        for i, job in enumerate(jobs):  # 3. count: never success with too many or too few rows
            expected = before.get(i, 0) + sent[i]
            got = _count(handle, job)
            if got != expected:
                raise EngineError(
                    tr("Row count mismatch in {0}: {1} expected, {2} found").format(
                        job.display, expected, got
                    )
                )
            database = "temp" if job.temporary else job.database
            tables.append(
                ImportedTable(
                    job.display,
                    job.qualified,
                    job.mode,
                    sent[i],
                    job.as_view,
                    database,
                    job.schema,
                    job.table,
                )
            )
        crs_lost = _geometry_without_crs(handle, jobs)
        handle.execute("COMMIT")
    except BaseException as exc:
        channel.abandon()  # the producer stops reading the layer
        roll_back_own(handle)
        if token.cancelled and not isinstance(exc, OperationCancelledError):
            # Cancelled in the middle of a statement: the interruption arrives as a DuckDB error
            raise OperationCancelledError(tr("Sending cancelled")) from exc
        raise
    return ImportReport(tuple(tables), tuple(crs_lost))


def _geometry_without_crs(handle: ConnectionHandle, jobs: list[ImportJob]) -> list[str]:
    """Notices of tables whose geometry has no CRS because the layer had none (never invented: C4)."""
    out = []
    for job in jobs:
        if job.geometry is None or job.geometry.crs:
            continue
        column = quote_identifier(job.geometry.name)
        rows = handle.execute(f"DESCRIBE SELECT {column} FROM {job.qualified}", max_rows=1).rows  # nosec B608
        if rows and is_geometry_type(str(rows[0][1])) and "(" not in str(rows[0][1]):
            out.append(tr("{0}: the geometry has no CRS (the layer had none)").format(job.display))
    return out


def import_target(handle: ConnectionHandle, database: str, schema: str) -> ImportTarget:
    """What the dialog needs from the target (qgis-import-spec §3): whether it stores the CRS (F-120), the
    tables that already exist with their columns, and the views. Metadata only."""
    db = quote_string_literal(database)
    sch = quote_string_literal(schema)
    rows = handle.execute(
        "SELECT table_name, column_name, data_type FROM duckdb_columns() "  # nosec B608
        f"WHERE database_name = {db} AND schema_name = {sch} ORDER BY table_name, column_index",
        max_rows=1_000_000,
    ).rows
    views = handle.execute(
        f"SELECT view_name FROM duckdb_views() WHERE database_name = {db} AND schema_name = {sch}",  # nosec B608
        max_rows=1_000_000,
    ).rows
    view_names = frozenset(str(r[0]).lower() for r in views)
    tables: dict[str, list[tuple[str, str]]] = {}
    for table, column, duck in rows:
        if str(table).lower() not in view_names:
            tables.setdefault(str(table).lower(), []).append((str(column), str(duck)))
    stores = database == "temp" or stores_geometry_crs(handle, database)
    return ImportTarget(stores, {k: tuple(v) for k, v in tables.items()}, view_names)


def drop_imported(handle: ConnectionHandle, tables: list[ImportedTable]) -> None:
    """«Undo» (§4): `DROP` of the tables (or views) the send created; never of a replaced one. It rejects an
    open user transaction, like the send."""
    if probe_transaction(handle).is_open:
        raise TransactionError(
            tr("The session has an open transaction: commit or roll it back before undoing the send")
        )
    for table in tables:
        if not table.can_undo:
            raise InvalidArgumentError(tr("Only a new table can be undone: {0}").format(table.display))
    for table in tables:
        kind = "VIEW" if table.view else "TABLE"
        handle.execute(f"DROP {kind} IF EXISTS {table.qualified}", max_rows=1)
