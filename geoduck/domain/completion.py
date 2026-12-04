# SPDX-License-Identifier: GPL-2.0-or-later
"""SQL editor autocompletion (G6 · E2, GD-SQL-007, sql-editor-spec §7 «P1 in G6», AT-SQL-007).

Pure logic: from the text up to the cursor, the catalog snapshot, the columns already read and DuckDB's
vocabulary, it decides what to suggest and what text to insert. It never runs SQL or queries DuckDB: if
an object's columns are missing, it says so (`Completion.missing`) and the caller asks the worker for
them.

The text analysis only serves to suggest (comments, strings, aliases and the statement at the cursor);
execution still uses DuckDB's parser (sql-editor-spec §2).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

from geoduck.domain.catalog import TEMP_CATALOG, CatalogSnapshot, ColumnInfo, catalog_key
from geoduck.domain.sql_text import sql_name

#: Maximum suggestions in the list.
MAX_ITEMS = 200
#: Typed characters from which the list opens by itself (without Ctrl+Space).
AUTO_PREFIX = 2

Source = tuple[str, str, str]


class Kind(str, Enum):
    COLUMN = "column"
    TABLE = "table"
    VIEW = "view"
    SCHEMA = "schema"
    DATABASE = "database"
    FUNCTION = "function"
    KEYWORD = "keyword"


#: Order of the groups in the list: the most likely at that point first.
_ORDER = (Kind.COLUMN, Kind.TABLE, Kind.VIEW, Kind.SCHEMA, Kind.DATABASE, Kind.FUNCTION, Kind.KEYWORD)


@dataclass(frozen=True)
class Vocabulary:
    """DuckDB words of the session: `duckdb_keywords()` and `duckdb_functions()`."""

    #: Keywords that force quoting an identifier (all but `unreserved`).
    reserved: frozenset[str] = frozenset()
    #: All keywords.
    keywords: tuple[str, ...] = ()
    #: Function names (without `pragma`), without repeats.
    functions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Suggestion:
    #: What is shown in the list.
    label: str
    #: What is written in place of the prefix.
    insert: str
    kind: Kind


@dataclass(frozen=True)
class Completion:
    #: Typed text the suggestion replaces (it can be empty, e.g. after a `.`).
    prefix: str
    items: tuple[Suggestion, ...] = ()
    #: Objects whose columns would be needed and are not known yet.
    missing: tuple[Source, ...] = field(default_factory=tuple)


# -- analysis of the text up to the cursor --------------------------------------------------------------

_IDENT = r'(?:[A-Za-z_][A-Za-z0-9_$]*|"(?:[^"]|"")+")'
_CHAIN_AT_END = re.compile(rf"((?:{_IDENT}\s*\.\s*)*)([A-Za-z_][A-Za-z0-9_$]*)?$")
_PART = re.compile(_IDENT)
_QUALIFIED = rf"{_IDENT}(?:\s*\.\s*{_IDENT}){{0,2}}"
_FROM_ITEM = re.compile(
    rf"(?P<name>{_QUALIFIED})(?:\s+(?:AS\s+)?(?P<alias>{_IDENT}))?",
    re.IGNORECASE,
)
_FROM_START = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+", re.IGNORECASE)
#: Words that, after a name in FROM, are not its alias.
_NOT_ALIAS = frozenset(
    {
        "where", "join", "inner", "left", "right", "full", "cross", "natural", "on", "using", "group",
        "order", "limit", "offset", "having", "union", "except", "intersect", "window", "qualify",
        "set", "values", "select", "as", "positional", "asof", "anti", "semi", "lateral",
    }
)  # fmt: skip


def blank_code(text: str) -> tuple[str, bool]:
    """`text` with comments and strings replaced by spaces (same positions), and whether its end is inside a
    comment, a string or a quoted identifier (nothing is suggested there)."""
    out = list(text)
    i, n = 0, len(text)
    inside = False
    while i < n:
        c = text[i]
        if c == "-" and text.startswith("--", i):
            end = text.find("\n", i)
            end = n if end < 0 else end
            inside = end == n
        elif c == "/" and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            inside = end < 0
            end = n if end < 0 else end + 2
        elif c in "'\"":
            end = i + 1
            while True:
                end = text.find(c, end)
                if end < 0:
                    end, inside = n, True
                    break
                if text.startswith(c * 2, end):  # doubled quote: still inside
                    end += 2
                    continue
                end += 1
                break
            if c == '"':  # quoted identifiers are kept to read names and aliases
                i = end
                continue
        else:
            i += 1
            continue
        for j in range(i, end):
            if out[j] != "\n":
                out[j] = " "
        i = end
    return "".join(out), inside


def unquote(part: str) -> str:
    part = part.strip()
    if len(part) >= 2 and part[0] == part[-1] == '"':
        return part[1:-1].replace('""', '"')
    return part


def _statement_bounds(code: str, cursor: int) -> tuple[int, int]:
    """Statement at the cursor in the text already without comments or strings (the `;` left are real)."""
    start = code.rfind(";", 0, cursor) + 1
    end = code.find(";", cursor)
    return start, len(code) if end < 0 else end


def _references(statement: str) -> list[tuple[list[str], str | None]]:
    """FROM/JOIN/UPDATE/INTO objects of a statement: (name parts, alias)."""
    refs: list[tuple[list[str], str | None]] = []
    for start in _FROM_START.finditer(statement):
        pos = start.end()
        while True:
            match = _FROM_ITEM.match(statement, pos)
            if match is None:
                break
            parts = [unquote(p) for p in _PART.findall(match.group("name"))]
            alias = match.group("alias")
            end = match.end()
            if alias is not None and unquote(alias).casefold() in _NOT_ALIAS:
                alias, end = None, match.end("name")
            refs.append((parts, unquote(alias) if alias else None))
            rest = re.match(r"\s*,\s*", statement[end:])
            if rest is None:
                break
            pos = end + rest.end()
    return refs


# -- resolution against the catalog ---------------------------------------------------------------------


def _resolve_object(catalog: CatalogSnapshot, parts: list[str]) -> Source | None:
    """`[obj]`, `[schema, obj]` or `[database, schema, obj]` → (database, schema, obj), as DuckDB does: first
    the database in use and its `main` schema, then the temporary ones."""
    if not parts or len(parts) > 3:
        return None
    if len(parts) == 3:
        candidates = [(parts[0], parts[1], parts[2])]
    elif len(parts) == 2:
        candidates = [(catalog.default, parts[0], parts[1]), (parts[0], "main", parts[1])]
    else:
        candidates = [(catalog.default, "main", parts[0]), (TEMP_CATALOG, "main", parts[0])]
    for database, schema, name in candidates:
        for obj in catalog.objects:
            if (
                catalog_key(obj.database) == catalog_key(database)
                and obj.schema.casefold() == schema.casefold()
                and obj.name.casefold() == name.casefold()
            ):
                return (obj.database, obj.schema, obj.name)
    return None


def complete(
    text_before_cursor: str,
    *,
    catalog: CatalogSnapshot | None,
    columns: Mapping[Source, tuple[ColumnInfo, ...]],
    vocabulary: Vocabulary | None,
    text_after_cursor: str = "",
    explicit: bool = False,
) -> Completion | None:
    """Suggestions for the cursor. `None` if there is nothing to suggest there (comment, string, nothing
    typed without asking with Ctrl+Space…). `explicit`: asked with Ctrl+Space."""
    code, inside = blank_code(text_before_cursor)
    if inside:
        return None
    match = _CHAIN_AT_END.search(code)
    chain = match.group(1) if match else ""
    prefix = (match.group(2) if match else None) or ""
    qualifier = [unquote(p) for p in _PART.findall(chain)]
    if not explicit and not qualifier and len(prefix) < AUTO_PREFIX:
        return None
    full_code, _ = blank_code(text_before_cursor + text_after_cursor)
    start, end = _statement_bounds(full_code, len(text_before_cursor))
    builder = _Builder(catalog, columns, vocabulary, full_code[start:end])
    if catalog is not None and qualifier:
        builder.after_dot(catalog, qualifier)
    elif catalog is not None:
        builder.anywhere(catalog)
    if not qualifier and vocabulary is not None:
        builder.words(vocabulary, upper=prefix[:1].isupper())
    return Completion(prefix, _rank(builder.found, prefix), tuple(dict.fromkeys(builder.missing)))


@dataclass
class _Builder:
    catalog: CatalogSnapshot | None
    columns: Mapping[Source, tuple[ColumnInfo, ...]]
    vocabulary: Vocabulary | None
    statement: str
    found: list[Suggestion] = field(default_factory=list)
    missing: list[Source] = field(default_factory=list)

    def name(self, value: str) -> str:
        return sql_name(value, self.vocabulary.reserved if self.vocabulary is not None else None)

    def add_columns(self, source: Source | None) -> None:
        if source is None:
            return
        known = self.columns.get(source)
        if known is None:
            self.missing.append(source)
            return
        self.found.extend(Suggestion(c.name, self.name(c.name), Kind.COLUMN) for c in known)

    def add_objects(self, catalog: CatalogSnapshot, database: str, schema: str) -> None:
        for obj in catalog.objects_in(database, schema):
            self.found.append(Suggestion(obj.name, self.name(obj.name), _kind_of(obj.kind.value)))

    def add_schemas(self, catalog: CatalogSnapshot, database: str, *, skip_main: bool = False) -> None:
        self.found.extend(
            Suggestion(s, self.name(s), Kind.SCHEMA)
            for s in catalog.schemas_of(database)
            if not (skip_main and s == "main")
        )

    def anywhere(self, catalog: CatalogSnapshot) -> None:
        """Without a `.` before: columns of the statement's objects, visible unqualified objects, schemas of
        the database in use and databases."""
        for parts, _alias in _references(self.statement):
            self.add_columns(_resolve_object(catalog, parts))
        self.add_objects(catalog, catalog.default, "main")
        for obj in catalog.temporaries:
            self.found.append(Suggestion(obj.name, self.name(obj.name), _kind_of(obj.kind.value)))
        self.add_schemas(catalog, catalog.default, skip_main=True)
        self.found.extend(Suggestion(db.name, self.name(db.name), Kind.DATABASE) for db in catalog.databases)

    def after_dot(self, catalog: CatalogSnapshot, qualifier: list[str]) -> None:
        """After `x.` or `x.y.`: columns of an alias or an object, schemas of a database or objects of a
        schema."""
        if len(qualifier) == 1:
            wanted = qualifier[0].casefold()
            for parts, alias in _references(self.statement):
                if alias is not None and alias.casefold() == wanted:
                    self.add_columns(_resolve_object(catalog, parts))
                    return
            db = catalog.get(qualifier[0])
            if db is not None:
                self.add_schemas(catalog, db.name)
            for schema in catalog.schemas_of(catalog.default):
                if schema.casefold() == wanted:
                    self.add_objects(catalog, catalog.default, schema)
        elif len(qualifier) == 2 and (db := catalog.get(qualifier[0])) is not None:
            for schema in catalog.schemas_of(db.name):
                if schema.casefold() == qualifier[1].casefold():
                    self.add_objects(catalog, db.name, schema)
        self.add_columns(_resolve_object(catalog, qualifier))

    def words(self, vocabulary: Vocabulary, *, upper: bool) -> None:
        self.found.extend(Suggestion(f, f, Kind.FUNCTION) for f in vocabulary.functions)
        self.found.extend(
            Suggestion(word, word, Kind.KEYWORD)
            for word in (k.upper() if upper else k for k in vocabulary.keywords)
        )


def _kind_of(object_kind: str) -> Kind:
    return Kind.TABLE if object_kind == "TABLE" else Kind.VIEW


def _rank(found: list[Suggestion], prefix: str) -> tuple[Suggestion, ...]:
    """Those starting with the prefix (case-insensitive), by group and by name, without repeats."""
    needle = prefix.casefold()
    seen: set[tuple[str, Kind]] = set()
    kept: list[Suggestion] = []
    for item in found:
        key = (item.label.casefold(), item.kind)
        if key in seen or not item.label.casefold().startswith(needle):
            continue
        if needle and item.label.casefold() == needle and item.kind is Kind.KEYWORD:
            continue  # already typed in full
        seen.add(key)
        kept.append(item)
    kept.sort(key=lambda s: (_ORDER.index(s.kind), s.label.casefold()))
    return tuple(kept[:MAX_ITEMS])


# -- what is under the cursor (#146, item 30: information on hover and Ctrl+click) ---------------

_CHAIN = re.compile(rf"{_IDENT}(?:\s*\.\s*{_IDENT})*")


@dataclass(frozen=True)
class Target:
    """A name in the text: a table or view (`source`), a column (`source` and `column`, if known) or a
    function (`name`). `start`/`end`: the part of the name under the cursor."""

    kind: Kind
    start: int
    end: int
    name: str
    source: Source | None = None
    column: ColumnInfo | None = None


def target_at(  # noqa: PLR0911 - one case per kind of name
    text: str,
    offset: int,
    *,
    catalog: CatalogSnapshot | None,
    columns: Mapping[Source, tuple[ColumnInfo, ...]],
    vocabulary: Vocabulary | None,
) -> Target | None:
    """What the name at `offset` is (outside comments and strings), or `None` if unknown."""
    code, _ = blank_code(text)
    for chain in _CHAIN.finditer(code):
        if chain.start() > offset:
            return None
        if chain.end() < offset:
            continue
        parts = list(_PART.finditer(chain.group(0)))
        index = next(
            (
                i
                for i, p in enumerate(parts)
                if chain.start() + p.start() <= offset <= chain.start() + p.end()
            ),
            None,
        )
        if index is None:
            return None
        part = parts[index]
        start, end = chain.start() + part.start(), chain.start() + part.end()
        names = [unquote(p.group(0)) for p in parts[: index + 1]]
        name = names[-1]
        call = code[chain.end() :].lstrip().startswith("(") and len(parts) == 1
        if call:
            known = vocabulary.functions if vocabulary is not None else ()
            if name.casefold() in {f.casefold() for f in known}:
                return Target(Kind.FUNCTION, start, end, name)
            return None
        if catalog is None:
            return None
        source = _resolve_object(catalog, names)
        if source is not None:
            obj = next(o for o in catalog.objects if (o.database, o.schema, o.name) == source)
            return Target(_kind_of(obj.kind.value), start, end, name, source)
        bounds = _statement_bounds(code, offset)
        statement = code[bounds[0] : bounds[1]]
        return _column_target(
            catalog, columns=columns, statement=statement, names=names, start=start, end=end
        )
    return None


def _column_target(
    catalog: CatalogSnapshot,
    *,
    columns: Mapping[Source, tuple[ColumnInfo, ...]],
    statement: str,
    names: list[str],
    start: int,
    end: int,
) -> Target | None:
    """A column: of the table or alias that qualifies it, or of one of the statement's objects."""
    name = names[-1]
    references = _references(statement)
    sources: list[Source] = []
    if len(names) > 1:
        qualifier = names[:-1]
        for parts, alias in references:
            if len(qualifier) == 1 and alias is not None and alias.casefold() == qualifier[0].casefold():
                found = _resolve_object(catalog, parts)
                if found is not None:
                    sources.append(found)
        found = _resolve_object(catalog, qualifier)
        if found is not None:
            sources.append(found)
    else:
        sources = [s for s in (_resolve_object(catalog, parts) for parts, _a in references) if s is not None]
    for source in sources:
        for column in columns.get(source, ()):
            if column.name.casefold() == name.casefold():
                return Target(Kind.COLUMN, start, end, column.name, source, column)
    return None
