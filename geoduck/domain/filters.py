# SPDX-License-Identifier: GPL-2.0-or-later
"""Result filters (#144, item 36; workspace-pro-spec §4): from what the user writes to the SQL DuckDB
runs page by page.

No Qt or DuckDB. Three forms, combined with AND:

- **the box of each column** (filter row under the headers), one per column, with a chip:
  - text: contains (`norte`);
  - comparisons: `>50`, `=Sur`, `10..50` (between, inclusive);
  - empty values: `empty` / `not empty` (also in Spanish);
  - regular expressions: `/…/` or `/…/i` (`regexp_matches`);
  - SQL starting with an operator: `> 50 AND < 100`, `IN (1, 5)`, `LIKE 'a%'`, `BETWEEN 1 AND 9`,
    `IS NULL`, `NOT IN (…)`. Each part joined with AND or OR starts with its operator and gets the column
    in front.
- **right-click on cells** (`cell_filters`): filter or exclude those values, greater or less, empty ones;
  what concerns a single column is written in its box; excluding values of several columns at once is a
  separate condition (`NOT (…)`), which the grid writes in the `WHERE` bar.
- **the `WHERE` bar**: a free SQL condition.

The user's SQL goes as it is (it is their session), but always as **a single condition**: no `;`, no
comments and with balanced parentheses and quotes, so it never changes the page, order or total GeoDuck
asks for around it. DuckDB validates the rest (the interface asks it before applying it).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier, quote_string_literal

#: Words for «empty» and «not empty» (in both languages: the box accepts both).
EMPTY_WORDS = ("vacío", "vacio", "empty")
NOT_EMPTY_WORDS = ("no vacío", "no vacio", "not empty", "non empty")

_NUMBER = re.compile(r"^[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?$")
_REGEX = re.compile(r"^/(.*)/(i?)$", re.DOTALL)
_RANGE = re.compile(r"^(?P<low>[^.\s]\S*?)\s*\.\.\s*(?P<high>\S+)$")
#: Operators a part can start with (the longest first).
_OPERATOR = re.compile(
    r"^(?P<op>>=|<=|<>|!=|==|=|>|<|"
    r"(?:NOT\s+)?(?:IN|LIKE|ILIKE|GLOB|BETWEEN|SIMILAR\s+TO)\b|"
    r"IS\s+(?:NOT\s+)?DISTINCT\s+FROM\b|IS\b)\s*(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_COMPARE = frozenset({"=", "==", "<>", "!=", ">", "<", ">=", "<="})
#: Words that are not a value to quote after `=` / `>`…
_KEYWORDS = frozenset({"NULL", "TRUE", "FALSE"})


class FilterError(ValueError):
    """The box or the `WHERE` bar cannot be used as they are; `message` says why (translated)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Condition:
    """A condition ready for the `WHERE`, with its text for the chip. `column`: the column of its box, or
    empty (`WHERE` bar, exclusion over several columns)."""

    sql: str
    label: str
    column: str = ""


def is_number(text: str) -> bool:
    return bool(_NUMBER.match(text.strip()))


def _literal(text: str) -> str:
    """A value written by the user as an SQL literal: numbers as they are, the rest quoted (DuckDB casts it
    to the column type: `kwh > '50'` compares numbers, `fecha > '2024-01-01'` dates)."""
    value = text.strip()
    return value if is_number(value) else quote_string_literal(value)


def check_sql(text: str) -> str:
    """The user's SQL as a single condition: no `;`, no comments and with balanced parentheses and quotes
    (outside the quotes). Returns the text without spaces at the edges."""
    depth = 0
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                if i + 1 < len(text) and text[i + 1] == quote:  # '' inside a string
                    i += 2
                    continue
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == ";":
            raise FilterError(tr("Only one condition: without «;»"))
        elif text.startswith("--", i) or text.startswith("/*", i):
            raise FilterError(tr("Comments are not allowed in a filter"))
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise FilterError(tr("A «)» has no «(»"))
        i += 1
    if quote:
        raise FilterError(tr("A quote is not closed"))
    if depth:
        raise FilterError(tr("A «(» is not closed"))
    return text.strip()


def _split_top(text: str) -> list[tuple[str, str]]:
    """Parts joined by AND or OR outside parentheses and quotes: `[(joiner, part), …]` (the first with an
    empty joiner). `BETWEEN a AND b` is not split."""
    parts: list[tuple[str, str]] = []
    joiner, start, depth, quote, i = "", 0, 0, "", 0
    between = False
    upper = text.upper()
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            match = re.match(r"\s+(AND|OR)\s+", upper[i:]) if ch.isspace() else None
            if match:
                word = match.group(1)
                if word == "AND" and between:
                    between = False  # the AND of BETWEEN a AND b
                else:
                    parts.append((joiner, text[start:i].strip()))
                    joiner = word
                    start = i + match.end()
                    i = start
                    continue
            elif re.match(r"BETWEEN\b", upper[i:]) and (i == 0 or not upper[i - 1].isalnum()):
                between = True
        i += 1
    parts.append((joiner, text[start:].strip()))
    return parts


def _operator_part(column: str, part: str) -> tuple[str, str]:
    """`> 50` → (`"kwh" > 50`, `kwh > 50`). A bare value after a comparison (`=Sur`) is quoted."""
    match = _OPERATOR.match(part)
    if match is None:
        raise FilterError(tr("Each part joined with AND or OR must start with an operator (=, >, IN, LIKE…)"))
    op = re.sub(r"\s+", " ", match.group("op").upper())
    rest = match.group("rest").strip()
    if op in _COMPARE:
        if not rest:
            raise FilterError(tr("A value is missing after «{}»").format(op))
        bare = not re.search(r"['\"()\s]", rest) and rest.upper() not in _KEYWORDS
        value = _literal(rest) if bare else rest
        op = "=" if op == "==" else op
        return f"{quote_identifier(column)} {op} {value}", f"{column} {op} {rest}"
    if not rest and op not in ("IS",):
        raise FilterError(tr("A value is missing after «{}»").format(op))
    return f"{quote_identifier(column)} {op} {rest}".rstrip(), f"{column} {op} {rest}".rstrip()


def box_condition(column: ColumnInfo, text: str) -> Condition | None:  # noqa: PLR0911 - one per form
    """The filter box of `column` (filter row under the headers). `None` if it is empty."""
    raw = text.strip()
    if not raw:
        return None
    name = column.name
    col = quote_identifier(name)
    textual = _is_text(column.data_type)
    lowered = raw.lower()
    if lowered in EMPTY_WORDS or lowered == tr("empty").lower():
        sql = f"({col} IS NULL OR CAST({col} AS VARCHAR) = '')" if textual else f"{col} IS NULL"
        return Condition(sql, tr("{}: empty").format(name), name)
    if lowered in NOT_EMPTY_WORDS or lowered == tr("not empty").lower():
        sql = f"({col} IS NOT NULL AND CAST({col} AS VARCHAR) <> '')" if textual else f"{col} IS NOT NULL"
        return Condition(sql, tr("{}: not empty").format(name), name)
    regex = _REGEX.match(raw)
    if regex:
        pattern, flags = regex.group(1), regex.group(2)
        if not pattern:
            raise FilterError(tr("The regular expression is empty"))
        options = ", 'i'" if flags else ""
        sql = f"regexp_matches(CAST({col} AS VARCHAR), {quote_string_literal(pattern)}{options})"
        return Condition(sql, f"{name} ~ {raw}", name)
    if _OPERATOR.match(raw):
        check_sql(raw)
        parts = []
        labels = []
        for joiner, part in _split_top(raw):
            sql, label = _operator_part(name, part)
            parts.append(f"{joiner} {sql}" if joiner else sql)
            labels.append(f"{joiner} {label}" if joiner else label)
        return Condition("(" + " ".join(parts) + ")", " ".join(labels), name)
    span = _RANGE.match(raw)
    if span:
        low, high = _literal(span.group("low")), _literal(span.group("high"))
        return Condition(f"{col} BETWEEN {low} AND {high}", f"{name} {raw}", name)
    value = quote_string_literal(raw)
    sql = f"contains(lower(CAST({col} AS VARCHAR)), lower({value}))"
    return Condition(sql, tr("{0} contains «{1}»").format(name, raw), name)


def where_condition(text: str) -> Condition | None:
    """The `WHERE` bar: a free SQL condition (DuckDB validates it). `None` if it is empty."""
    raw = check_sql(text)
    if not raw:
        return None
    flat = " ".join(raw.split())  # the chip, on one line even if the condition has several
    short = flat if len(flat) <= 40 else flat[:39] + "…"
    return Condition(f"({raw})", "SQL: " + short)


# -- right-click on cells ----------------------------------------------------------------------------

FILTER, EXCLUDE, GREATER, LESS, ONLY_EMPTY, NO_EMPTY = "filter", "exclude", "gt", "lt", "empty", "not_empty"
CONTAINS, NOT_CONTAINS, GREATER_EQ, LESS_EQ, BETWEEN = "contains", "not_contains", "ge", "le", "between"
_EDGES = {GREATER: ">", LESS: "<", GREATER_EQ: ">=", LESS_EQ: "<=", BETWEEN: "BETWEEN"}


def _value_text(value: object) -> str:
    """A cell value as a literal for the box: numbers as they are, the rest quoted."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    return quote_string_literal(str(value))


def textual(column: ColumnInfo) -> bool:
    """«Contains» makes sense: text columns."""
    return _is_text(column.data_type)


def _like_text(value: object) -> str:
    """`ILIKE '%value%'`, with `%`, `_` and `\\` of the value escaped (then with `ESCAPE`)."""
    raw = str(value)
    escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    literal = quote_string_literal("%" + escaped + "%")
    return f"ILIKE {literal}" + (" ESCAPE '\\'" if escaped != raw else "")


def comparable(column: ColumnInfo) -> bool:
    """Greater and less make sense: numbers and dates or times."""
    kind = column.data_type.upper()
    return _is_number_type(kind) or any(word in kind for word in ("DATE", "TIME", "INTERVAL"))


def cell_filters(
    cells: Sequence[tuple[ColumnInfo, object]], action: str
) -> tuple[dict[str, str], Condition | None]:
    """Right-click on one or several cells (#144, item 36). Returns the new text of the box of each column
    touched and, when excluding values of several columns at once, the separate condition (`NOT (…)`).

    - filter: one column with a value `= v`; with several, `IN (…)`; different columns, each its own (AND);
    - exclude: `IS DISTINCT FROM v` or `IS NULL OR NOT IN (…)` (empty rows are not lost); with several
      columns, `NOT (a = x AND b = y)`;
    - greater or less (or equal) than the value and «between» (one column, numbers and dates; «between»
      leaves the box with `BETWEEN v AND ` to write the other end);
    - contains or does not contain (one text column, case-insensitive; «does not contain» keeps the empty
      ones); only empty; without empty.
    """
    by_column: dict[str, tuple[ColumnInfo, list[object]]] = {}
    for column, value in cells:
        values = by_column.setdefault(column.name, (column, []))[1]
        if value not in values:
            values.append(value)
    if not by_column:
        return {}, None
    if action in (ONLY_EMPTY, NO_EMPTY):
        word = tr("empty") if action == ONLY_EMPTY else tr("not empty")
        return dict.fromkeys(by_column, word), None
    if action in _EDGES or action in (CONTAINS, NOT_CONTAINS):
        if len(by_column) != 1:
            raise FilterError(tr("Choose cells of one column"))
        name, (_column, values) = next(iter(by_column.items()))
        text = _edge_text(values, action) if action in _EDGES else _contains_text(values, action)
        return {name: text}, None
    if action == FILTER:
        return {name: _in_text(values) for name, (_c, values) in by_column.items()}, None
    if action == EXCLUDE and len(by_column) == 1:
        name, (_c, values) = next(iter(by_column.items()))
        return {name: _not_in_text(values)}, None
    if action == EXCLUDE:
        parts = []
        labels = []
        for column, values in by_column.values():
            condition = box_condition(column, _in_text(values))
            assert condition is not None
            parts.append(condition.sql)
            labels.append(condition.label)
        sql = "NOT coalesce(" + " AND ".join(parts) + ", false)"
        return {}, Condition(sql, tr("not ({})").format(tr(" and ").join(labels)))
    raise ValueError(f"unknown action: {action!r}")


def _edge_text(values: list[object], action: str) -> str:
    present = [v for v in values if v is not None]
    if not present:
        raise FilterError(tr("An empty cell has no value to compare"))
    upper = action in (GREATER, GREATER_EQ)
    edge = max(present) if upper else min(present)  # type: ignore[type-var]
    text = _EDGES[action] + " " + _value_text(edge)
    return text + (" AND " if action == BETWEEN else "")


def _contains_text(values: list[object], action: str) -> str:
    likes = [_like_text(v) for v in values if v is not None and str(v) != ""]
    if not likes:
        raise FilterError(tr("An empty cell has no text to look for"))
    if action == CONTAINS:
        return " OR ".join(likes)
    return "IS NULL OR " + " AND ".join("NOT " + like for like in likes)


def _in_text(values: list[object]) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return tr("empty")
    text = (
        "= " + _value_text(present[0])
        if len(present) == 1
        else "IN (" + ", ".join(_value_text(v) for v in present) + ")"
    )
    return text + (" OR IS NULL" if len(present) < len(values) else "")


def _not_in_text(values: list[object]) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return tr("not empty")
    if len(present) == 1:
        text = "IS DISTINCT FROM " + _value_text(present[0])
    else:
        text = "IS NULL OR NOT IN (" + ", ".join(_value_text(v) for v in present) + ")"
    return text if len(present) == len(values) else text.replace("IS NULL OR ", "") + " AND IS NOT NULL"


def preview(cells: Sequence[tuple[ColumnInfo, object]], action: str) -> str:
    """The exact condition the menu shows before applying it («zona = 'Sur' and tipo = 'Comercial'»)."""
    try:
        boxes, extra = cell_filters(cells, action)
    except FilterError as exc:
        return exc.message
    if action == BETWEEN:  # half written: the user puts in the other end
        name, text = next(iter(boxes.items()))
        return f"{name} {text}…"
    if extra is not None:
        return extra.label
    columns = {column.name: column for column, _value in cells}
    labels = []
    for name, text in boxes.items():
        condition = box_condition(columns[name], text)
        if condition is not None:
            labels.append(condition.label)
    return tr(" and ").join(labels)


_TEXT_TYPE = re.compile(r"^(VARCHAR|TEXT|STRING|CHAR|BPCHAR|UUID|ENUM)", re.IGNORECASE)
_NUMBER_TYPE = re.compile(
    r"^(TINYINT|SMALLINT|INTEGER|INT|BIGINT|HUGEINT|UTINYINT|USMALLINT|UINTEGER|UBIGINT|UHUGEINT|"
    r"FLOAT|REAL|DOUBLE|DECIMAL|NUMERIC)",
    re.IGNORECASE,
)


def _is_text(data_type: str) -> bool:
    return bool(_TEXT_TYPE.match(data_type.strip()))


def _is_number_type(data_type: str) -> bool:
    return bool(_NUMBER_TYPE.match(data_type.strip()))


def is_numeric_type(data_type: str) -> bool:
    return _is_number_type(data_type)
