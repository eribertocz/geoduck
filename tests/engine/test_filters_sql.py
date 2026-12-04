# SPDX-License-Identifier: GPL-2.0-or-later
"""Result filters (#144) against real DuckDB (1.5 and 2.x): every form gives the expected rows."""

from __future__ import annotations

import duckdb
import pytest

from geoduck.domain.browse import Browse
from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.filters import EXCLUDE, FILTER, cell_filters

COLUMNS = (
    ColumnInfo("id", "INTEGER", None),
    ColumnInfo("zone", "VARCHAR", None),
    ColumnInfo("kwh", "DOUBLE", None),
    ColumnInfo("date", "DATE", None),
)


@pytest.fixture
def con():
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES"
        " (1, 'South', 71.2, DATE '2024-01-05'), (2, 'North', 50.8, DATE '2024-03-01'),"
        " (3, 'South', 93.5, NULL), (4, NULL, 120.0, DATE '2024-12-31'), (5, '', 10.0, DATE '2023-07-01'),"
        " (6, 'client 6', NULL, DATE '2024-06-30')) v(id, zone, kwh, date)"
    )
    yield con
    con.close()


def ids(con, browse):
    return sorted(row[0] for row in con.execute(browse.page_sql(0)).fetchall())


@pytest.mark.parametrize(
    ("column", "text", "expected"),
    [
        ("zone", "south", [1, 3]),
        ("zone", "=South", [1, 3]),
        ("kwh", ">50", [1, 2, 3, 4]),
        ("kwh", "> 50 AND < 100", [1, 2, 3]),
        ("kwh", "10..71.2", [1, 2, 5]),
        ("date", "2024-01-01..2024-06-30", [1, 2, 6]),
        ("date", ">2024-06-01", [4, 6]),
        ("zone", "IS NULL OR = ''", [4, 5]),
        ("zone", "IS NOT NULL AND <> ''", [1, 2, 3, 6]),
        ("kwh", "IS NULL", [6]),
        ("zone", "/^s/i", [1, 3]),
        ("zone", "/^client [0-9]+$/", [6]),
        ("kwh", "IN (10, 120)", [4, 5]),
        ("zone", "LIKE 'N%'", [2]),
        ("kwh", "BETWEEN 50 AND 80 OR > 100", [1, 2, 4]),
        ("date", "IS NULL", [3]),
    ],
)
def test_each_box_form_runs_in_duckdb(con, column, text, expected):
    browse = Browse("memory", "main", "t", COLUMNS).with_box(column, text)
    assert ids(con, browse) == expected
    assert con.execute(browse.count_sql()).fetchone()[0] == len(expected)


def test_right_click_and_the_where_bar_run_in_duckdb(con):
    columns = {c.name: c for c in COLUMNS}
    boxes, _ = cell_filters([(columns["zone"], "South"), (columns["zone"], None)], FILTER)
    browse = Browse("memory", "main", "t", COLUMNS).with_box("zone", boxes["zone"])
    assert ids(con, browse) == [1, 3, 4]
    boxes, _ = cell_filters([(columns["zone"], "South")], EXCLUDE)
    assert ids(con, Browse("memory", "main", "t", COLUMNS).with_box("zone", boxes["zone"])) == [2, 4, 5, 6]
    _, extra = cell_filters([(columns["zone"], "South"), (columns["kwh"], 71.2)], EXCLUDE)
    assert ids(con, Browse("memory", "main", "t", COLUMNS).with_extra(extra)) == [2, 3, 4, 5, 6]
    browse = Browse("memory", "main", "t", COLUMNS).with_where("kwh > 60 AND zone <> 'South'")
    assert ids(con, browse) == []  # row 4 has a NULL zone: it does not pass «<>»
    assert con.execute(browse.check_sql("kwh > 1")).fetchall() == []


def test_a_query_result_filters_sorts_and_summarizes_in_duckdb(con):
    browse = Browse("", "", "", COLUMNS, subquery="SELECT * FROM t WHERE id < 6\n", has_rowid=False)
    browse = browse.with_box("kwh", ">= 50").next_order("kwh")
    assert [r[0] for r in con.execute(browse.page_sql(0)).fetchall()] == [2, 1, 3, 4]
    total, mean, low, high, nulls = con.execute(browse.summary_sql(COLUMNS[2])).fetchone()
    assert (round(float(total), 1), float(low), float(high), nulls) == (335.5, 50.8, 120.0, 0)
    assert float(mean) == pytest.approx(83.875)
    assert con.execute(browse.summary_sql(COLUMNS[1])).fetchone()[2:] == ("North", "South", 1)
    assert con.execute(browse.copy_sql(("zone",))).fetchall()[:2] == [("North",), ("South",)]
    assert con.execute(browse.total_sql()).fetchone()[0] == 5
