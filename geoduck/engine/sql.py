# SPDX-License-Identifier: GPL-2.0-or-later
"""Running user SQL scripts (G2; GD-SQL-001, 002, 004, 005; sql-editor-spec §2–§4).

A single operation of the serial worker runs the whole script, in order, and stops at the first error or
cancellation. Verified facts:

- It is split with `extract_statements`; a syntax error in any statement prevents running anything
  (F-34, F-38).
- The text of each statement is a stretch of the script with different bounds in 1.5 and 2.0, and
  `PRAGMA` is rewritten in 1.5 (F-35, F-36): the ranges are computed by searching in order and assigning
  the gaps.
- The text of each statement runs, not the `Statement` object, because that way DuckDB gives the line of
  the error (F-39).
- After **each** statement the transaction state is checked (decision of 2026-11-01).
- The preview uses `fetchmany(limit + 1)`: never `fetchall()` (GD-SQL-005).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any, TypeVar

import duckdb

from geoduck.domain.bridge_types import is_geometry_type
from geoduck.domain.errors import (
    ConfirmationRequiredError,
    ErrorCode,
    GeoDuckError,
    InvalidArgumentError,
    OperationCancelledError,
    SessionStateError,
)
from geoduck.domain.i18n import tr
from geoduck.domain.operations import StatementOutcome
from geoduck.domain.sql import (
    PREVIEW_LIMITS,
    OutputKind,
    Preview,
    RunScope,
    ScriptRun,
    SqlStatement,
    StatementResult,
    StatementStatus,
    error_offset_in,
    statement_at,
)
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.engine.compat import is_interrupt_error
from geoduck.engine.transactions import is_aborted_error, probe_transaction

if TYPE_CHECKING:
    from geoduck.engine.worker import CancelToken, ConnectionHandle

#: Receives each result as soon as it finishes (on the worker thread).
StatementListener = Callable[[StatementResult], None]

_DML = frozenset({"INSERT", "UPDATE", "DELETE"})
_log = logging.getLogger("geoduck.engine")
T = TypeVar("T")


def split_script(handle: ConnectionHandle, text: str, base: int = 0) -> tuple[SqlStatement, ...]:
    """Splits `text` with DuckDB's parser. `base` is the position of `text` within the editor."""
    parsed = handle.extract_statements(text)
    found: list[tuple[int, int] | None] = []
    cursor = 0
    for st in parsed:
        at = text.find(st.query, cursor)
        if at < 0:
            found.append(None)
        else:
            found.append((at, at + len(st.query)))
            cursor = at + len(st.query)
    statements = []
    for i, st in enumerate(parsed):
        span = found[i]
        if span is None:  # F-36: the gap between the previous statement and the next
            previous = found[i - 1] if i > 0 else None
            start = previous[1] if previous is not None else 0
            nxt = next((f for f in found[i + 1 :] if f is not None), None)
            span = (start, nxt[0] if nxt else len(text))
        statements.append(SqlStatement(i, _type_name(st.type), str(st.query), base + span[0], base + span[1]))
    return tuple(statements)


def _check_before(
    statements: tuple[SqlStatement, ...],
    guard: Callable[[SqlStatement], str | None] | None,
    ask: Callable[[SqlStatement], Any] | None,
) -> None:
    """Before running anything: either the whole script, or nothing. `guard` vetoes (unsaved layers); `ask`
    asks to confirm what deletes data or installs a non-official extension (security.md §2 and §3)."""
    if guard is not None:
        for st in statements:
            reason = guard(st)
            if reason:
                raise SessionStateError(reason)
    if ask is not None:
        risks = tuple(risk for risk in (ask(st) for st in statements) if risk is not None)
        if risks:
            raise ConfirmationRequiredError(risks)


def run_script(
    handle: ConnectionHandle,
    token: CancelToken,
    *,
    run_id: int,
    text: str,
    scope: RunScope,
    cursor: int = 0,
    base: int = 0,
    preview_limit: int,
    on_statement: StatementListener | None = None,
    guard: Callable[[SqlStatement], str | None] | None = None,
    ask: Callable[[SqlStatement], Any] | None = None,
    database: str | None = None,
) -> ScriptRun:
    """Runs `text` according to `scope`. For `CURRENT`, `text` is the whole editor and `cursor` the position;
    for `SELECTION`, `text` is the selection and `base` its position in the editor."""
    if preview_limit not in PREVIEW_LIMITS:
        raise InvalidArgumentError(tr("Preview limit not allowed: {0}").format(preview_limit))
    try:
        statements = split_script(handle, text, base)
    except duckdb.ParserException as exc:
        offset = error_offset_in(text, str(exc))
        return ScriptRun(
            run_id,
            scope,
            (),
            parse_error=_first_line(exc),
            parse_error_offset=None if offset is None else base + offset,
            parse_error_detail=str(exc).strip(),
        )
    if scope is RunScope.CURRENT:
        chosen = statement_at(statements, cursor)
        statements = (chosen,) if chosen is not None else ()
    _check_before(statements, guard, ask)
    if database is not None:
        use_database(handle, database)  # G7: the cell's database, in this same operation
    results: list[StatementResult] = []
    stopped = False
    for st in statements:
        if stopped or token.cancelled:
            result = StatementResult(st, StatementStatus.SKIPPED)
        else:
            result = _execute_one(handle, st, preview_limit, token)
            stopped = result.status is not StatementStatus.OK
            if result.preview is not None:
                result = replace(result, database=_current_database(handle))
        results.append(result)
        if on_statement is not None:
            on_statement(result)
    return ScriptRun(run_id, scope, tuple(results), current_database=_current_database(handle))


def use_database(handle: ConnectionHandle, database: str) -> None:
    """`USE` of a cell's database (sql-editor-spec §7 «G7 · Notebook»). If it is no longer attached, nothing
    of the cell runs."""
    attached = handle.execute(
        "SELECT database_name FROM duckdb_databases() WHERE NOT internal AND database_name = "  # nosec B608
        + quote_string_literal(database)
    ).rows
    if not attached:
        raise InvalidArgumentError(
            tr("The database «{0}» of the cell is no longer attached: choose another one").format(database)
        )
    handle.execute("USE " + quote_identifier(database))


def run_in_database(handle: ConnectionHandle, database: str | None, fn: Callable[[], T]) -> T:
    """`fn()` with `database` in use, and then the database in use goes back to the earlier one (G7: load a
    cell result in the database where it ran). With `database` None or already in use, just `fn()`."""
    if database is None:
        return fn()
    previous = _current_database(handle)
    if previous == database:
        return fn()
    use_database(handle, database)
    try:
        return fn()
    finally:
        if previous is not None:
            try:
                handle.execute("USE " + quote_identifier(previous))
            except (duckdb.Error, GeoDuckError):  # e.g. it was detached inside `fn`: the cell's stays
                _log.warning("Could not go back to the database in use «%s»", previous)


def _current_database(handle: ConnectionHandle) -> str | None:
    try:
        rows = handle.execute("SELECT current_database()").rows
    except (duckdb.Error, GeoDuckError):  # e.g. aborted transaction or invalidated session: unknown
        return None
    return str(rows[0][0]) if rows else None


def _execute_one(
    handle: ConnectionHandle, st: SqlStatement, limit: int, token: CancelToken | None = None
) -> StatementResult:
    started = time.perf_counter()
    try:
        if st.type == "COPY":
            with handle.sync_writes():
                out = handle.execute(st.text, max_rows=limit, token=token)
        else:
            out = handle.execute(st.text, max_rows=limit, token=token)
    except OperationCancelledError:  # cancelled right before starting
        return StatementResult(st, StatementStatus.SKIPPED)
    except duckdb.FatalException:
        raise  # invalidates the session in the worker (C13 §4 bis)
    except duckdb.Error as exc:
        cancelled = is_interrupt_error(exc)
        offset = error_offset_in(st.text, str(exc))
        return StatementResult(
            st,
            StatementStatus.CANCELLED if cancelled else StatementStatus.FAILED,
            duration_ms=_ms(started),
            message=tr("Execution cancelled") if cancelled else _first_line(exc),
            error_code=ErrorCode.CANCELLED
            if cancelled
            else ErrorCode.TRANSACTION_ABORTED
            if is_aborted_error(exc)
            else ErrorCode.ENGINE_ERROR,
            error_offset=None if offset is None else st.start + offset,
            error_kind="" if cancelled else type(exc).__name__,
            error_detail="" if cancelled else str(exc).strip(),
            transaction=probe_transaction(handle),
        )
    duration = _ms(started)
    transaction = probe_transaction(handle)
    output, message, preview = _describe(st, out, limit)
    if preview is not None and any(is_geometry_type(t) for t in preview.types):
        axis = axis_order_setting(handle)  # AX-2: shown, never changed
        if axis is not None:
            message = (
                tr("{0} · geometry_always_xy: {1}").format(message, axis)
                if message
                else f"geometry_always_xy: {axis}"
            )
    return StatementResult(
        st, StatementStatus.OK, output, duration, message, preview, transaction=transaction
    )


def _describe(st: SqlStatement, out: StatementOutcome, limit: int) -> tuple[OutputKind, str, Preview | None]:
    columns, types, rows = out.columns, out.types, out.rows
    if not columns:
        return OutputKind.STATUS, "OK", None
    if not st.is_read and columns == ("Count",) and types == ("BIGINT",):
        # DDL/DML without rows of their own: DuckDB returns the number of affected rows.
        count = rows[0][0] if rows else None
        return OutputKind.STATUS, ("OK" if count is None else tr("{0} rows affected").format(count)), None
    if not st.is_read and columns == ("Success",) and types == ("BOOLEAN",):
        # SET, ATTACH, DETACH, BEGIN, COMMIT, configuration PRAGMA: «Success» column without rows.
        return OutputKind.STATUS, "OK", None
    preview = Preview(columns, types, rows, out.truncated, limit)
    if st.is_plan:
        return OutputKind.PLAN, "", preview
    if st.type in _DML:
        return OutputKind.MUTATION_ROWS, tr("Write result: not repeated when loading"), preview
    return OutputKind.TABULAR, "", preview


def axis_order_setting(handle: ConnectionHandle) -> str | None:
    """Effective value of `geometry_always_xy` (`spatial` extension; F-14): «true», «false» or «not set».
    None if `spatial` is not loaded (the setting does not exist). Read from `duckdb_settings()`:
    `current_setting` fails while it is not set."""
    try:
        rows = handle.execute(
            "SELECT value FROM duckdb_settings() WHERE name = 'geometry_always_xy'", max_rows=1
        ).rows
    except duckdb.Error:
        return None
    if not rows:
        return None
    value = rows[0][0]
    return tr("not set") if value is None or str(value) == "" else str(value).lower()


def _type_name(value: Any) -> str:
    name = getattr(value, "name", None) or str(value)
    return str(name).rsplit(".", 1)[-1].replace("_STATEMENT", "")


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)
