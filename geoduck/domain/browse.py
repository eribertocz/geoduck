# SPDX-License-Identifier: GPL-2.0-or-later
"""What the table tab shows: filters, search, sort and page (workspace-pro-spec §4; GD-WSP-003;
AT-WSP-003).

No Qt or DuckDB: builds the read-only SQL that DuckDB runs (a page of 100 rows, total apart) and the
equivalent SQL of «View SQL». Identifiers and values are quoted (`sql_text`, like all SQL GeoDuck
generates); unquoted user text is never run. Geometries are read as text (WKT): DuckDB 1.5 does not hand
the `GEOMETRY` type to Python.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.filters import Condition, box_condition, is_numeric_type, where_condition
from geoduck.domain.i18n import N_, tr
from geoduck.domain.i18n import number as number_text
from geoduck.domain.sql_text import quote_identifier, quote_string_literal

#: Rows per page (no selector).
PAGE = 100
#: Characters of a geometry in the grid (the row detail reads it whole).
GEOMETRY_PREVIEW = 2000

EQ, NE, GT, GE, LT, LE = "=", "<>", ">", ">=", "<", "<="
CONTAINS, STARTS, IS_NULL, NOT_NULL = "contains", "starts", "null", "not_null"
#: Operators in menu order, with their text in the chip.
OPERATORS: tuple[tuple[str, str], ...] = (
    (EQ, "="),
    (NE, "≠"),
    (GT, ">"),
    (GE, "≥"),
    (LT, "<"),
    (LE, "≤"),
    (CONTAINS, N_("contains")),
    (STARTS, N_("starts with")),
    (IS_NULL, "IS NULL"),
    (NOT_NULL, "IS NOT NULL"),
)
#: Operators without a value.
UNARY = frozenset({IS_NULL, NOT_NULL})
_TEXT = re.compile(r"^(VARCHAR|TEXT|STRING|CHAR|BPCHAR|UUID|ENUM)", re.IGNORECASE)


def is_text(data_type: str) -> bool:
    return bool(_TEXT.match(data_type.strip()))


def operator_text(op: str) -> str:
    return tr(dict(OPERATORS)[op])


@dataclass(frozen=True)
class Filter:
    """A chip: «column operator value». They are combined with AND."""

    column: str
    op: str
    value: str = ""

    def __post_init__(self) -> None:
        if self.op not in dict(OPERATORS):
            raise ValueError(f"unknown operator: {self.op!r}")

    def sql(self) -> str:
        col = quote_identifier(self.column)
        if self.op == IS_NULL:
            return f"{col} IS NULL"
        if self.op == NOT_NULL:
            return f"{col} IS NOT NULL"
        value = quote_string_literal(self.value)
        if self.op == CONTAINS:
            return f"contains(lower(CAST({col} AS VARCHAR)), lower({value}))"
        if self.op == STARTS:
            return f"starts_with(lower(CAST({col} AS VARCHAR)), lower({value}))"
        # A text literal is cast to the column type (DuckDB): «> '50'» compares numbers
        return f"{col} {self.op} {value}"

    @property
    def label(self) -> tuple[str, str, str]:
        """The three parts of the chip: column, operator and value (empty if it has none)."""
        return self.column, operator_text(self.op), "" if self.op in UNARY else self.value


@dataclass(frozen=True)
class Browse:
    """A table or view with its filters, search and sort. `columns`: the table's, in order."""

    database: str
    schema: str
    name: str
    columns: tuple[ColumnInfo, ...]
    filters: tuple[Filter, ...] = ()
    search: str = ""
    #: `(column, ascending)` or `None` (insertion order, which DuckDB keeps).
    order: tuple[str, bool] | None = None
    #: It is a table (it has `rowid`). When sorting, ties are broken with `rowid` (in a view, with the
    #: other columns): without that, pages of repeated values could repeat or skip rows.
    has_rowid: bool = True
    #: The filter box of each column (#144): `(column, text)`, only those with text.
    boxes: tuple[tuple[str, str], ...] = ()
    #: Separate conditions: exclude values of several columns at once (right-click).
    extra: tuple[Condition, ...] = ()
    #: The `WHERE` bar (free SQL, already validated by DuckDB).
    where: str = ""
    #: The result of a query instead of a table (#144): its SQL, which is wrapped in a subquery.
    subquery: str = ""

    @property
    def source(self) -> str:
        if self.subquery:
            return f"({self.subquery}) AS geoduck_q"
        return ".".join(quote_identifier(part) for part in (self.database, self.schema, self.name))

    def box(self, column: str) -> str:
        """The text of the box of `column` (empty if it has none)."""
        return dict(self.boxes).get(column, "")

    def with_box(self, column: str, text: str) -> Browse:
        """The box of `column` with `text` (empty removes it). Keeps the column order."""
        boxes = dict(self.boxes)
        if text.strip():
            boxes[column] = text.strip()
        else:
            boxes.pop(column, None)
        order = [c.name for c in self.columns]
        ranked = sorted(boxes.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order))
        return replace(self, boxes=tuple(ranked))

    def with_extra(self, condition: Condition) -> Browse:
        return replace(self, extra=(*self.extra, condition))

    def without_extra(self, index: int) -> Browse:
        return replace(self, extra=self.extra[:index] + self.extra[index + 1 :])

    def with_where(self, text: str) -> Browse:
        return replace(self, where=text.strip())

    def cleared(self) -> Browse:
        """Without any filter (the sort stays)."""
        return replace(self, filters=(), search="", boxes=(), extra=(), where="")

    @property
    def filtered(self) -> bool:
        return bool(self.filters or self.search or self.boxes or self.extra or self.where)

    def box_conditions(self) -> list[Condition]:
        """The boxes as conditions (a box that is no longer understood does not filter: the interface does
        not let it in)."""
        columns = {c.name: c for c in self.columns}
        out = []
        for name, text in self.boxes:
            column = columns.get(name)
            if column is None:
                continue
            try:
                condition = box_condition(column, text)
            except ValueError:
                continue
            if condition is not None:
                out.append(condition)
        return out

    def with_filter(self, item: Filter) -> Browse:
        return replace(self, filters=(*self.filters, item))

    def without_filter(self, index: int) -> Browse:
        return replace(self, filters=self.filters[:index] + self.filters[index + 1 :])

    def with_search(self, text: str) -> Browse:
        return replace(self, search=text.strip())

    def next_order(self, column: str) -> Browse:
        """Click on the header: ascending, descending, no sort."""
        if self.order is None or self.order[0] != column:
            return replace(self, order=(column, True))
        if self.order[1]:
            return replace(self, order=(column, False))
        return replace(self, order=None)

    def conditions(self) -> list[str]:
        found = [f.sql() for f in self.filters]
        found += [c.sql for c in self.box_conditions()]
        found += [c.sql for c in self.extra]
        if self.where:
            where = where_condition(self.where)
            if where is not None:
                found.append(where.sql)
        texts = [c for c in self.columns if is_text(c.data_type)]
        if self.search and texts:
            value = quote_string_literal(self.search)
            found.append(
                "("
                + " OR ".join(f"contains(lower({quote_identifier(c.name)}), lower({value}))" for c in texts)
                + ")"
            )
        elif self.search:
            found.append("FALSE")  # without text columns, the search finds nothing
        return found

    def _where(self) -> str:
        conditions = self.conditions()
        return " WHERE " + " AND ".join(conditions) if conditions else ""

    def _order_by(self) -> str:
        if self.order is None:
            return ""
        column, ascending = self.order
        parts = [f"{quote_identifier(column)} {'ASC' if ascending else 'DESC'} NULLS LAST"]
        if self.has_rowid:
            parts.append("rowid")
        else:
            parts += [
                quote_identifier(c.name) for c in self.columns if c.name != column and not c.is_geometry
            ]
        return " ORDER BY " + ", ".join(parts)

    def _select_list(self, *, preview: bool) -> str:
        if not any(c.is_geometry for c in self.columns):
            return "*"
        parts = []
        for column in self.columns:
            name = quote_identifier(column.name)
            if column.is_geometry:  # as text: DuckDB 1.5 does not hand GEOMETRY to Python
                text = f"CAST({name} AS VARCHAR)"
                parts.append(
                    f"left({text}, {GEOMETRY_PREVIEW}) AS {name}" if preview else f"{text} AS {name}"
                )
            else:
                parts.append(name)
        return ", ".join(parts)

    @property
    def plain_table(self) -> bool:
        """A table without filters or sort: it can be read by position with `rowid` (performance-spec §9)."""
        return self.has_rowid and not self.subquery and not self.filtered and self.order is None

    def page_sql(self, offset: int, *, by_rowid: bool = False) -> str:
        """A block of `PAGE` rows from `offset`. With `by_rowid` (a table without filters or sort whose
        `rowid` values are consecutive, with no gaps), by position: it does not grow with the row, unlike
        `OFFSET`."""
        start = max(0, int(offset))
        if by_rowid and self.plain_table:
            return (
                f"SELECT {self._select_list(preview=True)} FROM {self.source}"  # nosec B608
                f" WHERE rowid >= {start} AND rowid < {start + PAGE} ORDER BY rowid"
            )
        return (
            f"SELECT {self._select_list(preview=True)} FROM {self.source}{self._where()}{self._order_by()}"  # nosec B608
            f" LIMIT {PAGE} OFFSET {start}"
        )

    def estimate_sql(self) -> str | None:
        """The total estimated instantly, from DuckDB's metadata (without reading rows); None if it is not a
        table without filters."""
        if not self.plain_table:
            return None
        return (
            "SELECT estimated_size FROM duckdb_tables() WHERE database_name = "  # nosec B608
            f"{quote_string_literal(self.database)} AND schema_name = {quote_string_literal(self.schema)}"
            f" AND table_name = {quote_string_literal(self.name)}"
        )

    def last_rowid_sql(self) -> str:
        """The last `rowid`: if it is the total minus one, there are no gaps and it reads by position."""
        return f"SELECT max(rowid) FROM {self.source}"  # nosec B608

    def row_sql(self, index: int) -> str:
        """A whole row (complete geometries) for the detail."""
        return (
            f"SELECT {self._select_list(preview=False)} FROM {self.source}{self._where()}{self._order_by()}"  # nosec B608
            f" LIMIT 1 OFFSET {max(0, int(index))}"
        )

    def count_sql(self) -> str:
        return f"SELECT count(*) FROM {self.source}{self._where()}"  # nosec B608

    def total_sql(self) -> str:
        """The total without filters («1 234 of 1 000 000 rows»)."""
        return f"SELECT count(*) FROM {self.source}"  # nosec B608

    def check_sql(self, condition: str) -> str:
        """Asks DuckDB whether a user condition is valid here, without reading rows."""
        return f"SELECT 1 FROM {self.source} WHERE {condition} LIMIT 0"  # nosec B608

    def copy_sql(self, columns: tuple[str, ...]) -> str:
        """Copy to the clipboard: all filtered and sorted rows of those columns, as text (no `LIMIT`: DuckDB
        writes it)."""
        chosen = [c for c in self.columns if c.name in columns] or list(self.columns)
        names = ", ".join(
            f"CAST({quote_identifier(c.name)} AS VARCHAR) AS {quote_identifier(c.name)}" for c in chosen
        )
        return f"SELECT {names} FROM {self.source}{self._where()}{self._order_by()}"  # nosec B608

    def summary_sql(self, column: ColumnInfo) -> str:
        """Summary of a column (#144, item 11), over all filtered rows: sum, average, minimum, maximum and
        nulls in a numeric column; minimum, maximum and nulls in the others (the geometry, nulls)."""
        col = quote_identifier(column.name)
        nulls = f"count(*) FILTER (WHERE {col} IS NULL)"
        if column.is_geometry:
            parts = ["NULL", "NULL", "NULL", "NULL", nulls]
        elif is_numeric_type(column.data_type):
            parts = [f"sum({col})", f"avg({col})", f"min({col})", f"max({col})", nulls]
        else:
            parts = ["NULL", "NULL", f"CAST(min({col}) AS VARCHAR)", f"CAST(max({col}) AS VARCHAR)", nulls]
        return f"SELECT {', '.join(parts)} FROM {self.source}{self._where()}"  # nosec B608

    def display_sql(self) -> str:
        """«View SQL»: the equivalent query, readable."""
        lines = [f"SELECT *\nFROM {self.source}"]  # nosec B608
        conditions = self.conditions()
        if conditions:
            lines.append("WHERE " + "\n  AND ".join(conditions))
        if self.order is not None:
            lines.append(self._order_by().strip())
        return "\n".join(lines) + ";\n"


def structure_sql(database: str, schema: str, name: str) -> str:
    """«Structure»: the definition (`CREATE`) and approximate size, and the primary and unique keys, in rows
    `(kind, text, value, columns)`, from metadata only (`duckdb_tables`, `duckdb_views`,
    `duckdb_constraints`)."""
    db, sc, nm = (quote_string_literal(part) for part in (database, schema, name))
    where = f"database_name = {db} AND schema_name = {sc}"
    return (
        "SELECT 'definition' AS kind, sql AS text, estimated_size AS value, NULL::VARCHAR[] AS columns"  # nosec B608
        f" FROM duckdb_tables() WHERE {where} AND table_name = {nm}"
        " UNION ALL SELECT 'definition', sql, NULL, NULL"
        f" FROM duckdb_views() WHERE {where} AND view_name = {nm}"
        " UNION ALL SELECT 'key', constraint_type, NULL, constraint_column_names"
        f" FROM duckdb_constraints() WHERE {where} AND table_name = {nm}"
        " AND constraint_type IN ('PRIMARY KEY', 'UNIQUE')"
    )


def size_sql(database: str, schema: str, name: str) -> str:
    """Approximate size on disk of a table: the blocks it uses times the block size of its database. A table
    in memory, or not yet saved to disk, gives 0."""
    qualified = ".".join(quote_identifier(part) for part in (database, schema, name))
    return (
        "SELECT count(DISTINCT block_id) FILTER (WHERE persistent) * (SELECT any_value(block_size)"  # nosec B608
        f" FROM pragma_database_size() WHERE database_name = {quote_string_literal(database)})"
        f" FROM pragma_storage_info({quote_string_literal(qualified)})"
    )


def page_label(offset: int, shown: int, total: int | None, *, estimate: int | None = None) -> str:
    """«Rows 1–100 of 48 312» for what is visible; «of ≈ 48 300» with the estimated total and «of …» while
    counting. The same text in the table tab and in a query result (#170: continuous scrolling)."""
    if shown == 0:
        return tr("No rows")
    span = f"{number_text(offset + 1)}–{number_text(offset + shown)}"
    if total is None and estimate is not None:
        return tr("Rows {} of {}").format(span, "≈ " + number_text(estimate))
    if total is None:
        return tr("Rows {} of …").format(span)
    return tr("Rows {} of {}").format(span, number_text(total))


_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def geometry_summary(wkt: str, data_type: str) -> tuple[str, str, int]:
    """Type («POLYGON»), CRS (the one of the column type, e.g. `GEOMETRY('EPSG:4326')`; empty if none) and
    vertex count of a WKT geometry, for the row detail."""
    head, _, body = wkt.partition("(")
    words = head.upper().split()
    kind = words[0] if words else "GEOMETRY"
    flags = "".join(w for w in words[1:] if w in ("Z", "M", "ZM"))
    vertices = len(_NUMBER.findall(body)) // (2 + len(flags))
    found = re.search(r"\((.*)\)\s*$", data_type.strip())
    crs = found.group(1).strip().strip("'\"") if found else ""
    return kind, crs, vertices


# -- type icon in the header (`tipo-columna` mockup) ------------------------

#: Type families: the header shows only the name with a family icon; the full type goes
#: in the tooltip and in the row detail.
INTEGER, DECIMAL, TEXT, DATE, DATETIME, BOOLEAN, NESTED, BINARY, OTHER = (
    "integer", "decimal", "text", "date", "datetime", "boolean", "nested", "binary", "other",
)  # fmt: skip
#: Geometries, by what is on the page: points, lines, polygons or mixed (also with no rows).
POINT, LINE, POLYGON, MIXED = "point", "line", "polygon", "mixed"

_INTEGER_TYPE = re.compile(r"^U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?\b|^(INT\d+|UINTEGER|UBIGINT|UHUGEINT)\b")
_DECIMAL_TYPE = re.compile(r"^(DOUBLE|FLOAT\d*|REAL|DECIMAL|NUMERIC)\b")
_TEXT_TYPE = re.compile(r"^(VARCHAR|CHAR|BPCHAR|TEXT|STRING|UUID|ENUM)\b")
_DATETIME_TYPE = re.compile(r"^(TIMESTAMP|DATETIME|TIME|INTERVAL)\b")
_NESTED_TYPE = re.compile(r"^(STRUCT|MAP|UNION|JSON|LIST|ARRAY)\b")
_BINARY_TYPE = re.compile(r"^(BLOB|BYTEA|BINARY|VARBINARY|BIT|BITSTRING)\b")
_GEOMETRY_FAMILY = {
    "POINT": POINT,
    "MULTIPOINT": POINT,
    "LINESTRING": LINE,
    "MULTILINESTRING": LINE,
    "POLYGON": POLYGON,
    "MULTIPOLYGON": POLYGON,
}


def type_family(data_type: str) -> str:  # noqa: PLR0911 - one family per group of types
    """The family of a DuckDB type, for its icon: `INTEGER[]` or `STRUCT(…)` are `NESTED`."""
    kind = data_type.strip().upper()
    if kind.endswith("]") or _NESTED_TYPE.match(kind):
        return NESTED
    if _INTEGER_TYPE.match(kind):
        return INTEGER
    if _DECIMAL_TYPE.match(kind):
        return DECIMAL
    if _TEXT_TYPE.match(kind):
        return TEXT
    if _DATETIME_TYPE.match(kind):
        return DATETIME
    if kind.startswith("DATE"):
        return DATE
    if kind.startswith("BOOL"):
        return BOOLEAN
    if _BINARY_TYPE.match(kind):
        return BINARY
    return OTHER


def geometry_family(wkts: list[str | None]) -> str:
    """Points, lines or polygons if all geometries of the page are of that type (in WKT; nulls do not
    count); if they are mixed or there are none, `MIXED`. DuckDB only says «GEOMETRY», without the subtype."""
    found = set()
    for wkt in wkts:
        if not wkt:
            continue
        head = wkt.lstrip().split("(", 1)[0].split()
        found.add(_GEOMETRY_FAMILY.get(head[0].upper(), MIXED) if head else MIXED)
        if len(found) > 1:
            return MIXED
    return found.pop() if found else MIXED
