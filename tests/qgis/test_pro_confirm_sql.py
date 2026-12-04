# SPDX-License-Identifier: GPL-2.0-or-later
"""Warnings before running editor SQL (security.md §2 and §3; G11, mockup `avisos-sql`). Real PyQGIS with
a real DuckDB session."""

from __future__ import annotations

import pytest
from qgis.PyQt.QtWidgets import QApplication

from geoduck.domain.i18n import tr
from geoduck.domain.sql import RunScope, SqlStatement
from geoduck.domain.sql_risk import RiskKind, risk_of
from geoduck.ui.pro.confirm_sql import TRUSTED_KEY, ConfirmSqlDialog
from tests.qgis import test_pro_query as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_query import Store, done, new_query, workspace

pytestmark = pytest.mark.qgis

coordinator = base.coordinator
recovery_dir = base.recovery_dir


def rows(coordinator, table):
    handle = coordinator._engine.submit(
        lambda h, _t: h.execute(f"SELECT count(*) FROM {table}", max_rows=1).rows
    )
    return int(handle.future.result(30)[0][0])


def answer(page, accept, *, never=False):
    asked = []

    def ask(dialog):
        asked.append(dialog)
        dialog.never.setChecked(never)
        return accept

    page._ask_confirmation = ask
    return asked


def run(coordinator, page, sql):
    page.editor.setText(sql)
    page.execute(RunScope.ALL)
    assert wait_for(lambda: done(coordinator, page))


def test_deleting_every_row_asks_first_and_cancel_runs_nothing(coordinator):
    ws = workspace(coordinator)
    page = new_query(ws)
    run(coordinator, page, "CREATE TABLE blocks AS SELECT range AS id FROM range(10)")
    asked = answer(page, False)
    run(coordinator, page, "INSERT INTO blocks VALUES (99); DELETE FROM blocks")
    assert len(asked) == 1 and asked[0].risk.kind is RiskKind.DELETE_ALL
    assert asked[0].run_button.text() == tr("Run") and asked[0].cancel_button.isDefault()
    assert "DELETE FROM blocks" in asked[0].sql.text()
    assert rows(coordinator, "blocks") == 10  # not even the INSERT: the whole script or nothing
    assert page.hint.text() == tr("Nothing was run.")


def test_accepting_runs_it_as_written_and_a_where_never_asks(coordinator):
    ws = workspace(coordinator)
    page = new_query(ws)
    run(coordinator, page, "CREATE TABLE t AS SELECT range AS id FROM range(10)")
    asked = answer(page, True)
    run(coordinator, page, "DELETE FROM t WHERE id < 3")
    assert asked == [] and rows(coordinator, "t") == 7
    run(coordinator, page, "UPDATE t SET id = 0")
    assert len(asked) == 1 and asked[0].risk.kind is RiskKind.UPDATE_ALL
    assert wait_for(lambda: rows(coordinator, "t") == 7)
    assert page.results and all(r.status.value == "OK" for r in page.results)


def test_do_not_ask_again_lasts_until_geoduck_starts_again(coordinator):
    ws = workspace(coordinator)
    page = new_query(ws)
    run(coordinator, page, "CREATE TABLE a (x INT); CREATE TABLE b (x INT); CREATE TABLE c (x INT)")
    asked = answer(page, True, never=True)
    run(coordinator, page, "DROP TABLE a")
    assert len(asked) == 1 and coordinator.skip_destructive_warnings
    run(coordinator, page, "DROP TABLE b")
    assert len(asked) == 1  # this session no longer asks
    coordinator.close_session()
    assert wait_for(lambda: coordinator.can_start)
    coordinator.start_memory_session()
    assert wait_for(lambda: coordinator.catalog is not None and done(coordinator, page))
    assert not coordinator.skip_destructive_warnings


def test_an_unofficial_extension_asks_and_trusting_it_is_remembered(coordinator):
    store = Store()
    ws = workspace(coordinator, store=store)
    page = new_query(ws)
    asked = answer(page, False)
    run(coordinator, page, "INSTALL h3 FROM community")
    assert len(asked) == 1
    dialog = asked[0]
    assert dialog.risk.kind is RiskKind.EXTENSION and dialog.run_button.text() == tr("Install")
    assert dialog.never.text() == tr("Do not ask again for «{0}»").format("h3")
    page.extension_trusted.emit("h3")  # what «Don't ask again for h3» does on accept
    assert store[TRUSTED_KEY] == "h3"
    coordinator.trusted_extensions.add("h3")
    check = coordinator._risk_check()
    assert check(SqlStatement(0, "LOAD", "INSTALL h3 FROM community", 0, 26)) is None
    assert check(SqlStatement(0, "LOAD", "INSTALL lindel FROM community", 0, 30)) is not None
    again = workspace(coordinator, store=store)  # when GeoDuck opens again, it is read from the settings
    assert again is not None and coordinator.trusted_extensions == {"h3"}


def test_the_dialog_shows_up_to_three_statements(qgis_app):
    risks = tuple(risk_of(SqlStatement(0, "DROP", f"DROP TABLE t{i}", 0, 13)) for i in range(5))
    dialog = ConfirmSqlDialog(risks)
    assert dialog.sql.text().count("DROP TABLE") == 3
    assert tr("…and {0} more").format(2) in dialog.sql.text()
    dialog.deleteLater()
    QApplication.processEvents()
