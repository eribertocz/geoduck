# SPDX-License-Identifier: GPL-2.0-or-later
"""Session coordinator: StartSession (memory and file), AttachDatabase, DetachDatabase, CloseSession,
CancelOperation,
invalidation and catalog.

It lives on the main thread. Every engine completion is forwarded to the main thread through the
`Dispatcher` before changing the state, so the state machine is never touched from two threads.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import replace
from typing import Any

from geoduck.app.events import (
    ActivationFailed,
    AppEvent,
    AttachFailed,
    CatalogChanged,
    CatalogUnavailable,
    CloseConfirmationRequiredError,
    ColumnsListed,
    ColumnsUnavailable,
    ConfirmationNeeded,
    DatabaseAttached,
    DatabaseDetached,
    DatabaseSaved,
    DetachFailed,
    DropFailed,
    ExportFailed,
    ExportFinished,
    ExportStarted,
    LoadFailed,
    LoadFinished,
    LoadPrepared,
    LoadPrepareFailed,
    LoadProgressed,
    LoadStarted,
    ObjectDropped,
    PreviewsInvalidated,
    SaveDatabaseFailed,
    ScriptFinished,
    ScriptRejected,
    SendFailed,
    SendFinished,
    SendProgressed,
    SendStarted,
    SendUndoFailed,
    SendUndone,
    SessionFailed,
    SessionInvalidated,
    SessionRestored,
    SessionStarted,
    SessionStateChanged,
    SpatialActivated,
    SpatialActivationFailed,
    SpatialChecked,
    SpatialIndexChanged,
    SpatialIndexFailed,
    StatementFinished,
    TransactionFailed,
    TransactionStateChanged,
    VocabularyChanged,
)
from geoduck.app.ports import Dispatcher, EngineFactory, LayerLoader, LayerSender, LoadTask, SessionEngine
from geoduck.domain.catalog import (
    AccessMode,
    AttachRequest,
    AttachResult,
    CatalogSnapshot,
    ColumnInfo,
    DetachResult,
    DropFacts,
    OpenAction,
    catalog_key,
)
from geoduck.domain.completion import Vocabulary
from geoduck.domain.errors import (
    ConfirmationRequiredError,
    ErrorCode,
    GeoDuckError,
    SessionInvalidatedError,
    SessionStateError,
)
from geoduck.domain.export import ExportReport, ExportRequest
from geoduck.domain.i18n import tr
from geoduck.domain.importing import ImportedTable, ImportReport, ImportTarget, SendCandidate, SendRequest
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest
from geoduck.domain.operations import EngineInfo, StatementOutcome
from geoduck.domain.session import ErrorCause, SessionState, SessionStateMachine
from geoduck.domain.sql import (
    DEFAULT_PREVIEW_LIMIT,
    RunScope,
    ScriptRun,
    SqlStatement,
    StatementResult,
    StatementStatus,
    detach_target,
)
from geoduck.domain.sql_risk import SqlRisk, extension_name, risk_of
from geoduck.domain.sql_text import load_sql, qualified_name, quote_identifier
from geoduck.domain.transaction import CloseChoice, TransactionState

_log = logging.getLogger("geoduck.app")

Listener = Callable[[AppEvent], None]


class SessionCoordinator:
    def __init__(
        self,
        engine_factory: EngineFactory,
        dispatcher: Dispatcher,
        loader: LayerLoader | None = None,
        sender: LayerSender | None = None,
    ) -> None:
        self._factory = engine_factory
        self._loader = loader
        #: «Send to DuckDB» (G8); None if QGIS is not available.
        self._sender = sender
        self._send_ids = 0
        #: Load into QGIS in progress (Memory or Snapshot); the session is BUSY while it lasts.
        self._load: LoadTask | None = None
        #: «Create spatial index» in progress (#154): its operation, so «Cancel» stops only that one.
        self._index_op: int | None = None
        self._load_ids = 0
        self._export_ids = 0
        self._prepare_tokens = 0
        self._dispatcher = dispatcher
        self._sm = SessionStateMachine()
        self._sm.subscribe(lambda a, b: self._emit(SessionStateChanged(a, b)))
        self._engine: SessionEngine | None = None
        self._info: EngineInfo | None = None
        self._catalog: CatalogSnapshot | None = None
        #: Each catalog read gets a number; only the most recent one is applied.
        self._catalog_generation = 0
        #: DuckDB vocabulary (keywords and functions) of the catalog shown: `(engine, catalog, …)`.
        #: Read again after a catalog change (e.g. `LOAD` adds functions).
        self._vocabulary: tuple[SessionEngine, CatalogSnapshot | None, Vocabulary] | None = None
        self._vocabulary_asked: tuple[SessionEngine, CatalogSnapshot | None] | None = None
        #: Columns already read from the catalog shown: `(catalog, {(database, schema, object): columns})`.
        self._columns: tuple[CatalogSnapshot | None, dict[tuple[str, str, str], tuple[ColumnInfo, ...]]] = (
            None,
            {},
        )
        #: File attached as soon as the session is ready (StartSession(mode=file)).
        self._pending_attach: AttachRequest | None = None
        #: The last engine crash (`SessionInvalidated`), until the next start.
        self._failure: SessionInvalidated | None = None
        #: The file databases open at the crash, for «Restart GeoDuck»; and the active one then.
        self._lost: list[AttachRequest] = []
        self._lost_default: str | None = None
        #: «Restart GeoDuck» in progress: those still to open, those opened and those that could not be.
        self._restoring: tuple[list[AttachRequest], list[str], list[tuple[str, str]]] | None = None
        self._restoring_alias = ""
        #: «Do not ask again in this session» (notices of what deletes data); back to False on start.
        self.skip_destructive_warnings = False
        #: Non-official extensions already accepted («Do not ask again about …»); the interface stores them.
        self.trusted_extensions: set[str] = set()
        #: Last transaction state checked in DuckDB; `None` without a session.
        self._transaction: TransactionState | None = None
        #: A recovery ROLLBACK in progress from ERROR_RECOVERABLE (it does not go through BUSY).
        self._recovering = False
        #: Close requested by the user waiting for their decision or for their COMMIT/ROLLBACK to finish.
        self._close_choice: CloseChoice | None = None
        self._awaiting_close_decision = False
        self._close_generation = 0
        #: Data epoch: goes up with anything that can change structure or data (decision of 2026-11-01).
        self._data_epoch = 0
        self._run_ids = 0
        self._listeners: list[Listener] = []

    # -- query -------------------------------------------------------------------------------------

    @property
    def state(self) -> SessionState:
        return self._sm.state

    @property
    def error_cause(self) -> ErrorCause | None:
        return self._sm.error_cause

    @property
    def engine_info(self) -> EngineInfo | None:
        return self._info

    @property
    def transaction_state(self) -> TransactionState | None:
        """Last transaction state checked in DuckDB (ADR-0007 item 6); `None` without a session."""
        return self._transaction

    @property
    def dispatcher(self) -> Dispatcher:
        """The one that carries replies to the main thread (to chain work, e.g. cells)."""
        return self._dispatcher

    @property
    def catalog(self) -> CatalogSnapshot | None:
        """Last valid catalog snapshot; `None` if there is no session or it could not be read."""
        return self._catalog

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    # -- use cases ------------------------------------------------------------------------------

    @property
    def can_start(self) -> bool:
        """A new session can start: there is no session, or the previous one ended with no live engine.

        With `ERROR_RECOVERABLE` due to an aborted transaction the engine is still alive (with its
        connection and its locks): it must be rolled back or closed first.
        """
        return (
            self._sm.state in (SessionState.DISCONNECTED, SessionState.ERROR_RECOVERABLE)
            and self._engine is None
        )

    def start_memory_session(self) -> None:
        """StartSession(mode=memory): `:memory:` root (ADR-0001)."""
        if not self.can_start:
            raise SessionStateError(
                tr("A session cannot be started in state {0}").format(self._sm.state.value)
            )
        self._sm.transition(SessionState.CONNECTING)
        try:
            engine = self._factory()
            started = engine.start()
        except Exception as exc:
            self._engine = None
            self._fail(exc)
            return
        self._engine = engine
        started.add_done_callback(lambda fut: self._dispatcher.post(lambda: self._on_started(engine, fut)))

    def start_file_session(self, request: AttachRequest) -> None:
        """StartSession(mode=file): `:memory:` root and then the `ATTACH` of the file (session-spec §2).

        If the `ATTACH` fails, the session stays in memory, `READY`, and it is reported with `AttachFailed`.
        """
        if not self.can_start:
            raise SessionStateError(
                tr("A session cannot be started in state {0}").format(self._sm.state.value)
            )
        self._pending_attach = request
        self.start_memory_session()  # if the start fails, _fail discards the pending ATTACH

    def attach_database(self, request: AttachRequest) -> None:
        """AttachDatabase: «Open existing» or «Create new». The session goes through `BUSY`."""
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(
                tr("A database cannot be attached in state {0}").format(self._sm.state.value)
            )
        engine = self._engine
        self._sm.transition(SessionState.BUSY)
        attaching = engine.attach(request)
        attaching.add_done_callback(lambda fut: self._dispatcher.post(lambda: self._on_attached(engine, fut)))

    def _guard_unsaved(self, action: str, database: str | None = None) -> None:
        """qgis-bridge-spec §5.5: no detaching or closing with unsaved Connected layers."""
        layers = self._loader.unsaved_layers(database) if self._loader is not None else []
        if layers:
            names = ", ".join(f"«{n}»" for n in layers[:3]) + ("…" if len(layers) > 3 else "")
            raise SessionStateError(
                tr("Cannot {0}: {1} has unsaved changes. Save or discard them first.").format(action, names)
            )

    def _detach_guard(self) -> Callable[[SqlStatement], str | None] | None:
        """Veto of a real `DETACH` (DuckDB parser type) of a database with unsaved Connected layers (§5.5).
        Databases and layers are read here, on the main thread; the veto runs in the engine."""
        blocked = self._loader.unsaved_by_database() if self._loader is not None else {}
        in_memory = (
            {k.lower(): v for k, v in self._loader.in_memory().items()} if self._loader is not None else {}
        )
        if not blocked and not in_memory:
            return None

        def guard(statement: SqlStatement) -> str | None:
            target = detach_target(statement)
            if target is None:
                return None
            memory_layers = in_memory.get(target.lower(), []) if target else []
            if memory_layers:  # #183: its Connected layers would lose their data forever
                names = ", ".join(f"«{n}»" for n in memory_layers[:3]) + (
                    "…" if len(memory_layers) > 3 else ""
                )
                return tr(
                    "Nothing was run: «{0}» is in memory and {1} reads it. Close it with «Close database» "
                    "to save it as a file."
                ).format(target, names)
            if not target:  # unreadable name: everything is protected
                layers = [n for v in blocked.values() for n in v]
            else:
                layers = blocked.get(target.lower(), []) + blocked.get("", [])
            if not layers:
                return None
            names = ", ".join(f"«{n}»" for n in layers[:3]) + ("…" if len(layers) > 3 else "")
            return tr(
                "Nothing was run: DETACH {0} with unsaved {1}. Save or discard them in QGIS and try again."
            ).format(target or tr("(unknown database)"), names)

        return guard

    def detach_database(self, alias: str) -> None:
        """DetachDatabase: real `DETACH`. The session goes through `DETACHING`.

        Running on the serial worker, it never gets ahead of a read in progress (session-spec §6). Rejected
        if a Connected layer of that database has unsaved changes.
        """
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(
                tr("A database cannot be detached in state {0}").format(self._sm.state.value)
            )
        self._guard_unsaved(tr("detach «{0}»").format(alias), alias)
        reason = self.close_reason(alias)
        if reason is not None:  # #168: the active one, the last one or a database in use are not closed
            raise SessionStateError(reason)
        engine = self._engine
        self._sm.transition(SessionState.DETACHING)
        detaching = engine.detach(alias)
        detaching.add_done_callback(lambda fut: self._dispatcher.post(lambda: self._on_detached(engine, fut)))

    def open_for_project(self, path: str, alias: str, timeout: float = 30.0) -> bool:
        """Opens `path` as `alias` right now (#183): QGIS is reading a project and its Connected layers need
        the database before it finishes. Starts GeoDuck if needed. True if it was left open."""
        if self.can_start:
            self._sm.transition(SessionState.CONNECTING)
            try:
                engine = self._factory()
                started = engine.start()
                started.result(timeout)
            except Exception as exc:
                self._engine = None
                self._fail(exc)
                return False
            self._engine = engine
            self._on_started(engine, started)
        current = self._engine
        if self._sm.state is not SessionState.READY or current is None:
            return False
        self._sm.transition(SessionState.BUSY)
        attaching = current.attach(
            AttachRequest(
                path, AccessMode.READ_WRITE, OpenAction.OPEN_EXISTING, alias=alias, replace_empty_memory=True
            )
        )
        with contextlib.suppress(Exception):  # `_on_attached` reports the reason with `AttachFailed`
            attaching.result(timeout)
        if not attaching.done():  # it takes longer than reasonable: it ends like any other open
            attaching.add_done_callback(
                lambda fut: self._dispatcher.post(lambda: self._on_attached(current, fut))
            )
            return False
        self._on_attached(current, attaching)
        return attaching.exception() is None

    def save_database_as(self, alias: str, path: str) -> None:
        """«Save as file and close…» (#183): the in-memory database `alias` moves to a new file, with the same
        alias, and the Connected layers that read it keep working."""
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(tr("GeoDuck is busy: wait until it finishes."))
        self._guard_unsaved(tr("save «{0}»").format(alias), alias)
        engine = self._engine
        self._sm.transition(SessionState.BUSY)
        saving = engine.save_database_as(alias, path)
        saving.add_done_callback(lambda fut: self._dispatcher.post(lambda: self._on_saved(engine, fut)))

    def _on_saved(self, engine: SessionEngine, fut: Future[AttachResult]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if exc is None:
            self._sm.transition(SessionState.READY)
            result = fut.result()
            if self._loader is not None:
                self._loader.database_saved(result.database.name, result.database.path or "")
            self._catalog_generation += 1
            self._catalog = result.catalog
            self._emit(CatalogChanged(result.catalog))
            self._emit(DatabaseSaved(result.database))
            self._bump_epoch()
            return
        code, message = _describe(exc)
        usable = self._end_failed_operation(exc)
        self._emit(SaveDatabaseFailed(code, message))
        if usable:
            self.refresh_catalog()

    def spatial_index(self, source: tuple[str, str, str], column: str) -> None:
        """«Create spatial index» or, if the column already has one, «Remove spatial index» (#154). The
        session goes through `BUSY`; creating is cancelled with `cancel_current_operation`. Replies with
        `SpatialIndexChanged` or `SpatialIndexFailed`."""
        engine = self._require_ready(tr("change the spatial index"))
        existing = self._catalog.spatial_index(*source, column) if self._catalog is not None else None
        name = existing.name if existing is not None else None
        handle = engine.spatial_index(source, column, name)
        self._sm.transition(SessionState.BUSY)
        started = time.monotonic()
        self._index_op = handle.op_id
        fut = handle.future
        fut.add_done_callback(
            lambda f: self._dispatcher.post(
                lambda: self._on_spatial_index(engine, f, source, column, name is None, started)
            )
        )

    def _on_spatial_index(  # noqa: PLR0917 - what the event says
        self,
        engine: SessionEngine,
        fut: Future[CatalogSnapshot],
        source: tuple[str, str, str],
        column: str,
        created: bool,
        started: float,
    ) -> None:
        self._index_op = None
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if exc is None:
            self._sm.transition(SessionState.READY)
            self._catalog_generation += 1
            self._catalog = fut.result()
            self._emit(CatalogChanged(self._catalog))
            self._emit(SpatialIndexChanged(source, column, created, time.monotonic() - started))
            return
        code, message = _describe(exc)
        usable = self._end_failed_operation(exc)
        self._emit(SpatialIndexFailed(source, created, code, message))
        if usable:
            self.refresh_catalog()

    def drop_facts(
        self,
        source: tuple[str, str, str],
        view: bool,
        on_done: Callable[[DropFacts | BaseException], None],
    ) -> None:
        """Rows (of a table) and columns, for the «Delete» dialog; `on_done` on the main thread."""
        engine = self._require_ready(tr("delete a table"))
        future = engine.drop_facts(source, view)
        future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result()))
        )

    def drop_object(self, source: tuple[str, str, str], view: bool) -> None:
        """«Delete table/view»: `DROP` and the new catalog. The session goes through `BUSY`; replies with
        `ObjectDropped` or `DropFailed`. With unsaved Connected layers of that table, it is not sent."""
        engine = self._require_ready(tr("delete a table"))
        unsaved = self.unsaved_layers_of(source)
        if unsaved:
            raise SessionStateError(
                tr("Save or discard the changes of these layers first: {0}").format(", ".join(unsaved))
            )
        handle = engine.drop_object(source, view)
        self._sm.transition(SessionState.BUSY)
        handle.future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: self._on_dropped(engine, f, source, view))
        )

    def _on_dropped(
        self, engine: SessionEngine, fut: Future[CatalogSnapshot], source: tuple[str, str, str], view: bool
    ) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if exc is None:
            self._sm.transition(SessionState.READY)
            self._catalog_generation += 1
            self._catalog = fut.result()
            self._emit(CatalogChanged(self._catalog))
            if self._loader is not None:
                self._loader.object_dropped(source)
            self._emit(ObjectDropped(source, view))
            return
        code, message = _describe(exc)
        usable = self._end_failed_operation(exc)
        self._emit(DropFailed(source, view, code, message))
        if usable:
            self.refresh_catalog()

    def layers_reading_object(self, source: tuple[str, str, str]) -> list[str]:
        """QGIS Connected layers that read the table or view `source` (notice before deleting it)."""
        return self._loader.layers_reading_object(source) if self._loader is not None else []

    def unsaved_layers_of(self, source: tuple[str, str, str]) -> list[str]:
        """Connected layers of the table `source` with unsaved changes: they prevent deleting it."""
        return self._loader.unsaved_layers_of(source) if self._loader is not None else []

    def cancel_spatial_index(self) -> bool:
        """Footer «Cancel» while a spatial index is being created: only that operation (#154)."""
        op = self._index_op
        return op is not None and self._engine is not None and self._engine.cancel(op)

    def close_reason(self, name: str) -> str | None:
        """Why the database `name` cannot be closed now (#168), or None if it can. The interface greys out
        «Close database» with this reason; `detach_database` checks it again."""
        catalog = self._catalog
        if catalog is None or catalog.get(name) is None:
            return None  # the engine answers «not attached» with what is in DuckDB, not with what is assumed
        if catalog_key(name) == catalog_key(catalog.default):
            return tr("It is the active database: make another database active first.")
        if len(catalog.databases) == 1:
            return tr("It is the only database: there must always be one.")
        if self._sm.state is not SessionState.READY:
            return tr("GeoDuck is busy: wait until it finishes.")
        if self._transaction is not None and self._transaction.is_open:
            return tr("There is an open transaction: commit (COMMIT) or roll back (ROLLBACK) first.")
        # Connected layers do not block (G3, qgis-bridge-spec §5.5): they become «unavailable» and come back
        # when the database is reopened; only unsaved changes block (`_guard_unsaved`).
        return None

    def unsaved_layers(self, name: str | None = None) -> list[str]:
        """Connected layers with unsaved changes (of the database `name`, or of all)."""
        return self._loader.unsaved_layers(name) if self._loader is not None else []

    def unavailable_layers(self) -> list[str]:
        """Connected layers that are not available in QGIS now (#183)."""
        if self._loader is None:
            return []
        return sorted({name for names in self._loader.unavailable().values() for name in names})

    def layers_reading(self, name: str) -> list[str]:
        """QGIS Connected layers that read the database `name` (notice when closing an in-memory one)."""
        return self._loader.layers_reading(name) if self._loader is not None else []

    def activate_database(self, name: str) -> None:
        """«Use as active database» (#168): the only active database of the session. The session goes through
        `BUSY`."""
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(
                tr("The active database cannot be changed in state {0}").format(self._sm.state.value)
            )
        if self._catalog is not None and catalog_key(name) == catalog_key(self._catalog.default):
            return
        engine = self._engine
        self._sm.transition(SessionState.BUSY)
        activating = engine.activate(name)
        activating.add_done_callback(
            lambda fut: self._dispatcher.post(lambda: self._on_activated(engine, fut))
        )

    def _on_activated(self, engine: SessionEngine, fut: Future[CatalogSnapshot]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return  # the session was closed or invalidated meanwhile
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if exc is None:
            self._sm.transition(SessionState.READY)
            self._catalog_generation += 1
            self._catalog = fut.result()
            self._emit(CatalogChanged(self._catalog))
            return
        code, message = _describe(exc)
        usable = self._end_failed_operation(exc)
        self._emit(ActivationFailed(code, message))
        if usable:
            self.refresh_catalog()

    @property
    def data_epoch(self) -> int:
        return self._data_epoch

    def is_stale(self, epoch: int) -> bool:
        """A preview of `epoch` is possibly stale if something in the session could change afterwards. It does
        not detect external changes: a preview is never the guaranteed current state."""
        return epoch < self._data_epoch

    def execute_sql(
        self,
        text: str,
        scope: RunScope,
        *,
        cursor: int = 0,
        base: int = 0,
        preview_limit: int = DEFAULT_PREVIEW_LIMIT,
        database: str | None = None,
        ask_first: bool = False,
    ) -> int:
        """GD-SQL-001/002/004: runs the current statement, the selection or everything. The session goes
        through `BUSY`; cancelled with `cancel_current_operation`. Returns the `run_id`. `database`: the
        cell's database (G7). With `ask_first` (the editor), what deletes data or installs a non-official
        extension does not run: it replies with `ConfirmationNeeded` (security.md §2 and §3)."""
        engine = self._require_ready(tr("run SQL"))
        if not text.strip():
            raise SessionStateError(tr("There is no SQL to run"))
        self._run_ids += 1
        run_id = self._run_ids
        self._sm.transition(SessionState.BUSY)

        def on_statement(result: StatementResult) -> None:  # engine thread
            self._dispatcher.post(lambda: self._on_statement(engine, run_id, result))

        handle = engine.run_script(
            guard=self._detach_guard(),
            ask=self._risk_check() if ask_first else None,
            run_id=run_id,
            text=text,
            scope=scope,
            cursor=cursor,
            base=base,
            preview_limit=preview_limit,
            on_statement=on_statement,
            database=database,
        )
        handle.future.add_done_callback(
            lambda fut: self._dispatcher.post(lambda: self._on_script(engine, fut, run_id))
        )
        return run_id

    def _risk_check(self) -> Callable[[SqlStatement], SqlRisk | None]:
        """The notices still active: «Do not ask again in this session» removes those that delete data and «…
        about h3», those of that extension. Read here, on the main thread; the check runs in the engine."""
        skip_destructive = self.skip_destructive_warnings
        trusted = frozenset(self.trusted_extensions)

        def check(statement: SqlStatement) -> SqlRisk | None:
            risk = risk_of(statement)
            if risk is None:
                return None
            if risk.kind.destructive:
                return None if skip_destructive else risk
            return None if extension_name(risk.target) in trusted else risk

        return check

    def _on_statement(self, engine: SessionEngine, run_id: int, result: StatementResult) -> None:
        if engine is not self._engine:
            return
        epoch = self._data_epoch
        self._emit(StatementFinished(run_id, result, epoch))
        if result.status is not StatementStatus.SKIPPED and (
            result.statement.may_change_state or result.status is not StatementStatus.OK
        ):
            self._bump_epoch()  # conservative invalidation: also after an error or a cancellation

    def _on_script(self, engine: SessionEngine, fut: Future[ScriptRun], run_id: int = 0) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if isinstance(exc, ConfirmationRequiredError):
            self._end_failed_operation(exc)
            self._emit(ConfirmationNeeded(run_id, exc.risks))
            return
        if exc is not None:
            code, message = _describe(exc)
            self._end_failed_operation(exc)
            self._emit(ScriptRejected(code, message))
            return
        run = fut.result()
        if run.last_transaction is not None:
            self._set_transaction(run.last_transaction)
        if self._transaction is TransactionState.ABORTED:
            # ADR-0007 item 6: with the transaction aborted it does not go back to READY until a ROLLBACK.
            self._sm.transition(SessionState.ERROR_RECOVERABLE, ErrorCause.TRANSACTION_ABORTED)
        else:
            self._sm.transition(SessionState.READY)
        self._emit(ScriptFinished(run))
        changed = any(
            r.status is not StatementStatus.SKIPPED and r.statement.may_change_state for r in run.results
        )
        # G7: the `USE` of a cell's database changes the database in use without being a user statement
        moved = (
            run.current_database is not None
            and self._catalog is not None
            and catalog_key(run.current_database) != catalog_key(self._catalog.default)
        )
        if (changed or moved) and self.state is SessionState.READY:
            self.refresh_catalog()  # GD-SES-003 (SQL): ATTACH/DETACH/CREATE/DROP are reflected in the panel

    def mark_data_changed(self) -> None:
        """Saving a Connected layer changed session data (qgis-bridge-spec §5.4)."""
        self._bump_epoch()

    def _bump_epoch(self) -> None:
        self._data_epoch += 1
        self._emit(PreviewsInvalidated(self._data_epoch))

    def commit_transaction(self) -> None:
        """COMMIT. The engine checks the real state first and never commits an aborted transaction."""
        engine = self._require_ready(tr("commit the transaction"))
        self._sm.transition(SessionState.BUSY)
        engine.commit().add_done_callback(
            lambda fut: self._dispatcher.post(lambda: self._on_transaction_end(engine, fut, recovering=False))
        )

    def rollback_transaction(self) -> None:
        """ROLLBACK. From `READY` it goes through `BUSY`. It is also the safe recovery of an aborted
        transaction: from `ERROR_RECOVERABLE` with cause `TRANSACTION_ABORTED`, a confirmed ROLLBACK returns
        the session to `READY` (ADR-0007 item 6)."""
        recovering = (
            self._sm.state is SessionState.ERROR_RECOVERABLE
            and self._sm.error_cause is ErrorCause.TRANSACTION_ABORTED
            and self._engine is not None
        )
        if recovering:
            if self._recovering:
                raise SessionStateError(tr("A recovery is already in progress"))
            engine = self._engine
            if engine is None:
                raise RuntimeError("engine is not set")
            self._recovering = True
        else:
            engine = self._require_ready(tr("roll back the transaction"))
            self._sm.transition(SessionState.BUSY)
        engine.rollback().add_done_callback(
            lambda fut: self._dispatcher.post(
                lambda: self._on_transaction_end(engine, fut, recovering=recovering)
            )
        )

    def _require_ready(self, action: str) -> SessionEngine:
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(tr("Cannot {0} in state {1}").format(action, self._sm.state.value))
        return self._engine

    def request_close(self) -> None:
        """Close requested by the user (decision of 2026-11-01).

        Without an open transaction, it closes. With an open transaction it emits
        `CloseConfirmationRequiredError` and waits for `resolve_close`: COMMIT, ROLLBACK or cancel the close.
        In `READY` the state is checked in DuckDB, not assumed.
        """
        if self._close_choice is not None or self._awaiting_close_decision:
            return  # a close is already in progress or a question is open
        self._guard_unsaved(tr("close the session"))
        state = self._sm.state
        engine = self._engine
        if engine is not None and state is SessionState.READY:
            self._close_generation += 1
            generation = self._close_generation
            engine.transaction_state().add_done_callback(
                lambda fut: self._dispatcher.post(lambda: self._on_close_check(engine, generation, fut))
            )
            return
        if engine is not None and self._transaction is not None and self._transaction.is_open:
            # ERROR_RECOVERABLE with the transaction aborted, or an operation in progress (BUSY/DETACHING):
            # COMMIT is not valid.
            self._ask_close(self._transaction, commit_allowed=False)
            return
        self.close_session()

    def resolve_close(self, choice: CloseChoice) -> None:
        """User's answer to `CloseConfirmationRequiredError`."""
        if not self._awaiting_close_decision:
            raise SessionStateError(tr("There is no pending closing decision"))
        state = self._sm.state
        commit_valid = state is SessionState.READY and self._transaction is TransactionState.ACTIVE
        if choice is CloseChoice.COMMIT and self._engine is not None and not commit_valid:
            raise SessionStateError(tr("COMMIT is not valid right now"))  # the question is still open
        self._awaiting_close_decision = False
        if choice is CloseChoice.CANCEL:
            return  # the session stays open and the transaction is not touched
        if self._engine is None:
            self.close_session()  # the session already ended while deciding
            return
        if choice is CloseChoice.COMMIT:
            self._close_choice = choice
            self.commit_transaction()
            return
        if state in (SessionState.BUSY, SessionState.DETACHING):
            self.close_session()  # cancels the operation; closing the connection discards the transaction
            return
        self._close_choice = choice
        self.rollback_transaction()

    def _on_close_check(self, engine: SessionEngine, generation: int, fut: Future[TransactionState]) -> None:
        if engine is not self._engine or generation != self._close_generation:
            return
        exc = fut.exception()
        if exc is not None:
            self._record_transaction(exc)
            known = self._transaction
            if known is not None and known.is_open:
                self._ask_close(known, commit_allowed=False)
            else:
                self.close_session()  # no known transaction to protect
            return
        state = fut.result()
        self._set_transaction(state)
        if state is TransactionState.NONE or self._sm.state is not SessionState.READY:
            self.close_session()
            return
        self._ask_close(state, commit_allowed=state is TransactionState.ACTIVE)

    def _ask_close(self, state: TransactionState, *, commit_allowed: bool) -> None:
        self._awaiting_close_decision = True
        self._emit(CloseConfirmationRequiredError(state, commit_allowed))

    def close_session(self) -> Future[None]:
        """CloseSession(): cancels what is in progress and closes the engine without blocking the UI."""
        state = self._sm.state
        if state is SessionState.DISCONNECTED or state is SessionState.CLOSING:
            done: Future[None] = Future()
            done.set_result(None)
            return done
        engine, self._engine = self._engine, None
        if self._loader is not None and engine is not None:
            self._loader.session_changed(None)  # Connected layers become unavailable
        self._info = None
        self._pending_attach = None
        self._recovering = False
        self._close_choice = None
        self._awaiting_close_decision = False
        self._close_generation += 1
        self._set_transaction(None)
        self._drop_catalog()
        if engine is None:  # ERROR_RECOVERABLE with no live engine
            self._sm.transition(SessionState.DISCONNECTED)
            done = Future()
            done.set_result(None)
            return done
        self._sm.transition(SessionState.CLOSING)
        closed = engine.close()
        closed.add_done_callback(lambda _f: self._dispatcher.post(self._on_closed))
        return closed

    def refresh_catalog(self) -> None:
        """Reads DuckDB's catalog again. The session must be `READY`.

        It is a short internal introspection, queued on the serial worker: it does not change the session
        state. The result is applied on the main thread and only if it is still the most recent read of the
        same session.
        """
        if self._sm.state is not SessionState.READY or self._engine is None:
            raise SessionStateError(
                tr("The catalog cannot be read in state {0}").format(self._sm.state.value)
            )
        engine = self._engine
        self._catalog_generation += 1
        generation = self._catalog_generation
        reading = engine.read_catalog()
        reading.add_done_callback(
            lambda fut: self._dispatcher.post(lambda: self._on_catalog(engine, generation, fut))
        )

    def list_columns(self, source: tuple[str, str, str]) -> None:
        """Asks for the columns of `source = (database, schema, object)` (session-spec `ListColumns`).

        With the session busy, the read waits its turn on the worker. The reply (`ColumnsListed` or
        `ColumnsUnavailable`) is only published if the catalog shown is still the same: after DDL,
        ATTACH/DETACH or invalidation, an earlier reply is discarded.
        """
        engine = self._engine
        if engine is None or self._sm.state not in (SessionState.READY, SessionState.BUSY):
            raise SessionStateError(tr("Columns cannot be read in state {0}").format(self._sm.state.value))
        catalog = self._catalog
        self.vocabulary()  # keywords are needed to quote the names
        fut = engine.list_columns(*source)
        fut.add_done_callback(
            lambda f: self._dispatcher.post(lambda: self._on_columns(engine, catalog, source, f))
        )

    def known_columns(self) -> dict[tuple[str, str, str], tuple[ColumnInfo, ...]]:
        """Columns already read from the catalog shown (empty after a catalog change)."""
        catalog, known = self._columns
        return dict(known) if catalog is self._catalog else {}

    def vocabulary(self) -> Vocabulary | None:
        """Vocabulary of the catalog shown; if not known yet, asks for it (once) and returns `None`. When it
        arrives, `VocabularyChanged` is published."""
        engine, catalog = self._engine, self._catalog
        if engine is None:
            return None
        if self._vocabulary is not None and self._vocabulary[:2] == (engine, catalog):
            return self._vocabulary[2]
        if self._vocabulary_asked != (engine, catalog) and self._sm.state in (
            SessionState.READY,
            SessionState.BUSY,
        ):
            self._vocabulary_asked = (engine, catalog)
            fut = engine.vocabulary()
            fut.add_done_callback(
                lambda f: self._dispatcher.post(lambda: self._on_vocabulary(engine, catalog, f))
            )
        return None

    @property
    def reserved_words(self) -> frozenset[str] | None:
        """Keywords that force quoting, of this session (even if the catalog changed: they do not change with
        it); `None` if not known yet (then everything is quoted)."""
        if self._vocabulary is None or self._vocabulary[0] is not self._engine:
            return None
        return self._vocabulary[2].reserved

    def _on_vocabulary(
        self, engine: SessionEngine, catalog: CatalogSnapshot | None, fut: Future[Vocabulary]
    ) -> None:
        if engine is not self._engine:
            return
        if fut.exception() is not None:
            self._vocabulary_asked = None  # retried next time
            return
        self._vocabulary = (engine, catalog, fut.result())
        if catalog is self._catalog:
            self._emit(VocabularyChanged())

    def _on_columns(
        self,
        engine: SessionEngine,
        catalog: CatalogSnapshot | None,
        source: tuple[str, str, str],
        fut: Future[tuple[ColumnInfo, ...]],
    ) -> None:
        if engine is not self._engine or catalog is not self._catalog:
            return  # session closed or new catalog: the reply no longer matches what is shown
        exc = fut.exception()
        if exc is not None:
            code, message = _describe(exc)
            self._emit(ColumnsUnavailable(source, code, message))
            return
        if self._columns[0] is not catalog:
            self._columns = (catalog, {})
        self._columns[1][source] = fut.result()
        self._emit(ColumnsListed(source, fut.result()))

    def cancel_current_operation(self) -> bool:
        if self._load is not None:
            self._load.cancel()
            return True
        return self._engine.cancel_current() if self._engine is not None else False

    # -- load into QGIS (qgis-bridge-spec, ADR-0012) ----------------------------------------------

    def load_modes(self) -> dict[LoadMode, str | None]:
        """Mode → reason why it is not available (None = available)."""
        if self._loader is None:
            return dict.fromkeys(LoadMode, tr("Loading into QGIS is not available"))
        return self._loader.availability()

    def prepare_load(
        self,
        sql: str,
        geometry: str | None = None,
        formats: Mapping[str, Any] | None = None,
        *,
        database: str | None = None,
    ) -> int:
        """Asks for the load plan (without reading data). Replies with `LoadPrepared` or `LoadPrepareFailed`.
        `database`: database where a cell result ran (G7)."""
        engine = self._require_ready(tr("prepare the load"))
        sql = load_sql(sql)  # without the final `;` or comments of the editor statement
        self._prepare_tokens += 1
        token = self._prepare_tokens
        fut = engine.prepare_load(sql, geometry, formats or None, database=database)
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: self._on_prepared(engine, token, f)))
        return token

    def _on_prepared(self, engine: SessionEngine, token: int, fut: Future[object]) -> None:
        if engine is not self._engine:
            return
        exc = fut.exception()
        if exc is not None:
            code, message = _describe(exc)
            self._emit(LoadPrepareFailed(token, code, message))
            return
        self._emit(LoadPrepared(token, fut.result()))  # type: ignore[arg-type]

    # -- spatial extension (spatial-spec §10, ADR-0011) ------------------------------------------

    def check_spatial(self) -> None:
        """State of `spatial` in the session: replies with `SpatialChecked` (installs or loads nothing)."""
        engine = self._require_ready(tr("query the spatial extension"))
        fut = engine.spatial_state()
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: self._on_spatial(engine, f, None)))

    def install_spatial_from(self, path: str) -> None:
        """«Install from a file…» (#193): `INSTALL '<file>'` and `LOAD spatial`. Replies with
        `SpatialActivated` or `SpatialActivationFailed` (with DuckDB's message)."""
        engine = self._require_ready(tr("activate the spatial extension"))
        fut = engine.install_spatial_from(path)
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: self._on_spatial(engine, f, True)))

    def activate_spatial(self, *, install: bool) -> None:
        """`INSTALL` (if `install`) and `LOAD spatial` (#193: also «Retry»). Replies with `SpatialActivated`
        or `SpatialActivationFailed`."""
        engine = self._require_ready(tr("activate the spatial extension"))
        fut = engine.activate_spatial(install=install)
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: self._on_spatial(engine, f, True)))

    def _on_spatial(self, engine: SessionEngine, fut: Future[Any], activated: bool | None) -> None:
        if engine is not self._engine:
            return
        exc = fut.exception()
        if exc is not None:
            code, message = _describe(exc)
            self._emit(SpatialActivationFailed(code, message))
            return
        state = fut.result()
        if activated:
            self._emit(SpatialActivated(state.version, state.always_xy))
        else:
            self._emit(SpatialChecked(state.installed, state.loaded))

    def load(self, request: LoadRequest) -> int:
        """Load into QGIS. Memory and Snapshot keep the session busy (BUSY) until published or discarded;
        cancelled with `cancel_current_operation`. Returns the load id."""
        engine = self._require_ready(tr("load into QGIS"))
        request = replace(request, sql=load_sql(request.sql))  # see `load_sql`
        if self._loader is None:
            raise SessionStateError(tr("Loading into QGIS is not available"))
        reason = self.load_modes().get(request.mode)
        if reason is not None:
            raise SessionStateError(reason)
        self._load_ids += 1
        load_id = self._load_ids
        self._sm.transition(SessionState.BUSY)
        self._emit(LoadStarted(load_id, request))
        try:
            self._load = self._loader.start(
                engine,
                request,
                on_progress=lambda rows: self._emit(LoadProgressed(load_id, rows)),
                on_done=lambda result: self._on_load_done(engine, load_id, result),
            )
        except BaseException as exc:
            self._load = None
            if self._sm.state is SessionState.BUSY:
                self._sm.transition(SessionState.READY)
            code, message = _describe(exc)
            self._emit(LoadFailed(load_id, code, message, cancelled=False))
            raise
        return load_id

    def _on_load_done(self, engine: SessionEngine, load_id: int, result: LoadReport | BaseException) -> None:
        self._load = None
        if engine is not self._engine:
            return
        if self._sm.state is SessionState.BUSY:
            self._sm.transition(SessionState.READY)
        if isinstance(result, BaseException):
            code, message = _describe(result)
            self._emit(LoadFailed(load_id, code, message, cancelled=code is ErrorCode.CANCELLED))
            return
        self._emit(LoadFinished(load_id, result))

    # -- «Export ▾» (G7 · E3, GD-NB-007) ----------------------------------------------------------

    def export(self, request: ExportRequest) -> int:
        """Exports the whole query of a result (repeatable read only, like «Load into QGIS»). The session goes
        through `BUSY`; cancelled with `cancel_current_operation`. Returns the id."""
        engine = self._require_ready(tr("export"))
        request = replace(request, sql=load_sql(request.sql))
        self._export_ids += 1
        export_id = self._export_ids
        self._sm.transition(SessionState.BUSY)
        self._emit(ExportStarted(export_id, request))
        handle = engine.export_query(request)
        handle.future.add_done_callback(
            lambda fut: self._dispatcher.post(lambda: self._on_exported(engine, export_id, fut))
        )
        return export_id

    def _on_exported(self, engine: SessionEngine, export_id: int, fut: Future[ExportReport]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return
        if exc is not None:
            self._end_failed_operation(exc)
            code, message = _describe(exc)
            self._emit(ExportFailed(export_id, code, message, cancelled=code is ErrorCode.CANCELLED))
            return
        self._sm.transition(SessionState.READY)
        self._emit(ExportFinished(export_id, fut.result()))

    # -- «Send to DuckDB» (G8, qgis-import-spec) ------------------------------------------------------

    def send_candidates(self, layer_ids: list[str] | None) -> list[SendCandidate]:
        """The layers for the dialog (all of the project if `layer_ids` is None)."""
        if self._sender is None:
            raise SessionStateError(tr("Sending layers to GeoDuck is not available"))
        return self._sender.describe(layer_ids)

    def read_import_target(
        self, database: str, schema: str, on_done: Callable[[ImportTarget | BaseException], None]
    ) -> None:
        """Target for the dialog (F-120, existing tables); `on_done` on the main thread."""
        engine = self._require_ready(tr("read the destination"))
        fut = engine.import_target(database, schema)
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result())))

    def read_rows(
        self,
        sql: str,
        max_rows: int,
        on_done: Callable[[StatementOutcome | BaseException], None],
        *,
        database: str | None = None,
    ) -> None:
        """Read for the table tab (G9; workspace-pro-spec §4): a page, the total, a row or the structure. Only
        read-only SQL built by GeoDuck (`domain.browse`); it does not go through `BUSY` or invalidate
        anything. Queued on the serial worker; `on_done` arrives on the main thread."""
        engine = self._require_ready(tr("read the table"))
        handle = engine.query(sql, max_rows=max_rows, priority=False, database=database)
        handle.future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result()))
        )

    def copy_text(
        self,
        sql: str,
        delimiter: str,
        headers: bool,
        on_done: Callable[[str | BaseException], None],
        *,
        database: str | None = None,
    ) -> int:
        """Copy the whole query to the clipboard (TSV or CSV): DuckDB writes the text on the worker, in the
        background (the session stays `READY`); `on_done` gets the text or the error on the main thread.
        Returns the id: `cancel_operation` stops it."""
        engine = self._require_ready(tr("copy"))
        handle = engine.copy_text(sql, delimiter, headers, database)
        handle.future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result()))
        )
        return handle.op_id

    def save_result(
        self,
        name: str,
        sql: str,
        on_done: Callable[[StatementOutcome | BaseException], None],
        *,
        database: str | None = None,
    ) -> int:
        """Saves the result of an expensive query **once** in `temp.<name>` (#170, performance-spec §8): from
        there, scrolling, sorting, counting, exporting and loading do not repeat it. In the background (the
        session stays `READY`; reads wait their turn), with «Cancel» (`cancel_operation`). DuckDB moves it to
        disk if it does not fit in memory. Returns the operation id."""
        engine = self._require_ready(tr("save the result"))
        statement = f"CREATE OR REPLACE TEMP TABLE {quote_identifier(name)} AS {load_sql(sql)}"

        def save(handle: Any, _token: Any) -> StatementOutcome:
            outcome: StatementOutcome = handle.execute(statement, max_rows=1)
            return outcome

        handle = engine.submit(save, database=database)
        handle.future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result()))
        )
        return handle.op_id

    def drop_result(self, name: str) -> None:
        """Deletes a saved result (when running again or closing the tab). Without a session it is not needed:
        temporary tables go with it."""
        engine = self._engine
        if engine is None or self._sm.state not in (SessionState.READY, SessionState.BUSY):
            return
        statement = f"DROP TABLE IF EXISTS temp.main.{quote_identifier(name)}"
        try:
            engine.submit(lambda h, _t: h.execute(statement, max_rows=1))
        except GeoDuckError:
            return

    def cancel_operation(self, op_id: int) -> bool:
        """Cancels a specific engine operation (saving a result), without touching the others."""
        return self._engine.cancel(op_id) if self._engine is not None else False

    def query_progress(self) -> float | None:
        return self._engine.progress() if self._engine is not None else None

    def scan_files(self, paths: list[str], on_done: Callable[[Any], None]) -> int:
        """Files → DuckDB, step 1 (qgis-import-spec §10): the layers of each file, read by DuckDB from their
        metadata only. It does not go through `BUSY`; `on_done` gets the list or the error (main thread).
        Returns the operation id: `cancel_operation` stops it (#171, when closing the window)."""
        engine = self._require_ready(tr("read the files"))
        handle = engine.scan_files(paths)
        handle.future.add_done_callback(
            lambda f: self._dispatcher.post(lambda: on_done(f.exception() or f.result()))
        )
        return handle.op_id

    def send_layers(self, request: SendRequest) -> int:
        """Sends QGIS layers to DuckDB in one transaction (qgis-import-spec §4). The session goes through
        `BUSY` (it blocks `DETACH` and closing, §9); cancelled with `cancel_current_operation`. Returns the
        id."""
        engine = self._require_ready(tr("send layers to GeoDuck"))
        if self._sender is None:
            raise SessionStateError(tr("Sending layers to GeoDuck is not available"))
        self._send_ids += 1
        send_id = self._send_ids
        self._sm.transition(SessionState.BUSY)
        self._emit(SendStarted(send_id, request))
        try:
            self._load = self._sender.start(
                engine,
                request,
                on_progress=lambda rows: self._emit(SendProgressed(send_id, rows)),
                on_done=lambda result: self._on_sent(engine, send_id, result),
            )
        except BaseException as exc:
            self._load = None
            if self._sm.state is SessionState.BUSY:
                self._sm.transition(SessionState.READY)
            code, message = _describe(exc)
            self._emit(SendFailed(send_id, code, message, cancelled=False))
            raise
        return send_id

    def _on_sent(self, engine: SessionEngine, send_id: int, result: ImportReport | BaseException) -> None:
        self._load = None
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return
        if isinstance(result, BaseException):
            if isinstance(result, SessionInvalidatedError):
                return
            self._end_failed_operation(result)
            code, message = _describe(result)
            self._emit(SendFailed(send_id, code, message, cancelled=code is ErrorCode.CANCELLED))
            return
        self._sm.transition(SessionState.READY)
        self._emit(SendFinished(send_id, result))
        self._bump_epoch()  # new tables or with more rows: previews and Connected layers are read again
        self.refresh_catalog()

    def undo_send(self, tables: list[ImportedTable]) -> None:
        """«Undo» (§4): `DROP` of the send's new tables (`SendUndone` or `SendUndoFailed`)."""
        engine = self._require_ready(tr("undo the send"))
        fut = engine.drop_imported(tables)
        fut.add_done_callback(lambda f: self._dispatcher.post(lambda: self._on_undone(engine, tables, f)))

    def _on_undone(self, engine: SessionEngine, tables: list[ImportedTable], fut: Future[None]) -> None:
        if engine is not self._engine:
            return
        exc = fut.exception()
        if exc is not None:
            self._record_transaction(exc)
            code, message = _describe(exc)
            self._emit(SendUndoFailed(code, message))
            return
        self._emit(SendUndone(tuple(tables)))
        self._bump_epoch()
        if self._sm.state is SessionState.READY:
            self.refresh_catalog()

    def shutdown(self, timeout: float = 10.0) -> bool:
        """Blocking close for unloading the plugin. Returns False if the deadline passed."""
        closing = self.close_session()
        try:
            closing.result(timeout)
        except FutureTimeout:
            _log.warning("The engine did not finish in %.1f s while unloading GeoDuck", timeout)
            return False
        return True

    # -- completions (main thread) -----------------------------------------------------------------

    def _on_started(self, engine: SessionEngine, fut: Future[EngineInfo]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.CONNECTING:
            return  # the session was closed while starting
        exc = fut.exception()
        if exc is not None:
            self._engine = None
            self._fail(exc)
            return
        self._info = fut.result()
        self._sm.transition(SessionState.READY)
        if self._loader is not None:
            self._loader.session_changed(self._engine)
        self._emit(SessionStarted(self._info))
        self._set_transaction(TransactionState.NONE)  # a new connection starts in autocommit
        engine.invalidation().add_done_callback(
            lambda inv: self._dispatcher.post(lambda: self._on_invalidated(engine, inv))
        )
        self._failure = None
        self.skip_destructive_warnings = False
        if self._restoring is None:
            self._lost, self._lost_default = [], None  # a normal start: nothing to reopen
        if self._restoring is not None:
            self.refresh_catalog()
            self._restore_next()
            return
        pending, self._pending_attach = self._pending_attach, None
        if pending is not None:
            self.attach_database(pending)  # the result brings the catalog
        else:
            self.refresh_catalog()

    def _on_attached(self, engine: SessionEngine, fut: Future[AttachResult]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.BUSY:
            return  # the session was closed or invalidated meanwhile
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return  # the invalidation comes its own way and leads to ERROR_RECOVERABLE
        if exc is None:
            self._sm.transition(SessionState.READY)
            result = fut.result()
            self._catalog_generation += 1  # any earlier read is superseded
            self._catalog = result.catalog
            self._emit(CatalogChanged(result.catalog))
            self._emit(DatabaseAttached(result.database))
            self._bump_epoch()
            if self._restoring is not None:
                self._restoring[1].append(result.database.name)
                self._restore_next()
            return
        code, message = _describe(exc)
        _log.warning("The database was not attached [%s]", code.value)
        usable = self._end_failed_operation(exc)
        self._emit(AttachFailed(code, message))
        if usable:
            self.refresh_catalog()  # the catalog is read again from DuckDB; never assumed
        if self._restoring is not None:
            self._restoring[2].append((self._restoring_alias, message))
            self._restore_next()

    def _on_catalog(self, engine: SessionEngine, generation: int, fut: Future[CatalogSnapshot]) -> None:
        if engine is not self._engine or generation != self._catalog_generation:
            return  # session closed or read overtaken by a more recent one
        exc = fut.exception()
        if exc is None:
            self._catalog = fut.result()
            self._emit(CatalogChanged(self._catalog))
            return
        self._catalog = None
        if isinstance(exc, GeoDuckError):
            code, message = exc.code, exc.message
        else:
            code, message = ErrorCode.ENGINE_ERROR, f"{type(exc).__name__}: {exc}"
        _log.warning("The catalog could not be read [%s]", code.value)
        self._emit(CatalogUnavailable(code, message))

    def _on_detached(self, engine: SessionEngine, fut: Future[DetachResult]) -> None:
        if engine is not self._engine or self._sm.state is not SessionState.DETACHING:
            return  # the session was closed or invalidated meanwhile
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return  # the invalidation comes its own way and leads to ERROR_RECOVERABLE
        if exc is None:
            self._sm.transition(SessionState.READY)
            result = fut.result()
            self._catalog_generation += 1
            self._catalog = result.catalog
            self._emit(CatalogChanged(result.catalog))
            self._emit(DatabaseDetached(result.database))
            self._bump_epoch()
            return
        code, message = _describe(exc)
        _log.warning("The database was not detached [%s]", code.value)
        usable = self._end_failed_operation(exc)
        self._emit(DetachFailed(code, message))
        if usable:
            self.refresh_catalog()  # the database is still attached: confirmed with DuckDB, not assumed

    def _on_transaction_end(
        self, engine: SessionEngine, fut: Future[TransactionState], *, recovering: bool
    ) -> None:
        expected = SessionState.ERROR_RECOVERABLE if recovering else SessionState.BUSY
        if engine is not self._engine or self._sm.state is not expected:
            return  # the session was closed or invalidated meanwhile
        if recovering:
            self._recovering = False
        exc = fut.exception()
        if isinstance(exc, SessionInvalidatedError):
            return  # the invalidation comes its own way
        closing, self._close_choice = self._close_choice, None
        if exc is None:
            self._set_transaction(fut.result())
            if recovering:
                self._sm.resolve_transaction()
            self._sm.transition(SessionState.READY)
            self._bump_epoch()  # COMMIT or ROLLBACK change the visible data
            if closing is not None:
                self.close_session()  # COMMIT or ROLLBACK confirmed: the requested close is completed
            return
        code, message = _describe(exc)
        _log.warning("COMMIT/ROLLBACK rejected [%s]", code.value)
        if recovering:
            self._record_transaction(exc)  # still in ERROR_RECOVERABLE: the transaction was not resolved
        else:
            self._end_failed_operation(exc)
        self._emit(TransactionFailed(code, message))
        if closing is not None and self._transaction is not None and self._transaction.is_open:
            # Never closes after a failed COMMIT or ROLLBACK: it asks again with the real state.
            self._ask_close(
                self._transaction,
                commit_allowed=self._transaction is TransactionState.ACTIVE
                and self._sm.state is SessionState.READY,
            )
        elif closing is not None:
            self.close_session()

    def _end_failed_operation(self, exc: BaseException) -> bool:
        """Closes a failed operation (BUSY or DETACHING). It goes back to `READY` only if the connection and
        the transaction are still usable (ruling C13); with the transaction aborted it moves to
        `ERROR_RECOVERABLE` until a ROLLBACK. Returns True if the session was left `READY`."""
        self._record_transaction(exc)
        if self._transaction is TransactionState.ABORTED:
            self._sm.transition(SessionState.ERROR_RECOVERABLE, ErrorCause.TRANSACTION_ABORTED)
            return False
        self._sm.transition(SessionState.READY)
        return True

    def _record_transaction(self, exc: BaseException) -> None:
        state = exc.transaction if isinstance(exc, GeoDuckError) else None
        if state is not None:
            self._set_transaction(state)

    def _set_transaction(self, state: TransactionState | None) -> None:
        if state is not self._transaction:
            self._transaction = state
            self._emit(TransactionStateChanged(state))

    def _drop_catalog(self) -> None:
        """Without a session there is no catalog: it is discarded and reads in progress are voided."""
        self._catalog_generation += 1
        if self._catalog is not None:
            self._catalog = None
            self._emit(CatalogChanged(None))

    def _on_invalidated(self, engine: SessionEngine, fut: Future[SessionInvalidatedError | None]) -> None:
        """C13 §4 bis: the engine already rejected new work, failed what was pending and closed the
        connection."""
        if engine is not self._engine:
            return  # session already closed or replaced: a requested close is not an invalidation (INV-5)
        cause = fut.result()
        if cause is None:
            return
        self._engine = None
        self._info = None
        self._recovering = False
        self._close_choice = None
        self._close_generation += 1
        self._set_transaction(None)
        self._remember_lost(self._catalog)
        self._restoring = None
        self._drop_catalog()
        # only the code: DuckDB's message can carry values (security §4); it is shown in GeoDuck
        _log.error("Session invalidated [%s]", cause.code.value)
        if self._sm.state is SessionState.ERROR_RECOVERABLE:
            self._sm.mark_invalidated()  # e.g. while recovering an aborted transaction
        else:
            self._sm.transition(SessionState.ERROR_RECOVERABLE, ErrorCause.SESSION_INVALIDATED)
        self._failure = SessionInvalidated(cause.code, cause.message, cause.detail)
        self._emit(self._failure)

    def _remember_lost(self, catalog: CatalogSnapshot | None) -> None:
        """The file databases of the crashing session, with their mode, to open them again on restart."""
        if catalog is None:
            return
        self._lost = [
            AttachRequest(d.path, d.access, OpenAction.OPEN_EXISTING, alias=d.name)
            for d in catalog.databases
            if d.path
        ]
        self._lost_default = catalog.default

    @property
    def failure(self) -> SessionInvalidated | None:
        """The engine crash that stopped the session, until GeoDuck starts again."""
        return self._failure

    @property
    def lost_databases(self) -> list[str]:
        """The databases «Restart GeoDuck» will open again."""
        return [request.alias or request.path for request in self._lost]

    def restart_after_failure(self) -> None:
        """«Restart GeoDuck» after a crash: a new session and, one after another, the same file databases with
        the same mode; it ends with `SessionRestored`. What was only in memory does not come back."""
        queue, self._lost = list(self._lost), []
        self._restoring = (queue, [], [])
        try:
            self.start_memory_session()
        except Exception:
            self._restoring = None
            raise

    def _restore_next(self) -> None:
        if self._restoring is None:
            return
        queue, reopened, failed = self._restoring
        if self._sm.state is not SessionState.READY or self._engine is None:
            self._restoring = None  # the new session also crashed or was closed
            return
        if queue:
            request = queue.pop(0)
            self._restoring_alias = request.alias or request.path
            self.attach_database(request)
            return
        self._restoring = None
        default = self._lost_default
        self._lost_default = None
        self._emit(SessionRestored(tuple(reopened), tuple(failed)))
        if default is not None and default in reopened:
            with contextlib.suppress(SessionStateError):
                self.activate_database(default)

    def _on_closed(self) -> None:
        if self._sm.state is SessionState.CLOSING:
            self._sm.transition(SessionState.DISCONNECTED)

    def _fail(self, exc: BaseException) -> None:
        self._pending_attach = None
        if isinstance(exc, GeoDuckError):
            code, message = exc.code, exc.message
        else:
            code, message = ErrorCode.ENGINE_ERROR, f"{type(exc).__name__}: {exc}"
        _log.warning("Session failure [%s]", code.value)
        self._sm.transition(SessionState.ERROR_RECOVERABLE, ErrorCause.START_FAILED)
        self._emit(SessionFailed(code, message))

    def _emit(self, event: AppEvent) -> None:
        if isinstance(event, CatalogChanged) and self._loader is not None:
            catalog = event.catalog
            if catalog is None:
                self._loader.catalog_changed(None)
            else:
                self._loader.catalog_changed(
                    {d.name: d.path for d in catalog.databases},
                    {qualified_name((o.database, o.schema, o.name)).lower() for o in catalog.objects},
                )
        for listener in list(self._listeners):
            listener(event)


def _describe(exc: BaseException) -> tuple[ErrorCode, str]:
    if isinstance(exc, GeoDuckError):
        return exc.code, exc.message
    return ErrorCode.ENGINE_ERROR, f"{type(exc).__name__}: {exc}"
