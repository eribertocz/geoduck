# SPDX-License-Identifier: GPL-2.0-or-later
"""`load_sql`: the editor's statement, ready to wrap in a subquery when loading (G5 E4b)."""

import pytest

from geoduck.domain.sql_text import load_sql


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SELECT 1", "SELECT 1\n"),
        ("SELECT 1;", "SELECT 1\n"),
        ("SELECT 1;;  \n", "SELECT 1\n"),
        ("SELECT 1\nFROM t\nWHERE x = '0201';\n-- Total by zone\n", "SELECT 1\nFROM t\nWHERE x = '0201'\n"),
        ("SELECT 1 -- note final", "SELECT 1 -- note final\n"),  # the newline protects the `)`
        ("SELECT ';' AS s;", "SELECT ';' AS s\n"),  # a `;` inside a literal is left alone
        ("-- solo un comment\nSELECT 2;\n-- y another\n\n", "-- solo un comment\nSELECT 2\n"),
    ],
)
def test_load_sql_strips_only_the_end(text, expected):
    assert load_sql(text) == expected
