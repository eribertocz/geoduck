# SPDX-License-Identifier: GPL-2.0-or-later
"""Session Worker: the only owner of the DuckDB connection (ADR-0006, ADR-0007).

Invariants this module guarantees in DuckDB 1.5.x and 2.x alike:

1. The connection is created, used and closed on a single thread (the worker's).
2. Operations run serially, in order of arrival.
3. While an Arrow reader is open, any other statement is rejected with `ActiveResultError` before
   reaching DuckDB (DuckDB 1.5.x would truncate the reader without an error: evidence F-01).
4. A read is complete only if the reader was exhausted (`ReadSummary.completed`).
5. The only call to the connection from another thread is `interrupt()`, inside `cancel()`, and only in
   verified versions (`EngineCapabilities.interrupt_verified`).
6. Invalidation (C13 §4 bis): if the connection is no longer usable, first all new work is rejected, what
   is pending fails and the connection is closed; then `invalidation()` resolves once with the cause. A
   requested close is never reported as an invalidation.
7. On close, also when unloading the plugin or quitting QGIS, a pending transaction is rolled back if
   possible and never committed (decision of 2026-11-01).
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import os
import queue
import shutil
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

import duckdb

from geoduck.domain.bridge_types import is_geometry_type
from geoduck.domain.catalog import (
    AttachRequest,
    AttachResult,
    CatalogSnapshot,
    ColumnInfo,
    DetachResult,
    DropFacts,
)
from geoduck.domain.channel import BatchChannel
from geoduck.domain.completion import Vocabulary
from geoduck.domain.errors import (
    ActiveResultError,
    EngineError,
    ErrorCode,
    GeoDuckError,
    OperationCancelledError,
    SessionClosedError,
    SessionInvalidatedError,
    UnsupportedEngineError,
    WrongThreadError,
)
from geoduck.domain.export import ExportReport, ExportRequest
from geoduck.domain.i18n import tr
from geoduck.domain.importing import ImportedTable, ImportJob, ImportReport, ImportTarget
from geoduck.domain.operations import EngineInfo, ReadOutcome, ReadSummary, StatementOutcome
from geoduck.domain.resources import session_temp_dir, sweep_stale, temp_limit
from geoduck.domain.sql import DEFAULT_PREVIEW_LIMIT, RunScope, ScriptRun, SqlStatement
from geoduck.domain.sql_text import quote_string_literal
from geoduck.domain.transaction import TransactionState
from geoduck.engine.arrow_plain import plain_batch
from geoduck.engine.attach import attach_database, save_database_as
from geoduck.engine.bridge_read import DEFAULT_BATCH, LoadOutcome, load_query, prepare_load
from geoduck.engine.catalog import read_catalog, read_columns, read_vocabulary
from geoduck.engine.compat import MINIMUM, EngineCapabilities, is_interrupt_error
from geoduck.engine.detach import detach_database
from geoduck.engine.drop import drop_facts, drop_object
from geoduck.engine.export import copy_text, export_query
from geoduck.engine.files import scan_files
from geoduck.engine.importing import drop_imported, import_batches, import_target
from geoduck.engine.spatial import (
    activate_spatial,
    create_spatial_index,
    drop_spatial_index,
    install_spatial_from,
    spatial_state,
)
from geoduck.engine.sql import StatementListener, run_in_database, run_script, use_database
from geoduck.engine.transactions import commit, is_aborted_error, probe_transaction, rollback

_log = logging.getLogger("geoduck.engine")

T = TypeVar("T")


class CancelToken:
    """Cooperative cancellation signal; checked between batches and between statements."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise OperationCancelledError(tr("Operation cancelled"))


class ConnectionHandle:
    """The only way to the connection. Valid only inside the worker thread."""

    def __init__(self, con: Any, owner_ident: int, caps: EngineCapabilities) -> None:
        self._con = con
        self._owner = owner_ident
        self._caps = caps
        self._reader_open = False
        self._closed = False
        #: The token of the main statement in progress (`execute(..., token=)`); `cancel()` reads it.
        self._live: CancelToken | None = None
        self._live_lock = threading.Lock()

    @property
    def capabilities(self) -> EngineCapabilities:
        return self._caps

    @property
    def reader_open(self) -> bool:
        return self._reader_open

    def _guard(self) -> None:
        if threading.get_ident() != self._owner:
            raise WrongThreadError(tr("The session can only be used from its owner thread"))
        if self._closed:
            raise SessionClosedError(tr("The session is closed"))
        if self._reader_open:
            raise ActiveResultError(
                tr("There is an open Arrow reader in this session; finish or cancel the reading first")
            )

    def extract_statements(self, text: str) -> list[Any]:
        """Splits a script with DuckDB's official parser (sql-editor-spec §2). Goes through the guard."""
        self._guard()
        return list(self._con.extract_statements(text))

    def execute(
        self,
        sql: str,
        parameters: Sequence[object] | None = None,
        *,
        max_rows: int = 200,
        token: CancelToken | None = None,
    ) -> StatementOutcome:
        """Runs a statement and returns at most `max_rows` rows.

        It never materializes unbounded results (NF-02). If rows are left unread in DuckDB 2.x, the result
        is closed with `complete()` so the connection is not left busy.

        With `token`, the statement is cancellable: if already cancelled it does not start, and if cancelled
        while running it is interrupted until it ends (an interruption that arrives before DuckDB starts is
        lost).
        """
        self._guard()
        if token is None:
            return self._execute(sql, parameters, max_rows)
        with self._live_lock:
            token.raise_if_cancelled()
            self._live = token
        try:
            return self._execute(sql, parameters, max_rows)
        finally:
            with self._live_lock:
                self._live = None

    def interrupt_if_live(self, token: CancelToken) -> bool:
        """Interrupts the statement of `token` if still running. Called from another thread (ADR-0007)."""
        with self._live_lock:
            if self._live is not token:
                return False
            self._con.interrupt()
            return True

    def _execute(self, sql: str, parameters: Sequence[object] | None, max_rows: int) -> StatementOutcome:
        result = self._con.execute(sql) if parameters is None else self._con.execute(sql, parameters)
        description = result.description
        if not description:
            return StatementOutcome()
        types = [str(d[1]) for d in description]
        geometry = [i for i, t in enumerate(types) if is_geometry_type(t)]
        fetched = result.fetchmany(max_rows + 1)
        if geometry:  # same presentation in all versions: «TYPE · n B»
            fetched = [
                tuple(describe_wkb(v) if i in geometry else v for i, v in enumerate(row)) for row in fetched
            ]
        truncated = len(fetched) > max_rows
        if self._caps.has_complete:
            self._con.complete()
        return StatementOutcome(
            columns=tuple(str(d[0]) for d in description),
            rows=tuple(tuple(r) for r in fetched[:max_rows]),
            truncated=truncated,
            types=tuple(str(d[1]) for d in description),
        )

    @contextmanager
    def arrow_batches(self, sql: str, *, batch_size: int) -> Iterator[Any]:
        """Opens a batched Arrow reader on a read relation built by GeoDuck.

        The reader is always closed when leaving the block. While it is open, the connection rejects any
        other operation (invariant 3).
        """
        self._guard()
        if batch_size <= 0:
            raise GeoDuckError("batch_size must be positive", code=ErrorCode.INVALID_ARGUMENT)
        relation = self._con.sql(sql)
        if relation is None:
            raise GeoDuckError(
                tr("The statement produces no rows; it cannot be read as Arrow"),
                code=ErrorCode.INVALID_ARGUMENT,
            )
        reader = relation.to_arrow_reader(batch_size=batch_size)
        self._reader_open = True
        try:
            yield reader
        finally:
            try:
                reader.close()
            finally:
                self._reader_open = False

    @contextmanager
    def sync_writes(self) -> Iterator[None]:
        """Writing without async threads during the block, and afterwards as it was (#175).

        DuckDB 2.0 writes the files of `COPY … TO` in the background, and cancelling that write sometimes
        leaves it stuck forever inside DuckDB. Without async threads it writes just as fast and cancelling
        always ends; outside the block reads stay asynchronous. In versions without the setting (1.5)
        nothing changes.
        """
        self._guard()
        rows = self._con.execute(
            "SELECT value FROM duckdb_settings() WHERE name = 'async_threads'"
        ).fetchall()
        if not rows or str(rows[0][0]) == "0":
            yield
            return
        self._con.execute("SET async_threads = 0")
        try:
            yield
        finally:
            self._con.execute(f"SET async_threads = {int(rows[0][0])}")

    @contextmanager
    def registered(self, name: str, data: Any) -> Iterator[None]:
        """Registers an Arrow object as a temporary view during the block (batched writes, ADR-0012)."""
        self._guard()
        self._con.register(name, data)
        try:
            yield
        finally:
            self._con.unregister(name)

    def execute_many(self, sql: str, rows: Sequence[Sequence[object]]) -> None:
        """Runs a parameterized statement for each row (without a result)."""
        self._guard()
        self._con.executemany(sql, [list(r) for r in rows])

    def read_arrow(
        self,
        sql: str,
        *,
        batch_size: int,
        on_batch: Callable[[Any], None],
        token: CancelToken,
    ) -> ReadSummary:
        """Reads a relation in batches, handing each `RecordBatch` to `on_batch` on this thread.

        Returns `EXHAUSTED` only if the reader was exhausted without cancellation (invariant 4). Exceptions
        from `on_batch` propagate: a consumer that fails cannot produce a «complete» read.
        """
        rows = batches = 0
        try:
            with self.arrow_batches(sql, batch_size=batch_size) as reader:
                for batch in reader:
                    if token.cancelled:
                        return ReadSummary(rows, batches, ReadOutcome.CANCELLED)
                    # Without extension types another component registered in Arrow (F-121)
                    on_batch(plain_batch(batch))
                    rows += batch.num_rows
                    batches += 1
        except Exception as exc:
            if token.cancelled or is_interrupt_error(exc):
                return ReadSummary(rows, batches, ReadOutcome.CANCELLED, error=type(exc).__name__)
            if isinstance(exc, duckdb.Error):
                return ReadSummary(rows, batches, ReadOutcome.FAILED, error=_message(exc))
            raise
        if token.cancelled:
            return ReadSummary(rows, batches, ReadOutcome.CANCELLED)
        return ReadSummary(rows, batches, ReadOutcome.EXHAUSTED)

    def _close(self) -> None:
        self._closed = True


Operation = Callable[[ConnectionHandle, CancelToken], T]


@dataclass
class _Job(Generic[T]):
    op_id: int
    fn: Operation[T]
    future: Future[T] = field(default_factory=Future)
    token: CancelToken = field(default_factory=CancelToken)
    #: `interrupt()` was called during this job; it forces checking the connection afterwards (ADR-0007 §3),
    #: even if the job absorbed the error (e.g. an Arrow read that returns CANCELLED).
    engine_interrupted: bool = False


@dataclass(frozen=True)
class OperationHandle(Generic[T]):
    op_id: int
    future: Future[T]
    token: CancelToken


class SessionWorker:
    """Owner thread of a DuckDB connection with a serial queue of operations."""

    def __init__(
        self, database: str = ":memory:", *, name: str = "geoduck-session", spatial: bool | None = None
    ) -> None:
        self._database = database
        #: #193: `spatial` is installed (if missing) and loaded at start. None: according to `GEODUCK_SPATIAL`
        #: («0» leaves it unloaded; used by the tests that measure the path without it).
        self._want_spatial = spatial if spatial is not None else os.environ.get("GEODUCK_SPATIAL", "1") != "0"
        self._spatial_error = ""
        self._name = name
        #: (level, order of arrival, job). Level 0: map reads (ADR-0012 §5); 1: the rest;
        #: 2: end of the loop. Within each level the order of arrival is kept.
        self._queue: queue.PriorityQueue[tuple[int, int, _Job[Any] | None]] = queue.PriorityQueue()
        self._order = itertools.count()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._pending: dict[int, _Job[Any]] = {}
        self._current: _Job[Any] | None = None
        self._con: Any = None  # only used on the worker thread; interrupt() is the exception
        self._handle: ConnectionHandle | None = None
        self._caps: EngineCapabilities | None = None
        self._root = ""
        #: #172: the session's own temporary folder and its disk limit (bytes).
        self._temp_dir = ""
        self._temp_limit = 0
        self._accepting = False
        self._close_requested = False
        self._invalidated: SessionInvalidatedError | None = None
        self._thread: threading.Thread | None = None
        self._started: Future[EngineInfo] = Future()
        self._stopped: Future[None] = Future()
        self._invalidation: Future[SessionInvalidatedError | None] = Future()

    # -- life cycle ---------------------------------------------------------------------------

    def start(self) -> Future[EngineInfo]:
        with self._lock:
            if self._thread is not None:
                raise GeoDuckError("The worker has already started", code=ErrorCode.INVALID_TRANSITION)
            self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
            self._thread.start()
        return self._started

    def close(self) -> Future[None]:
        """Closes without blocking: rejects new work, cancels the pending and the current one.

        The returned `Future` completes when the connection is already closed; it is the last thing the
        thread does, and it ends right after (use `thread.join()` if you need to wait for the thread).
        """
        with self._lock:
            self._close_requested = True
            if self._thread is None:
                _resolve(self._invalidation, None)
                _resolve(self._stopped, None)
                return self._stopped
            was_accepting = self._accepting
            self._accepting = False
            for job in self._pending.values():
                job.token.cancel()
            self._interrupt_current_locked()
        if was_accepting or not self._started.done():
            self._queue.put((_STOP, next(self._order), None))
        return self._stopped

    def invalidation(self) -> Future[SessionInvalidatedError | None]:
        """Resolves once when the thread ends, after closing the connection.

        Result: the cause (`SessionInvalidatedError`) if the session was invalidated; `None` if it ended
        through a requested close or because it never started. It never resolves with an exception.
        """
        return self._invalidation

    @property
    def capabilities(self) -> EngineCapabilities | None:
        return self._caps

    @property
    def thread(self) -> threading.Thread | None:
        return self._thread

    # -- operations -------------------------------------------------------------------------------

    def read_catalog(self) -> Future[CatalogSnapshot]:
        """Catalog snapshot, read from DuckDB in a single serial operation."""
        root = self._root
        return self._submit_future(lambda h, _t: read_catalog(h, root))

    def list_columns(self, database: str, schema: str, name: str) -> Future[tuple[ColumnInfo, ...]]:
        """Columns of a table or view (session-spec `ListColumns`), in a short serial operation."""
        return self._submit_future(lambda h, _t: read_columns(h, database, schema, name))

    def vocabulary(self) -> Future[Vocabulary]:
        """Keywords and functions of the session (`duckdb_keywords()`, `duckdb_functions()`)."""
        return self._submit_future(lambda h, _t: read_vocabulary(h))

    def attach(self, request: AttachRequest) -> Future[AttachResult]:
        """«Open existing» or «Create new» (`geoduck.engine.attach`), in a single serial operation."""
        root = self._root
        return self._submit_future(lambda h, _t: attach_database(h, request, root))

    def spatial_state(self) -> Future[Any]:
        """State of `spatial` in the session (without installing or loading anything)."""
        return self._submit_future(lambda h, _t: spatial_state(h))

    def scan_files(self, paths: list[str]) -> OperationHandle[Any]:
        """Files → DuckDB, step 1: what each file holds, with metadata only (`geoduck.engine.files`). Returns
        the operation, so it can be cancelled (#171)."""
        return self.submit(lambda h, t: scan_files(h, paths, t))

    def activate_spatial(self, *, install: bool) -> Future[Any]:
        """`INSTALL` (if `install`) and `LOAD spatial` (spatial-spec §10)."""
        return self._submit_future(lambda h, _t: activate_spatial(h, install=install))

    def install_spatial_from(self, path: str) -> Future[Any]:
        """`INSTALL '<file>'` and `LOAD spatial`: without internet access (#193)."""
        return self._submit_future(lambda h, _t: install_spatial_from(h, path))

    def prepare_load(
        self,
        sql: str,
        geometry: str | None = None,
        formats: Mapping[str, Any] | None = None,
        *,
        database: str | None = None,
    ) -> Future[Any]:
        """Load plan (normalized columns, geometries, notices) without reading the data. `database`: database
        where the result ran (G7); the database in use does not change."""
        try:
            return self.submit(
                lambda h, _t: prepare_load(h, sql, geometry, pick_first=True, formats=formats),
                database=database,
            ).future
        except SessionClosedError as exc:
            failed: Future[Any] = Future()
            failed.set_exception(exc)
            return failed

    def load_query(
        self,
        sql: str,
        *,
        geometry: str | None = None,
        formats: Mapping[str, Any] | None = None,
        batch_size: int = DEFAULT_BATCH,
        on_plan: Callable[[Any], None],
        on_batch: Callable[[Any], None],
        database: str | None = None,
    ) -> OperationHandle[LoadOutcome]:
        """Normalized batched read of a repeatable query (qgis-bridge-spec §2).

        `on_plan` and `on_batch` arrive on the worker thread; the consumer applies the backpressure.
        `database`: database where the result ran (G7); the database in use does not change.
        """
        return self.submit(
            lambda h, t: load_query(
                h,
                t,
                sql,
                geometry=geometry,
                formats=formats,
                batch_size=batch_size,
                on_plan=on_plan,
                on_batch=on_batch,
            ),
            database=database,
        )

    def export_query(self, request: ExportRequest) -> OperationHandle[ExportReport]:
        """«Export ▾» (G7 · E3): `COPY` of the whole query, in the result's database; cancellable."""
        return self.submit(lambda h, t: export_query(h, t, request), database=request.database)

    def copy_text(
        self, sql: str, delimiter: str, headers: bool, database: str | None = None
    ) -> OperationHandle[str]:
        """Copy to the clipboard: the text (TSV or CSV) of the whole query, written by DuckDB."""
        return self.submit(lambda h, t: copy_text(h, t, sql, delimiter, headers), database=database)

    def import_batches(
        self, jobs: list[ImportJob], channel: BatchChannel[Any]
    ) -> OperationHandle[ImportReport]:
        """«Send to DuckDB» (G8): writes the channel batches in one transaction (`geoduck.engine.importing`).
        Cancelled with `cancel(handle.op_id)`: `ROLLBACK` and nothing changes."""
        return self.submit(lambda h, t: import_batches(h, t, jobs, channel))

    def import_target(self, database: str, schema: str) -> Future[ImportTarget]:
        """Target of «Send to DuckDB»: whether it stores the CRS and which tables and views exist (metadata
        only)."""
        return self.submit(lambda h, _t: import_target(h, database, schema)).future

    def drop_imported(self, tables: list[ImportedTable]) -> Future[None]:
        """«Undo» a send: `DROP` of the new tables it created."""
        return self.submit(lambda h, _t: drop_imported(h, tables)).future

    def read_table(
        self, sql: str, *, priority: bool = True, database: str | None = None
    ) -> OperationHandle[Any]:
        """Reads a bounded query whole (a page of a Connected layer) as a `pyarrow.Table`.

        The caller bounds the query (`LIMIT`); the worker is free as soon as the read ends. `database`:
        database of a cell result (G7); the database in use does not change.
        """

        def read(handle: ConnectionHandle, token: CancelToken) -> Any:
            batches: list[Any] = []
            summary = handle.read_arrow(sql, batch_size=DEFAULT_BATCH, on_batch=batches.append, token=token)
            if summary.outcome is ReadOutcome.CANCELLED:
                raise OperationCancelledError(tr("Reading cancelled"))
            if summary.outcome is ReadOutcome.FAILED:
                raise EngineError(summary.error)
            return batches

        return self.submit(read, priority=priority, database=database)

    def query(
        self, sql: str, *, max_rows: int = 1000, priority: bool = True, database: str | None = None
    ) -> OperationHandle[StatementOutcome]:
        """Short metadata query (columns, key, extension) with map-read priority."""
        return self.submit(
            lambda h, _t: h.execute(sql, max_rows=max_rows), priority=priority, database=database
        )

    def save_database_as(self, alias: str, path: str) -> Future[AttachResult]:
        """«Save as file» (`geoduck.engine.attach.save_database_as`), in a single serial operation."""
        root = self._root
        return self._submit_future(lambda h, _t: save_database_as(h, alias, path, root))

    def detach(self, alias: str) -> Future[DetachResult]:
        """DetachDatabase (`geoduck.engine.detach`), in a single serial operation."""
        root = self._root

        def detach(handle: ConnectionHandle, _token: Any) -> DetachResult:
            result = detach_database(handle, alias, root)
            with self._lock:  # #168: if the start database was closed, the reference moves to the active one
                self._root = result.catalog.root
            return result

        return self._submit_future(detach)

    def activate(self, name: str) -> Future[CatalogSnapshot]:
        """«Use as active database» (#168): `USE` of `name` and the new catalog, in a single operation."""
        root = self._root

        def activate(handle: ConnectionHandle, _token: Any) -> CatalogSnapshot:
            use_database(handle, name)
            return read_catalog(handle, root)

        return self._submit_future(activate)

    def spatial_index(
        self, source: tuple[str, str, str], column: str, existing: str | None
    ) -> OperationHandle[CatalogSnapshot]:
        """«Create spatial index» (`existing` None) or «Remove» the index `existing` (#154), and the new
        catalog, in a single operation. Creating is cancelled with `cancel(op_id)`."""
        root = self._root

        def run(handle: ConnectionHandle, token: CancelToken) -> CatalogSnapshot:
            if existing is None:
                create_spatial_index(handle, token, source, column)
            else:
                drop_spatial_index(handle, source[0], source[1], existing)
            return read_catalog(handle, root)

        return self.submit(run)

    def drop_facts(self, source: tuple[str, str, str], view: bool) -> Future[DropFacts]:
        """Rows and columns of a table or view, to confirm «Delete»."""
        return self.submit(lambda h, _t: drop_facts(h, source, view)).future

    def drop_object(self, source: tuple[str, str, str], view: bool) -> OperationHandle[CatalogSnapshot]:
        """«Delete table/view»: `DROP` and the new catalog in a single operation."""
        root = self._root
        return self.submit(lambda h, _t: drop_object(h, root, source, view))

    def transaction_state(self) -> Future[TransactionState]:
        """Real transaction state, checked without changing it."""
        return self._submit_future(lambda h, _t: probe_transaction(h))

    def commit(self) -> Future[TransactionState]:
        """COMMIT only if there is an open, usable transaction; never of an aborted one (F-07)."""
        return self._submit_future(lambda h, _t: commit(h))

    def rollback(self) -> Future[TransactionState]:
        return self._submit_future(lambda h, _t: rollback(h))

    def run_script(
        self,
        *,
        run_id: int,
        text: str,
        scope: RunScope,
        cursor: int = 0,
        base: int = 0,
        preview_limit: int = DEFAULT_PREVIEW_LIMIT,
        on_statement: StatementListener | None = None,
        guard: Callable[[SqlStatement], str | None] | None = None,
        ask: Callable[[SqlStatement], Any] | None = None,
        database: str | None = None,
    ) -> OperationHandle[ScriptRun]:
        """Runs user SQL in a single serial operation (`geoduck.engine.sql`). Cancelled with
        `cancel(handle.op_id)`."""
        return self.submit(
            lambda h, token: run_script(
                h,
                token,
                run_id=run_id,
                text=text,
                scope=scope,
                cursor=cursor,
                base=base,
                preview_limit=preview_limit,
                on_statement=on_statement,
                guard=guard,
                ask=ask,
                database=database,
            )
        )

    def _submit_future(self, fn: Operation[T]) -> Future[T]:
        """Like `submit`, but a session that accepts no work is delivered as a failed `Future`."""
        try:
            return self.submit(fn).future
        except SessionClosedError as exc:
            failed: Future[T] = Future()
            failed.set_exception(exc)
            return failed

    def submit(
        self, fn: Operation[T], *, priority: bool = False, database: str | None = None
    ) -> OperationHandle[T]:
        """Queues an operation. `priority`: short map read (a page of a Connected layer), handled before the
        queued work without interrupting the operation in progress (ADR-0012 §5). `database` (G7): the
        operation runs with that database in use and then the database in use goes back to the earlier one
        (a cell result is repeated in the database where it ran)."""
        if database is not None:
            inner = fn

            def fn(handle: ConnectionHandle, token: CancelToken) -> T:
                return run_in_database(handle, database, lambda: inner(handle, token))

        with self._lock:
            if not self._accepting:
                if self._invalidated is not None:
                    raise self._invalidated.fresh()
                raise SessionClosedError(tr("The session does not accept operations"))
            job: _Job[T] = _Job(next(self._ids), fn)
            self._pending[job.op_id] = job
            self._queue.put((_PRIORITY if priority else _NORMAL, next(self._order), job))
        return OperationHandle(job.op_id, job.future, job.token)

    def cancel(self, op_id: int) -> bool:
        """Cancels a pending or running operation. Returns False if it does not exist."""
        with self._lock:
            job = self._pending.get(op_id)
            if job is None:
                return False
            job.token.cancel()
            if self._current is job:
                self._interrupt_current_locked()
            return True

    def progress(self) -> float | None:
        """The progress of the running operation according to DuckDB (0–100), or None if unknown (#170:
        «Preparing the result… 64 %»). `query_progress()` can be asked from another thread while the query
        runs."""
        with self._lock:
            con = self._con if self._current is not None else None
        if con is None:
            return None
        try:
            value = float(con.query_progress())
        except Exception:
            return None
        return value if value >= 0 else None

    def cancel_current(self) -> bool:
        with self._lock:
            job = self._current
        return job is not None and self.cancel(job.op_id)

    def _interrupt_current_locked(self) -> None:
        """Controlled exception of ADR-0007. Must be called with `self._lock` held.

        With the lock held, the worker cannot switch operations, so the interruption only reaches the
        current operation.
        """
        job = self._current
        if job is None or self._con is None or self._caps is None:
            return
        job.token.cancel()
        if self._caps.interrupt_verified:
            job.engine_interrupted = True
            self._con.interrupt()
            if self._handle is not None:
                threading.Thread(
                    target=self._keep_interrupting, args=(job, self._handle), daemon=True
                ).start()

    def _keep_interrupting(self, job: _Job[Any], handle: ConnectionHandle) -> None:
        """Repeats the interruption while the cancellable statement of `job` is still running."""
        while True:
            time.sleep(_REINTERRUPT_S)
            with self._lock:
                if self._current is not job or not handle.interrupt_if_live(job.token):
                    return

    # -- worker thread --------------------------------------------------------------------------

    def _open(self) -> tuple[Any, EngineCapabilities, str]:
        """Opens the connection on this thread and reads the real name of the root catalog."""
        caps = EngineCapabilities.for_version(duckdb.__version__)
        if not caps.supported:
            minimum = ".".join(map(str, MINIMUM))
            raise UnsupportedEngineError(
                tr("DuckDB {0} is not supported; {1} or later is required").format(
                    duckdb.__version__, minimum
                )
            )
        con = duckdb.connect(database=self._database)
        try:
            root = str(con.execute("SELECT current_database()").fetchall()[0][0])
            self._temp_dir, self._temp_limit = _own_temp_directory(con)
            if self._want_spatial:
                self._spatial_error = _own_spatial(con)
            # progress of long work («64 %», 1.5 and 2.0): DuckDB's tracking from the first moment, on
            # GeoDuck's own connection and without printing anything
            con.execute("SET enable_progress_bar = true")
            con.execute("SET enable_progress_bar_print = false")
            con.execute("SET progress_bar_time = 0")
        except BaseException:
            con.close()
            raise
        return con, caps, root

    def _run(self) -> None:
        try:
            con, caps, root = self._open()
        except BaseException as exc:
            self._started.set_exception(_wrap_start_error(exc))
            _resolve(self._invalidation, None)
            self._stopped.set_result(None)
            return

        handle = ConnectionHandle(con, threading.get_ident(), caps)
        self._handle = handle
        with self._lock:
            self._con = con
            self._caps = caps
            self._root = root
            self._accepting = True
        self._started.set_result(
            EngineInfo(
                duckdb_version=duckdb.__version__,
                database=self._database,
                interrupt_enabled=caps.interrupt_verified,
                root_catalog=root,
                temp_directory=self._temp_dir,
                temp_limit=self._temp_limit,
                spatial=self._want_spatial and not self._spatial_error,
                spatial_error=self._spatial_error if self._want_spatial else "",
            )
        )
        cause: SessionInvalidatedError | None = None
        try:
            cause = self._loop(handle)
        except BaseException as exc:  # a failure of the loop itself: the thread cannot go on
            _log.exception("The session thread ended unexpectedly")
            cause = SessionInvalidatedError(
                tr("The session thread ended unexpectedly; the session was invalidated"),
                detail=type(exc).__name__,
            )
        finally:
            if cause is None:
                self._rollback_pending(handle)  # never an automatic COMMIT (decision of 2026-11-01)
            with self._lock:
                if self._close_requested:
                    cause = None  # a requested close is never reported as an invalidation (INV-5)
                self._invalidated = cause
                self._accepting = False
                self._con = None
                leftovers = list(self._pending.values())
                self._pending.clear()
            for job in leftovers:
                if not job.future.done():
                    job.future.set_exception(
                        cause.fresh()
                        if cause is not None
                        else SessionClosedError(tr("The session was closed"))
                    )
            handle._close()
            try:
                con.close()
            except Exception:
                _log.warning("Could not close the DuckDB connection", exc_info=True)
            finally:
                if self._temp_dir:  # #172: the session's temporary folder goes with it
                    shutil.rmtree(self._temp_dir, ignore_errors=True)
                    with contextlib.suppress(OSError):  # `<temp>/geoduck`, if no other session uses it
                        os.rmdir(os.path.dirname(self._temp_dir))
                _resolve(self._invalidation, cause)
                self._stopped.set_result(None)

    def _loop(self, handle: ConnectionHandle) -> SessionInvalidatedError | None:
        """Runs jobs until a requested close (`None`) or an invalidation (the cause)."""
        while True:
            _level, _order, job = self._queue.get()
            if job is None:
                return None
            if not job.future.set_running_or_notify_cancel():
                self._forget(job)
                continue
            with self._lock:
                self._current = job
            result, failure, fatal, interrupted = self._execute(job, handle)
            with self._lock:
                self._current = None  # nothing can interrupt this operation any more (not even the check)
            unusable = None
            if fatal is None and (failure is not None or interrupted or job.engine_interrupted):
                unusable = self._verify_after(handle, failure, interrupted or job.engine_interrupted)
            self._deliver(job, result, failure)
            if fatal is not None:
                _log.error("Fatal DuckDB error; the session is invalidated")
                return fatal
            if unusable is not None:
                _log.error("The connection is not usable [%s]; the session is invalidated", unusable.detail)
                return unusable

    @staticmethod
    def _execute(
        job: _Job[Any], handle: ConnectionHandle
    ) -> tuple[Any, BaseException | None, SessionInvalidatedError | None, bool]:
        """Runs a job. Returns (result, classified failure, fatal invalidation, interrupted)."""
        try:
            job.token.raise_if_cancelled()
            return job.fn(handle, job.token), None, None, False
        except BaseException as exc:
            interrupted = is_interrupt_error(exc)
            fatal_cause = _fatal_in_chain(exc)
            if fatal_cause is None:
                return None, _classify(exc, job.token), None, interrupted
            fatal = SessionInvalidatedError(
                tr("The session had a fatal error and was invalidated"),
                detail=_first_line(fatal_cause),
            )
            return None, fatal.fresh(), fatal, interrupted

    def _verify_after(
        self, handle: ConnectionHandle, failure: BaseException | None, interrupted: bool
    ) -> SessionInvalidatedError | None:
        """ADR-0007 §3 and item 6: after a failure or an interruption, the connection must respond and its
        transaction state must be known before reusing it. It is checked before delivering the result, and
        the state is attached to the error. Returns the invalidation cause if it is not usable."""
        state = self._check_connection(handle)
        if state is None:
            if interrupted:
                return SessionInvalidatedError(
                    tr("The session does not respond after an interruption and was invalidated"),
                    detail="unresponsive_after_interrupt",
                )
            return SessionInvalidatedError(
                tr("The state of the connection could not be checked; the session was invalidated"),
                detail="transaction_state_unknown",
            )
        if isinstance(failure, GeoDuckError):
            failure.transaction = state
        return None

    def _deliver(self, job: _Job[Any], result: Any, failure: BaseException | None) -> None:
        try:
            if failure is not None:
                job.future.set_exception(failure)
            else:
                job.future.set_result(result)
        finally:
            with self._lock:
                self._pending.pop(job.op_id, None)

    def _forget(self, job: _Job[Any]) -> None:
        with self._lock:
            self._pending.pop(job.op_id, None)

    @staticmethod
    def _rollback_pending(handle: ConnectionHandle) -> None:
        """On close (including unloading the plugin or quitting QGIS), rolls back a pending transaction when
        possible. It never commits it. Only tried if the connection was not invalidated; if it cannot be,
        closing the connection discards it anyway."""
        try:
            if probe_transaction(handle).is_open:
                handle.execute("ROLLBACK")
                _log.warning("A pending transaction was rolled back when closing the session")
        except Exception:
            _log.warning(
                "Could not roll back the transaction when closing; DuckDB discards it", exc_info=True
            )

    @staticmethod
    def _check_connection(handle: ConnectionHandle) -> TransactionState | None:
        """Later check of ADR-0007 §3 and item 6, on the owner thread.

        Returns the transaction state if the connection responds (an aborted transaction responds: it only
        accepts `ROLLBACK`), or `None` if it does not respond or the state cannot be determined.
        """
        try:
            return probe_transaction(handle)
        except Exception:
            return None


def _own_spatial(con: Any) -> str:
    """#193: GeoDuck is for spatial analysis: `spatial` is loaded at start and, if missing, installed from
    DuckDB's signed official repository. With it, `geometry_always_xy = true` (longitude, latitude). Returns
    DuckDB's message if it was not possible (no internet, for example); the session goes on without it."""
    try:
        try:
            con.execute("LOAD spatial")
        except duckdb.Error:
            con.execute("INSTALL spatial")
            con.execute("LOAD spatial")
    except duckdb.Error as exc:
        return str(exc).strip() or type(exc).__name__
    with contextlib.suppress(duckdb.Error):  # the setting exists since spatial 2.0
        con.execute("SET geometry_always_xy = true")
    return ""


def _own_temp_directory(con: Any) -> tuple[str, int]:
    """#172: DuckDB's temporary files, in a folder of the session's own, with its disk limit. Without this,
    an in-memory database writes to `.tmp` inside the QGIS working folder (often read-only) and a query that
    does not fit in memory fails instead of using disk. If it cannot be created, DuckDB carries on as usual
    (it never prevents opening the session)."""
    path = session_temp_dir()
    try:
        sweep_stale()
        os.makedirs(path, exist_ok=True)
        limit = temp_limit(shutil.disk_usage(path).free)
        con.execute(f"SET temp_directory = {quote_string_literal(path)}")
        con.execute(f"SET max_temp_directory_size = '{limit // 1024**2}MiB'")
    except (OSError, duckdb.Error):
        _log.warning("Could not set the session's temporary folder", exc_info=True)
        return "", 0
    return path, limit


def _fatal_in_chain(exc: BaseException) -> BaseException | None:
    """Looks for a `duckdb.FatalException` in the cause chain: an operation that wraps the error (e.g. to
    classify it) cannot hide that the database was invalidated."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, duckdb.FatalException):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


def _resolve(future: Future[Any], value: Any) -> None:
    if not future.done():
        future.set_result(value)


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def _message(exc: BaseException) -> str:
    """DuckDB's message as it is, complete (#189)."""
    return str(exc).strip() or type(exc).__name__


def _classify(exc: BaseException, token: CancelToken) -> BaseException:
    if isinstance(exc, GeoDuckError):
        return exc
    if is_interrupt_error(exc) or (token.cancelled and isinstance(exc, (duckdb.Error, OSError))):
        return OperationCancelledError(tr("Operation cancelled"), detail=type(exc).__name__)
    if isinstance(exc, duckdb.Error) and is_aborted_error(exc):
        return GeoDuckError(
            _message(exc),
            code=ErrorCode.TRANSACTION_ABORTED,
            detail=type(exc).__name__,
        )
    if isinstance(exc, duckdb.Error):
        return EngineError(_message(exc), detail=type(exc).__name__)
    return exc


def _wrap_start_error(exc: BaseException) -> BaseException:
    if isinstance(exc, GeoDuckError):
        return exc
    if isinstance(exc, duckdb.Error):
        return EngineError(
            tr("The session could not start: {0}").format(_message(exc)), detail=type(exc).__name__
        )
    return exc


_PRIORITY, _NORMAL, _STOP = 0, 1, 2
#: How often the interruption of a cancelled statement still running is repeated.
_REINTERRUPT_S = 0.05

_WKB_NAMES = {
    1: "POINT",
    2: "LINESTRING",
    3: "POLYGON",
    4: "MULTIPOINT",
    5: "MULTILINESTRING",
    6: "MULTIPOLYGON",
    7: "GEOMETRYCOLLECTION",
}


def describe_wkb(value: bytes | None) -> str | None:
    """Short text for the preview: geometry type and WKB size."""
    if value is None:
        return None
    if len(value) < 5:
        return f"GEOMETRY · {len(value)} B"
    code = int.from_bytes(value[1:5], "little" if value[0] == 1 else "big")
    name = _WKB_NAMES.get(code % 1000, "GEOMETRY")
    suffix = {1: " Z", 2: " M", 3: " ZM"}.get(code // 1000, "")
    return f"{name}{suffix} · {len(value)} B"
