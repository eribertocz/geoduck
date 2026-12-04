# SPDX-License-Identifier: GPL-2.0-or-later
"""Warnings before running editor SQL (security.md §2 and §3; mockup `avisos-sql`)."""

from __future__ import annotations

import pytest

from geoduck.domain.sql import SqlStatement
from geoduck.domain.sql_risk import RiskKind, extension_name, risk_of


def st(kind, text):
    return SqlStatement(0, kind, text, 0, len(text))


@pytest.mark.parametrize(
    ("kind", "text", "risk", "target"),
    [
        ("DROP", "DROP TABLE blocks", RiskKind.DROP, "blocks"),
        ("DROP", "drop view if exists census.main.v", RiskKind.DROP, "census.main.v"),
        ("DROP", 'DROP SCHEMA "my schema" CASCADE', RiskKind.DROP, '"my schema"'),
        ("DELETE", "TRUNCATE TABLE t", RiskKind.TRUNCATE, "t"),
        ("DELETE", "truncate t", RiskKind.TRUNCATE, "t"),
        ("DELETE", "DELETE FROM blocks", RiskKind.DELETE_ALL, "blocks"),
        ("DELETE", "DELETE FROM t -- WHERE id = 1", RiskKind.DELETE_ALL, "t"),
        ("DELETE", "DELETE FROM t RETURNING 'WHERE'", RiskKind.DELETE_ALL, "t"),
        ("UPDATE", "UPDATE t SET a = 1", RiskKind.UPDATE_ALL, "t"),
        ("LOAD", "INSTALL h3 FROM community", RiskKind.EXTENSION, "h3"),
        ("LOAD", "INSTALL x FROM 'https://example.org/ext'", RiskKind.EXTENSION, "x"),
        ("LOAD", "INSTALL '/tmp/odd.duckdb_extension'", RiskKind.EXTENSION, "/tmp/odd.duckdb_extension"),
        (
            "LOAD",
            "LOAD 'C:\\ext\\odd.duckdb_extension'",
            RiskKind.EXTENSION,
            "C:\\ext\\odd.duckdb_extension",
        ),
    ],
)
def test_statements_that_ask_first(kind, text, risk, target):
    found = risk_of(st(kind, text))
    assert found is not None and found.kind is risk and found.target == target and found.statement == text


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("DELETE", "DELETE FROM t WHERE id = 1"),
        ("UPDATE", "UPDATE t SET a = 1 WHERE a IS NULL"),
        ("DROP", "DROP INDEX i"),
        ("DROP", "DROP MACRO m"),
        ("CREATE", "CREATE OR REPLACE TABLE t AS SELECT 1"),
        ("SELECT", "SELECT 'DROP TABLE t'"),
        ("LOAD", "INSTALL httpfs"),
        ("LOAD", "INSTALL spatial FROM core"),
        ("LOAD", "FORCE INSTALL spatial"),
        ("LOAD", "LOAD spatial"),
    ],
)
def test_statements_that_run_without_asking(kind, text):
    assert risk_of(st(kind, text)) is None


def test_destructive_and_extension_kinds():
    assert RiskKind.DROP.destructive and RiskKind.UPDATE_ALL.destructive
    assert not RiskKind.EXTENSION.destructive


def test_an_extension_is_remembered_by_its_name():
    assert extension_name("h3") == "h3"
    assert extension_name("/tmp/Odd.duckdb_extension") == "odd"
    assert extension_name("C:\\ext\\odd.duckdb_extension.gz") == "odd"
