# SPDX-License-Identifier: GPL-2.0-or-later
"""«Open existing» and «Create new»: attach a DuckDB file to the session (G1 step 3, GD-SES-002).

Everything happens in a single operation of the serial worker (ADR-0006), so nothing gets in between the
checks, the `ATTACH` and reading the resulting catalog.

Facts verified with DuckDB 1.5.0, 1.5.6 and 2.0.0 that set this design:

- A read-write `ATTACH` of a path that does not exist **creates the file without notice** (F-18). That is
  why «Open existing» checks first that the file exists, and afterwards that it is the same one: device,
  inode, size and modification time. The inode alone is not enough, because Linux reuses that of a deleted
  file at once. If it was replaced or deleted in between, the database is detached and the operation
  fails. Attaching an existing file, RO or RW, does not change that data.
- An empty file is not a valid database, so the name cannot be reserved by creating the file beforehand.
- `ATTACH ?` with a parameter does not work in 1.5 (F-06): path and alias go as quoted literals.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

import duckdb

from geoduck.domain.catalog import (
    MEMORY_PATH,
    RESERVED_CATALOG_NAMES,
    AccessMode,
    AttachRequest,
    AttachResult,
    CatalogSnapshot,
    OpenAction,
    catalog_key,
)
from geoduck.domain.errors import AttachError, EngineError, ErrorCode, InvalidArgumentError
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.engine.catalog import read_catalog

if TYPE_CHECKING:
    from geoduck.engine.worker import ConnectionHandle

_log = logging.getLogger("geoduck.engine")

#: Stable code of each DuckDB `ATTACH` error, in order (lowercase text). The message shown is
#: always DuckDB's, as it is (#189).
_RULES: tuple[tuple[str, ErrorCode], ...] = (
    ("current transaction is aborted", ErrorCode.TRANSACTION_ABORTED),
    ("conflicting lock is held", ErrorCode.DB_LOCKED),
    ("could not set lock", ErrorCode.DB_LOCKED),
    # Windows: the system part of the message is in the user's language; DuckDB's own line is not.
    ("file is already open in", ErrorCode.DB_LOCKED),
    ("unique file handle conflict", ErrorCode.DB_ALIAS_CONFLICT),
    ("already exists", ErrorCode.DB_ALIAS_CONFLICT),
    ("reserved name", ErrorCode.DB_ALIAS_CONFLICT),
    ("database does not exist", ErrorCode.DB_NOT_FOUND),
    ("no such file or directory", ErrorCode.DB_NOT_FOUND),
    ("permission denied", ErrorCode.DB_READ_ONLY),
    ("read-only file system", ErrorCode.DB_READ_ONLY),
)


def classify_attach_error(exc: BaseException) -> AttachError:
    """The stable session-spec §5 code for a DuckDB error, with its message as it is.

    `detail` only carries the exception class and the rule applied, never the path or user data.
    """
    message = str(exc).strip() or type(exc).__name__
    text = message.lower()
    for needle, code in _RULES:
        if needle in text:
            return AttachError(message, code=code, detail=f"{type(exc).__name__}: {needle}")
    return AttachError(message, code=ErrorCode.ENGINE_ERROR, detail=type(exc).__name__)


def attach_database(handle: ConnectionHandle, request: AttachRequest, root: str) -> AttachResult:
    alias = request.effective_alias
    before = read_catalog(handle, root)
    replace = request.replace_empty_memory and _empty_memory(before, alias)
    if not replace:
        _check_alias(before, alias)
    if request.action is OpenAction.IN_MEMORY:  # #168: no file, nothing to check on disk
        path, identity = MEMORY_PATH, None
    else:
        path = os.path.abspath(request.path)
        identity = _check_path(path, request.action)
    held = dropped = False
    if replace:
        held = _drop_empty_memory(handle, alias)  # the alias is left free for the file
        dropped = True
    sql = f"ATTACH {quote_string_literal(path)} AS {quote_identifier(alias)}"
    if request.access is AccessMode.READ_ONLY:
        sql += " (READ_ONLY)"
    try:
        _execute_attach(handle, sql)
    except duckdb.FatalException:
        raise  # not an ATTACH failure: the worker invalidates the session (C13 §4 bis)
    except duckdb.Error as exc:
        if dropped:
            _restore_memory(handle, alias, held=held)
        raise classify_attach_error(exc) from exc
    if held:
        handle.execute(f"USE {quote_identifier(alias)}")
        _detach_quietly(handle, _HOLD)
    if identity is not None and _identity(path) != identity:
        _detach_quietly(handle, alias)
        raise AttachError(
            tr("The file changed or disappeared while it was being opened; it was not used."),
            code=ErrorCode.DB_NOT_FOUND,
            detail="file_replaced_during_attach",
        )
    catalog = read_catalog(handle, root)
    database = catalog.get(alias)
    if database is None or database.access is not request.access:
        _detach_quietly(handle, alias)
        raise EngineError(tr("The attached database does not match the request; it was detached"))
    return AttachResult(database, catalog)


def _check_alias(catalog: CatalogSnapshot, alias: str) -> None:
    if catalog_key(alias) in RESERVED_CATALOG_NAMES:
        raise AttachError(
            tr("The alias «{0}» is reserved.").format(alias),
            code=ErrorCode.DB_ALIAS_CONFLICT,
            detail="reserved",
        )
    existing = catalog.get(alias)
    if existing is not None:
        raise AttachError(
            tr("There is already a database called «{0}» in the session.").format(existing.name),
            code=ErrorCode.DB_ALIAS_CONFLICT,
            detail="alias_in_catalog",
        )


def _check_path(path: str, action: OpenAction) -> tuple[int, int, int, int] | None:
    """Checks the path before the `ATTACH`. Returns the file identity for «Open existing»."""
    if action is OpenAction.OPEN_EXISTING:
        if not os.path.isfile(path):
            raise AttachError(
                tr("The file does not exist."), code=ErrorCode.DB_NOT_FOUND, detail="missing_file"
            )
        return _identity(path)
    if os.path.lexists(path):
        raise InvalidArgumentError(
            tr("A file with that name already exists; «Create new» never overwrites it.")
        )
    if os.path.lexists(path + ".wal"):
        raise InvalidArgumentError(
            tr(
                "There is a .wal file with that name; it would be applied to the "
                "new database. Choose another name."
            )
        )
    if not os.path.isdir(os.path.dirname(path)):
        raise AttachError(
            tr("The folder does not exist."), code=ErrorCode.DB_NOT_FOUND, detail="missing_directory"
        )
    return None


def _identity(path: str) -> tuple[int, int, int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _execute_attach(handle: ConnectionHandle, sql: str) -> None:
    handle.execute(sql)


def _detach_quietly(handle: ConnectionHandle, alias: str) -> None:
    try:
        handle.execute(f"DETACH {quote_identifier(alias)}")
    except duckdb.FatalException:
        raise  # a fatal error is never silenced: it invalidates the session
    except duckdb.Error:
        _log.warning("A rejected database could not be detached", exc_info=True)


#: Provisional alias while a database is copied to its new file.
_SAVING = "__geoduck_saving"
#: Empty database that holds the session while the active database is replaced.
_HOLD = "__geoduck_hold"


def save_database_as(handle: ConnectionHandle, alias: str, path: str, root: str) -> AttachResult:
    """«Save as file» (#183): copies the whole `alias` database (tables, views and sequences) to a new file
    and replaces it with that file under the same alias. If something fails before the replacement, the
    original database stays the same and the half-written file is deleted."""
    path = os.path.abspath(path)
    if os.path.exists(path) or os.path.exists(path + ".wal"):
        raise InvalidArgumentError(tr("That file already exists: choose a new name."))
    target = quote_identifier(_SAVING)
    try:
        # v1.5.0: the first format that stores GEOMETRY with its CRS (DuckDB 1.5 creates v1.0 by default)
        _execute_attach(handle, f"ATTACH {quote_string_literal(path)} AS {target} (STORAGE_VERSION 'v1.5.0')")
    except duckdb.FatalException:
        raise
    except duckdb.Error as exc:
        raise classify_attach_error(exc) from exc
    try:
        handle.execute(f"COPY FROM DATABASE {quote_identifier(alias)} TO {target}")
        handle.execute(f"DETACH {target}")
    except BaseException:
        _detach_quietly(handle, _SAVING)
        for leftover in (path, path + ".wal"):
            if os.path.exists(leftover):
                os.remove(leftover)
        raise
    name = quote_identifier(alias)
    active = handle.execute("SELECT current_database()", max_rows=1).rows[0][0] == alias
    hold = quote_identifier(_HOLD)
    if active:  # the active database cannot be closed: another one replaces it meanwhile
        handle.execute(f"ATTACH ':memory:' AS {hold}")
        handle.execute(f"USE {hold}")
    handle.execute(f"DETACH {name}")
    _execute_attach(handle, f"ATTACH {quote_string_literal(path)} AS {name}")
    if active:
        handle.execute(f"USE {name}")
        handle.execute(f"DETACH {hold}")
    catalog = read_catalog(handle, root)
    database = catalog.get(alias)
    if database is None:
        raise EngineError(tr("The saved database could not be opened again."))
    return AttachResult(database, catalog)


def _empty_memory(catalog: CatalogSnapshot, alias: str) -> bool:
    database = catalog.get(alias)
    if database is None or not database.in_memory:
        return False
    return not any(o.database.lower() == alias.lower() for o in catalog.objects)


def _drop_empty_memory(handle: ConnectionHandle, alias: str) -> bool:
    """Closes the empty in-memory database `alias`; if it is the active one, another holds the session
    meanwhile. Returns True if the provisional database was left active."""
    active = handle.execute("SELECT current_database()", max_rows=1).rows[0][0] == alias
    if active:
        handle.execute(f"ATTACH ':memory:' AS {quote_identifier(_HOLD)}")
        handle.execute(f"USE {quote_identifier(_HOLD)}")
    handle.execute(f"DETACH {quote_identifier(alias)}")
    return active


def _restore_memory(handle: ConnectionHandle, alias: str, *, held: bool) -> None:
    handle.execute(f"ATTACH ':memory:' AS {quote_identifier(alias)}")
    if held:
        handle.execute(f"USE {quote_identifier(alias)}")
        _detach_quietly(handle, _HOLD)
