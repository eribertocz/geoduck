# SPDX-License-Identifier: GPL-2.0-or-later
"""«Export ▾» with the whole query, always with DuckDB's engine (G7 · E3, GD-NB-007; G9:
qgis-import-spec §10; `geoduck.domain.export`).

- CSV, JSON and Parquet: `COPY (<query>) TO … (FORMAT …)`, included in DuckDB.
- Arrow/Feather: DuckDB's Arrow reader written by PyArrow, in batches.
- GeoPackage, FlatGeobuf, Shapefile, GeoJSON, KML, Geodatabase and Excel: `COPY … (FORMAT gdal, DRIVER …)`
  of the `spatial` extension. If it is not loaded, only with the user's permission (`allow_spatial`,
  spatial-spec §10). With a CRS in the geometry, DuckDB 2.0 requires setting `geometry_always_xy`: if the
  user did not set it, GeoDuck sets it to `true` (east-north order, DuckDB's) **only during the export**
  and leaves it as it was; if the user set it, it is not touched.

Everything is written first to a temporary folder next to the target and, if it finishes well, moved to
the chosen place (a Shapefile is several files; a Geodatabase, a folder): if it is cancelled or fails,
nothing is left half-written and what already existed is not touched until the end (the file dialog asks
for confirmation).
"""

from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from geoduck.domain.bridge_types import is_geometry_type
from geoduck.domain.completion import blank_code
from geoduck.domain.errors import InvalidArgumentError
from geoduck.domain.export import (
    GEOMETRY_TYPES,
    ExportFormat,
    ExportReport,
    ExportRequest,
    copy_options,
    gdal_select,
)
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import load_sql, quote_identifier, quote_string_literal
from geoduck.engine.bridge_read import describe_query
from geoduck.engine.spatial import activate_spatial, spatial_state

if TYPE_CHECKING:
    from geoduck.engine.worker import CancelToken, ConnectionHandle

#: Rows per batch when writing Arrow.
ARROW_BATCH = 100_000
#: Files that come with a Shapefile.
SHP_PARTS = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx")


def temporary_path(target: Path) -> Path:
    """Hidden temporary file next to the target (same disk, so the rename is atomic)."""
    return target.with_name(f".{target.name}.geoduck-{uuid.uuid4().hex[:8]}.tmp")


def _replace_into(written: Path, target: Path) -> None:
    """Moves what was written in the temporary folder to its target (file, folder or the Shapefile parts)."""
    if written.is_dir():  # Geodatabase
        if target.exists():
            shutil.rmtree(target)
        os.replace(written, target)
        return
    if target.suffix.lower() == ".shp":
        for part in SHP_PARTS:
            source = written.with_suffix(part)
            old = target.with_suffix(part)
            if source.exists():
                os.replace(source, old)
            elif old.exists():  # an old part that no longer belongs (e.g. another .prj)
                old.unlink()
        return
    os.replace(written, target)


def _geometry_type(handle: ConnectionHandle, body: str, column: str) -> str:
    """The single geometry type (GDAL requires it in a Geodatabase)."""
    rows = handle.execute(
        f"SELECT DISTINCT upper(ST_GeometryType({quote_identifier(column)})::VARCHAR) "  # nosec B608
        f"FROM (\n{body}\n) AS geoduck_q WHERE {quote_identifier(column)} IS NOT NULL LIMIT 3",
        max_rows=3,
    ).rows
    kinds = sorted({str(r[0]) for r in rows})
    if len(kinds) > 1:
        raise InvalidArgumentError(
            tr("The geometry mixes types ({0}): this format accepts only one").format(", ".join(kinds))
        )
    return GEOMETRY_TYPES.get(kinds[0], "GEOMETRY") if kinds else "GEOMETRY"


_ORDER_BY = re.compile(r"\border\s+by\b", re.IGNORECASE)


def has_order_by(sql: str) -> bool:
    """The query asks for an order: `ORDER BY` outside comments and strings, at any level."""
    return bool(_ORDER_BY.search(blank_code(sql)[0]))


def _insertion_order(handle: ConnectionHandle) -> bool:
    rows = handle.execute(
        "SELECT value FROM duckdb_settings() WHERE name = 'preserve_insertion_order'", max_rows=1
    ).rows
    return not rows or str(rows[0][0]).lower() == "true"


def _axis_setting(handle: ConnectionHandle) -> str | None:
    rows = handle.execute(
        "SELECT value FROM duckdb_settings() WHERE name = 'geometry_always_xy'", max_rows=1
    ).rows
    return None if not rows or rows[0][0] is None else str(rows[0][0])


def _write_arrow(handle: ConnectionHandle, token: CancelToken, body: str, path: Path) -> int:
    import pyarrow as pa  # noqa: PLC0415 - only when exporting Arrow

    rows = 0
    with (
        handle.arrow_batches(body, batch_size=ARROW_BATCH) as reader,
        pa.OSFile(str(path), "wb") as sink,
        pa.ipc.new_file(sink, reader.schema) as writer,
    ):
        for batch in reader:
            token.raise_if_cancelled()
            writer.write_batch(batch)
            rows += batch.num_rows
    return rows


def export_query(handle: ConnectionHandle, token: CancelToken, request: ExportRequest) -> ExportReport:
    body = load_sql(request.sql)  # without the final `;` or comments of the cell statement
    fmt = request.format
    if fmt.needs_spatial:
        state = spatial_state(handle)
        if not state.loaded:
            if not request.allow_spatial:
                raise InvalidArgumentError(
                    tr("{0} is written with the «spatial» extension, which is not loaded").format(fmt.label)
                )
            activate_spatial(handle, install=not state.installed)  # the user accepted it (spatial-spec §10)
    columns = describe_query(handle, body)
    options, warnings = copy_options(columns, fmt)
    target = Path(request.path)
    # Without the target name: GDAL mistakes a «….xlsx.…» folder for the file (Excel is not saved)
    folder = target.with_name(f".geoduck-export-{uuid.uuid4().hex[:8]}")
    folder.mkdir()
    written = folder / target.name
    restore_axis = False
    # Cancel at once (performance-spec §3; measured: 4 ms–3.3 s with order, 14–77 ms without): keeping
    # insertion order makes DuckDB's threads wait for each other when cancelling. Without `ORDER BY`, SQL
    # guarantees no order, so it is turned off **only during the export** and left as it was; with
    # `ORDER BY`, DuckDB respects it anyway. If the user turned it off, it stays off.
    restore_order = fmt is not ExportFormat.ARROW and not has_order_by(body) and _insertion_order(handle)
    if restore_order:
        handle.execute("SET preserve_insertion_order = false", max_rows=1)
    try:
        token.raise_if_cancelled()
        if fmt is ExportFormat.ARROW:
            rows = _write_arrow(handle, token, body, written)
        else:
            select = body
            if fmt.needs_spatial:
                select = gdal_select(body, columns, fmt)
                geometries = [name for name, kind in columns if is_geometry_type(kind)]
                if fmt is ExportFormat.GDB and geometries:
                    kind = _geometry_type(handle, body, geometries[0])
                    options += f", GEOMETRY_TYPE {quote_string_literal(kind)}"
                with_crs = any("(" in kind for name, kind in columns if is_geometry_type(kind))
                if with_crs and _axis_setting(handle) is None:
                    handle.execute("SET geometry_always_xy = true", max_rows=1)
                    restore_axis = True
            with handle.sync_writes():
                out = handle.execute(
                    f"COPY (\n{select}\n) TO {quote_string_literal(str(written))} ({options})",
                    max_rows=1,
                    token=token,
                )
            count = out.rows[0][0] if out.rows and out.rows[0] else None  # COPY returns the rows written
            rows = int(str(count)) if count is not None else 0
        token.raise_if_cancelled()
        _replace_into(written, target)
    finally:
        if restore_order:
            handle.execute("SET preserve_insertion_order = true", max_rows=1)
        if restore_axis:
            handle.execute("RESET geometry_always_xy", max_rows=1)  # as it was: not set
        shutil.rmtree(folder, ignore_errors=True)
    return ExportReport(str(target), fmt, rows, warnings)


def copy_text(handle: ConnectionHandle, token: CancelToken, sql: str, delimiter: str, headers: bool) -> str:
    """Copy to the clipboard: the text of the whole query, separated by `delimiter` (TSV or CSV). DuckDB
    writes it (`COPY … TO` a temporary file), not Python: fast, with little memory and cancellable; the query
    order is respected."""
    import tempfile  # noqa: PLC0415

    body = load_sql(sql)
    folder = Path(tempfile.mkdtemp(prefix="geoduck-copy-"))
    written = folder / "copy.csv"
    options = (
        f"FORMAT csv, HEADER {'true' if headers else 'false'}, DELIMITER {quote_string_literal(delimiter)}"
    )
    try:
        token.raise_if_cancelled()
        with handle.sync_writes():
            handle.execute(
                f"COPY (\n{body}\n) TO {quote_string_literal(str(written))} ({options})",
                max_rows=1,
                token=token,
            )
        token.raise_if_cancelled()
        text = written.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return text.removesuffix("\n").removesuffix("\r")
