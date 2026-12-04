# SPDX-License-Identifier: GPL-2.0-or-later
"""Descriptive titles for result tabs (SQL interface improvement)."""

import pytest

from geoduck.domain.sql import SqlStatement, automatic_title, result_title


def stmt(text, kind="SELECT", start=0):
    return SqlStatement(0, kind, text, start, start + len(text))


@pytest.mark.parametrize(
    ("sql", "kind", "title"),
    [
        ("SELECT * FROM products;", "SELECT", "Products"),
        ("SELECT COUNT(*) AS n FROM products;", "SELECT", "Total products"),
        ("SELECT count(*) FROM main.sales_2026", "SELECT", "Total sales 2026"),
        ("SELECT id, name FROM commercial.main.clients WHERE id > 3", "SELECT", "Clients"),
        ('SELECT * FROM "Sales Año"', "SELECT", "Sales Año"),
        ("WITH x AS (SELECT 1) SELECT * FROM x", "SELECT", "X"),
        ("SELECT 42 AS answer;", "SELECT", "Answer"),
        ("SELECT 1, 2", "SELECT", "Result"),
        ("SELECT 'FROM fake' AS text", "SELECT", "Text"),
        ("INSERT INTO t SELECT 1 RETURNING *", "INSERT", "Inserted into t"),
        (
            "WITH n AS (SELECT 2) INSERT INTO orders SELECT * FROM n RETURNING id",
            "INSERT",
            "Inserted into orders",
        ),
        ("UPDATE sales SET a = 1 RETURNING a", "UPDATE", "Updated in sales"),
        ("DELETE FROM sales WHERE a = 1 RETURNING a", "DELETE", "Deleted from sales"),
        ("EXPLAIN SELECT * FROM products", "EXPLAIN", "Plan products"),
        ("PRAGMA version", "PRAGMA", "PRAGMA VERSION"),
        ("CREATE TABLE products AS SELECT 1", "CREATE", "Create products"),
        ("CREATE TABLE p AS SELECT range FROM range(500)", "CREATE", "Create p"),
        ("CREATE OR REPLACE TEMP VIEW IF NOT EXISTS main.v_sales AS SELECT 1", "CREATE", "Create v sales"),
        ("DROP TABLE IF EXISTS products", "DROP", "Drop products"),
        ("ATTACH 'c:/x/commercial.duckdb' AS commercial (READ_ONLY)", "ATTACH", "Attach commercial"),
        ("DETACH commercial", "DETACH", "Detach commercial"),
        ("BEGIN TRANSACTION", "TRANSACTION", "BEGIN TRANSACTION"),
        ("COMMIT", "TRANSACTION", "COMMIT"),
        ("SET threads = 2", "SET", "SET THREADS"),
        ("CHECKPOINT", "CHECKPOINT", "Checkpoint"),
        (
            "SELECT * FROM a_table_with_a_really_long_name_indeed",
            "SELECT",
            "A table with a really long…",
        ),
    ],
)
def test_automatic_titles(sql, kind, title):
    assert automatic_title(stmt(sql, kind)) == title


def test_explicit_title_from_the_comment_above():
    editor = "SELECT 1;\n-- Total by region\nSELECT region, count(*) FROM sales GROUP BY 1;"
    start = editor.index("SELECT region")
    assert result_title(editor, stmt(editor[start:], start=start)) == "Total by region"


def test_explicit_title_when_the_statement_text_includes_the_comment():
    """DuckDB 1.5.x includes the preceding comment in the statement text (F-35)."""
    editor = "-- Clients actives\nSELECT * FROM clients;"
    assert result_title(editor, stmt(editor)) == "Clients actives"


def test_a_comment_separated_by_a_blank_line_is_not_a_title():
    editor = "-- notes general\n\nSELECT * FROM clients;"
    start = editor.index("SELECT")
    assert result_title(editor, stmt(editor[start:], start=start)) == "Clients"


def test_comment_above_a_line_with_two_statements_names_only_the_first():
    editor = "-- One\nSELECT * FROM a; SELECT * FROM b;"
    first_end = editor.index("SELECT * FROM b")
    assert result_title(editor, stmt(editor[: first_end - 1])) == "One"
    assert result_title(editor, stmt(editor[first_end:], start=first_end)) == "B"
