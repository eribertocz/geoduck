# SPDX-License-Identifier: GPL-2.0-or-later
"""Autocompletion: what to suggest and what to insert (G6 · E2, AT-SQL-007; sql-editor-spec §7). Without
DuckDB or Qt."""

import pytest

from geoduck.domain.catalog import (
    AccessMode,
    AttachedDatabase,
    CatalogObject,
    CatalogSnapshot,
    ColumnInfo,
    ObjectKind,
)
from geoduck.domain.completion import MAX_ITEMS, Kind, Vocabulary, blank_code, complete

ROOT = AttachedDatabase("memory", None, AccessMode.READ_WRITE, "memory")
SALES = AttachedDatabase("my sales", "/data/v.duckdb", AccessMode.READ_ONLY, "duckdb")
T, V = ObjectKind.TABLE, ObjectKind.VIEW
CATALOG = CatalogSnapshot(
    (ROOT, SALES),
    root="memory",
    default="memory",
    schemas=(("memory", "main"), ("memory", "census"), ("my sales", "main"), ("my sales", "south")),
    objects=(
        CatalogObject("memory", "main", "zones", T),
        CatalogObject("memory", "main", "summary", V),
        CatalogObject("memory", "census", "homes", T),
        CatalogObject("my sales", "south", "Orders", T),
        CatalogObject("temp", "main", "tmp", T, temporary=True),
    ),
)
ZONES = ("memory", "main", "zones")
COLUMNS = {
    ZONES: (ColumnInfo("id", "INTEGER", False), ColumnInfo("Name", "VARCHAR", True)),
    ("my sales", "south", "Orders"): (ColumnInfo("order", "INTEGER", True),),
}
VOCABULARY = Vocabulary(
    frozenset({"select", "from", "order"}), ("from", "select", "where"), ("sum", "st_area")
)


def suggest(before, after="", *, explicit=False, columns=COLUMNS, vocabulary=VOCABULARY, catalog=CATALOG):
    result = complete(
        before,
        catalog=catalog,
        columns=columns,
        vocabulary=vocabulary,
        text_after_cursor=after,
        explicit=explicit,
    )
    return result


def labels(result, kind=None):
    return [s.label for s in result.items if kind is None or s.kind is kind]


def test_after_an_alias_dot_only_the_columns_of_that_object():
    result = suggest("SELECT z.", " FROM zones z")
    assert result.prefix == "" and [(s.label, s.insert) for s in result.items] == [
        ("id", "id"),
        ("Name", '"Name"'),
    ]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("SELECT z.", " FROM zones AS z"),
        ("SELECT * FROM summary r JOIN zones z ON z.", ""),
        ("SELECT * FROM summary r, zones z WHERE z.", ""),
        ("UPDATE zones z SET z.", ""),
        ("SELECT zones.", " FROM zones"),
        ("SELECT main.zones.", ""),
        ("SELECT memory.main.zones.", ""),
    ],
)
def test_columns_by_alias_or_by_name(before, after):
    assert labels(suggest(before, after)) == ["id", "Name"]


def test_columns_of_the_tables_in_the_statement_come_first():
    result = suggest("SELECT ", " FROM zones", explicit=True)
    assert labels(result)[:2] == ["id", "Name"]
    assert {"zones", "summary", "tmp"} <= set(labels(result, Kind.TABLE) + labels(result, Kind.VIEW))
    assert "homes" not in labels(result)  # in another schema: with «census.»


def test_only_the_statement_at_the_cursor_counts():
    result = suggest("SELECT * FROM summary; SELECT ", " FROM zones; SELECT * FROM tmp", explicit=True)
    assert labels(result, Kind.COLUMN) == ["id", "Name"]


def test_schemas_of_a_database_and_objects_of_a_schema():
    assert labels(suggest('SELECT * FROM "my sales".')) == ["main", "south"]
    assert labels(suggest('SELECT * FROM "my sales".south.')) == ["Orders"]
    assert labels(suggest("SELECT * FROM census.")) == ["homes"]


def test_names_are_quoted_only_when_needed():
    result = suggest("SELECT p.", ' FROM "my sales".south."Orders" p')
    assert [(s.label, s.insert) for s in result.items] == [("order", '"order"')]  # keyword
    assert [s.insert for s in suggest('SELECT * FROM "my sales".south.').items] == ['"Orders"']  # uppercase
    databases = {s.label: s.insert for s in suggest("SELECT * FROM my").items}
    assert databases == {"my sales": '"my sales"'}


def test_prefix_filters_case_insensitively_and_keeps_group_order():
    result = suggest("SELECT * FROM zo")
    assert result.prefix == "zo" and labels(result) == ["zones"]
    result = suggest("SEL")
    assert [(s.label, s.insert, s.kind) for s in result.items] == [("SELECT", "SELECT", Kind.KEYWORD)]
    assert [s.insert for s in suggest("sel").items] == ["select"]  # as written
    assert labels(suggest("SELECT su")) == ["summary", "sum"]


@pytest.mark.parametrize(
    "before",
    [
        "SELECT 'zo",  # string
        "-- zo",  # line comment
        "/* zo",  # block comment
        'SELECT "zo',  # quoted identifier half-typed
        "SELECT * FROM z",  # a single character, unrequested
        "SELECT ",  # nothing typed, unrequested
    ],
)
def test_nothing_is_suggested_in_comments_strings_or_without_a_prefix(before):
    assert suggest(before) is None


def test_ctrl_space_suggests_even_without_a_prefix():
    assert suggest("SELECT ", explicit=True) is not None
    assert suggest("SELECT 'a", explicit=True) is None  # but never inside a string


def test_after_a_closed_comment_or_string_it_works_again():
    assert labels(suggest("SELECT 'a;b' /* x */ FROM zo")) == ["zones"]


def test_unknown_columns_are_reported_as_missing_not_invented():
    result = suggest("SELECT z.", " FROM zones z", columns={})
    assert result.items == () and result.missing == (ZONES,)
    result = suggest("SELECT ", " FROM zones", explicit=True, columns={})
    assert result.missing == (ZONES,) and "zones" in labels(result)


def test_without_catalog_or_vocabulary_the_editor_still_works():
    assert suggest("SEL", catalog=None, vocabulary=None).items == ()
    assert labels(suggest("SELECT * FROM zo", vocabulary=None)) == ["zones"]
    result = suggest("SELECT * FROM my", vocabulary=None)
    assert [s.insert for s in result.items] == ['"my sales"']  # not a keyword, quoted


def test_the_list_is_bounded():
    many = Vocabulary(functions=tuple(f"f{i:04d}" for i in range(1000)))
    assert len(suggest("SELECT f0", vocabulary=many).items) == MAX_ITEMS


def test_blanking_keeps_positions_and_quoted_identifiers():
    text = 'SELECT \'a;b\' -- x\n, "q""r" /* c */ FROM t'
    code, inside = blank_code(text)
    assert len(code) == len(text) and not inside
    assert ";" not in code and '"q""r"' in code and "FROM t" in code


def test_the_name_under_the_cursor_is_a_table_a_column_or_a_function():
    from geoduck.domain.completion import target_at

    def at(text, word, nth=0):
        offset = [i for i in range(len(text)) if text.startswith(word, i)][nth] + 1
        return target_at(text, offset, catalog=CATALOG, columns=COLUMNS, vocabulary=VOCABULARY)

    text = 'SELECT z.Name, id, ST_Area(g) FROM zones z JOIN "my sales".south."Orders" p ON true'
    table = at(text, "zones")
    assert (table.kind, table.source, text[table.start : table.end]) == (Kind.TABLE, ZONES, "zones")
    column = at(text, "Name")
    assert column.kind is Kind.COLUMN and column.source == ZONES and column.column.data_type == "VARCHAR"
    assert at(text, "id").column.name == "id"
    assert at(text, "ST_Area").kind is Kind.FUNCTION
    assert at(text, "Orders").source == ("my sales", "south", "Orders")
    assert at("SELECT 'zones' FROM t", "zones") is None  # inside a string
    assert at("SELECT nothing FROM zones", "nothing") is None
