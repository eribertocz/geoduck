# SPDX-License-Identifier: GPL-2.0-or-later
"""Delete a table or a view from the explorer (workspace-pro-spec §3).

Before confirming, `drop_facts` gives what the dialog shows: rows (only for a table; a view would have to be
run) and columns. `drop_object` runs the `DROP TABLE` or `DROP VIEW` and reads the new catalog in the same
operation; if DuckDB cannot (another view depends on it, read-only database), its error goes up as it is.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from geoduck.domain.catalog import CatalogSnapshot, DropFacts
from geoduck.domain.sql_text import qualified_name, quote_string_literal
from geoduck.engine.catalog import read_catalog

if TYPE_CHECKING:
    from geoduck.engine.worker import ConnectionHandle


def drop_facts(handle: ConnectionHandle, source: tuple[str, str, str], view: bool) -> DropFacts:
    db, schema, name = (quote_string_literal(part) for part in source)
    columns = handle.execute(
        "SELECT count(*) FROM duckdb_columns() "  # nosec B608
        f"WHERE database_name = {db} AND schema_name = {schema} AND table_name = {name}",
        max_rows=1,
    ).rows
    rows: int | None = None
    if not view:
        counted = handle.execute(f"SELECT count(*) FROM {qualified_name(source)}", max_rows=1).rows  # nosec B608
        rows = int(str(counted[0][0]))
    return DropFacts(rows=rows, columns=int(str(columns[0][0])) if columns else 0)


def drop_object(
    handle: ConnectionHandle, root: str, source: tuple[str, str, str], view: bool
) -> CatalogSnapshot:
    handle.execute(f"DROP {'VIEW' if view else 'TABLE'} {qualified_name(source)}", max_rows=1)
    return read_catalog(handle, root)
