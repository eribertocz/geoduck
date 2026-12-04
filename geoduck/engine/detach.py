# SPDX-License-Identifier: GPL-2.0-or-later
"""DetachDatabase: effective `DETACH` and lock release (G1 steps 4 and 5, GD-SES-004, AT-SES-004).

Everything happens in a single operation of the serial worker (ADR-0006): no Arrow reader can still be
open when the `DETACH` arrives, and no other statement gets in between the checks, the `DETACH` and the
final verification.

Facts verified with DuckDB 1.5.0, 1.5.6 and 2.0.0:

- DuckDB does not detach the default database (F-25). Since #168 the default is GeoDuck's **active
  database** and it is not closed (nor the last one): another must be activated first. Any other database
  is closed, also the one from the start (`memory`).
- In 1.5.x, a `DETACH` with an Arrow reader open on that database is accepted and the reader delivers
  0 rows without an error (F-26). The open-reader guard of `ConnectionHandle` (`ACTIVE_RESULT`) prevents
  it.
- `DETACH` checkpoints: after it, the `.wal` is gone and another process can open the file and sees the
  committed data (F-27).
- With an open transaction with changes, 1.5.0 detaches anyway and 1.5.6/2.0 reject it and leave the
  transaction aborted (F-28, F-29). Mandatory rule (ruling of 2026-11-01): **with any open transaction,
  active or aborted, the `DETACH` is blocked in all versions**, before sending it to DuckDB.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import duckdb

from geoduck.domain.catalog import DetachResult, catalog_key
from geoduck.domain.errors import DetachError, ErrorCode
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier
from geoduck.domain.transaction import TransactionState
from geoduck.engine.catalog import read_catalog
from geoduck.engine.transactions import is_aborted_error, probe_transaction

if TYPE_CHECKING:
    from geoduck.engine.worker import ConnectionHandle

_log = logging.getLogger("geoduck.engine")


def detach_database(handle: ConnectionHandle, alias: str, root: str) -> DetachResult:
    transaction = probe_transaction(handle)
    if transaction.is_open:
        raise DetachError(
            tr("There is an open transaction: commit (COMMIT) or roll back (ROLLBACK) before detaching.")
            if transaction is TransactionState.ACTIVE
            else tr("The transaction is aborted: roll it back (ROLLBACK) before detaching."),
            detail=f"open_transaction: {transaction.value}",
        )
    catalog = read_catalog(handle, root)
    target = catalog.get(alias)
    if target is None:
        raise DetachError(tr("There is no attached database «{0}».").format(alias), detail="not_attached")
    # #168: any database is closed, also the one from the start, except the active one and the
    # last one. The active one is never changed silently so it can be closed.
    if catalog_key(target.name) == catalog_key(catalog.default):
        raise DetachError(
            tr("«{0}» is the active database: make another database active first.").format(target.name),
            code=ErrorCode.DEFAULT_CATALOG,
            detail="active_catalog",
        )
    if len(catalog.databases) == 1:
        raise DetachError(
            tr("«{0}» is the only database of the session.").format(target.name),
            code=ErrorCode.DEFAULT_CATALOG,
            detail="last_catalog",
        )
    try:
        _execute_detach(handle, f"DETACH {quote_identifier(target.name)}")
    except duckdb.FatalException:
        raise  # invalidates the session (C13 §4 bis); not classified
    except duckdb.Error as exc:
        raise _classify(exc) from exc
    # if the start database was closed, the reference moves to the active one (still attached)
    after = read_catalog(handle, catalog.default if catalog.is_root(target.name) else root)
    if after.get(target.name) is not None:
        raise DetachError(tr("The database is still open after closing it."), detail="still_attached")
    return DetachResult(target, after)


def _classify(exc: duckdb.Error) -> DetachError:
    """The stable code for a DuckDB error when closing a database, with its message as it is (#189)."""
    message = str(exc).strip() or type(exc).__name__
    text = message.lower()
    if is_aborted_error(exc):
        return DetachError(message, code=ErrorCode.TRANSACTION_ABORTED, detail=type(exc).__name__)
    if "outstanding work" in text:
        return DetachError(message, detail=f"{type(exc).__name__}: outstanding work")
    if "open result" in text:
        return DetachError(message, code=ErrorCode.ACTIVE_RESULT, detail=type(exc).__name__)
    return DetachError(message, detail=type(exc).__name__)


def _execute(handle: ConnectionHandle, sql: str) -> None:
    handle.execute(sql)


def _execute_detach(handle: ConnectionHandle, sql: str) -> None:
    handle.execute(sql)
