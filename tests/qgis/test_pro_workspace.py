# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro structure (G9 · E2; workspace-pro-spec §3, §6, §8, §11; AT-WSP-002, 006, 008).

Real PyQGIS with a real DuckDB session: session states, sidebar (databases, recents, favorites, filter),
tabs, Ctrl+K and window ↔ panel. Preferences go to a dictionary, never to the profile.
"""

from __future__ import annotations

import contextlib
import gc
import time

import pytest
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QColor, QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QPushButton, QShortcut, QTreeWidgetItem, QWidget

from geoduck.app.coordinator import SessionCoordinator
from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope
from geoduck.plugin import make_memory_engine
from geoduck.ui.dispatcher import QtDispatcher
from geoduck.ui.pro.places import PREFIX, QUERY, TABLE, Place
from geoduck.ui.pro.shell import Mode, ProController
from geoduck.ui.pro.sidebar import PLACE, ROLE, SECTION
from geoduck.ui.pro.workspace import STATE, TABS, WELCOME, ProWorkspace
from tests.qgis.conftest import wait_for

pytestmark = pytest.mark.qgis


class Store(dict):
    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, defaultValue)

    def setValue(self, key, value):
        self[key] = value


#: Workspaces created in the test: deleted at the end on the main thread. If Python's cycle collector
#: picked them up, it could do it on the engine thread, and Qt fails when widgets die outside their thread.
_CREATED: list = []


@pytest.fixture(autouse=True)
def delete_widgets_in_the_main_thread():
    yield
    while _CREATED:
        widget = _CREATED.pop()
        with contextlib.suppress(RuntimeError):  # already deleted (e.g. with its window)
            widget.close()
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture
def coordinator(qgis_app):
    dispatcher = QtDispatcher()
    coordinator = SessionCoordinator(make_memory_engine, dispatcher)
    yield coordinator
    coordinator.shutdown(10)
    dispatcher.close()


def ready(coordinator):
    return coordinator.state is SessionState.READY and coordinator.catalog is not None


def start(coordinator):
    coordinator.start_memory_session()
    assert wait_for(lambda: ready(coordinator))


def run(coordinator, sql, expect=None):
    coordinator.execute_sql(sql, RunScope.ALL)
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    if expect is not None:
        assert wait_for(lambda: expect(coordinator.catalog))


def has(name):
    return lambda catalog: any(o.name == name for o in catalog.objects)


def workspace(coordinator, store=None):
    ws = ProWorkspace(coordinator, lambda: None, store if store is not None else Store())
    _CREATED.append(ws)
    ws.resize(1200, 800)
    ws.show()
    return ws


def table(name, database="memory"):
    return Place(TABLE, name, database, "main")


def item_of(ws, name):
    """The `name` row in «Databases» (the last one shown: recents and favorites come first)."""
    found = []

    def visit(item):
        data = item.data(0, ROLE)
        if data and data[0] == PLACE and data[1].name == name:
            found.append(item)
        for i in range(item.childCount()):
            visit(item.child(i))

    for i in range(ws.sidebar.tree.topLevelItemCount()):
        visit(ws.sidebar.tree.topLevelItem(i))
    return found[-1]


def shortcut(ws, keys):
    return next(s for s in ws.findChildren(QShortcut) if s.key().toString() == keys)


def test_without_session_it_offers_to_start_and_then_welcomes(coordinator):
    ws = workspace(coordinator)
    assert ws.body.currentIndex() == STATE
    assert ws.start_button.isVisible() and ws.start_button.isEnabled()
    assert ws.sidebar.status.text() == tr("Stopped")
    ws.start_button.click()
    assert wait_for(lambda: ready(coordinator))
    assert wait_for(lambda: ws.body.currentIndex() == WELCOME)
    assert ws.sidebar.title.text() == "GeoDuck"  # without the DuckDB version (#149)
    assert ws.sidebar.status.text() == tr("Active")  # no database: the explorer shows it (2026-11-13)
    assert ws.status()[1] == tr("Active")


def test_the_sidebar_lists_databases_schemas_tables_views_and_temporaries(coordinator):
    start(coordinator)
    ws = workspace(coordinator)
    run(
        coordinator,
        "CREATE TABLE customers(x INT); CREATE VIEW v_usage AS SELECT 1; CREATE SCHEMA sales;"
        " CREATE TABLE sales.invoices(x INT); CREATE TEMP TABLE temporal(x INT);",
        has("invoices"),
    )
    places = {(p.kind, p.schema, p.name) for p in ws.sidebar.visible_places()}
    assert ("table", "main", "customers") in places
    assert ("table", "sales", "invoices") in places
    assert ("table", "main", "temporal") in places
    tree = ws.sidebar.tree
    group = next(
        item
        for item in tree.findItems(
            tr("Views") + " (1)", Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive
        )
    )
    assert not group.isExpanded()  # views, collapsed until opened
    assert group.childCount() == 0  # #174: what is collapsed is created when expanded
    group.setExpanded(True)
    assert item_of(ws, "v_usage").parent() is group


def test_double_click_opens_a_tab_once_and_ctrl_w_closes_it(coordinator):
    start(coordinator)
    store = Store()
    ws = workspace(coordinator, store)
    run(coordinator, "CREATE TABLE customers(x INT); CREATE TABLE readings(x INT);", has("readings"))
    tree = ws.sidebar.tree
    for _ in range(2):
        tree.itemActivated.emit(item_of(ws, "customers"), 0)
    assert [p.name for p in ws.tabs.places()] == ["customers"]
    assert ws.body.currentIndex() == TABS
    assert [p.name for p in ws.places.recents] == ["customers"]  # only sorts Ctrl+K
    ws.sidebar.render(coordinator.catalog)
    sections = [tree.topLevelItem(i).data(0, ROLE) for i in range(tree.topLevelItemCount())]
    assert (SECTION, "recent") not in [tuple(s) for s in sections if s]  # no «Recent» (2026-11-06)
    tree.itemActivated.emit(item_of(ws, "readings"), 0)
    assert ws.tabs.current.name == "readings"
    shortcut(ws, "Ctrl+W").activated.emit()
    assert [p.name for p in ws.tabs.places()] == ["customers"]
    shortcut(ws, "Ctrl+W").activated.emit()
    assert len(ws.tabs) == 0 and ws.body.currentIndex() == WELCOME


def test_new_queries_are_numbered_and_tabs_come_back_after_a_restart(coordinator):
    start(coordinator)
    store = Store()
    ws = workspace(coordinator, store)
    run(coordinator, "CREATE TABLE a(x INT); CREATE TABLE b(x INT);", has("b"))
    ws.new_query_button.click()
    ws.new_query_button.click()
    assert [p.name for p in ws.tabs.places()] == [tr("Query {}").format(1), tr("Query {}").format(2)]
    ws.open_place(table("a"))
    ws.open_place(table("b"))
    ws.tabs.bar.setCurrentIndex(2)  # «a»
    again = workspace(coordinator, store)
    assert [p.name for p in again.tabs.places()] == ["a", "b"]  # unsaved queries are not
    assert again.tabs.current.name == "a"


def test_the_filter_finds_letters_in_order_and_enter_opens_the_first(coordinator):
    start(coordinator)
    ws = workspace(coordinator)
    run(coordinator, "CREATE TABLE customers(x INT); CREATE TABLE zones(x INT);", has("zones"))
    ws.sidebar.search.edit.setText("CSTM")
    assert [p.name for p in ws.sidebar.visible_places()] == ["customers"]
    QTest.keyClick(ws.sidebar.search.edit, Qt.Key.Key_Return)
    assert ws.tabs.current.name == "customers"
    ws.sidebar.search.edit.clear()
    assert {"customers", "zones"} <= {p.name for p in ws.sidebar.visible_places()}


def test_favorites_survive_a_restart_and_a_dropped_table_is_dimmed_with_its_reason(coordinator):
    start(coordinator)
    store = Store()
    ws = workspace(coordinator, store)
    run(coordinator, "CREATE TABLE customers(x INT);", has("customers"))
    ws.toggle_favorite(table("customers"))
    assert ws.places.is_favorite(table("customers"))
    run(coordinator, "DROP TABLE customers;", lambda c: not has("customers")(c))
    again = workspace(coordinator, store)  # «restart»: another workspace with the same settings
    favorite = again.sidebar.tree.topLevelItem(1)
    assert favorite.text(0) == "customers"
    assert favorite.foreground(0).color() == QColor(again.colors.null)
    assert tr("It is no longer in the database") in favorite.toolTip(0)
    again.open_place(table("customers"))
    assert len(again.tabs) == 0
    assert tr("It is no longer in the database") in again.notice.text()
    assert "customers" in store[PREFIX + "favorites"]  # only the name


def test_ctrl_k_finds_without_accents_opens_with_enter_and_closes_with_esc(coordinator):
    start(coordinator)
    ws = workspace(coordinator)
    run(coordinator, "CREATE TABLE readings(x INT); CREATE TABLE niño(x INT);", has("niño"))
    shortcut(ws, "Ctrl+K").activated.emit()
    palette = ws.command_palette
    assert palette.isVisible()
    QTest.keyClicks(palette.edit, "nino")
    assert palette.shown[0].title == "niño"
    QTest.keyClick(palette.edit, Qt.Key.Key_Return)
    assert not palette.isVisible()
    assert ws.tabs.current.name == "niño"
    ws.open_palette()
    QTest.keyClicks(palette.edit, "rdng")
    assert palette.shown[0].title == "readings"
    QTest.keyClick(palette.edit, Qt.Key.Key_Escape)
    assert not palette.isVisible()
    assert ws.tabs.current.name == "niño"
    ws.open_palette()
    titles = [e.title for e in palette.shown]
    assert titles[0] == "niño"  # no text: the open tabs first
    assert tr("New query") in titles


def test_ctrl_k_with_a_thousand_objects_answers_under_50_ms_per_key(coordinator):
    start(coordinator)
    ws = workspace(coordinator)
    sql = " ".join(f"CREATE TABLE tbl_{i:04d}_usage(x INT);" for i in range(1000))
    run(coordinator, sql, lambda c: len(c.objects) >= 1000)
    ws.open_palette()
    worst = 0.0
    for text in ("t", "ta", "tab", "tbl_09", "tbl_099", "cnsm", "xyz"):
        begin = time.perf_counter()
        ws.command_palette.refresh(text)
        worst = max(worst, time.perf_counter() - begin)
    assert worst < 0.05, worst
    ws.command_palette.refresh("tbl_0999")
    assert ws.command_palette.shown[0].title == "tbl_0999_usage"


def test_window_and_panel_share_the_same_tabs_and_the_sidebar_choice_is_remembered(coordinator, iface):
    start(coordinator)
    run(coordinator, "CREATE TABLE a(x INT);", has("a"))
    iface.mainWindow().resize(1200, 800)
    iface.mainWindow().show()
    store = Store()
    ws = ProWorkspace(coordinator, lambda: None, store)
    controller = ProController(iface, ws, store)
    controller.set_visible(True)
    ws.open_place(table("a"))
    ws.new_query()
    assert controller.window.isVisible() and ws.sidebar.isVisible()
    ws.dock_button.click()
    assert controller.mode is Mode.DOCK and controller.dock.isVisible()
    assert not controller.window.isVisible()
    assert ws.parent() is controller.dock.slot
    assert [p.kind for p in ws.tabs.places()] == [TABLE, QUERY]  # nothing is lost
    assert not ws.sidebar.isVisible() and not ws.dock_button.isVisible()
    assert controller.dock.header.status.text() == ws.status()[1]
    assert controller.dock.header.minimumSizeHint().width() < 360  # the state is trimmed: it fits narrow
    controller.dock.header.window_button.click()
    assert controller.mode is Mode.WINDOW and controller.window.isVisible()
    assert ws.parent() is controller.window.slot and ws.sidebar.isVisible()
    shortcut(ws, "Ctrl+B").activated.emit()
    assert not ws.sidebar.isVisible() and str(store[PREFIX + "sidebar"]) == "0"
    assert coordinator.state is SessionState.READY  # changing the layout does not touch the session
    controller.unload()
    again = ProWorkspace(coordinator, lambda: None, store)
    controller = ProController(iface, again, store)
    controller.set_visible(True)
    assert not again.sidebar.isVisible()  # Ctrl+B is remembered
    controller.unload()


def test_the_style_stays_inside_geoduck_and_every_icon_button_has_a_name(coordinator):
    before = QApplication.instance().styleSheet()
    ws = workspace(coordinator)
    assert QApplication.instance().styleSheet() == before
    for widget in ws.findChildren(QPushButton):
        if not widget.text():
            assert widget.accessibleName() and widget.toolTip(), widget.objectName()


def test_a_folded_database_with_many_tables_is_built_when_unfolded_and_still_searchable(coordinator):
    """#174: with thousands of tables, the explorer does not create the rows of what is collapsed; expanding,
    searching and revealing (Ctrl+click in the SQL) create them."""
    start(coordinator)
    ws = workspace(coordinator)
    tables = "; ".join(f"CREATE TABLE t_{i:04d} (x INT)" for i in range(2000))
    run(coordinator, tables, has("t_1999"))
    tree = ws.sidebar.tree
    database = next(
        tree.topLevelItem(i)
        for i in range(tree.topLevelItemCount())
        if tree.topLevelItem(i).text(0) == "memory"
    )
    assert database.childCount() == 2000  # expanded: all
    database.setExpanded(False)
    ws.sidebar.render(coordinator.catalog)
    database = next(
        tree.topLevelItem(i)
        for i in range(tree.topLevelItemCount())
        if tree.topLevelItem(i).text(0) == "memory"
    )
    assert database.childCount() == 0 and not database.isExpanded()
    assert database.childIndicatorPolicy() == QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
    ws.sidebar.search.edit.setText("t_1234")
    assert [p.name for p in ws.sidebar.visible_places()] == ["t_1234"]
    ws.sidebar.search.edit.clear()
    ws.sidebar.render(coordinator.catalog)
    assert ws.sidebar.reveal("memory", "main", "t_0042")
    assert tree.currentItem().text(0) == "t_0042"


def test_ctrl_k_narrows_each_key_and_finds_the_same_as_a_full_search():
    """#174: each extra letter only searches among what already matched, without losing results."""
    from geoduck.ui.pro import fuzzy

    names = [fuzzy.fold(n) for n in ("usage_total", "costs", "zone_north", "counters", "Año_2024", "cons")]
    for query in ("c", "co", "with", "cons", "cnt", "ano"):
        letters = fuzzy.in_order_pattern(query)
        pool = [n for n in names if letters.search(n)]
        assert fuzzy.rank(query, pool, lambda n: n) == fuzzy.rank(query, names, lambda n: n)


def test_without_spatial_at_start_a_notice_offers_retry(coordinator, monkeypatch):
    """#193: if `spatial` could not be installed at start, the notice says why and «Retry» installs it."""
    from geoduck.app.events import SessionStarted, SpatialActivated
    from geoduck.domain.operations import EngineInfo

    start(coordinator)
    ws = workspace(coordinator)
    bars, retries = [], []
    ws.push_bar = lambda text, level, actions: bars.append((text, level, actions))
    monkeypatch.setattr(coordinator, "activate_spatial", lambda *, install: retries.append(install))
    info = EngineInfo(
        "2.0.0", ":memory:", True, "memory", spatial_error="IO Error: Failed to download extension"
    )
    ws._on_event(SessionStarted(info))
    text, level, actions = bars[-1]
    assert text == (
        "The «spatial» extension is required for spatial analysis. It could not be installed. "
        "IO Error: Failed to download extension"
    )
    assert level == "warning"
    assert [label for label, _ in actions] == ["Retry", "Install from a file…"]
    actions[0][1]()
    assert retries == [True]
    files = []
    monkeypatch.setattr(coordinator, "install_spatial_from", files.append)
    ws._ask_spatial_file = lambda: "D:/downloads/spatial.duckdb_extension.gz"
    actions[1][1]()
    assert files == ["D:/downloads/spatial.duckdb_extension.gz"]
    ws._on_event(SpatialActivated("1.5", "true"))
    assert bars[-1][0] == "The «spatial» extension is loaded: spatial analysis is available."


def test_the_export_window_shows_duckdbs_progress(qgis_app, tmp_path):
    """#174, item 3: «Writing… 42 %» with the progress DuckDB reports (1.5 and 2.0)."""
    from geoduck.app.events import ExportStarted
    from geoduck.domain.export import ExportFormat, ExportRequest
    from geoduck.ui.pro.export_progress import ExportProgress

    request = ExportRequest("SELECT 1", str(tmp_path / "output.csv"), ExportFormat.CSV)
    values: list[float | None] = [None]
    trace = ExportProgress(
        None, ExportStarted(1, request), cancel=lambda: None, load=lambda _p: None, progress=lambda: values[0]
    )
    assert trace.row.status.text() == "Writing…"
    values[0] = 42.4
    trace._render()
    assert trace.row.status.text() == "Writing… 42 %"
    assert trace.steps[1].progress == 0.424
    trace.window.close()


def test_a_closed_export_window_is_freed(qgis_app, tmp_path):
    """#175: each export opens its window; closing it frees it (it used to stay in memory)."""
    from qgis.PyQt import sip

    from geoduck.app.events import ExportFinished, ExportStarted
    from geoduck.domain.export import ExportFormat, ExportReport, ExportRequest
    from geoduck.ui.pro.export_progress import ExportProgress

    path = tmp_path / "output.csv"
    path.write_text("n\n1\n")
    request = ExportRequest("SELECT 1", str(path), ExportFormat.CSV)
    trace = ExportProgress(None, ExportStarted(1, request), cancel=lambda: None, load=lambda _p: None)
    trace.finish(ExportFinished(1, ExportReport(str(path), ExportFormat.CSV, 1, ())))
    window = trace.window
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(window)


def _controller(coordinator, iface, store):
    iface.mainWindow().resize(1200, 800)
    iface.mainWindow().show()
    canvas = iface.mapCanvas()
    canvas.resize(800, 500)
    canvas.show()
    ws = ProWorkspace(coordinator, lambda: None, store)
    return ProController(iface, ws, store), canvas


def test_the_map_button_appears_only_while_the_window_is_minimized_and_one_click_brings_it_back(
    coordinator, iface
):
    start(coordinator)
    controller, canvas = _controller(coordinator, iface, Store())
    button = controller.map_button
    assert button is not None and button.parentWidget() is canvas
    controller.set_visible(True)
    assert not button.isVisible()
    controller.minimize_for_map()
    assert controller.window.isMinimized() and button.isVisible()
    assert (
        button.geometry().right() > canvas.width() - 40 and button.geometry().bottom() > canvas.height() - 40
    )
    assert button.state == "ok" and controller.workspace.status()[1] in button.toolTip()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not controller.window.isMinimized() and controller.window.isVisible()
    assert not button.isVisible()
    controller.set_mode(Mode.DOCK)
    controller.window.showMinimized()
    assert not button.isVisible()  # docked, there is no window to bring
    controller.unload()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert canvas.findChild(QWidget, "GeoDuckMapButton") is None


def _drag_to(widget, point):
    local = QPointF(point)
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        local,
        QPointF(widget.mapToGlobal(point)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def test_the_map_button_can_be_dragged_and_keeps_its_place_from_the_corner(coordinator, iface):
    store = Store()
    controller, canvas = _controller(coordinator, iface, store)
    controller.set_visible(True)
    controller.minimize_for_map()
    button = controller.map_button
    start_pos = button.pos()
    middle = button.rect().center()
    QTest.mousePress(button, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle)
    _drag_to(button, middle - QPoint(150, 100))
    QTest.mouseRelease(
        button, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle - QPoint(150, 100)
    )
    assert controller.window.isMinimized()  # dragging does not open the window
    moved = button.pos()
    assert moved.x() < start_pos.x() - 100 and moved.y() < start_pos.y() - 60
    right, bottom = canvas.width() - button.width() - moved.x(), canvas.height() - button.height() - moved.y()
    assert store[PREFIX + "map_button/offset"] == f"{right},{bottom}"
    canvas.resize(900, 600)
    QApplication.processEvents()
    assert canvas.width() - button.width() - button.x() == right  # stays at the same distance from the corner
    controller.unload()
    again, _ = _controller(coordinator, iface, store)
    again.set_visible(True)
    again.minimize_for_map()
    assert canvas.height() - again.map_button.height() - again.map_button.y() == bottom
    again.unload()
