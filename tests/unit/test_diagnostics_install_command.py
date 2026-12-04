# SPDX-License-Identifier: GPL-2.0-or-later
"""ADR-0017: without DuckDB, Diagnostics shows the exact command to install it, and never runs it."""

from __future__ import annotations

from geoduck.infra import diagnostics


def test_the_command_installs_only_duckdb_in_the_user_site():
    assert diagnostics.install_command() == "!pip install --user --no-deps duckdb==2.0.0"


def test_the_certified_version_is_supported():
    version = tuple(int(x) for x in diagnostics.DUCKDB_INSTALL.split("."))
    assert version >= diagnostics.DUCKDB_MINIMUM


def test_missing_or_old_duckdb_shows_the_command():
    check = diagnostics._check_duckdb_version("1.4.4")
    assert diagnostics.install_command() in check.action


def test_without_duckdb_the_report_shows_the_command():
    def importer(name):
        if name == "duckdb":
            raise ImportError("No module named 'duckdb'")
        raise ImportError(name)

    report = diagnostics.collect(import_module=importer)
    check = next(c for c in report.checks if c.id == "duckdb")
    assert diagnostics.install_command() in check.action
