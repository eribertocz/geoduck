# SPDX-License-Identifier: GPL-2.0-or-later
"""Ports the application layer needs. `engine` and `ui` implement them."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import Future
from typing import Any, Protocol

from geoduck.domain.catalog import (
    AttachRequest,
    AttachResult,
    CatalogSnapshot,
    ColumnInfo,
    DetachResult,
    DropFacts,
)
from geoduck.domain.completion import Vocabulary
from geoduck.domain.errors import SessionInvalidatedError
from geoduck.domain.export import ExportRequest
from geoduck.domain.importing import ImportedTable, ImportReport, ImportTarget, SendCandidate, SendRequest
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest
from geoduck.domain.operations import EngineInfo
from geoduck.domain.sql import RunScope, ScriptRun, SqlStatement, StatementResult
from geoduck.domain.transaction import TransactionState


class ScriptHandle(Protocol):
    """Run of a script in progress."""

    @property
    def future(self) -> Future[ScriptRun]: ...


class OperationHandle(Protocol):
    """Engine operation in progress: id to cancel it and its result."""

    @property
    def op_id(self) -> int: ...

    @property
    def future(self) -> Future[Any]: ...


class SessionEngine(Protocol):
    """Engine of a session. Real implementation: `geoduck.engine.worker.SessionWorker`."""

    def start(self) -> Future[EngineInfo]: ...

    def close(self) -> Future[None]: ...

    def cancel_current(self) -> bool: ...

    def read_catalog(self) -> Future[CatalogSnapshot]:
        """Catalog snapshot read from DuckDB (never partial). Fails if the session accepts no work."""
        ...

    def list_columns(self, database: str, schema: str, name: str) -> Future[tuple[ColumnInfo, ...]]:
        """Columns of a table or view (session-spec `ListColumns`): metadata only, in order."""
        ...

    def vocabulary(self) -> Future[Vocabulary]:
        """DuckDB keywords and functions in the session (they change after `LOAD` of an extension)."""
        ...

    def attach(self, request: AttachRequest) -> Future[AttachResult]:
        """«Open existing» or «Create new». Returns the database and the resulting catalog."""
        ...

    def detach(self, alias: str) -> Future[DetachResult]:
        """Real DetachDatabase. Returns the detached database and the resulting catalog."""
        ...

    def save_database_as(self, alias: str, path: str) -> Future[AttachResult]:
        """Copies the database `alias` to a new file and replaces it with that file, under the same alias
        (#183)."""
        ...

    def activate(self, name: str) -> Future[CatalogSnapshot]:
        """«Use as active database» (#168): `USE name` and the resulting catalog."""
        ...

    def spatial_index(
        self, source: tuple[str, str, str], column: str, existing: str | None
    ) -> OperationHandle:
        """Creates (`existing` None) or removes the spatial index of a column (#154) and reads the catalog;
        the operation is cancelled by its id."""
        ...

    def drop_facts(self, source: tuple[str, str, str], view: bool) -> Future[DropFacts]:
        """Rows (of a table) and columns, to confirm «Delete table/view»."""
        ...

    def drop_object(self, source: tuple[str, str, str], view: bool) -> OperationHandle:
        """`DROP TABLE` or `DROP VIEW` and the new catalog, in a single operation."""
        ...

    def transaction_state(self) -> Future[TransactionState]:
        """Real transaction state, checked in DuckDB without changing it."""
        ...

    def commit(self) -> Future[TransactionState]:
        """COMMIT of an open, usable transaction; rejects an aborted one (never sends it)."""
        ...

    def rollback(self) -> Future[TransactionState]:
        """ROLLBACK of an open or aborted transaction."""
        ...

    def run_script(
        self,
        *,
        run_id: int,
        text: str,
        scope: RunScope,
        cursor: int = 0,
        base: int = 0,
        preview_limit: int = 200,
        on_statement: Callable[[StatementResult], None] | None = None,
        guard: Callable[[SqlStatement], str | None] | None = None,
        ask: Callable[[SqlStatement], Any] | None = None,
        database: str | None = None,
    ) -> ScriptHandle:
        """Runs user SQL in a serial operation; `on_statement` arrives on the engine thread. `guard` (engine
        thread) can veto the whole script before running anything: it returns the reason. `ask` (engine
        thread) gives the notice a statement calls for: if any calls for one, nothing runs and the script
        ends with `ConfirmationRequiredError`. `database`: the cell's database; `USE` of it runs in the same
        operation, before the SQL (G7)."""
        ...

    def load_query(
        self,
        sql: str,
        *,
        geometry: str | None = None,
        formats: Mapping[str, Any] | None = None,
        batch_size: int = ...,
        on_plan: Callable[[Any], None],
        on_batch: Callable[[Any], None],
        database: str | None = None,
    ) -> OperationHandle:
        """Normalized batched read of a repeatable query to load it into QGIS (ADR-0012).

        `on_plan` and `on_batch` arrive on the engine thread; the consumer applies the backpressure.
        """
        ...

    def cancel(self, op_id: int) -> bool: ...

    def progress(self) -> float | None:
        """Progress of the running operation (0–100) according to DuckDB, or None."""
        ...

    def submit(self, fn: Any, *, priority: bool = ..., database: str | None = None) -> OperationHandle:
        """Queues an engine operation (here: saving the result of an expensive query, #170)."""
        ...

    def query(
        self, sql: str, *, max_rows: int = ..., priority: bool = ..., database: str | None = None
    ) -> OperationHandle:
        """Short read-only query GeoDuck builds (a page of the table tab, its total, its structure): columns,
        types and at most `max_rows` rows (`StatementOutcome`)."""
        ...

    def spatial_state(self) -> Future[Any]:
        """State of the `spatial` extension in the session (`SpatialState`)."""
        ...

    def scan_files(self, paths: list[str]) -> OperationHandle:
        """Files → DuckDB, step 1: the layers of each file (`list[FileLayer]`), without reading them whole. It
        can be cancelled (#171)."""
        ...

    def activate_spatial(self, *, install: bool) -> Future[Any]:
        """`INSTALL` (if `install`) and `LOAD spatial` (spatial-spec §10)."""
        ...

    def install_spatial_from(self, path: str) -> Future[Any]:
        """`INSTALL '<file>'` and `LOAD spatial`: without internet access (#193)."""
        ...

    def export_query(self, request: ExportRequest) -> OperationHandle:
        """«Export ▾» (G7 · E3): `COPY` of the whole query to CSV or Parquet (`ExportReport`)."""
        ...

    def copy_text(
        self, sql: str, delimiter: str, headers: bool, database: str | None = None
    ) -> OperationHandle:
        """Copy to the clipboard: the text (TSV or CSV) of the whole query, written by DuckDB."""
        ...

    def import_target(self, database: str, schema: str) -> Future[ImportTarget]:
        """Target of «Send to DuckDB» (G8): whether it stores the CRS and which tables and views exist."""
        ...

    def drop_imported(self, tables: list[ImportedTable]) -> Future[None]:
        """«Undo» a send: `DROP` of the new tables it created."""
        ...

    def prepare_load(
        self,
        sql: str,
        geometry: str | None = None,
        formats: Mapping[str, Any] | None = None,
        *,
        database: str | None = None,
    ) -> Future[Any]:
        """`LoadPlan` of the query without reading data (qgis-bridge-spec §2). `database`: database where the
        result ran (G7)."""
        ...

    def invalidation(self) -> Future[SessionInvalidatedError | None]:
        """Resolves once, when the engine ends: the cause if it was invalidated, `None` otherwise."""
        ...


EngineFactory = Callable[[], SessionEngine]


class LoadTask(Protocol):
    """Load into QGIS in progress."""

    def cancel(self) -> None: ...


class LayerLoader(Protocol):
    """Takes results to QGIS in one of the modes of ADR-0012. Implementation: `qgis_bridge`.

    `on_progress` and `on_done` are called on the main thread.
    """

    def availability(self) -> dict[LoadMode, str | None]:
        """Mode → reason why it is not available (None = available)."""
        ...

    def unsaved_layers(self, database: str | None = None) -> list[str]:
        """Connected layers with unsaved changes (of `database`, or of any database if None). They block the
        DETACH of their database and closing the session (qgis-bridge-spec §5.5)."""
        ...

    def unsaved_by_database(self) -> dict[str, list[str]]:
        """Database (lowercase) → Connected layers with unsaved changes; "" if the database is unknown."""
        ...

    def layers_reading(self, database: str) -> list[str]:
        """Project Connected layers that read from `database` (their database or the one where their query
        ran). They block closing that database (#168)."""
        ...

    def in_memory(self) -> dict[str, list[str]]:
        """Connected layers that read an in-memory database, by database (#183)."""
        ...

    def unavailable(self) -> dict[str, list[str]]:
        """Unavailable Connected layers, by the database they read (#183)."""
        ...

    def database_saved(self, alias: str, path: str) -> None:
        """The in-memory database `alias` is now the file `path`: its Connected layers remember it."""
        ...

    def catalog_changed(self, bases: dict[str, str | None] | None, objects: set[str] | None = None) -> None:
        """Databases open in the active session (alias → path, None for in-memory) and their tables and views:
        Connected layers become available or unavailable (#183)."""
        ...

    def object_dropped(self, source: tuple[str, str, str]) -> None:
        """The table or view `source` was deleted: its Connected layers become unavailable."""
        ...

    def layers_reading_object(self, source: tuple[str, str, str]) -> list[str]:
        """Connected layers that read the table or view `source`."""
        ...

    def unsaved_layers_of(self, source: tuple[str, str, str]) -> list[str]:
        """Connected layers of the table `source` with unsaved changes."""
        ...

    def session_changed(self, engine: SessionEngine | None) -> None:
        """There is a new session (or none): Connected layers of attached databases use it."""
        ...

    def start(
        self,
        engine: SessionEngine,
        request: LoadRequest,
        *,
        on_progress: Callable[[int], None],
        on_done: Callable[[LoadReport | BaseException], None],
    ) -> LoadTask: ...


class LayerSender(Protocol):
    """«Send to DuckDB» (G8, qgis-import-spec): reads QGIS layers. Implementation: `qgis_bridge.importer`.

    `on_progress` and `on_done` are called on the main thread.
    """

    def describe(self, layer_ids: list[str] | None) -> list[SendCandidate]:
        """The layers for the dialog (all of the project if `layer_ids` is None), without reading features."""
        ...

    def start(
        self,
        engine: SessionEngine,
        request: SendRequest,
        *,
        on_progress: Callable[[int], None],
        on_done: Callable[[ImportReport | BaseException], None],
    ) -> LoadTask: ...


class Dispatcher(Protocol):
    """Runs a function on the main thread (the UI and QGIS thread).

    Engine completions arrive from the worker thread; the application layer always forwards them through
    here before touching its state or notifying the UI.
    """

    def post(self, fn: Callable[[], None]) -> None: ...
