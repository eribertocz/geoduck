# SPDX-License-Identifier: GPL-2.0-or-later
"""Explorer and panel width (#147, items 20, 21, 23 and 28; mockups `explorador-lake` and
`explorador-columns`): real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import pytest
from qgis.PyQt.QtWidgets import QApplication

from geoduck.domain.i18n import tr
from geoduck.domain.sql import RunScope
from geoduck.ui.pro.places import HISTORY, TABLE, VIEW, Place
from geoduck.ui.pro.sidebar import COLUMN, META, NEW_SECONDS, ROLE
from geoduck.ui.pro.widgets import reduced_motion, relayout
from geoduck.ui.pro.workspace import PINNED_KEY
from tests.qgis import test_pro_query as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_query import done, new_query, workspace

pytestmark = pytest.mark.qgis

#: The query tab fixtures: a ready session and the recovery copy kept apart.
coordinator = base.coordinator
recovery_dir = base.recovery_dir

PANEL = 320


def _tables(coordinator):
    ws = workspace(coordinator)
    page = new_query(
        ws,
        "CREATE TABLE readings AS SELECT range AS id, 'South' AS zone, range * 1.5 AS kwh, "
        + ", ".join(f"range AS col_with_name_long_{i}" for i in range(12))
        + " FROM range(500);\n"
        "CREATE VIEW summary AS SELECT zone, sum(kwh) AS total FROM readings GROUP BY zone;",
    )
    page.execute(RunScope.ALL)
    assert wait_for(lambda: done(coordinator, page) and page.results)
    assert wait_for(lambda: any(o.name == "summary" for o in coordinator.catalog.objects))
    return ws


def _fits(ws, what):
    QApplication.processEvents()
    relayout(ws)
    page = ws.tabs.stack.currentWidget() if len(ws.tabs) else ws.body.currentWidget()
    assert ws.minimumSizeHint().width() <= PANEL, what
    assert page.minimumSizeHint().width() <= PANEL, what


def test_the_docked_panel_works_at_320_px_with_every_kind_of_tab(coordinator):
    ws = _tables(coordinator)
    ws.set_presentation(wide=False)
    ws.resize(PANEL, 700)
    _fits(ws, "query with result")
    query = ws.tabs.stack.currentWidget()
    query.editor.setText("SELECT kwhh FROM readings;")
    query.execute(RunScope.ALL)
    assert wait_for(lambda: done(coordinator, query) and query.cards)
    _fits(ws, "query with an error card")
    for place, what in (
        (Place(TABLE, "readings", "memory", "main"), "tbl"),
        (Place(VIEW, "summary", "memory", "main"), "view"),
        (Place(HISTORY, "History"), "history"),
    ):
        ws.open_place(place)
        QApplication.processEvents()
        _fits(ws, what)
    page = ws.tabs.stack.currentWidget()
    ws.open_place(Place(TABLE, "readings", "memory", "main"))
    table = ws.tabs.stack.currentWidget()
    assert wait_for(lambda: table.model.rowCount() > 0)
    table.structure_button.setChecked(True)  # the structure too
    _fits(ws, "structure")
    assert page is not None and ws.compact


def test_compact_mode_follows_the_window_and_never_gets_stuck(coordinator):
    ws = _tables(coordinator)
    ws.open_place(Place(TABLE, "readings", "memory", "main"))
    ws.resize(1300, 800)
    QApplication.processEvents()
    assert not ws.compact
    ws.resize(600, 800)  # the window can be narrowed: its minimum width is not set by the page
    QApplication.processEvents()
    assert ws.width() == 600 and ws.compact
    ws.resize(1300, 800)
    QApplication.processEvents()
    assert not ws.compact


# -- pin or float (item 20) --------------------------------------------------------------------------------


def _docked(coordinator, store=None):
    ws = workspace(coordinator, store=store)
    ws.set_presentation(wide=False)
    ws.resize(420, 700)
    QApplication.processEvents()
    return ws


def test_the_pin_keeps_the_explorer_beside_and_is_remembered(coordinator):
    from qgis.PyQt.QtCore import QEvent, QPointF, Qt
    from qgis.PyQt.QtGui import QMouseEvent

    store = base.Store()
    ws = _docked(coordinator, store)
    side = ws.sidebar
    assert side.dock_head.isVisibleTo(side) and not side.session_head.isVisibleTo(side)
    assert ws.floating and not side.pin_button.isChecked()
    ws.toggle_sidebar()
    assert side.isVisible() and ws.layout().indexOf(side) < 0  # floats on top
    side.pin_button.click()
    assert not ws.floating and store[PINNED_KEY] is True
    assert ws.layout().indexOf(side) >= 0 and side.isVisible()  # beside: the editor narrows
    click = QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip
    QApplication.sendEvent(ws.body, click)
    assert side.isVisible()  # pinned, it does not close by itself
    again = _docked(coordinator, store)
    assert not again.floating and again.sidebar.pin_button.isChecked()
    again.sidebar.pin_button.click()
    assert again.floating and again.overlay_open and store[PINNED_KEY] is False
    from qgis.PyQt.QtTest import QTest

    QTest.keyClick(again.sidebar.search.edit, Qt.Key.Key_Escape)
    assert not again.overlay_open


# -- dragging with the explorer closed (item 20) and the lake (item 21) -----------------------------------


def _drag(kind, widget, mime, pos):
    from qgis.PyQt.QtCore import QPointF, Qt
    from qgis.PyQt.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent

    buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    action = Qt.DropAction.CopyAction
    if kind == "enter":
        event = QDragEnterEvent(pos, action, mime, buttons, keys)
    elif kind == "move":
        event = QDragMoveEvent(pos, action, mime, buttons, keys)
    else:
        event = QDropEvent(QPointF(pos), action, mime, buttons, keys)
    QApplication.sendEvent(widget, event)
    return event


def test_holding_a_drag_over_the_menu_button_opens_the_explorer_and_it_never_closes(coordinator, tmp_path):
    from qgis.PyQt.QtCore import QPoint

    from tests.qgis.test_pro_files import urls_mime
    from tests.qgis.test_pro_send import database_item

    path = tmp_path / "networks.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    ws = _docked(coordinator)
    assert not ws.overlay_open
    enter = _drag("enter", ws.sidebar_button, urls_mime([path]), QPoint(5, 5))
    assert enter.isAccepted() and ws.sidebar_button.property("drop") is True
    assert wait_for(lambda: ws.overlay_open, 3)  # after ½ s
    assert ws.sidebar.drop_guide.isVisible()  # «Drop on a database…»
    tree = ws.sidebar.tree
    item = database_item(ws, "memory")
    pos = tree.visualItemRect(item).center()
    _drag("enter", tree.viewport(), urls_mime([path]), pos)
    _drag("move", tree.viewport(), urls_mime([path]), pos)
    assert tree.drop_item is item  # the lake
    if not reduced_motion(tree):
        assert tree._wave.state() == tree._wave.State.Running  # looping ripples
    _drag("drop", tree.viewport(), urls_mime([path]), pos)
    assert tree.drop_item is None and not ws.sidebar.drop_guide.isVisible()
    assert ws.overlay_open  # while dragging and on drop, the explorer does not close
    if not reduced_motion(tree):
        assert tree.splash_item is item  # the ring and the duck's hop


def test_a_new_table_is_highlighted_and_fades(coordinator):
    ws = _tables(coordinator)
    side = ws.sidebar
    side.mark_new([("memory", "main", "readings")])
    [item] = side._items_of(("memory", "main", "readings"))
    assert side.tree.fresh(item) > 0.5 and item.parent().isExpanded()
    assert wait_for(lambda: side.tree.fresh(item) == 0, NEW_SECONDS + 2)


# -- columns (item 23) ---------------------------------------------------------------------------------


def _expand(ws, source):
    side = ws.sidebar
    [item] = side._items_of(source)
    item.setExpanded(True)
    assert wait_for(lambda: item.childCount() and item.child(0).data(0, ROLE)[0] == COLUMN)
    return item


def test_columns_load_on_expand_with_icon_type_and_key(coordinator):
    ws = _tables(coordinator)
    page = new_query(ws, 'CREATE TABLE clients (id INTEGER PRIMARY KEY, "Name Client" VARCHAR, kwh DOUBLE);')
    page.execute(RunScope.ALL)
    assert wait_for(
        lambda: done(coordinator, page) and any(o.name == "clients" for o in coordinator.catalog.objects)
    )
    item = _expand(ws, ("memory", "main", "clients"))
    rows = [(item.child(i).text(0), item.child(i).data(0, META)) for i in range(item.childCount())]
    assert rows == [("id", "INTEGER"), ("Name Client", "VARCHAR"), ("kwh", "DOUBLE")]
    assert tr("primary key") in item.child(0).toolTip(0)
    # double click: its name in the editor, quoted if needed
    ws.sidebar.tree.itemActivated.emit(item.child(1), 0)
    assert page.editor.text().endswith('"Name Client"')
    item.child(0).setSelected(True)
    item.child(2).setSelected(True)
    item.child(1).setSelected(False)
    assert ws.sidebar.column_text(ws.sidebar.tree.selectedItems()) == "id, kwh"
    ws.sidebar.tree.itemActivated.emit(item.child(2), 0)
    assert page.editor.text().endswith('"Name Client"id, kwh')
    # an ALTER: the open table updates by itself
    page.editor.setText("ALTER TABLE clients ADD COLUMN date DATE;")
    page.execute(RunScope.ALL)
    assert wait_for(lambda: done(coordinator, page))
    assert wait_for(
        lambda: any(
            it.childCount() == 4 and it.child(3).text(0) == "date"
            for it in ws.sidebar._items_of(("memory", "main", "clients"))
        )
    )


def test_the_search_finds_columns(coordinator):
    ws = _tables(coordinator)
    side = ws.sidebar
    side.search.edit.setText("kwh")
    [item] = side._items_of(("memory", "main", "readings"))
    assert wait_for(lambda: not item.isHidden() and item.isExpanded() and item.childCount() > 1)
    shown = [item.child(i).text(0) for i in range(item.childCount()) if not item.child(i).isHidden()]
    assert shown == ["kwh"]
    side.search.edit.setText("")
    assert all(not item.child(i).isHidden() for i in range(item.childCount()))


def test_column_icons_by_type():
    from geoduck.domain.catalog import ColumnInfo
    from geoduck.ui.pro.sidebar import column_icon

    assert column_icon(ColumnInfo("id", "INTEGER", False, True)) == "key"
    assert column_icon(ColumnInfo("g", "GEOMETRY('EPSG:4326')", True)) == "geometry"
    assert [
        column_icon(ColumnInfo("x", t, True)) for t in ("VARCHAR", "DECIMAL(10,2)", "TIMESTAMP", "BOOLEAN")
    ] == [
        "type-text",
        "type-number",
        "type-date",
        "type-bool",
    ]
    assert column_icon(ColumnInfo("s", "STRUCT(a INTEGER)", True)) == "type-other"
