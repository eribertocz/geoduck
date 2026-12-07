# SPDX-License-Identifier: GPL-2.0-or-later
"""DuckDB → QGIS type normalization (qgis-bridge-spec §7, ADR-0012).

A single decision table for the three load modes. From the columns `DESCRIBE` returns (name and type as
DuckDB 1.5.x and 2.x write them), it produces a wrapping `SELECT` that DuckDB runs in C++: what QGIS or
GDAL cannot represent without loss is converted here, explicitly and with a notice. Nothing is converted
silently.

Pure module: no DuckDB or QGIS; tested with type strings.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from geoduck.domain.errors import ErrorCode, GeoDuckError
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier


class FieldKind(str, Enum):
    """Resulting field type, shared by QGIS (memory/ogr) and the connected provider."""

    BOOL = "bool"
    INT = "int"  # 32-bit integer
    INT64 = "int64"
    DOUBLE = "double"
    TEXT = "text"
    DATE = "date"
    DATETIME = "datetime"  # TIMESTAMP without time zone (µs)
    DATETIME_TZ = "datetime_tz"  # TIMESTAMPTZ: absolute instant
    TIME = "time"  # TIME: time of day (ms in QGIS), #141
    BINARY = "binary"


@dataclass(frozen=True)
class FieldPlan:
    """An output column: how it is read in DuckDB and which QGIS field it produces."""

    name: str
    source_type: str
    kind: FieldKind
    expression: str
    #: The QGIS value can be written back into the column without loss (Connected mode).
    writable: bool
    note: str = ""


class GeometryFormat(str, Enum):
    """How DuckDB stores a column loaded as geometry (spatial-spec §2.2)."""

    GEOMETRY = "geometry"  # GEOMETRY type
    WKB = "wkb"  # BLOB marked by the user
    WKT = "wkt"  # VARCHAR marked by the user


@dataclass(frozen=True)
class GeometryColumn:
    name: str
    source_type: str
    #: CRS declared in the type (`GEOMETRY('OGC:CRS84')`), if any; the final one travels in GeoArrow.
    declared_crs: str | None
    format: GeometryFormat = GeometryFormat.GEOMETRY


@dataclass(frozen=True)
class LoadPlan:
    """Normalized query ready to be read with Arrow in batches."""

    sql: str
    fields: tuple[FieldPlan, ...]
    geometry: GeometryColumn | None
    warnings: tuple[str, ...] = field(default=())
    #: All geometry columns of the query (marked ones included), for the user to choose.
    geometries: tuple[GeometryColumn, ...] = field(default=())
    #: Columns the user can mark as geometry: (name, format) for BLOB (WKB) and VARCHAR
    #: (WKT). They are never marked on their own (spatial-spec §2.2).
    candidates: tuple[tuple[str, GeometryFormat], ...] = field(default=())
    #: Auxiliary boolean column of the query: true if the marked geometry could not be read.
    #: Copies check it and do not load it.
    unreadable_flag: str | None = None

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields)


_INTS = {"TINYINT", "SMALLINT", "INTEGER", "UTINYINT", "USMALLINT"}
_DECIMAL = re.compile(r"^DECIMAL\((\d+),\s*(\d+)\)$")
_GEOMETRY = re.compile(r"^GEOMETRY(?:\('(?P<crs>(?:[^']|'')*)'\))?$")
_NESTED = ("STRUCT(", "MAP(", "UNION(")

#: Maximum precision of a DECIMAL that fits a `double` without loss (15 significant digits).
DOUBLE_SAFE_DIGITS = 15


#: Name of the auxiliary unreadable-geometry column (in practice it cannot clash with a valid user
#: DuckDB name; if it did, `build_load_plan` rejects it).
UNREADABLE = "__geoduck_unreadable"
#: Types of an integer key that serves as the QGIS FID (Connected layers, `fid=key`).
INTEGER_KEY_TYPES = frozenset(
    {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "UTINYINT", "USMALLINT", "UINTEGER"}
)


def is_geometry_type(source_type: str) -> bool:
    return bool(_GEOMETRY.match(source_type.strip()))


def candidate_format(source_type: str) -> GeometryFormat | None:
    """Format with which the user can mark a column as geometry (`BLOB`, `VARCHAR`)."""
    upper = source_type.strip().upper()
    if upper == "BLOB":
        return GeometryFormat.WKB
    if upper == "VARCHAR":
        return GeometryFormat.WKT
    return None


def geometry_read_sql(column: str, fmt: GeometryFormat) -> str:
    """Expression that converts the column to GEOMETRY with DuckDB core functions (no `spatial`,
    spike G4-A F-94). An unreadable value gives NULL."""
    col = quote_identifier(column)
    if fmt is GeometryFormat.WKB:
        return f"TRY(ST_GeomFromWKB({col}))"
    if fmt is GeometryFormat.WKT:
        return f"TRY(CAST({col} AS GEOMETRY))"
    return col


def geometry_write_sql(value: str, fmt: GeometryFormat) -> str:
    """Expression that writes a geometry (GEOMETRY in `value`) back in its source format."""
    if fmt is GeometryFormat.WKB:
        return f"ST_AsWKB({value})"
    if fmt is GeometryFormat.WKT:
        return f"ST_AsText({value})"
    return value


def _geometry(name: str, source_type: str, fmt: GeometryFormat | None = None) -> GeometryColumn:
    if fmt is not None and fmt is not GeometryFormat.GEOMETRY:
        return GeometryColumn(name, source_type, None, fmt)  # WKB/WKT declare no CRS (spatial-spec §4)
    match = _GEOMETRY.match(source_type.strip())
    crs = match.group("crs").replace("''", "'") if match and match.group("crs") else None
    return GeometryColumn(name, source_type, crs)


def plan_field(name: str, source_type: str) -> FieldPlan:  # noqa: PLR0911, PLR0912 - one exit per row of §7
    """Decides the output of a non-geometry column according to qgis-bridge-spec §7."""
    col = quote_identifier(name)
    t = source_type.strip()
    upper = t.upper()

    def same(kind: FieldKind, writable: bool = True, note: str = "") -> FieldPlan:
        return FieldPlan(name, t, kind, col, writable, note)

    def cast(kind: FieldKind, target: str, writable: bool, note: str) -> FieldPlan:
        return FieldPlan(name, t, kind, f"CAST({col} AS {target})", writable, note)

    if upper == "BOOLEAN":
        return same(FieldKind.BOOL)
    if upper in _INTS:
        return cast(FieldKind.INT, "INTEGER", True, "") if upper != "INTEGER" else same(FieldKind.INT)
    if upper == "BIGINT":
        return same(FieldKind.INT64)
    if upper == "UINTEGER":
        return cast(FieldKind.INT64, "BIGINT", True, "")
    if upper in {"UBIGINT", "HUGEINT", "UHUGEINT", "BIGNUM", "VARINT"}:
        return cast(FieldKind.TEXT, "VARCHAR", False, tr("converted to text (read only)"))
    if upper in {"FLOAT", "DOUBLE", "REAL"}:
        return same(FieldKind.DOUBLE)
    decimal = _DECIMAL.match(upper)
    if decimal:
        precision = int(decimal.group(1))
        if precision <= DOUBLE_SAFE_DIGITS:
            return cast(FieldKind.DOUBLE, "DOUBLE", True, "")
        return cast(FieldKind.TEXT, "VARCHAR", False, tr("converted to text (read only)"))
    if upper == "VARCHAR":
        return same(FieldKind.TEXT)
    if upper == "UUID":
        return cast(FieldKind.TEXT, "VARCHAR", True, "")
    if upper.startswith("ENUM("):
        return cast(FieldKind.TEXT, "VARCHAR", True, "")
    if upper == "DATE":
        return same(FieldKind.DATE)
    if upper in {"TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_MS"}:
        return (
            same(FieldKind.DATETIME)
            if upper == "TIMESTAMP"
            else cast(FieldKind.DATETIME, "TIMESTAMP", False, "")
        )
    if upper == "TIMESTAMP_NS":
        return cast(
            FieldKind.DATETIME,
            "TIMESTAMP",
            False,
            tr("reduced to microseconds (read only)"),
        )
    if upper == "TIMESTAMP WITH TIME ZONE":
        return same(FieldKind.DATETIME_TZ)
    if upper == "TIME":  # time of day: QTime, round trip without losing the type (#141)
        return same(FieldKind.TIME)
    if upper in {"TIME WITH TIME ZONE", "INTERVAL"} or upper.startswith("TIME"):
        return cast(FieldKind.TEXT, "VARCHAR", False, tr("converted to ISO text (read only)"))
    if upper == "BLOB":
        return same(FieldKind.BINARY)
    if upper == "BIT":
        return cast(FieldKind.TEXT, "VARCHAR", False, tr("converted to text (read only)"))
    if upper.endswith("]") or upper.startswith(_NESTED):
        return FieldPlan(
            name,
            t,
            FieldKind.TEXT,
            f"CAST(to_json({col}) AS VARCHAR)",
            False,
            tr("converted to JSON (read only)"),
        )
    return cast(FieldKind.TEXT, "VARCHAR", False, tr("converted to text (read only)"))


def _marked_columns(types: dict[str, str], formats: Mapping[str, Any]) -> dict[str, GeometryFormat]:
    """Validates the columns marked as geometry: only BLOB → WKB and VARCHAR → WKT."""
    if UNREADABLE in types:
        raise GeoDuckError(
            tr("Reserved column name: «{0}»").format(UNREADABLE), code=ErrorCode.INVALID_ARGUMENT
        )
    marked: dict[str, GeometryFormat] = {}
    for name, value in formats.items():
        fmt = GeometryFormat(value)
        if name not in types:
            raise GeoDuckError(
                tr("«{0}» is not a column of the query").format(name), code=ErrorCode.INVALID_ARGUMENT
            )
        if fmt is GeometryFormat.GEOMETRY or candidate_format(types[name]) is not fmt:
            raise GeoDuckError(
                tr("«{0}» ({1}) cannot be read as {2}").format(name, types[name], fmt.value.upper()),
                code=ErrorCode.INVALID_ARGUMENT,
            )
        marked[name] = fmt
    return marked


def build_load_plan(
    inner_sql: str,
    columns: list[tuple[str, str]],
    *,
    geometry: str | None = None,
    pick_first: bool = False,
    formats: Mapping[str, GeometryFormat] | None = None,
) -> LoadPlan:
    """Normalized `SELECT` over `inner_sql`.

    `geometry`: primary geometry column. If None and there is a single geometry column, that one is used;
    with several, one must be chosen (or, with `pick_first`, the first is proposed: to ask the user).
    Non-primary geometries are left out with a notice.

    `formats`: `BLOB`/`VARCHAR` columns the user marked as WKB/WKT geometry (spatial-spec §2.2). They
    count as geometry columns; nothing is marked on its own.
    """
    if not columns:
        raise GeoDuckError(tr("The query returns no columns"), code=ErrorCode.INVALID_ARGUMENT)
    types = dict(columns)
    marked = _marked_columns(types, formats or {})

    def is_geom(name: str, source_type: str) -> bool:
        return is_geometry_type(source_type) or name in marked

    geoms = [(n, t) for n, t in columns if is_geom(n, t)]
    if geometry is None and len(geoms) > 1 and not pick_first:
        raise GeoDuckError(
            tr("The query has several geometry columns; choose which one to load: ")
            + ", ".join(n for n, _ in geoms),
            code=ErrorCode.INVALID_ARGUMENT,
        )
    if geometry is not None and geometry not in {n for n, _ in geoms}:
        raise GeoDuckError(
            tr("«{0}» is not a geometry column").format(geometry), code=ErrorCode.INVALID_ARGUMENT
        )
    primary = geometry if geometry is not None else (geoms[0][0] if geoms else None)

    fields: list[FieldPlan] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for name, source_type in columns:
        if name in seen:
            raise GeoDuckError(
                tr("Repeated column name: «{0}»").format(name), code=ErrorCode.INVALID_ARGUMENT
            )
        seen.add(name)
        if is_geom(name, source_type):
            if name != primary:
                warnings.append(tr("Column «{0}» skipped (secondary geometry)").format(name))
            continue
        plan = plan_field(name, source_type)
        fields.append(plan)
        if plan.note:
            warnings.append(tr("Column «{0}» ({1}) {2}").format(name, source_type, plan.note))

    select = [f"{f.expression} AS {quote_identifier(f.name)}" for f in fields]
    geom = None
    flag = None
    if primary is not None:
        geom = _geometry(primary, types[primary], marked.get(primary))
        read = geometry_read_sql(primary, geom.format)
        select.append(f"{read} AS {quote_identifier(primary)}")
        if geom.format is not GeometryFormat.GEOMETRY:
            col = quote_identifier(primary)
            flag = UNREADABLE
            select.append(f"({col} IS NOT NULL AND {read} IS NULL) AS {quote_identifier(flag)}")
    body = strip_terminator(inner_sql)
    sql = f"SELECT {', '.join(select) or '*'} FROM (\n{body}\n) AS __geoduck_q"  # \n: ends a final `--`  # nosec B608
    candidates = tuple((n, fmt) for n, t in columns if (fmt := candidate_format(t)) is not None)
    return LoadPlan(
        sql,
        tuple(fields),
        geom,
        tuple(warnings),
        tuple(_geometry(n, t, marked.get(n)) for n, t in geoms),
        candidates,
        flag,
    )


def strip_terminator(sql: str) -> str:
    """Removes the final `;` and spaces, so the query can be used as a subquery."""
    text = sql.strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise GeoDuckError(tr("The query is empty"), code=ErrorCode.INVALID_ARGUMENT)
    return text


def unreadable_warning(geometry: GeometryColumn, count: int) -> str:
    """Notice of unreadable geometries in a marked column (spatial-spec §3, §9)."""
    return tr("{0} unreadable geometries in «{1}» ({2}): shown without geometry").format(
        count, geometry.name, geometry.format.value.upper()
    )


def unreadable_error(geometry: GeometryColumn, row: int) -> GeoDuckError:
    """Error of a copy with an unreadable geometry: nothing is published (spatial-spec §3)."""
    return GeoDuckError(
        tr("Unreadable geometry in column «{0}» ({1}), row {2}: nothing was loaded").format(
            geometry.name, geometry.format.value.upper(), row
        ),
        code=ErrorCode.INVALID_ARGUMENT,
    )


def missing_crs_warning(geometry: GeometryColumn | None, override: str | None) -> str:
    """Notice of a layer without CRS (spatial-spec §4): keeps the declared text QGIS does not recognize."""
    declared = geometry.declared_crs if geometry is not None else None
    if override is None and declared:
        return tr("CRS «{0}» not recognized by QGIS: no CRS assigned").format(declared)
    return tr("No CRS assigned")


#: ISO type codes (`code % 1000`) of each geometry family (spatial-spec §6; F-92).
FAMILY_CODES: dict[str, tuple[int, ...]] = {
    "Point": (1, 4),
    "LineString": (2, 5, 8, 9, 11),  # also CircularString, CompoundCurve, MultiCurve
    "Polygon": (3, 6, 10, 12, 15, 16, 17),  # also CurvePolygon, MultiSurface, surfaces
    "GeometryCollection": (7,),
}


def wkb_family(code: int) -> str:
    """Family of an ISO WKB type code (with or without Z/M)."""
    base = code % 1000
    return next((name for name, codes in FAMILY_CODES.items() if base in codes), "GeometryCollection")


def family_code_sql(geometry: str) -> str:
    """ISO type code `% 1000` of a GEOMETRY expression, read from the `ST_AsWKB` header (DuckDB core,
    always little-endian: F-92). NULL if the geometry is NULL."""
    h = f"hex(ST_AsWKB({geometry}))"
    return f"(('0x' || substr({h}, 5, 2) || substr({h}, 3, 2))::INTEGER % 1000)"


def family_filter_sql(geometry: str, family: str) -> str:
    """SQL condition: the geometry is of the family (filter pushed down to DuckDB, without `spatial`)."""
    codes = FAMILY_CODES.get(family)
    if codes is None:
        raise GeoDuckError(
            tr("Unknown geometry family: «{0}»").format(family), code=ErrorCode.INVALID_ARGUMENT
        )
    return f"{family_code_sql(geometry)} IN ({', '.join(str(c) for c in codes)})"
