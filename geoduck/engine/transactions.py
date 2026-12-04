# SPDX-License-Identifier: GPL-2.0-or-later
"""Transaction tracking, COMMIT and ROLLBACK (G1 step 6, GD-SES-005; ADR-0007 items 5 and 6).

Facts verified with DuckDB 1.5.0, 1.5.6 and 2.0.0:

- No function says whether a transaction is open, and a `BEGIN` inside another one **aborts the user's
  transaction** (F-30). It cannot be used to check.
- `txid_current()` returns the same value in two consecutive statements only inside an explicit
  transaction; in autocommit each statement has its own (F-31). Two consecutive reads, in the same serial
  operation, tell the state without changing it. With the transaction aborted, the read fails with
  «Current transaction is aborted».
- `COMMIT` of an aborted transaction answers OK and rolls it back without notice (F-07). GeoDuck never
  sends it: it checks first.
- An interruption inside a transaction leaves it aborted in all versions (F-32); a catalog error aborts
  it in 2.0 but not in 1.5.x (F-33).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import duckdb

from geoduck.domain.errors import EngineError, ErrorCode, TransactionError
from geoduck.domain.i18n import tr
from geoduck.domain.transaction import TransactionState

if TYPE_CHECKING:
    from geoduck.engine.worker import ConnectionHandle

_TXID_SQL = "SELECT txid_current()"


def is_aborted_error(exc: BaseException) -> bool:
    return "current transaction is aborted" in str(exc).lower()


def probe_transaction(handle: ConnectionHandle) -> TransactionState:
    """Real transaction state, without changing it. Errors other than «aborted» propagate."""
    try:
        first = handle.execute(_TXID_SQL).rows
        second = handle.execute(_TXID_SQL).rows
    except duckdb.Error as exc:
        if is_aborted_error(exc):
            return TransactionState.ABORTED
        raise
    return TransactionState.ACTIVE if first == second else TransactionState.NONE


def commit(handle: ConnectionHandle) -> TransactionState:
    state = probe_transaction(handle)
    if state is TransactionState.ABORTED:
        raise TransactionError(
            tr(
                "The transaction is aborted: COMMIT would roll it back without "
                "warning. It can only be rolled back (ROLLBACK)."
            ),
            detail="commit_aborted",
        )
    if state is TransactionState.NONE:
        raise TransactionError(
            tr("There is no open transaction."), code=ErrorCode.INVALID_ARGUMENT, detail="no_transaction"
        )
    _execute(handle, "COMMIT")
    return _expect_none(handle, "COMMIT")


def rollback(handle: ConnectionHandle) -> TransactionState:
    if probe_transaction(handle) is TransactionState.NONE:
        raise TransactionError(
            tr("There is no open transaction."), code=ErrorCode.INVALID_ARGUMENT, detail="no_transaction"
        )
    _execute(handle, "ROLLBACK")
    return _expect_none(handle, "ROLLBACK")


def _expect_none(handle: ConnectionHandle, statement: str) -> TransactionState:
    state = probe_transaction(handle)
    if state is not TransactionState.NONE:
        raise EngineError(tr("After {0} the transaction is still {1}").format(statement, state.value))
    return state


def _execute(handle: ConnectionHandle, sql: str) -> None:
    handle.execute(sql)


def roll_back_own(handle: ConnectionHandle, attempts: int = 3) -> None:
    """Rolls back the transaction GeoDuck opened (a send, saving a layer) even if «Cancel» lands on it.
    `cancel()` marks the token and then interrupts DuckDB: if the interruption lands on the ROLLBACK, it
    makes it fail and the transaction was left open and aborted (#118, #157). It repeats until none is
    left; if one still is, the worker detects it when checking the connection afterwards. Only for its own
    transactions: never called if the user had one open."""
    for _ in range(attempts):
        with contextlib.suppress(Exception):
            handle.execute("ROLLBACK")
        with contextlib.suppress(Exception):
            if not probe_transaction(handle).is_open:
                return
