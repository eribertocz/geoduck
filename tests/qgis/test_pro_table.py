# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro table tab (G9 · E3; workspace-pro-spec §4; AT-WSP-003, 004, 012 partial).

Real PyQGIS with a real DuckDB session: pages of 100 rows, sorting, chips, search, «View SQL», row detail,
«Structure», copy, and the table re-reads when the user's SQL changes the data.
"""

from __future__ import annotations

import contextlib
import gc
import time

import pytest
from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt
from qgis.PyQt.QtWidgets import QApplication

from geoduck.app.coordinator import SessionCoordinator
from geoduck.domain.browse import GT, LT, PAGE, Filter
from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope
from geoduck.plugin import make_memory_engine
from geoduck.ui.dispatcher import QtDispatcher
from geoduck.ui.pro.places import QUERY, TABLE, VIEW, Place
from geoduck.ui.pro.table_page import GRID, TablePage
from geoduck.ui.pro.workspace import ProWorkspace
from tests.qgis.conftest import wait_for

pytestmark = pytest.mark.qgis

_CREATED: list = []


class Store(dict):
    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, defaultValue)

    def setValue(self, key, value):
        self[key] = value


@pytest.fixture(autouse=True)
def delete_widgets_in_the_main_thread():
    """Workspaces are deleted on the main thread: Python's collector may run on the engine's."""
    yield
    while _CREATED:
        widget = _CREATED.pop()
        with contextlib.suppress(RuntimeError):
            widget.detach_coordinator()
            widget.close()
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture
def coordinator(qgis_app):
    dispatcher = QtDispatcher()
    coordinator = SessionCoordinator(make_memory_engine, dispatcher)
    coordinator.start_memory_session()
    assert wait_for(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    yield coordinator
    coordinator.shutdown(10)
    dispatcher.close()


def run(coordinator, sql):
    coordinator.execute_sql(sql, RunScope.ALL)
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    wait_for(lambda: False, 0.2)


def scalar(coordinator, sql):
    answers = []
    coordinator.read_rows(sql, 1, answers.append)
    assert wait_for(lambda: answers)
    return answers[0].rows[0][0]


def open_table(coordinator, name, kind=TABLE):
    ws = ProWorkspace(coordinator, lambda: None, Store())
    _CREATED.append(ws)
    ws.resize(1300, 800)
    ws.show()
    ws.open_place(Place(kind, name, "memory", "main"))
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert isinstance(page, TablePage)
    return ws, page


def loaded(page):
    return page.body.currentIndex() == GRID and page.model.rowCount() > 0


def counted(page):
    return page.total is not None


@pytest.fixture
def customers(coordinator):
    run(
        coordinator,
        "CREATE TABLE customers AS SELECT range AS id, "
        "CASE WHEN range % 10 = 0 THEN NULL ELSE 'Client ' || range END AS name, "
        "(range % 500) * 1.5 AS kwh FROM range(1000000);",
    )
    return coordinator


def test_a_million_rows_first_page_quickly_then_the_total(customers):
    begin = time.perf_counter()
    _ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page))
    elapsed = time.perf_counter() - begin
    assert elapsed < 2.0, elapsed  # target §13: < 0.5 s on the reference machine (measured in E7)
    shown = page.model.rowCount()  # #170: the model only has the rows in view
    assert 0 < shown <= PAGE and shown == min(page.model.visible, PAGE)
    assert wait_for(lambda: counted(page))
    assert page.total == 1_000_000
    # the footer counts the rows fully in view (the bottom one may be half visible)
    assert page.range_label.text() == tr("Rows {} of {}").format(f"1–{page.model.full}", "1,000,000")
    assert [c.name for c in page.model.columns] == ["id", "name", "kwh"]
    assert page.model.headerData(0, 2) == "1"  # row number (vertical)
    # the type is no longer next to the name: its family's icon and the full type in the tooltip (2026-11-13)
    assert page.model.families == ("integer", "text", "decimal")
    tip = page.model.headerData(2, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    assert tip.startswith("kwh · decimal(")  # (15,1) or (21,1) depending on the DuckDB version


def test_sort_filters_search_and_pages_match_sql(customers):
    _ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page))
    page.header.sort_requested.emit(2)  # kwh's ⇅ (#144): ascending
    assert wait_for(lambda: loaded(page) and page.browse.order == ("kwh", True))
    page.header.sort_requested.emit(2)  # descending
    assert wait_for(lambda: loaded(page) and page.model.rows[0][2] == 748.5)
    assert page.browse.order == ("kwh", False)
    page.add_filter(Filter("kwh", GT, "700"))  # a column filter goes to its box
    page.add_filter(Filter("id", LT, "200000"))
    assert wait_for(
        lambda: page.header.boxes["kwh"].text() == "> 700" and page.browse.box("id") == "< 200000"
    )
    expected = scalar(customers, "SELECT count(*) FROM customers WHERE kwh > 700 AND id < 200000")
    assert wait_for(lambda: page.total == expected)
    page.search.edit.setText("client 19")
    page.search.edit.returnPressed.emit()
    expected = scalar(
        customers,
        "SELECT count(*) FROM customers WHERE kwh > 700 AND id < 200000 AND name ILIKE '%client 19%'",
    )
    assert wait_for(lambda: page.total == expected and loaded(page))
    first = page.model.row(0)[0]
    assert page.total > PAGE
    page.go(PAGE)  # #170: scroll to row 101 (formerly «›»)
    assert wait_for(lambda: page.offset == PAGE and page.model.row(0) is not None)
    assert page.model.row(0)[0] != first
    assert page.range_label.text().startswith(tr("Rows {} of {}").split("{}")[0] + "101–")
    page.go(0)
    assert wait_for(lambda: page.offset == 0 and page.model.row(0)[0] == first)
    page.header.boxes["kwh"].clear()  # its ✕: only that filter
    assert wait_for(lambda: page.browse.boxes == (("id", "< 200000"),) and loaded(page))


def test_a_filter_box_marks_its_column_and_no_rows_keeps_the_boxes(customers):
    """#144: the box under the header filters (contains) and its column turns teal; without rows, the headers
    and their boxes stay so they can be fixed, with «Clear filters ▾» on top."""
    _ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page))
    assert page.header.filters_visible and page.header.boxes["name"].isVisibleTo(page)
    page.header.boxes["name"].setText("no exists")
    page.header.boxes["name"].returnPressed.emit()
    assert wait_for(lambda: page.browse.boxes == (("name", "no exists"),))
    assert page.header.filtered == {"name"}
    assert wait_for(lambda: page.total == 0 and page.data.no_rows.isVisible())
    assert page.body.currentIndex() == GRID and page.header.boxes["name"].isVisible()  # can be fixed
    assert (
        page.clear_button.isVisible()
        and page.clear_button.text() == tr("Clear filters ({})").format(1) + " ▾"
    )
    page.data.clear_filters()
    assert wait_for(lambda: loaded(page))
    assert not page.browse.filtered and page.header.boxes["name"].text() == ""


def test_view_sql_opens_the_equivalent_query(customers):
    ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page))
    tools = [page.data.tools.itemAt(i).widget() for i in range(page.data.tools.count())]
    at = tools.index(page.sql_button)  # next to Export and Load, on the right
    assert tools[at + 1 : at + 3] == [page.export_button, page.load_button]
    assert page.sql_button.isVisibleTo(page)
    assert page.sql_button.toolTip() == tr(
        "View SQL: opens the query of this table, with its filters and order, in a new tab"
    )
    page.add_filter(Filter("kwh", GT, "700"))
    assert wait_for(lambda: page.browse.box("kwh") == "> 700")
    page.sql_button.click()
    query = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert ws.tabs.current.kind == QUERY
    assert query.editor.text() == page.browse.display_sql()
    assert 'WHERE ("kwh" > 700)' in query.editor.text()


def test_row_detail_shows_full_values_and_a_geometry_summary(coordinator):
    long_text = "x" * 3000
    run(
        coordinator,
        f"CREATE TABLE places AS SELECT 1 AS id, '{long_text}' AS note, NULL::VARCHAR AS empty_col, "
        "'POLYGON((0 0, 1 0, 1 1, 0 0))'::GEOMETRY AS geom;",
    )
    _ws, page = open_table(coordinator, "places")
    assert wait_for(lambda: loaded(page))
    assert not page.detail.isVisible()  # collapsed until opened with ◫
    page.detail_button.setChecked(True)
    assert page.detail.isVisible()
    assert wait_for(lambda: dict(page.detail.fields).get("geom", "").startswith("POLYGON"))
    fields = dict(page.detail.fields)
    assert fields["note"] == long_text  # complete (the grid abbreviates it)
    assert page.model.data(page.model.index(0, 1)).endswith("…")
    assert fields["empty_col"] == "NULL"
    assert fields["geom"] == " · ".join(["POLYGON", tr("no CRS"), tr("{} vertices").format(4)])
    page.detail_button.setChecked(False)
    assert not page.detail.isVisible()


def test_structure_of_a_table_and_a_view(coordinator):
    run(
        coordinator,
        "CREATE TABLE keys (id INTEGER PRIMARY KEY, code VARCHAR UNIQUE, x DOUBLE NOT NULL);"
        " INSERT INTO keys VALUES (1, 'a', 1.0), (2, 'b', 2.0);"
        " CREATE VIEW v_keys AS SELECT id FROM keys;",
    )
    _ws, page = open_table(coordinator, "keys")
    assert wait_for(lambda: loaded(page) and counted(page))
    page.mode.buttons[1].click()
    table = page.structure.table
    assert wait_for(lambda: table.rowCount() == 3 and page.structure.create.toPlainText())
    rows = [[table.item(r, c).text() for c in range(4)] for r in range(3)]
    assert rows[0] == ["id", "INTEGER", tr("no"), tr("primary")]
    assert rows[1][3] == tr("unique")
    assert rows[2][2] == tr("no")
    assert page.structure.create.toPlainText().startswith("CREATE TABLE keys")
    assert tr("{0} rows").format(2) in page.structure.summary.text()
    assert not page.search.isVisible()
    _ws2, view = open_table(coordinator, "v_keys", VIEW)
    assert wait_for(lambda: loaded(view))
    view.mode.buttons[1].click()
    assert wait_for(lambda: "SELECT id FROM keys" in view.structure.create.toPlainText())


def test_ctrl_c_copies_the_selected_rows_as_text(coordinator):
    run(coordinator, "CREATE TABLE two AS SELECT * FROM (VALUES (1, 'a'), (2, NULL)) t(n, s);")
    _ws, page = open_table(coordinator, "two")
    assert wait_for(lambda: loaded(page))
    page.grid.selectAll()
    page.copy_selection()
    assert QApplication.clipboard().text() == "1\ta\n2\t"


def test_user_sql_that_changes_data_reloads_the_page(coordinator):
    run(coordinator, "CREATE TABLE changing AS SELECT 1 AS n;")
    _ws, page = open_table(coordinator, "changing")
    assert wait_for(lambda: loaded(page) and page.total == 1)
    run(coordinator, "INSERT INTO changing VALUES (2), (3);")
    assert wait_for(lambda: page.total == 3 and page.model.rowCount() == 3)


def test_a_dropped_table_says_so_and_a_closed_tab_stops_listening(coordinator):
    run(coordinator, "CREATE TABLE efimera AS SELECT 1 AS n;")
    ws, page = open_table(coordinator, "efimera")
    assert wait_for(lambda: loaded(page))
    run(coordinator, "DROP TABLE efimera;")
    assert wait_for(lambda: page.body.currentIndex() != GRID)
    assert page.retry_button.isVisible()
    ws.tabs.close_current()
    assert page._closed
    run(coordinator, "CREATE TABLE efimera AS SELECT 1 AS n;")  # nothing reaches the closed tab


def test_scrolling_reads_blocks_by_position_and_never_keeps_the_whole_table(customers):
    """#170 (mockup `scroll`): no ‹ ›; the wheel, the keys and the bar reach any row; the missing blocks are
    read when scrolling stops, by `rowid` if they are consecutive; only a few thousand in memory."""
    from qgis.PyQt.QtCore import QPoint, QPointF
    from qgis.PyQt.QtGui import QWheelEvent
    from qgis.PyQt.QtWidgets import QApplication

    from geoduck.ui.pro.grid import KEEP_BLOCKS

    _ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page) and counted(page))
    data = page.data
    assert wait_for(lambda: data.dense)  # rowid 0..999,999 without gaps
    assert not hasattr(page, "next_button") and data.vbar.isVisible()
    assert data.vbar.maximum() >= 1_000_000 - data.model.visible
    data.vbar.setValue(999_000)  # drag the bar
    assert wait_for(lambda: data.model.row(0) is not None and data.model.row(0)[0] == 999_000, 10)
    assert page.range_label.text().startswith(tr("Rows {} of {}").split("{}")[0] + "999,001–")
    wheel = QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    QApplication.sendEvent(page.grid.viewport(), wheel)
    assert page.offset == 999_003  # 3 rows per wheel step
    assert wait_for(lambda: data.model.row(0) is not None and data.model.row(0)[0] == 999_003, 10)
    data.scroll_to(10**12)  # past the end: the last window
    assert page.offset == 1_000_000 - data.model.full  # the last row, fully at the bottom
    data.scroll_to(0)
    assert wait_for(lambda: data.model.row(0) is not None and data.model.row(0)[0] == 0, 10)
    assert len(data.model.blocks) <= KEEP_BLOCKS + 1  # never the whole table in the interface


def test_at_the_end_the_last_row_is_whole_and_not_cut_off(customers):
    """The last row in view is not cut (or hidden) under the grid's edge."""
    _ws, page = open_table(customers, "customers")
    assert wait_for(lambda: loaded(page) and counted(page))
    data = page.data
    data.scroll_to(10**12)
    model = data.model
    assert model.top + model.full == page.total  # the last row is the last one fully in view
    last = model.full - 1
    rect = page.grid.visualRect(model.index(last, 0))
    assert rect.bottom() < page.grid.viewport().height()
    assert wait_for(lambda: model.row(last) is not None and model.row(last)[0] == page.total - 1, 10)
