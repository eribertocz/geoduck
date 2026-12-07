# SPDX-License-Identifier: GPL-2.0-or-later
"""Send QGIS layers to DuckDB: rules without Qt or DuckDB (G8, qgis-import-spec; ADR-0015).

Table and column names, DuckDB types for each QGIS field type, the SQL of each batch and the «large layer»
estimate. The engine (`geoduck.engine.importing`) runs it in one transaction.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier, quote_string_literal

#: Name of the temporary view with which the engine registers each Arrow batch.
BATCH_VIEW = "__geoduck_import_batch"
#: Batch column with the geometry in WKB.
WKB_COLUMN = "__geoduck_wkb"
#: Temporary view with the ids of a Connected layer's selection (F-119: `JOIN`, not `IN`).
SELECTION_VIEW = "__geoduck_import_selection"
#: Features per second to estimate the general path: cautious figure from spike G8-A (F-114: 140–205 k).
RATE = 100_000
#: More than this (estimated seconds) is a «large layer»: a notice, never a block (qgis-import-spec §3).
LARGE_SECONDS = 60


class ImportMode(str, Enum):
    """What to do with the target table (qgis-import-spec §3)."""

    CREATE = "create"  # new table; if it exists, it fails
    REPLACE = "replace"
    APPEND = "append"


@dataclass(frozen=True)
class ImportColumn:
    """A field of the layer: its name in DuckDB, its column in the Arrow batch and its DuckDB type."""

    name: str
    source: str
    duck_type: str


@dataclass(frozen=True)
class ImportGeometry:
    """The geometry: column name in DuckDB and CRS (`EPSG:…`, PROJJSON or None = no CRS)."""

    name: str
    crs: str | None


@dataclass(frozen=True)
class ImportJob:
    """A layer → a table. Batches carry the fields in `columns[i].source` and the geometry in WKB."""

    layer_name: str
    table: str
    mode: ImportMode
    columns: tuple[ImportColumn, ...]
    geometry: ImportGeometry | None
    database: str = "memory"
    schema: str = "main"
    #: Temporary table (this session only): `database` and `schema` are not used.
    temporary: bool = False
    #: SQL path (qgis-import-spec §5.1 and §5.2): `SELECT` with the final columns, which DuckDB runs without
    #: batches. None = general path (Arrow batches from the channel).
    source_sql: str | None = None
    #: Database in use for `source_sql` (the Connected layer's, G7); None = unchanged.
    source_database: str | None = None
    #: View instead of a copy (only a Parquet without selection or filter, §5.2).
    as_view: bool = False
    #: SQL path with a selection: Arrow table of ids that `source_sql` joins as `SELECTION_VIEW`.
    selection: Any = None
    #: Arrow/Feather file (qgis-import-spec §10): the engine registers it as `ARROW_VIEW` with PyArrow.
    source_arrow: str | None = None
    #: Rows QGIS shows with the layer filter (§5.4): if DuckDB gives another count, nothing is written
    #: and the send fails with `FILTER_MISMATCH` (the layer is then copied through QGIS).
    expected_rows: int | None = None

    @property
    def by_sql(self) -> bool:
        return self.source_sql is not None

    @property
    def qualified(self) -> str:
        if self.temporary:
            return f"temp.main.{quote_identifier(self.table)}"
        return ".".join(quote_identifier(p) for p in (self.database, self.schema, self.table))

    @property
    def display(self) -> str:
        """Name for messages: `db.main.table` or `table (temporary)`."""
        if self.temporary:
            return tr("{0} (temporary)").format(self.table)
        return f"{self.database}.{self.schema}.{self.table}"

    def select_sql(self) -> str:
        """`SELECT` over the registered batch: each field cast to its type and the geometry with its CRS."""
        parts = [
            f"CAST({quote_identifier(c.source)} AS {c.duck_type}) AS {quote_identifier(c.name)}"
            for c in self.columns
        ]
        if self.geometry is not None:
            geom = f"ST_GeomFromWKB({quote_identifier(WKB_COLUMN)})"
            if self.geometry.crs:  # no `spatial`: ST_SetCRS works, GEOMETRY('EPSG:…') does not (F-115)
                geom = f"ST_SetCRS({geom}, {quote_string_literal(self.geometry.crs)})"
            parts.append(f"{geom} AS {quote_identifier(self.geometry.name)}")
        return f"SELECT {', '.join(parts)} FROM {quote_identifier(BATCH_VIEW)}"  # nosec B608

    def first_batch_sql(self) -> str:
        """First batch: creates the table (or replaces it), or appends rows by column name."""
        select = self.select_sql()
        temp = "TEMP " if self.temporary else ""
        name = quote_identifier(self.table) if self.temporary else self.qualified
        if self.mode is ImportMode.CREATE:
            return f"CREATE {temp}TABLE {name} AS {select}"
        if self.mode is ImportMode.REPLACE:
            return f"CREATE OR REPLACE {temp}TABLE {name} AS {select}"
        return self.next_batch_sql()

    def next_batch_sql(self) -> str:
        return f"INSERT INTO {self.qualified} BY NAME {self.select_sql()}"

    def source_write_sql(self) -> str:
        """SQL path: the table (or view) from `source_sql`, or its rows appended by name."""
        if self.source_sql is None:
            raise RuntimeError("self.source_sql is not set")
        temp = "TEMP " if self.temporary else ""
        name = quote_identifier(self.table) if self.temporary else self.qualified
        kind = "VIEW" if self.as_view else "TABLE"
        if self.mode is ImportMode.CREATE:
            return f"CREATE {temp}{kind} {name} AS {self.source_sql}"
        if self.mode is ImportMode.REPLACE:
            return f"CREATE OR REPLACE {temp}{kind} {name} AS {self.source_sql}"
        return f"INSERT INTO {self.qualified} BY NAME {self.source_sql}"


@dataclass(frozen=True)
class ImportedTable:
    display: str
    qualified: str
    mode: ImportMode
    rows: int
    #: View over a Parquet (§5.2), not a table.
    view: bool = False
    #: Database, schema and name, to open it in the explorer.
    database: str = ""
    schema: str = ""
    name: str = ""

    @property
    def can_undo(self) -> bool:
        """Only a new table (or view) is undone, with `DROP` (§4); replacing or appending is not."""
        return self.mode is ImportMode.CREATE


@dataclass(frozen=True)
class ImportReport:
    tables: tuple[ImportedTable, ...]
    warnings: tuple[str, ...] = field(default=())

    @property
    def rows(self) -> int:
        return sum(t.rows for t in self.tables)


# -- names ------------------------------------------------------------------------------------------


def table_name_for(layer_name: str) -> str:
    """Proposed table name: lowercase, without accents, `_` instead of spaces and symbols."""
    plain = unicodedata.normalize("NFKD", layer_name).encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")
    if not name:
        return "layer"
    return f"t_{name}" if name[0].isdigit() else name


def unique_name(name: str, taken: Iterable[str]) -> str:
    """`name`, or `name_2`, `name_3`… if taken (case-insensitive, like DuckDB)."""
    used = {t.lower() for t in taken}
    if name.lower() not in used:
        return name
    n = 2
    while f"{name}_{n}".lower() in used:
        n += 1
    return f"{name}_{n}"


def column_names(names: Iterable[str]) -> tuple[list[str], list[str]]:
    """Column names for DuckDB, which is case-insensitive: `ID` and `id` clash and the second is renamed
    (`id_2`), with a notice (qgis-import-spec §6)."""
    out: list[str] = []
    warnings: list[str] = []
    for name in names:
        fixed = unique_name(name, out)
        if fixed != name:
            warnings.append(
                tr(
                    "Field «{0}» renamed to «{1}»: the database does not tell upper and lower case apart"
                ).format(name, fixed)
            )
        out.append(fixed)
    return out, warnings


# -- types -------------------------------------------------------------------------------------------

#: QGIS field type (`QMetaType` name, without depending on Qt) → DuckDB type (qgis-import-spec §6).
_TYPES = {
    "int": "INTEGER",
    "uint": "UINTEGER",
    "longlong": "BIGINT",
    "qlonglong": "BIGINT",
    "ulonglong": "UBIGINT",
    "qulonglong": "UBIGINT",
    "double": "DOUBLE",
    "bool": "BOOLEAN",
    "qstring": "VARCHAR",
    "string": "VARCHAR",
    "qdate": "DATE",
    "date": "DATE",
    "qtime": "TIME",
    "time": "TIME",
    "qdatetime": "TIMESTAMP",
    "datetime": "TIMESTAMP",
    "qbytearray": "BLOB",
    "bytearray": "BLOB",
    "qstringlist": "VARCHAR[]",
    "stringlist": "VARCHAR[]",
}
_LIST_ITEMS = {"int": "BIGINT", "longlong": "BIGINT", "qlonglong": "BIGINT", "double": "DOUBLE"}


def duck_type_for(
    type_name: str, sub_type: str | None = None, *, timezone: bool = False
) -> tuple[str, str | None]:
    """DuckDB type for a QGIS field and a notice if the conversion is not direct.

    `type_name`: `QMetaType` name of the field (`int`, `QString`, `QDate`, `QVariantList`…); `sub_type`:
    that of its elements, in lists. `timezone`: date and time with zone → `TIMESTAMPTZ`."""
    key = type_name.lower()
    if key in ("qdatetime", "datetime") and timezone:
        return "TIMESTAMPTZ", None
    if key in _TYPES:
        return _TYPES[key], None
    if key in ("qvariantlist", "list"):
        item = _LIST_ITEMS.get((sub_type or "").lower())
        if item is not None:
            return f"{item}[]", None
        return "VARCHAR[]", tr("list of «{0}» sent as text").format(sub_type or "?")
    return "JSON", tr("type «{0}» sent as JSON text").format(type_name)


# -- big layer ---------------------------------------------------------------------------------------


def estimated_seconds(features: int) -> float:
    """Cautious estimate of the general path (QGIS read in Arrow batches)."""
    return features / RATE


def is_large(features: int) -> bool:
    return estimated_seconds(features) > LARGE_SECONDS


# -- «Send to DuckDB» dialog (G8 · E3; qgis-import-spec §3) --------------------------------------------

#: Path of each layer (§5), for the summary.
PATH_CONNECTED = "connected"
PATH_PARQUET = "parquet"
PATH_QGIS = "qgis"
#: File read by DuckDB (qgis-import-spec §10).
PATH_FILE = "file"
#: QGIS layer from a file DuckDB's GDAL reads (`ST_Read`, §5.4): DuckDB copies it without QGIS.
PATH_GDAL = "gdal"


def path_label(path: str) -> str:
    if path == PATH_CONNECTED:
        return tr("inside the database (Connected layer)")
    if path == PATH_PARQUET:
        return tr("read directly by GeoDuck (GeoParquet)")
    if path in (PATH_FILE, PATH_GDAL):
        return tr("read directly by GeoDuck")
    return tr("read by QGIS in the background")


@dataclass(frozen=True)
class SendCandidate:
    """A project layer, as the dialog shows it (without Qt). `qgis_bridge` prepares it."""

    layer_id: str
    name: str
    #: Readable source: «GeoPackage», «Shapefile», «Connected (GeoDuck)», «Memory»…
    source: str
    #: Features the layer shows (with its filter); -1 if QGIS does not know.
    features: int
    #: Selected features.
    selected: int
    #: «MultiPolygon», «Point»…; None if it has no geometry.
    geometry_type: str | None
    #: `EPSG:32719`, «custom» or None (no CRS).
    crs_label: str | None
    #: The layer has a filter (Layer → Filter…): what it shows is sent.
    filtered: bool
    #: Path without a selection (§5); with a selection, a GeoParquet layer is read through QGIS.
    path: str
    columns: tuple[ImportColumn, ...]
    geometry: ImportGeometry | None
    warnings: tuple[str, ...]
    #: Proposed table name (without clashing with another layer of the dialog).
    table: str
    #: Reason why it cannot be sent (raster, invalid layer…); None if it can.
    problem: str | None = None
    #: The layer CRS cannot be expressed (§7): it is only sent «without CRS».
    crs_problem: bool = False
    #: Files → DuckDB (§10): the file layer (`domain.files.FileLayer`); None = QGIS layer.
    file: Any = None
    #: Where it comes from, for step 3 traceability: «file», «database», «web», «memory», «duckdb» or
    #: «other»; and its short format («GPKG», «SHP», «POSTGIS», «WFS»…).
    source_kind: str = "other"
    source_format: str = ""
    #: The direct path (`PATH_GDAL`) reads with GDAL and needs `spatial`; False: DuckDB reads it with its
    #: own reader (Parquet, Arrow, CSV, JSON; #140).
    needs_spatial: bool = True

    @property
    def can_view(self) -> bool:
        """«View instead of a copy»: only a GeoParquet without a filter (and without a selection, which the
        send decides)."""
        return self.path == PATH_PARQUET and not self.filtered

    def path_for(
        self, only_selected: bool, reproject: bool = False, duckdb: bool = True, direct: bool = True
    ) -> str:
        """Effective path (§5): reprojecting a GeoParquet or sending a selection of it forces reading with
        QGIS (without `spatial`, DuckDB does not transform coordinates). A Connected layer is not reprojected.
        `duckdb`: `spatial` loaded; `direct`: False after a direct attempt that failed (#140)."""
        if self.path == PATH_GDAL and (
            not direct
            or (self.needs_spatial and not duckdb)
            or reproject
            or (only_selected and self.selected)
        ):
            return PATH_QGIS  # no `spatial` (GDAL), selection, reprojection or failure: QGIS reads
        if self.path == PATH_PARQUET and reproject and self.geometry is not None:
            return PATH_QGIS
        if self.path == PATH_PARQUET and only_selected and self.selected:
            return PATH_QGIS
        return self.path

    def rows_for(self, only_selected: bool) -> int:
        return self.selected if only_selected and self.selected else max(self.features, 0)


@dataclass(frozen=True)
class SendItem:
    layer_id: str
    table: str
    mode: ImportMode
    #: Files → DuckDB (§10): the file layer; None = QGIS layer (`layer_id`).
    file: Any = None


@dataclass(frozen=True)
class SendRequest:
    """What the user confirmed in the dialog."""

    items: tuple[SendItem, ...]
    database: str
    schema: str
    temporary: bool
    only_selected: bool = False
    as_view: bool = False
    #: Geometry without CRS, chosen by the user (database not storing it, F-120, or inexpressible CRS).
    without_crs: bool = False
    #: «Reproject to…» (§3): target CRS definition (`EPSG:…` or WKT) for QGIS/PROJ; None = no.
    reproject_to: str | None = None
    #: `spatial` loaded: a layer from a file is copied by DuckDB with `ST_Read` (§5.4).
    duckdb_reads: bool = False
    #: DuckDB can read the layer's file without QGIS (Parquet, Arrow, CSV, JSON do not need `spatial`);
    #: False after a direct attempt that failed: then QGIS reads (#140).
    direct: bool = True


@dataclass(frozen=True)
class ImportTarget:
    """What the dialog needs to know about the target: whether it stores the CRS (F-120) and what exists."""

    stores_crs: bool
    #: Lowercase name → columns (name, DuckDB type) of each existing table.
    tables: dict[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    #: Lowercase names of the existing views.
    views: frozenset[str] = frozenset()


class Conflict(str, Enum):
    """What to do if the table exists (§3): by default, do not send."""

    SKIP = "skip"
    REPLACE = "replace"
    APPEND = "append"
    RENAME = "rename"


#: Lossless conversions for «Append rows» (§6): layer type → table types that accept it.
_LOSSLESS = {
    "INTEGER": {"INTEGER", "BIGINT", "HUGEINT", "DOUBLE"},
    "UINTEGER": {"UINTEGER", "BIGINT", "UBIGINT", "HUGEINT", "DOUBLE"},
    "BIGINT": {"BIGINT", "HUGEINT"},
    "UBIGINT": {"UBIGINT", "HUGEINT"},
    "DOUBLE": {"DOUBLE"},
    "BOOLEAN": {"BOOLEAN"},
    "VARCHAR": {"VARCHAR", "JSON"},
    "JSON": {"JSON", "VARCHAR"},
    "DATE": {"DATE", "TIMESTAMP"},
    "TIME": {"TIME"},
    "TIMESTAMP": {"TIMESTAMP"},
    "TIMESTAMPTZ": {"TIMESTAMPTZ", "TIMESTAMP WITH TIME ZONE"},
    "BLOB": {"BLOB"},
    "VARCHAR[]": {"VARCHAR[]"},
    "BIGINT[]": {"BIGINT[]"},
    "DOUBLE[]": {"DOUBLE[]"},
}


def append_problem(
    columns: Iterable[ImportColumn],
    geometry: ImportGeometry | None,
    target: Iterable[tuple[str, str]],
) -> str | None:
    """Why the layer rows cannot be appended to the table (§6), or None if they can.

    Each field must exist in the table with a type that accepts it without loss, and the geometry with the
    same CRS. Table columns the layer does not bring stay `NULL`."""
    types = {name.lower(): duck.upper() for name, duck in target}
    for column in columns:
        duck = types.get(column.name.lower())
        if duck is None:
            return tr("the table has no column «{0}»").format(column.name)
        if duck not in _LOSSLESS.get(column.duck_type.upper(), {column.duck_type.upper()}):
            return tr("column «{0}» is {1} in the table and {2} in the layer").format(
                column.name, duck, column.duck_type
            )
    if geometry is not None:
        duck = types.get(geometry.name.lower())
        if duck is None:
            return tr("the table has no geometry column «{0}»").format(geometry.name)
        expected = f"GEOMETRY('{geometry.crs}')".upper() if geometry.crs else "GEOMETRY"
        if duck != expected:
            return tr("the geometry «{0}» has another CRS in the table ({1})").format(geometry.name, duck)
    return None
