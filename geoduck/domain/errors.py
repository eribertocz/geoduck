# SPDX-License-Identifier: GPL-2.0-or-later
"""Typed GeoDuck errors.

The `DB_*`, `ACTIVE_RESULT`, `DEFAULT_CATALOG`, `TRANSACTION_ABORTED` and `DETACH_FAILED` codes come from
`spec/specs/session-spec.md` §5. The rest are operational codes of the implementation.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from geoduck.domain.transaction import TransactionState


class ErrorCode(str, Enum):
    """Stable, distinguishable codes that the UI translates into actionable messages."""

    # session-spec §5
    DB_NOT_FOUND = "DB_NOT_FOUND"
    DB_LOCKED = "DB_LOCKED"
    DB_ALIAS_CONFLICT = "DB_ALIAS_CONFLICT"
    DB_READ_ONLY = "DB_READ_ONLY"
    ACTIVE_RESULT = "ACTIVE_RESULT"
    DEFAULT_CATALOG = "DEFAULT_CATALOG"
    TRANSACTION_ABORTED = "TRANSACTION_ABORTED"
    DETACH_FAILED = "DETACH_FAILED"
    # Operational
    WRONG_THREAD = "WRONG_THREAD"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    SESSION_NOT_READY = "SESSION_NOT_READY"
    SESSION_CLOSED = "SESSION_CLOSED"
    #: session-spec §5 / C13 §4 bis: the connection is no longer usable.
    SESSION_INVALIDATED = "SESSION_INVALIDATED"
    CANCELLED = "CANCELLED"
    UNSUPPORTED_ENGINE = "UNSUPPORTED_ENGINE"
    ENGINE_ERROR = "ENGINE_ERROR"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    #: qgis-import-spec §5.4: the layer filter read by DuckDB does not give the rows QGIS shows.
    FILTER_MISMATCH = "FILTER_MISMATCH"
    #: #172 (performance-spec §4): a Copy to QGIS does not fit the memory budget.
    MEMORY_BUDGET = "MEMORY_BUDGET"
    #: security.md §2 and §3 (G11): the editor SQL deletes data or installs a non-official extension.
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"


class GeoDuckError(Exception):
    """Base error with a stable code. `detail` is technical and never contains user data."""

    code: ErrorCode = ErrorCode.ENGINE_ERROR

    def __init__(self, message: str, *, code: ErrorCode | None = None, detail: str = "") -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.message = message
        self.detail = detail
        #: Transaction state checked by the worker after the failure (ADR-0007 item 6); `None` if it was
        #: not checked.
        self.transaction: TransactionState | None = None

    def __str__(self) -> str:
        return f"[{self.code.value}] {self.message}"


class ActiveResultError(GeoDuckError):
    """The connection was used while a reader of its own Arrow result is still open (ADR-0006)."""

    code = ErrorCode.ACTIVE_RESULT


class WrongThreadError(GeoDuckError):
    """The connection was used outside its owner thread (ADR-0006)."""

    code = ErrorCode.WRONG_THREAD


class SessionStateError(GeoDuckError):
    """Session state transition not allowed."""

    code = ErrorCode.INVALID_TRANSITION


class ConfirmationRequiredError(GeoDuckError):
    """The script was not run: the user must be asked first (security.md §2 and §3). `risks` says why."""

    code = ErrorCode.NEEDS_CONFIRMATION

    def __init__(self, risks: tuple[Any, ...]) -> None:
        super().__init__("confirmation required")
        self.risks = risks


class SessionClosedError(GeoDuckError):
    """The session is closed or closing and accepts no new operations."""

    code = ErrorCode.SESSION_CLOSED


class InvalidArgumentError(GeoDuckError):
    """The request is invalid before reaching the engine."""

    code = ErrorCode.INVALID_ARGUMENT


class AttachError(GeoDuckError):
    """A database could not be attached. The code gives the cause (`DB_NOT_FOUND`, `DB_LOCKED`, …)."""


class TransactionError(GeoDuckError):
    """COMMIT or ROLLBACK rejected. `TRANSACTION_ABORTED` if the transaction is aborted."""

    code = ErrorCode.TRANSACTION_ABORTED


class DetachError(GeoDuckError):
    """The database was not detached: it is still attached (session-spec §2, `DETACH_FAILED` by default)."""

    code = ErrorCode.DETACH_FAILED


class SessionInvalidatedError(SessionClosedError):
    """The connection is no longer usable and the session was invalidated (C13 §4 bis, ADR-0007 §3).

    It is a `SessionClosedError`: no later operation reaches DuckDB. The connection is not reused; getting
    out of the failure takes a new session.
    """

    code = ErrorCode.SESSION_INVALIDATED

    def fresh(self) -> SessionInvalidatedError:
        """Copy without traceback, to hand the same cause to several operations."""
        return SessionInvalidatedError(self.message, detail=self.detail)


class OperationCancelledError(GeoDuckError):
    """The operation was cancelled; its result must never be treated as complete."""

    code = ErrorCode.CANCELLED


class MemoryBudgetError(GeoDuckError):
    """A Copy to QGIS does not fit the free memory (#172): it stopped before filling it. `estimate` and
    `available` in bytes, for the notice with «Load as Connected» or «Export»."""

    code = ErrorCode.MEMORY_BUDGET

    def __init__(self, message: str, *, estimate: int, available: int) -> None:
        super().__init__(message)
        self.estimate = estimate
        self.available = available


class UnsupportedEngineError(GeoDuckError):
    """The available DuckDB version is outside the supported range."""

    code = ErrorCode.UNSUPPORTED_ENGINE


class EngineError(GeoDuckError):
    """Error returned by DuckDB when running an operation."""

    code = ErrorCode.ENGINE_ERROR
