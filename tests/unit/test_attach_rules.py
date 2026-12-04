# SPDX-License-Identifier: GPL-2.0-or-later
"""Attach request and classification of ATTACH errors (G1 step 3), without opening files.

The texts are those returned by DuckDB 1.5.0, 1.5.6 and 2.0.0 (verified).
"""

import pytest

from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
from geoduck.domain.errors import ErrorCode, InvalidArgumentError
from geoduck.engine.attach import classify_attach_error

RO, RW = AccessMode.READ_ONLY, AccessMode.READ_WRITE
OPEN, CREATE = OpenAction.OPEN_EXISTING, OpenAction.CREATE_NEW


class IOException(Exception):  # noqa: N818 (same names as DuckDB)
    pass


class BinderException(Exception):  # noqa: N818
    pass


class ResourceInUseException(Exception):  # noqa: N818
    pass


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (
            IOException(
                'IO Error: Could not set lock on file "/u/x.duckdb": Conflicting lock is held in '
                "/usr/bin/python3 (PID 748)"
            ),
            ErrorCode.DB_LOCKED,
        ),
        (
            IOException(
                'IO Error: Cannot open database "/u/no.duckdb" in read-only mode: database does not exist'
            ),
            ErrorCode.DB_NOT_FOUND,
        ),
        (
            IOException('IO Error: Cannot open file "/u/nodir/x.duckdb": No such file or directory'),
            ErrorCode.DB_NOT_FOUND,
        ),
        (
            BinderException('Binder Error: Failed to attach database: database with name "G" already exists'),
            ErrorCode.DB_ALIAS_CONFLICT,
        ),
        (
            BinderException(
                'Binder Error: Attached database name "temp" cannot be used because it is a reserved name'
            ),
            ErrorCode.DB_ALIAS_CONFLICT,
        ),
        (
            BinderException(
                'Binder Error: Unique file handle conflict: Cannot attach "g3" - the database file '
                '"/u/g.duckdb" is already attached by database "g"'
            ),
            ErrorCode.DB_ALIAS_CONFLICT,
        ),
        (
            ResourceInUseException('Resource In Use Error: Unique file handle conflict: Cannot attach "l1"'),
            ErrorCode.DB_ALIAS_CONFLICT,
        ),
        (
            IOException('IO Error: The file "/u/t.txt" exists, but it is not a valid DuckDB database file!'),
            ErrorCode.ENGINE_ERROR,
        ),
        (IOException('IO Error: Cannot open file "/u/x.duckdb": Permission denied'), ErrorCode.DB_READ_ONLY),
        (IOException("IO Error: something unexpected"), ErrorCode.ENGINE_ERROR),
    ],
)
def test_attach_errors_map_to_stable_codes(exc, code):
    error = classify_attach_error(exc)
    assert error.code is code
    assert "/u/" not in error.detail  # the detail goes to the log: no user paths
    assert error.message == str(exc)  # what the user sees: DuckDB's message as it is (#189)
    assert error.detail.startswith(type(exc).__name__)


@pytest.mark.parametrize(
    ("path", "alias"),
    [
        ("/data/Sales.duckdb", "Sales"),
        (r"C:\GIS\data of Año.duckdb", "data of Año"),
        ("/data/b.c.duckdb", "b.c"),
        ("/data/without_extension", "without_extension"),
        ("/data/.hidden", ".hidden"),
        ("relative/x.db", "x"),
    ],
)
def test_default_alias_is_the_file_name_without_extension(path, alias):
    assert AttachRequest(path, RO, OPEN).effective_alias == alias


def test_explicit_alias_is_kept_verbatim():
    assert AttachRequest("/d/x.duckdb", RO, OPEN, alias="My Base").effective_alias == "My Base"


@pytest.mark.parametrize(
    ("path", "access", "action", "alias"),
    [
        ("", RO, OPEN, None),
        ("   ", RW, OPEN, None),
        ("/d/x\x00.duckdb", RO, OPEN, None),
        ("/d/x.duckdb", RO, CREATE, None),  # «Create new» only in RW
        ("/d/x.duckdb", RW, OPEN, ""),
        ("/d/x.duckdb", RW, OPEN, "a\x00b"),
    ],
)
def test_invalid_requests_are_rejected_before_the_engine(path, access, action, alias):
    with pytest.raises(InvalidArgumentError):
        AttachRequest(path, access, action, alias)


def test_a_file_locked_on_windows_is_db_locked_in_any_language():
    # Windows 11 in Spanish (2026-11-29): the system part is translated, DuckDB's own line is not.
    message = (
        'IO Error: Cannot open file "C:\\\\data\\\\census.duckdb": El proceso no tiene acceso al archivo '
        "porque está siendo utilizado por otro proceso.\r\n\nFile is already open in \n"
        "C:\\\\OSGeo4W\\\\bin\\\\python3.exe (PID 16600)"
    )
    error = classify_attach_error(Exception(message))
    assert error.code is ErrorCode.DB_LOCKED
    assert "census" not in error.detail
