# SPDX-License-Identifier: GPL-2.0-or-later
"""Result filters without Qt or DuckDB (#144, item 36; `geoduck.domain.filters`)."""

from __future__ import annotations

import pytest

from geoduck.domain.browse import Browse
from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.filters import (
    EXCLUDE,
    FILTER,
    GREATER,
    LESS,
    NO_EMPTY,
    ONLY_EMPTY,
    FilterError,
    box_condition,
    cell_filters,
    check_sql,
    comparable,
    preview,
    where_condition,
)
from geoduck.domain.i18n import tr

ZONE = ColumnInfo("zone", "VARCHAR", None)
KIND = ColumnInfo("kind", "VARCHAR", None)
KWH = ColumnInfo("kwh", "DOUBLE", None)
DATE = ColumnInfo("date", "DATE", None)


@pytest.mark.parametrize(
    ("column", "text", "sql", "label"),
    [
        (ZONE, "north", """contains(lower(CAST("zone" AS VARCHAR)), lower('north'))""", None),
        (ZONE, "=South", """("zone" = 'South')""", "zone = South"),
        (KWH, ">50", '("kwh" > 50)', "kwh > 50"),
        (KWH, "> 50 AND < 100", '("kwh" > 50 AND "kwh" < 100)', "kwh > 50 AND kwh < 100"),
        (KWH, "10..50", '"kwh" BETWEEN 10 AND 50', "kwh 10..50"),
        (DATE, "2024-01-01..2024-12-31", """"date" BETWEEN '2024-01-01' AND '2024-12-31'""", None),
        (DATE, ">2024-01-01", """("date" > '2024-01-01')""", None),
        (ZONE, "/^cli/i", """regexp_matches(CAST("zone" AS VARCHAR), '^cli', 'i')""", "zone ~ /^cli/i"),
        (ZONE, "/o'k/", """regexp_matches(CAST("zone" AS VARCHAR), 'o''k')""", None),
        (KWH, "IN (1, 5)", '("kwh" IN (1, 5))', None),
        (ZONE, "like 'a%'", """("zone" LIKE 'a%')""", None),
        (KWH, "BETWEEN 1 AND 9 OR > 100", '("kwh" BETWEEN 1 AND 9 OR "kwh" > 100)', None),
        (KWH, "IS NULL", '("kwh" IS NULL)', None),
        (ZONE, "NOT IN ('a', 'b')", """("zone" NOT IN ('a', 'b'))""", None),
        (ZONE, "IS DISTINCT FROM 'South'", """("zone" IS DISTINCT FROM 'South')""", None),
        (ZONE, "island", """contains(lower(CAST("zone" AS VARCHAR)), lower('island'))""", None),
    ],
)
def test_the_filter_box_understands_text_comparisons_regex_and_sql(column, text, sql, label):
    condition = box_condition(column, text)
    assert condition is not None and condition.sql == sql and condition.column == column.name
    if label is not None:
        assert condition.label == label


def test_empty_values_are_written_in_sql_as_they_are():
    assert box_condition(KWH, "IS NULL").sql == '("kwh" IS NULL)'
    assert box_condition(KWH, "IS NOT NULL").label == "kwh IS NOT NULL"
    assert box_condition(ZONE, "IS NULL OR = ''").sql == """("zone" IS NULL OR "zone" = '')"""


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("> 1; DROP TABLE t", "Only one condition: without «;»"),
        ("> 1 -- y", "Comments are not allowed in a filter"),
        ("> 1 /* y */", "Comments are not allowed in a filter"),
        ("IN (1, 2", "A «(» is not closed"),
        ("> 1) OR (1 = 1", "A «)» has no «(»"),
        ("= 'South", "A quote is not closed"),
        ("> 50 AND 100", "Each part joined with AND or OR must start with an operator (=, >, IN, LIKE…)"),
        (">", "A value is missing after «{}»"),
        ("//", "The regular expression is empty"),
    ],
)
def test_one_condition_only_with_a_clear_reason(text, reason):
    with pytest.raises(FilterError) as error:
        box_condition(KWH, text)
    assert error.value.message.startswith(tr(reason).split("{")[0])


def test_the_where_bar_is_one_free_condition():
    assert box_condition(KWH, "") is None and where_condition("  ") is None
    condition = where_condition("zone = 'South' AND (kwh > 80 OR kwh IS NULL)")
    assert condition.sql == "(zone = 'South' AND (kwh > 80 OR kwh IS NULL))"
    assert condition.label.startswith("SQL: ") and condition.column == ""
    assert where_condition("x" * 80).label.endswith("…")
    with pytest.raises(FilterError):
        where_condition("1 = 1; SELECT 2")
    assert check_sql(" a = 'b;c' ") == "a = 'b;c'"  # a ; inside a string does not count


def test_right_click_filters_one_or_several_columns():
    boxes, extra = cell_filters([(ZONE, "South")], FILTER)
    assert boxes == {"zone": "= 'South'"} and extra is None
    boxes, _ = cell_filters([(ZONE, "South"), (ZONE, "North"), (ZONE, "South"), (KWH, 1.5)], FILTER)
    assert boxes == {"zone": "IN ('South', 'North')", "kwh": "= 1.5"}  # same column «or», different «and»
    boxes, _ = cell_filters([(ZONE, "South"), (ZONE, None)], FILTER)
    assert boxes == {"zone": "= 'South' OR IS NULL"}
    assert box_condition(ZONE, boxes["zone"]).sql == """("zone" = 'South' OR "zone" IS NULL)"""


def test_excluding_keeps_empty_rows_and_several_columns_go_together():
    boxes, extra = cell_filters([(ZONE, "South")], EXCLUDE)
    assert boxes == {"zone": "IS DISTINCT FROM 'South'"} and extra is None
    boxes, _ = cell_filters([(ZONE, "South"), (ZONE, "Este")], EXCLUDE)
    assert box_condition(ZONE, boxes["zone"]).sql == """("zone" IS NULL OR "zone" NOT IN ('South', 'Este'))"""
    boxes, extra = cell_filters([(ZONE, "South"), (KIND, "Commercial")], EXCLUDE)
    assert boxes == {}
    assert extra.sql == """NOT coalesce(("zone" = 'South') AND ("kind" = 'Commercial'), false)"""
    assert extra.label == "NOT (zone = 'South' AND kind = 'Commercial')"


def test_greater_less_and_empties():
    assert cell_filters([(KWH, 3.0), (KWH, 7.5)], GREATER)[0] == {"kwh": "> 7.5"}
    assert cell_filters([(KWH, 3), (KWH, 7)], LESS)[0] == {"kwh": "< 3"}
    with pytest.raises(FilterError):
        cell_filters([(KWH, 3), (DATE, "2024-01-01")], GREATER)
    assert cell_filters([(ZONE, "a"), (KWH, 1)], ONLY_EMPTY)[0] == {
        "zone": "IS NULL OR = ''",
        "kwh": "IS NULL",
    }
    assert cell_filters([(ZONE, "a")], NO_EMPTY)[0] == {"zone": "IS NOT NULL AND <> ''"}
    assert comparable(KWH) and comparable(DATE) and not comparable(ZONE)


def test_the_menu_shows_the_exact_condition_before_applying_it():
    text = preview([(ZONE, "South"), (KIND, "Commercial")], FILTER)
    assert text == "zone = 'South' AND kind = 'Commercial'"
    assert preview([(ZONE, "South"), (KIND, "x")], EXCLUDE).startswith("NOT (")


def test_browse_combines_boxes_extra_where_and_paging():
    columns = (ZONE, KWH)
    browse = Browse("memory", "main", "t", columns).with_box("kwh", ">50").with_box("zone", "=South")
    assert browse.boxes == (("zone", "=South"), ("kwh", ">50"))  # in column order
    browse = browse.with_where("kwh < 90").with_extra(cell_filters([(ZONE, "a"), (KWH, 1)], EXCLUDE)[1])
    assert browse.filtered and browse.box("zone") == "=South"
    sql = browse.page_sql(0)
    assert (
        """WHERE ("zone" = 'South') AND ("kwh" > 50) AND NOT coalesce(""" in sql and "AND (kwh < 90)" in sql
    )
    assert browse.with_box("zone", "").boxes == (("kwh", ">50"),)
    assert not browse.cleared().filtered and browse.without_extra(0).extra == ()
    assert browse.total_sql() == 'SELECT count(*) FROM "memory"."main"."t"'
    assert browse.check_sql("x > 1").endswith("WHERE x > 1 LIMIT 0")


def test_a_query_result_is_browsed_as_a_subquery():
    browse = Browse("", "", "", (ZONE, KWH), subquery="SELECT * FROM t\n", has_rowid=False)
    browse = browse.next_order("kwh").with_box("zone", "north")
    assert browse.page_sql(100) == (
        """SELECT * FROM (SELECT * FROM t\n) AS geoduck_q WHERE contains(lower(CAST("zone" AS VARCHAR)), """
        """lower('north')) ORDER BY "kwh" ASC NULLS LAST, "zone" LIMIT 100 OFFSET 100"""
    )


def test_summary_and_copy_read_every_filtered_row():
    browse = Browse("memory", "main", "t", (ZONE, KWH)).with_box("zone", "=South")
    assert browse.summary_sql(KWH).startswith('SELECT sum("kwh"), avg("kwh"), min("kwh"), max("kwh")')
    assert 'CAST(min("zone") AS VARCHAR)' in browse.summary_sql(ZONE)
    assert browse.copy_sql(("kwh",)).startswith('SELECT CAST("kwh" AS VARCHAR) AS "kwh" FROM')
    assert "LIMIT" not in browse.copy_sql(("kwh",))  # no cap: DuckDB writes it
