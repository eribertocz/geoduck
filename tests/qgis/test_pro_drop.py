# SPDX-License-Identifier: GPL-2.0-or-later
"""«Delete table…» and «Delete view…» from the explorer (mockup `eliminar-tbl`).
Real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import duckdb
import pytest
from qgis.PyQt.QtWidgets import QApplication

from geoduck.domain.catalog import DropFacts
from geoduck.domain.i18n import tr
from geoduck.ui.pro.drop_dialog import DropDialog
from geoduck.ui.pro.places import TABLE, Place
from geoduck.ui.pro.workspace import ProWorkspace
from tests.qgis import test_pro_workspace as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_spatial_index import actions, menu_for, settle
from tests.qgis.test_pro_workspace import _CREATED, Store, run, start

pytestmark = pytest.mark.qgis

coordinator = base.coordinator
delete_widgets_in_the_main_thread = base.delete_widgets_in_the_main_thread


def workspace(coordinator, answer=True):
    ws = ProWorkspace(coordinator, lambda: None, Store())
    _CREATED.append(ws)
    ws.resize(1200, 800)
    ws.show()
    ws.asked = []

    def ask(name, database, view, facts, layers):
        ws.asked.append((name, database, view, facts, layers))
        return answer

    ws._ask_drop = ask
    ws.told = []
    ws._tell_blocked = lambda title, text: ws.told.append((title, text))
    return ws


def names(coordinator):
    return {o.name for o in coordinator.catalog.objects}


def test_delete_a_table_from_the_explorer_after_confirming_with_its_rows_and_columns(coordinator):
    start(coordinator)
    run(coordinator, "CREATE TABLE readings AS SELECT range AS id, 'x' AS zone, 1.5 AS kwh FROM range(1200)")
    ws = workspace(coordinator)
    settle(coordinator)
    ws.open_place(Place(TABLE, "readings", "memory", "main"))
    menu = menu_for(ws, "readings")
    drop = actions(menu)[tr("Delete table…")]
    assert menu.actions()[-1] is drop and drop.isEnabled()  # at the end, separated
    menu.close()
    drop.trigger()
    assert wait_for(lambda: "readings" not in names(coordinator))
    settle(coordinator)
    [(name, database, view, facts, layers)] = ws.asked
    assert (name, database, view, layers) == ("readings", "memory", False, [])
    assert facts == DropFacts(rows=1200, columns=3)
    assert all(p.name != "readings" for p in ws.tabs.places())  # its tab closed
    assert ws.notice.text() == tr("«{0}» deleted").format("readings")


def test_cancel_keeps_the_table_and_a_view_shows_no_rows(coordinator):
    start(coordinator)
    run(coordinator, "CREATE TABLE t AS SELECT 1 AS a, 2 AS b; CREATE VIEW v AS SELECT a FROM t")
    ws = workspace(coordinator, answer=False)
    settle(coordinator)
    menu = menu_for(ws, "v")
    drop = actions(menu)[tr("Delete view…")]
    menu.close()
    drop.trigger()
    assert wait_for(lambda: ws.asked)
    settle(coordinator)
    assert ws.asked[0][2] is True and ws.asked[0][3] == DropFacts(rows=None, columns=1)
    assert {"t", "v"} <= names(coordinator)


def test_read_only_databases_say_why_and_duckdb_errors_are_shown_as_they_are(coordinator, tmp_path):
    path = tmp_path / "census.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE blocks (id INTEGER)")
    con.close()
    start(coordinator)
    run(coordinator, f"ATTACH '{path}' AS census (READ_ONLY)")
    run(
        coordinator,
        "CREATE TABLE parent (id INTEGER PRIMARY KEY); "
        "CREATE TABLE child (id INTEGER, parent INTEGER REFERENCES parent(id))",
    )
    ws = workspace(coordinator)
    settle(coordinator)
    # the full catalog first: if another read arrives while the menu opens, the explorer is rebuilt
    assert wait_for(lambda: {"blocks", "parent", "child"} <= names(coordinator))
    settle(coordinator)
    menu = menu_for(ws, "blocks")
    drop = actions(menu)[tr("Delete table…")]
    assert not drop.isEnabled()
    assert drop.toolTip() == tr("The database «{0}» is open read-only.").format("census")
    menu.close()
    errors = []
    ws.notify = lambda text, **kw: errors.append((text, kw.get("error")))
    ws.drop(Place(TABLE, "parent", "memory", "main"))
    assert wait_for(lambda: errors and errors[-1][1])
    settle(coordinator)
    text = errors[-1][0]
    assert text.startswith(tr("«{0}» was not deleted.").format("parent"))
    assert "parent" in names(coordinator)
    assert "Could not drop the table" in text and "child" in text  # DuckDB's message as it is


def test_the_dialog_says_what_is_lost_and_which_layers_will_be_unavailable(qgis_app):
    dialog = DropDialog("points", "cadastre", DropFacts(50_000, 4), ["points", "points · geom"], view=False)
    assert dialog.windowTitle() == tr("Delete table")
    assert dialog.drop_button.text() == tr("Delete table") and dialog.cancel_button.isDefault()
    assert dialog.warning is not None and "«points · geom»" in dialog.warning.text()
    dialog.deleteLater()
    view = DropDialog("v", "memory", DropFacts(None, 1), [], view=True)
    assert view.warning is None and view.drop_button.text() == tr("Delete view")
    view.deleteLater()
    QApplication.processEvents()
