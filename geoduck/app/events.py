# SPDX-License-Identifier: GPL-2.0-or-later
"""Events the application layer publishes for the UI (always on the main thread)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from geoduck.domain.bridge_types import LoadPlan
from geoduck.domain.catalog import AttachedDatabase, CatalogSnapshot, ColumnInfo
from geoduck.domain.errors import ErrorCode
from geoduck.domain.export import ExportReport, ExportRequest
from geoduck.domain.importing import ImportedTable, ImportReport, SendRequest
from geoduck.domain.load import LoadReport, LoadRequest
from geoduck.domain.operations import EngineInfo
from geoduck.domain.session import SessionState
from geoduck.domain.sql import ScriptRun, StatementResult
from geoduck.domain.transaction import TransactionState


@dataclass(frozen=True)
class SessionStateChanged:
    previous: SessionState
    current: SessionState


@dataclass(frozen=True)
class SessionStarted:
    info: EngineInfo


@dataclass(frozen=True)
class SessionRestored:
    """«Restart GeoDuck» after a crash finished: the databases opened again and those that were not, with
    DuckDB's message for each."""

    reopened: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class SessionFailed:
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class SessionInvalidated:
    """The connection is no longer usable (C13 §4 bis). Emitted once per session."""

    code: ErrorCode
    message: str
    detail: str


@dataclass(frozen=True)
class CatalogChanged:
    """New catalog snapshot, or `None` when there is no session to read it from any more."""

    catalog: CatalogSnapshot | None


@dataclass(frozen=True)
class CatalogUnavailable:
    """The catalog could not be read. The previous snapshot is discarded: a doubtful one is never shown."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class ColumnsListed:
    """Columns of `source = (database, schema, object)` (GD-CAT-002), from the catalog shown now."""

    source: tuple[str, str, str]
    columns: tuple[ColumnInfo, ...]


@dataclass(frozen=True)
class ColumnsUnavailable:
    """The columns of `source` could not be read (e.g. the object no longer exists)."""

    source: tuple[str, str, str]
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class VocabularyChanged:
    """DuckDB's vocabulary (keywords and functions) of the catalog shown arrived."""


@dataclass(frozen=True)
class DatabaseAttached:
    database: AttachedDatabase


@dataclass(frozen=True)
class AttachFailed:
    """The database was not attached. The session is still usable with the catalog it had."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class DatabaseDetached:
    database: AttachedDatabase


@dataclass(frozen=True)
class DatabaseSaved:
    """An in-memory database was saved as a file and stays open with the same alias (#183)."""

    database: AttachedDatabase


@dataclass(frozen=True)
class SaveDatabaseFailed:
    """The database was not saved; it stays as it was."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class DetachFailed:
    """The database was not detached: it is still attached and the session is still usable."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class ActivationFailed:
    """The active database was not changed (#168): the previous one stays and the session is still usable."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class TransactionStateChanged:
    """Transaction state checked in DuckDB; `None` when there is no session any more."""

    state: TransactionState | None


@dataclass(frozen=True)
class TransactionFailed:
    """COMMIT or ROLLBACK rejected or failed."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class CloseConfirmationRequiredError:
    """There is an open transaction: the user chooses COMMIT, ROLLBACK or cancelling the close.

    `commit_allowed` is False if COMMIT is not valid (aborted transaction, or an operation in progress).
    """

    transaction: TransactionState
    commit_allowed: bool


@dataclass(frozen=True)
class StatementFinished:
    """A statement ended (OK, FAILED, CANCELLED or SKIPPED). `epoch` tells whether its preview is possibly
    stale (`SessionCoordinator.is_stale`)."""

    run_id: int
    result: StatementResult
    epoch: int


@dataclass(frozen=True)
class ScriptFinished:
    run: ScriptRun


@dataclass(frozen=True)
class ScriptRejected:
    """The script never ran (invalid request)."""

    code: ErrorCode
    message: str


@dataclass(frozen=True)
class ConfirmationNeeded:
    """Script `run_id` did not run: it deletes data or installs a non-official extension (security.md §2
    and §3). The interface asks and, if the user agrees, runs it again with `confirmed=True`."""

    run_id: int
    risks: tuple[Any, ...]


@dataclass(frozen=True)
class PreviewsInvalidated:
    """Something could change structure or data: every preview with an epoch before `epoch` is possibly
    stale (decision of 2026-11-01). It does not detect changes made outside the session."""

    epoch: int


@dataclass(frozen=True)
class LoadPrepared:
    """Load plan ready (geometries, declared CRS, notices) for the UI to confirm."""

    token: int
    plan: LoadPlan


@dataclass(frozen=True)
class LoadPrepareFailed:
    token: int
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class LoadStarted:
    load_id: int
    request: LoadRequest


@dataclass(frozen=True)
class LoadProgressed:
    load_id: int
    rows: int


@dataclass(frozen=True)
class LoadFinished:
    load_id: int
    report: LoadReport


@dataclass(frozen=True)
class LoadFailed:
    load_id: int
    code: ErrorCode
    message: str
    cancelled: bool


@dataclass(frozen=True)
class ExportStarted:
    """«Export ▾» in progress (G7 · E3): the session stays busy until `ExportFinished` or `ExportFailed`."""

    export_id: int
    request: ExportRequest


@dataclass(frozen=True)
class ExportFinished:
    export_id: int
    report: ExportReport


@dataclass(frozen=True)
class ExportFailed:
    export_id: int
    code: ErrorCode
    message: str
    cancelled: bool


@dataclass(frozen=True)
class SpatialChecked:
    """State of `spatial` in the session, asked by «Activate spatial…» (spatial-spec §10)."""

    installed: bool
    loaded: bool


@dataclass(frozen=True)
class SpatialActivated:
    """`spatial` loaded (#193): version and `geometry_always_xy`."""

    version: str
    always_xy: str | None


@dataclass(frozen=True)
class SpatialActivationFailed:
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class SpatialIndexChanged:
    """Spatial index created or removed (#154)."""

    source: tuple[str, str, str]
    column: str
    created: bool
    seconds: float


@dataclass(frozen=True)
class SpatialIndexFailed:
    """The spatial index was not created or removed (#154): DuckDB's message as it is."""

    source: tuple[str, str, str]
    created: bool
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class ObjectDropped:
    """A table or a view was deleted from the explorer."""

    source: tuple[str, str, str]
    view: bool


@dataclass(frozen=True)
class DropFailed:
    """The table or view was not deleted: DuckDB's message as it is."""

    source: tuple[str, str, str]
    view: bool
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class SendStarted:
    """«Send to DuckDB» in progress (G8): the session stays busy until `SendFinished` or `SendFailed`."""

    send_id: int
    request: SendRequest


@dataclass(frozen=True)
class SendProgressed:
    send_id: int
    #: Features read from QGIS (layers DuckDB copies through SQL do not count here).
    rows: int


@dataclass(frozen=True)
class SendFinished:
    send_id: int
    report: ImportReport


@dataclass(frozen=True)
class SendFailed:
    send_id: int
    code: ErrorCode
    message: str
    cancelled: bool


@dataclass(frozen=True)
class SendUndone:
    """«Undo»: the new tables of the send were deleted."""

    tables: tuple[ImportedTable, ...]


@dataclass(frozen=True)
class SendUndoFailed:
    code: ErrorCode
    message: str


AppEvent = (
    SessionStateChanged
    | SessionStarted
    | SessionFailed
    | SessionInvalidated
    | SessionRestored
    | CatalogChanged
    | CatalogUnavailable
    | ColumnsListed
    | ColumnsUnavailable
    | VocabularyChanged
    | DatabaseAttached
    | AttachFailed
    | DatabaseDetached
    | DatabaseSaved
    | SaveDatabaseFailed
    | SpatialIndexChanged
    | SpatialIndexFailed
    | ObjectDropped
    | DropFailed
    | DetachFailed
    | ActivationFailed
    | TransactionStateChanged
    | TransactionFailed
    | CloseConfirmationRequiredError
    | StatementFinished
    | ScriptFinished
    | ScriptRejected
    | ConfirmationNeeded
    | PreviewsInvalidated
    | LoadPrepared
    | LoadPrepareFailed
    | LoadStarted
    | LoadProgressed
    | LoadFinished
    | LoadFailed
    | ExportStarted
    | ExportFinished
    | ExportFailed
    | SpatialChecked
    | SpatialActivated
    | SpatialActivationFailed
    | SendStarted
    | SendProgressed
    | SendFinished
    | SendFailed
    | SendUndone
    | SendUndoFailed
)
