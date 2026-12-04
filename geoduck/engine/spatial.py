# SPDX-License-Identifier: GPL-2.0-or-later
"""The `spatial` extension in the session (spatial-spec §10, ADR-0011, #193).

GeoDuck is for spatial analysis: the session loads it at start (and installs it if missing, from the
signed official repository). If that was not possible (no internet), «Retry» tries again with
`activate_spatial`.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb

from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.engine.sql import axis_order_setting

if TYPE_CHECKING:
    from geoduck.engine.worker import CancelToken, ConnectionHandle


@dataclass(frozen=True)
class SpatialState:
    installed: bool
    loaded: bool
    version: str = ""
    #: `geometry_always_xy` with `spatial` loaded («true», «false», «not set»); GeoDuck does not change it.
    always_xy: str | None = None


def spatial_state(handle: ConnectionHandle) -> SpatialState:
    rows = handle.execute(
        "SELECT installed, loaded, coalesce(extension_version, '') FROM duckdb_extensions() "
        "WHERE extension_name = 'spatial'",
        max_rows=1,
    ).rows
    if not rows:
        return SpatialState(False, False)
    installed, loaded, version = bool(rows[0][0]), bool(rows[0][1]), str(rows[0][2])
    return SpatialState(installed, loaded, version, axis_order_setting(handle) if loaded else None)


def install_spatial_from(handle: ConnectionHandle, path: str) -> SpatialState:
    """«Install from a file…» (#193): a network without internet access. The file must be the one for this
    DuckDB version and this system; otherwise DuckDB says so."""
    handle.execute(f"INSTALL {quote_string_literal(path)}", max_rows=1)
    return activate_spatial(handle, install=False)


def activate_spatial(handle: ConnectionHandle, *, install: bool) -> SpatialState:
    """`INSTALL spatial` (only if `install`, from the signed official repository) and `LOAD spatial`."""
    if install:
        handle.execute("INSTALL spatial", max_rows=1)
    handle.execute("LOAD spatial", max_rows=1)
    with contextlib.suppress(duckdb.Error):  # lon, lat (#193); the setting exists since spatial 2.0
        handle.execute("SET geometry_always_xy = true", max_rows=1)
    return spatial_state(handle)


def create_spatial_index(
    handle: ConnectionHandle, token: CancelToken, source: tuple[str, str, str], column: str
) -> None:
    """«Create spatial index» (#154): `CREATE INDEX … USING RTREE (column)`. It can be cancelled."""
    table = source[2]
    name = quote_identifier(f"{table}_{column}_rtree"[:120])
    target = ".".join(quote_identifier(part) for part in source)
    handle.execute(f"CREATE INDEX {name} ON {target} USING RTREE ({quote_identifier(column)})", token=token)


def drop_spatial_index(handle: ConnectionHandle, database: str, schema: str, name: str) -> None:
    """«Remove spatial index» (#154)."""
    handle.execute(f"DROP INDEX {'.'.join(quote_identifier(p) for p in (database, schema, name))}")
