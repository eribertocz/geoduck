# SPDX-License-Identifier: GPL-2.0-or-later
"""Session state machine (spec/specs/session-spec.md §5; C13).

`TRANSITIONS` is the normative table of `session-spec` §5 (an architecture test compares it with the
specification). In addition, entering and leaving `ERROR_RECOVERABLE` depends on the cause of the failure:

- `READY → ERROR_RECOVERABLE` only through invalidation of the session;
- `ERROR_RECOVERABLE → READY` only if the connection and the transaction are still usable, that is, if the
  cause was the failure of an operation (never after an invalidation or after a failed start).
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from geoduck.domain.errors import SessionStateError
from geoduck.domain.i18n import tr


class SessionState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    READY = "READY"
    BUSY = "BUSY"
    DETACHING = "DETACHING"
    CLOSING = "CLOSING"
    ERROR_RECOVERABLE = "ERROR_RECOVERABLE"


class ErrorCause(str, Enum):
    """Why the session is in `ERROR_RECOVERABLE`."""

    #: An operation failed; the connection responds and its transaction state is usable.
    OPERATION_FAILED = "OPERATION_FAILED"
    #: The start failed; there is no connection.
    START_FAILED = "START_FAILED"
    #: The connection is no longer usable (`SESSION_INVALIDATED`); it is not reused.
    SESSION_INVALIDATED = "SESSION_INVALIDATED"
    #: The connection responds, but the transaction was aborted (`TRANSACTION_ABORTED`). It only goes back to
    #: `READY` after a `ROLLBACK` (ADR-0007 item 6).
    TRANSACTION_ABORTED = "TRANSACTION_ABORTED"


_S = SessionState

#: Allowed transitions. Any other one is a programming error.
TRANSITIONS: dict[SessionState, frozenset[SessionState]] = {
    _S.DISCONNECTED: frozenset({_S.CONNECTING}),
    _S.CONNECTING: frozenset({_S.READY, _S.ERROR_RECOVERABLE, _S.CLOSING}),
    _S.READY: frozenset({_S.BUSY, _S.DETACHING, _S.CLOSING, _S.ERROR_RECOVERABLE}),
    _S.BUSY: frozenset({_S.READY, _S.CLOSING, _S.ERROR_RECOVERABLE}),
    _S.DETACHING: frozenset({_S.READY, _S.ERROR_RECOVERABLE, _S.CLOSING}),
    _S.CLOSING: frozenset({_S.DISCONNECTED}),
    _S.ERROR_RECOVERABLE: frozenset({_S.CONNECTING, _S.READY, _S.CLOSING, _S.DISCONNECTED}),
}

Listener = Callable[[SessionState, SessionState], None]


class SessionStateMachine:
    """Observable session state. Not thread-safe: it lives on the main thread (app layer)."""

    def __init__(self, initial: SessionState = SessionState.DISCONNECTED) -> None:
        if initial is SessionState.ERROR_RECOVERABLE:
            raise SessionStateError(tr("ERROR_RECOVERABLE requires a cause; use transition()"))
        self._state: SessionState = initial
        self._cause: ErrorCause | None = None
        self._listeners: list[Listener] = []

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def error_cause(self) -> ErrorCause | None:
        """Cause of the failure while the state is `ERROR_RECOVERABLE`; `None` otherwise."""
        return self._cause

    def can(self, target: SessionState, cause: ErrorCause | None = None) -> bool:
        return self._reject_reason(target, cause) is None

    def transition(self, target: SessionState, cause: ErrorCause | None = None) -> None:
        reason = self._reject_reason(target, cause)
        if reason is not None:
            raise SessionStateError(
                tr("Transition not allowed: {0} → {1} ({2})").format(self._state.value, target.value, reason)
            )
        previous, self._state = self._state, target
        self._cause = cause if target is SessionState.ERROR_RECOVERABLE else None
        for listener in list(self._listeners):
            listener(previous, target)

    def resolve_transaction(self) -> None:
        """After a confirmed `ROLLBACK`, the transaction stops blocking: the remaining cause is the failure of
        an operation with a usable connection and transaction, and going back to `READY` is allowed."""
        if (
            self._state is not SessionState.ERROR_RECOVERABLE
            or self._cause is not ErrorCause.TRANSACTION_ABORTED
        ):
            raise SessionStateError(tr("There is no aborted transaction to resolve"))
        self._cause = ErrorCause.OPERATION_FAILED

    def mark_invalidated(self) -> None:
        """The connection was invalidated while already in `ERROR_RECOVERABLE` (e.g. while recovering an
        aborted transaction). The session-spec §5 table has no `ERROR_RECOVERABLE → ERROR_RECOVERABLE`: the
        state does not change, only the cause, and `READY` becomes forbidden."""
        if self._state is not SessionState.ERROR_RECOVERABLE:
            raise SessionStateError(tr("Invalidation is only marked in ERROR_RECOVERABLE"))
        self._cause = ErrorCause.SESSION_INVALIDATED

    def _reject_reason(self, target: SessionState, cause: ErrorCause | None) -> str | None:
        if target not in TRANSITIONS[self._state]:
            return tr("not in the session-spec §5 table")
        if target is SessionState.ERROR_RECOVERABLE:
            return self._entry_rejection(cause)
        if cause is not None:
            return tr("the cause only goes with ERROR_RECOVERABLE")
        if (
            self._state is SessionState.ERROR_RECOVERABLE
            and target is SessionState.READY
            and self._cause is not ErrorCause.OPERATION_FAILED
        ):
            return tr("the connection is not usable; a new session is required")
        return None

    def _entry_rejection(self, cause: ErrorCause | None) -> str | None:
        if cause is None:
            return tr("the cause of the failure is missing")
        if self._state is SessionState.READY and cause is not ErrorCause.SESSION_INVALIDATED:
            return tr("from READY only through invalidation")
        return None

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe
