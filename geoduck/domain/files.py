# SPDX-License-Identifier: GPL-2.0-or-later
"""Files → DuckDB: formats, picker filters and the SQL that reads them, always with DuckDB's engine
 (qgis-import-spec §10). No Qt or DuckDB.

- Parquet, CSV and JSON: readers included in DuckDB (`read_parquet`, `read_csv`, `read_json`).
- Arrow/Feather: PyArrow (`pyarrow.dataset`) registered in DuckDB, which reads it as a stream.
- GeoPackage, Shapefile, FlatGeobuf, GeoJSON, KML/KMZ, Geodatabase, OSM and Excel: `ST_Read` from the
  `spatial` extension, with consent (spatial-spec §10).
- No other format: it is opened in QGIS first and added as a layer.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass
from enum import Enum

from geoduck.domain.i18n import decimal, tr
from geoduck.domain.importing import (
    PATH_FILE,
    ImportGeometry,
    ImportJob,
    ImportMode,
    SendCandidate,
)
from geoduck.domain.sql_text import quote_identifier, quote_string_literal

#: View with which the engine registers an Arrow file (PyArrow) during the import.
ARROW_VIEW = "__geoduck_file"


class Reader(str, Enum):
    PARQUET = "parquet"
    CSV = "csv"
    JSON = "json"
    ARROW = "arrow"
    GDAL = "gdal"


@dataclass(frozen=True)
class FileFormat:
    key: str
    #: Name for the user (untranslated: it is translated when shown).
    label: str
    #: Lowercase extensions, with the dot (`.osm.pbf` included).
    suffixes: tuple[str, ...]
    reader: Reader
    #: ⚡ in the picker: columnar or read as a stream, the fastest for a lot of data.
    fast: bool = False

    @property
    def needs_spatial(self) -> bool:
        return self.reader is Reader.GDAL

    @property
    def patterns(self) -> str:
        return " ".join("*" + s for s in self.suffixes)


#: In the picker order (approved mockup, 2026-11-07).
FORMATS: tuple[FileFormat, ...] = (
    FileFormat("parquet", "Parquet / GeoParquet", (".parquet",), Reader.PARQUET, fast=True),
    FileFormat("arrow", "Arrow / Feather", (".arrow", ".feather", ".ipc"), Reader.ARROW, fast=True),
    FileFormat("fgb", "FlatGeobuf", (".fgb",), Reader.GDAL, fast=True),
    FileFormat("csv", "CSV / TSV", (".csv", ".tsv"), Reader.CSV, fast=True),
    FileFormat("json", "JSON / NDJSON", (".json", ".ndjson", ".jsonl"), Reader.JSON),
    FileFormat("gpkg", "GeoPackage", (".gpkg",), Reader.GDAL),
    FileFormat("shp", "Shapefile", (".shp", ".zip"), Reader.GDAL),
    FileFormat("geojson", "GeoJSON", (".geojson", ".geojsonl", ".geojsons"), Reader.GDAL),
    FileFormat("kml", "KML / KMZ", (".kml", ".kmz"), Reader.GDAL),
    FileFormat("gdb", "ArcGIS Geodatabase", (".gdb",), Reader.GDAL),
    FileFormat("osm", "OpenStreetMap", (".osm.pbf",), Reader.GDAL),
    FileFormat("xlsx", "Excel", (".xlsx",), Reader.GDAL),
)
#: Any other file: not accepted. Only modern formats,
#: fast or widely used; another one (e.g. SpatiaLite) is opened in QGIS first and added as a QGIS layer.
OTHER = FileFormat("other", "Unsupported format", (), Reader.GDAL)


def label_text(label: str) -> str:
    """The name of a format for the user: proper names are not translated."""
    names = {
        "ArcGIS Geodatabase": tr("ArcGIS Geodatabase"),
        "JSON (one object per line)": tr("JSON (one object per line)"),
        "Unsupported format": tr("Unsupported format"),
    }
    return names.get(label, label)


def _gdb_folder(path: str) -> str | None:
    """A Geodatabase is a `.gdb` folder: a file inside it also works (the picker does not choose folders)."""
    clean = path.rstrip("/\\")
    if clean.lower().endswith(".gdb"):
        return clean
    parent = os.path.dirname(clean)
    return parent if parent.lower().endswith(".gdb") else None


def format_for(path: str) -> FileFormat:
    """The format of a file by its extension; `OTHER` if it is not one of the list."""
    if _gdb_folder(path) is not None:
        return next(f for f in FORMATS if f.key == "gdb")
    lower = path.lower()
    for fmt in FORMATS:
        if any(lower.endswith(s) for s in fmt.suffixes):
            return fmt
    return OTHER


def source_path(path: str) -> str:
    """The path that is read: the folder of a Geodatabase, or the path as it is."""
    return _gdb_folder(path) or path


def needs_spatial(paths: list[str]) -> bool:
    return any(format_for(p).needs_spatial for p in paths)


def file_filters() -> list[str]:
    """File picker filters: «All supported» and one per format."""
    every = " ".join(f.patterns for f in FORMATS)
    out = [tr("All supported files") + f" ({every})"]
    for fmt in FORMATS:
        mark = "⚡ " if fmt.fast else ""
        out.append(f"{mark}{label_text(fmt.label)} ({fmt.patterns})")
    return out


def unsupported_reason() -> str:
    return tr("Format not supported: open it in QGIS first, then add the layer to GeoDuck")


@dataclass(frozen=True)
class FileLayer:
    """A layer (or a sheet) of a file, as the engine read it for step 1."""

    path: str
    format: str
    #: Name shown (the layer, the sheet or the file name).
    name: str
    #: Layer inside the file (`ST_Read(…, layer=…)`); None = the only one.
    layer: str | None = None
    #: Path for GDAL (`/vsizip/…` for a `.zip` or a `.kmz`); empty = `path`.
    gdal_source: str = ""
    #: Geometry column the reader gives; None = no geometry.
    geometry_column: str | None = None
    #: «Point», «MultiPolygon»…; empty if unknown.
    geometry_type: str = ""
    #: `EPSG:…` of the file; None = no CRS (or unknown).
    crs: str | None = None
    #: Rows according to the metadata; -1 = unknown without reading everything (CSV, JSON).
    rows: int = -1
    #: File size in bytes.
    size: int = 0
    #: Reason why it cannot be read; None = it can.
    problem: str | None = None

    @property
    def file_format(self) -> FileFormat:
        return next((f for f in FORMATS if f.key == self.format), OTHER)

    @property
    def reader(self) -> Reader:
        return self.file_format.reader

    @property
    def display_source(self) -> str:
        base = os.path.basename(self.path.rstrip("/\\"))
        return f"{base} › {self.layer}" if self.layer and self.layer != self.name else base


def gdal_read(source: str, layer: str | None) -> str:
    args = [quote_string_literal(source)]
    if layer:
        args.append("layer = " + quote_string_literal(layer))
    return f"ST_Read({', '.join(args)})"


def reader_sql(item: FileLayer) -> str:
    """The table function that reads the file (for `FROM`)."""
    path = quote_string_literal(item.path)
    if item.reader is Reader.PARQUET:
        return f"read_parquet({path})"
    if item.reader is Reader.CSV:
        return f"read_csv({path})"
    if item.reader is Reader.JSON:
        return f"read_json({path})"
    if item.reader is Reader.ARROW:
        return quote_identifier(ARROW_VIEW)
    return gdal_read(item.gdal_source or item.path, item.layer)


def select_sql(item: FileLayer, *, without_crs: bool = False) -> str:
    """`SELECT` of the import: all columns; the geometry with the file's CRS (GeoParquet without `spatial`
    does not read it: F-118), or without CRS if the user chose so (F-120)."""
    source = reader_sql(item)
    column = item.geometry_column
    if column is None or (not without_crs and not item.crs):
        return f"SELECT * FROM {source}"  # nosec B608
    name = quote_identifier(column)
    if without_crs:
        value = f"CAST({name} AS GEOMETRY)"
    else:
        if item.crs is None:
            raise RuntimeError("item.crs is not set")
        value = f"ST_SetCRS({name}, {quote_string_literal(item.crs)})"
    return f"SELECT * REPLACE ({value} AS {name}) FROM {source}"  # nosec B608


def editor_sql(item: FileLayer) -> str:
    """What a file dropped on the editor writes there: its read, without running it."""
    if item.reader is Reader.ARROW:
        return ""  # DuckDB does not read Arrow without PyArrow: it is imported with «Import files…»
    return f"SELECT * FROM {reader_sql(item)}"  # nosec B608


def editor_sql_for_path(path: str) -> str:
    """`editor_sql` without reading the file with the engine (dropping on the editor does not wait for
    DuckDB)."""
    fmt = format_for(path)
    real = source_path(path)
    if fmt.reader is Reader.GDAL:
        return f"SELECT * FROM {gdal_read(vsi_path(real), None)}"  # nosec B608
    return editor_sql(FileLayer(real, fmt.key, os.path.basename(real)))


def vsi_path(path: str) -> str:
    """A `.zip` (compressed Shapefile) is read inside with `/vsizip/`; a `.kmz`, the `.kml` inside it."""
    lower = path.lower()
    if not lower.endswith((".zip", ".kmz")):
        return path
    base = "/vsizip/" + path.replace("\\", "/")
    if lower.endswith(".kmz"):
        try:
            with zipfile.ZipFile(path) as archive:
                inner = next((n for n in archive.namelist() if n.lower().endswith(".kml")), "doc.kml")
        except (OSError, zipfile.BadZipFile):
            inner = "doc.kml"
        return f"{base}/{inner}"
    return base


def size_label(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{decimal(value)} {unit}"
        value /= 1024
    return ""


# -- from step 1 to sending -------------------------------------------------------------------------------


def file_formats_needing_spatial(items: list[FileLayer]) -> str:
    """«GeoPackage, Shapefile and Excel» (without repeats, in the picker order)."""
    keys = {i.format for i in items}
    names = [label_text(f.label) for f in (*FORMATS, OTHER) if f.key in keys]
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " " + tr("and") + " " + names[-1]


def format_label(item: FileLayer) -> str:
    fmt = item.file_format
    return ("⚡ " if fmt.fast else "") + label_text(fmt.label)


def candidate_for(item: FileLayer, index: int, table: str) -> SendCandidate:
    """The row of the three-step dialog (the same as «QGIS layers → DuckDB»)."""
    geometry = ImportGeometry(item.geometry_column, item.crs) if item.geometry_column else None
    return SendCandidate(
        layer_id=f"file:{index}",
        name=item.name,
        source=format_label(item),
        features=item.rows,
        selected=0,
        geometry_type=(item.geometry_type or "Geometry") if geometry is not None else None,
        crs_label=item.crs,
        filtered=False,
        path=PATH_FILE,
        columns=(),
        geometry=geometry,
        warnings=(),
        table=table,
        problem=item.problem,
        file=item,
        source_kind="file",
        source_format=(
            item.file_format.suffixes[0].lstrip(".").split(".")[0] if item.file_format.suffixes else ""
        ).upper()
        or os.path.splitext(item.path)[1].lstrip(".").upper(),
    )


def file_job(
    item: FileLayer,
    *,
    table: str,
    mode: ImportMode,
    database: str,
    schema: str,
    temporary: bool,
    without_crs: bool = False,
) -> ImportJob:
    """A file layer → a table, with `CREATE TABLE … AS SELECT` inside DuckDB."""
    geometry = None
    if item.geometry_column:
        geometry = ImportGeometry(item.geometry_column, None if without_crs else item.crs)
    return ImportJob(
        item.name,
        table,
        mode,
        (),
        geometry,
        database=database,
        schema=schema,
        temporary=temporary,
        source_sql=select_sql(item, without_crs=without_crs),
        source_arrow=item.path if item.reader is Reader.ARROW else None,
    )


#: Vector data DuckDB's GDAL reads although it is not in GeoDuck's list: for those who know SQL,
#: «Write query»; for the rest, «Open in QGIS».
GDAL_DATA = (
    ".sqlite",
    ".db",
    ".dxf",
    ".dgn",
    ".gml",
    ".gpx",
    ".tab",
    ".mif",
    ".ods",
    ".topojson",
    ".gmt",
    ".vrt",
    ".mbtiles",
    ".pmtiles",
    ".gdbtable",
    ".e00",
    ".svg",
)


def gdal_readable(path: str) -> bool:
    """Not in the list, but DuckDB's GDAL reads it (SpatiaLite, DXF, GML, GPX, MapInfo, ODS…)."""
    return format_for(path) is OTHER and path.lower().endswith(GDAL_DATA)


def _names(paths: list[str]) -> str:
    return ", ".join(os.path.basename(p.rstrip("/\\")) for p in paths)


def unsupported_lines(paths: list[str], supported: int) -> list[str]:
    """The notice of files GeoDuck does not import, one idea per line:
    those DuckDB reads with SQL (or QGIS opens), those that are not data, and whether the rest go on."""
    readable = [p for p in paths if gdal_readable(p)]
    other = [p for p in paths if p not in readable]
    lines = []
    if readable:
        lines.append(
            tr("«{0}» is not in GeoDuck's list").format(_names(readable))
            if len(readable) == 1
            else tr("{0} files are not in GeoDuck's list: {1}").format(len(readable), _names(readable))
        )
        lines.append(
            tr("Read it with SQL in the editor, or open it in QGIS and then add the layer")
            if len(readable) == 1
            else tr("Read them with SQL in the editor, or open them in QGIS and then add the layers")
        )
    if other:
        lines.append(tr("GeoDuck cannot read: {0}").format(_names(other)))
    if supported:
        lines.append(
            tr("The other file goes on to «Files → GeoDuck»")
            if supported == 1
            else tr("The other {0} files go on to «Files → GeoDuck»").format(supported)
        )
    return lines


def editor_readable(path: str) -> bool:
    """The editor can write the read of this file with SQL (not Arrow: PyArrow reads it)."""
    fmt = format_for(path)
    return fmt is not OTHER and fmt.reader is not Reader.ARROW


#: What DuckDB reads by just naming the file (`FROM 'path'`), by its extension.
_REPLACEMENT_SCAN = (".parquet", ".csv", ".tsv", ".json", ".jsonl", ".ndjson")


def from_sql(paths: list[str], *, spatial: str = "") -> str:
    """Files dropped on the editor (#146, item 14): one statement per file, without running it.
    `FROM 'path';` if DuckDB reads it by its extension alone; otherwise with its function (`read_csv(…)`),
    or `FROM ST_Read('path');` for GDAL formats. `spatial`: «load» or «install» puts `LOAD spatial;` (or
    also `INSTALL`) first, visible so the user decides (ADR-0011)."""
    parts = []
    if spatial == "install":
        parts.append("INSTALL spatial;\nLOAD spatial;")
    elif spatial == "load":
        parts.append("LOAD spatial;")
    for path in paths:
        real = source_path(path)
        fmt = format_for(path)
        if fmt.reader is Reader.GDAL or (fmt is OTHER and gdal_readable(path)):
            parts.append(f"FROM {gdal_read(vsi_path(real), None)};")
        elif real.lower().endswith(_REPLACEMENT_SCAN):
            parts.append(f"FROM {quote_string_literal(real)};")
        else:
            parts.append(editor_sql_for_path(path).replace("SELECT * FROM ", "FROM ", 1) + ";")
    return "\n\n".join(parts)
