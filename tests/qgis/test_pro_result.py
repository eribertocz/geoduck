# SPDX-License-Identifier: GPL-2.0-or-later
"""Result and filters (#144; workspace-pro-spec §4, §5): detail, spreadsheet-like selection, Ctrl+C with
DuckDB, ⇅, column summary, filters (boxes, chips, right-click, WHERE bar) in the table and in a query
result, and the collapsible result.

Real PyQGIS with a real DuckDB session.
"""

from __future__ import annotations

import pytest
from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QItemSelectionModel, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QPushButton

from geoduck.domain.filters import BETWEEN, CONTAINS, EXCLUDE, FILTER, GREATER_EQ, NOT_CONTAINS
from geoduck.domain.i18n import tr
from geoduck.domain.sql import RunScope
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_query import (
    done,
    new_query,
    recovery_dir,  # noqa: F401 - deletes the workspaces on the main thread
    workspace,
)
from tests.qgis.test_pro_table import coordinator, counted, loaded, open_table, run  # noqa: F401

pytestmark = pytest.mark.qgis


@pytest.fixture
def readings(coordinator):  # noqa: F811
    run(
        coordinator,
        "CREATE TABLE readings AS SELECT range AS id, 'client ' || range AS name, "
        "CASE range % 3 WHEN 0 THEN 'South' WHEN 1 THEN 'North' ELSE NULL END AS zone, "
        "(range % 100) * 1.5 AS kwh FROM range(250);",
    )
    return coordinator


def _count(coordinator, sql):  # noqa: F811 - the test's session
    answers = []
    coordinator.read_rows(sql, 1, answers.append)
    assert wait_for(lambda: answers)
    return answers[0].rows[0][0]


def test_filter_boxes_and_the_where_bar_keep_the_last_valid_filter(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    data = page.data
    data.apply_box("zone", "=South")
    expected = _count(readings, "SELECT count(*) FROM readings WHERE zone = 'South'")
    assert wait_for(lambda: page.total == expected and loaded(page))
    assert page.header.boxes["zone"].property("active") is True and data.filter_count() == 1
    assert data.count_label.text() == tr("{0} of {1} rows").format(expected, 250)
    data.apply_box("kwh", "> 50 AND <")  # error: the box turns red and the previous filter stays
    assert wait_for(lambda: page.header.boxes["kwh"].property("invalid") is True)
    assert page.browse.box("kwh") == "" and page.total == expected
    data.apply_box("kwh", "> 50 AND < 100")
    both = _count(readings, "SELECT count(*) FROM readings WHERE zone = 'South' AND kwh > 50 AND kwh < 100")
    assert wait_for(lambda: page.total == both)
    assert page.header.boxes["kwh"].property("invalid") is False
    data.where_edit.setText("kwh >> 80")
    data.apply_where()  # DuckDB does not understand it: red bar, message and the last valid filter
    assert wait_for(lambda: data.where_error.text().startswith("✕ "))
    assert data.where_edit.property("invalid") is True and page.browse.where == ""
    data.where_edit.setText("id % 2 = 0")
    data.apply_where()
    even = _count(
        readings,
        "SELECT count(*) FROM readings WHERE zone = 'South' AND kwh > 50 AND kwh < 100 AND id % 2 = 0",
    )
    assert wait_for(lambda: page.total == even and data.filter_count() == 3)
    assert data.where_error.text() == ""
    page.header.boxes["zone"].clear()  # the zone's ✕
    assert wait_for(lambda: page.browse.box("zone") == "" and page.header.boxes["zone"].text() == "")
    assert 'WHERE ("kwh" > 50 AND "kwh" < 100)\n  AND (id % 2 = 0)' in page.browse.display_sql()


def test_right_click_filters_or_excludes_the_chosen_cells(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    data = page.data
    zone = page.model.columns[2]
    data.grid.setCurrentIndex(page.model.index(0, 2))
    menu = data.cell_menu(data.grid.visualRect(page.model.index(0, 2)).center())
    titles = [a.text() for a in menu.actions() if a.text()]
    assert titles == [tr("Filter"), tr("Copy") + "\tCtrl+C", tr("Copy with headers") + "\tCtrl+Shift+C"]
    sub = {a.text(): a for a in data.last_filter_menu.actions() if a.text()}
    assert list(sub) == [
        tr("Equal to"),
        tr("Not equal to"),
        tr("Contains"),
        tr("Does not contain"),
        tr("Greater than"),
        tr("Less than"),
        tr("Greater or equal"),
        tr("Less or equal"),
        tr("Between…"),
        tr("Only empty"),
        tr("Without empty"),
    ]
    assert sub[tr("Contains")].isEnabled() and not sub[tr("Greater than")].isEnabled()  # text
    menu.close()
    data.apply_cells([(zone, "South"), (zone, "North")], FILTER)  # same column: «or»
    expected = _count(readings, "SELECT count(*) FROM readings WHERE zone IN ('South', 'North')")
    assert wait_for(lambda: page.total == expected)
    assert page.header.boxes["zone"].text() == "IN ('South', 'North')"
    data.clear_filters()
    assert wait_for(lambda: not page.browse.filtered and page.total == 250)
    data.apply_cells([(zone, "South"), (page.model.columns[0], 0)], EXCLUDE)  # several columns: NOT (… and …)
    assert wait_for(lambda: page.total == 249)
    assert not page.browse.extra and data.where_edit.text().startswith("NOT coalesce(")  # to the WHERE bar


def test_sort_with_the_header_icon_and_choose_a_whole_column(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    header = page.header
    rect = header._sort_rect(3)
    assert header.section_at_sort(rect.center()) == 3
    assert header.section_at_sort(rect.center() - rect.topLeft() + header._sort_rect(0).topLeft()) == 0
    header.sort_requested.emit(3)
    assert wait_for(lambda: page.total == 250 and loaded(page) and page.model.rows[1][3] == 0)
    assert page.grid.selectionModel().selectedIndexes() == []  # sorting does not select the column
    page.grid.selectColumn(3)  # click on the name: the whole column (logical: all rows)
    assert page.data.whole_columns() == [3]
    # the column summary (#144, item 11), from DuckDB over the 250 rows, not only the page
    assert wait_for(lambda: page.column_summary.text().startswith("kwh · Σ 16,687.5 · x̄ 66.75"))
    assert tr("max {}").format("148.5") in page.column_summary.text()
    assert tr("nulls {}").format(0) in page.column_summary.text()


def test_ctrl_c_of_whole_columns_is_written_by_duckdb_without_a_row_limit(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page) and page.total == 250)
    page.grid.selectColumn(0)
    page.copy_selection()  # 250 rows, more than the page: DuckDB reads them
    assert wait_for(lambda: QApplication.clipboard().text().count("\n") == 249)
    assert QApplication.clipboard().text().split("\n")[:3] == ["0", "1", "2"]
    page.grid.selectionModel().select(
        page.model.index(0, 1),
        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Columns,
    )
    page.data.copy_selection(headers=True)  # two whole columns, with headers
    assert wait_for(lambda: QApplication.clipboard().text().startswith("id\tname\n0\tclient 0\n"))
    assert QApplication.clipboard().text().count("\n") == 250
    page.grid.clearSelection()
    page.grid.selectionModel().select(page.model.index(2, 1), QItemSelectionModel.SelectionFlag.Select)
    page.copy_selection()  # one cell: from the page
    assert QApplication.clipboard().text() == "client 2"


def test_the_detail_starts_folded_and_follows_the_chosen_cell_without_a_close_button(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    assert not page.detail.isVisible() and not page.detail_button.isChecked()  # collapsed when opened
    page.detail_button.click()
    assert page.detail.isVisible()
    page.grid.setCurrentIndex(page.model.index(4, 2))
    assert page.detail.title.text() == tr("Row {}").format(5)
    page.grid.setFocus()
    from qgis.PyQt.QtTest import QTest

    QTest.keyClick(page.grid, Qt.Key.Key_Down)
    assert page.detail.title.text() == tr("Row {}").format(6)
    assert page.detail_button.isChecked()
    page.detail_button.click()
    assert not page.detail.isVisible() and not page.detail_button.isChecked()


def test_a_query_result_filters_with_duckdb_and_exports_what_is_shown(readings):
    ws = workspace(readings)
    page = new_query(ws, "SELECT * FROM readings;")
    page.run_button.click()
    assert wait_for(lambda: done(readings, page) and page.model.rowCount() > 0)  # those in view (#170)
    assert wait_for(lambda: page.data.total == 250)
    # no toggle: the boxes and the WHERE bar, always in view
    assert page.data.filter_bar.isVisibleTo(page) and page.header.filters_visible
    assert not hasattr(page, "filter_button") and not hasattr(page.data, "funnel_button")
    assert not page.data.tools_row.isVisibleTo(page)  # no filters, no counter row
    page.data.apply_box("zone", "=North")
    expected = _count(readings, "SELECT count(*) FROM readings WHERE zone = 'North'")
    assert wait_for(lambda: page.data.total == expected)
    assert all(row[2] == "North" for row in page.model.rows)
    shown = min(page.model.rowCount(), page.model.full)  # those fully in view
    assert page.range_label.text().startswith(tr("Rows {} of {}").format(f"1–{shown}", expected))
    loads = []
    page._loader = lambda *args, **kwargs: loads.append(args)
    page.load_in_qgis("copy")
    assert "AS geoduck_q" in loads[0][0] and "\"zone\" = 'North'" in loads[0][0]
    assert page.data.tools_row.isVisibleTo(page) and page.data.clear_button.isVisibleTo(page)
    assert page.data.sql_button.isHidden()  # the SQL is already in the editor: «View SQL» only for tables
    assert not hasattr(page, "view_sql_requested")


def test_a_write_with_rows_cannot_be_filtered_again(readings):
    ws = workspace(readings)
    page = new_query(ws, "CREATE TABLE w AS SELECT range AS n FROM range(5); DELETE FROM w RETURNING n;")
    page.execute(RunScope.ALL)
    assert wait_for(lambda: done(readings, page) and page.results)
    assert not page.header.filters_visible and not page.data.replayable  # no boxes: not repeated
    assert not page.header.sortable


def test_the_result_folds_and_the_editor_takes_the_whole_height(readings):
    QgsSettings().remove("geoduck/pro/result_height")
    ws = workspace(readings)
    page = new_query(ws, "SELECT 1 AS one;")
    page.run_button.click()
    assert wait_for(lambda: done(readings, page) and page.results)
    before = page.split.sizes()
    page.toggle_result()  # ⌄ (or Ctrl+J, or double click on the bar)
    assert not page.result_open and not page.result_body.isVisible()
    head = page.result_head.sizeHint().height()
    assert page.split.sizes()[1] <= head and page.split.sizes()[0] > before[0]
    assert page.fold_button.toolTip() == tr("Show the result · Ctrl+J")
    page.run_button.click()  # when running, it opens by itself, with the height it had
    assert page.result_open and page.result_body.isVisible()
    assert abs(page.split.sizes()[1] - before[1]) <= 2
    assert wait_for(lambda: done(readings, page))
    from qgis.PyQt.QtCore import QEvent, QPointF
    from qgis.PyQt.QtGui import QMouseEvent

    click = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(page.result_head, click)  # double click on the bar
    assert not page.result_open
    page.toggle_result()
    sizes = page.split.sizes()
    page.split.moveSplitter(sum(sizes) - head + 4, 1)  # dragging to the bottom collapses it
    assert not page.result_open
    page.toggle_result()
    page.split.moveSplitter(sum(sizes) - 300, 1)
    assert int(QgsSettings().value("geoduck/pro/result_height")) == page.split.sizes()[1]


def test_typing_in_a_filter_box_keeps_the_column_in_view_and_its_width(coordinator):  # noqa: F811
    columns = ", ".join(f"'v' || (range % 7) AS c{i}" for i in range(30))
    run(coordinator, f"CREATE TABLE wide AS SELECT range AS id, {columns} FROM range(500);")
    _ws, page = open_table(coordinator, "wide")
    assert wait_for(lambda: loaded(page))
    grid = page.data.grid
    grid.setColumnWidth(30, 300)  # the user widened it
    bar = grid.horizontalScrollBar()
    bar.setValue(bar.maximum())
    QApplication.processEvents()
    x = bar.value()
    box = page.header.boxes["c29"]
    box.setFocus()
    QTest.keyClicks(box, "v")
    assert wait_for(lambda: page.browse.box("c29") == "v")
    QTest.keyClicks(box, "1")  # typing continues while the «v» result arrives
    assert wait_for(lambda: page.browse.box("c29") == "v1" and loaded(page) and counted(page))
    QApplication.processEvents()
    assert box.text() == "v1" and box.isVisible() and box.hasFocus()
    assert bar.value() == x and grid.columnWidth(30) == 300


def test_the_filter_submenu_writes_contains_between_and_or_equal_in_the_box(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    data = page.data
    name, kwh = page.model.columns[1], page.model.columns[3]
    data.apply_cells([(name, "client 1")], CONTAINS)
    expected = _count(readings, "SELECT count(*) FROM readings WHERE name ILIKE '%client 1%'")
    assert wait_for(lambda: page.total == expected and loaded(page))
    assert page.header.boxes["name"].text() == "ILIKE '%client 1%'"
    data.apply_cells([(name, "client 1")], NOT_CONTAINS)
    assert wait_for(lambda: page.total == 250 - expected and loaded(page))
    data.clear_filters()
    assert wait_for(lambda: not page.browse.filtered and page.total == 250)
    data.apply_cells([(kwh, 147.0)], GREATER_EQ)
    expected = _count(readings, "SELECT count(*) FROM readings WHERE kwh >= 147")
    assert wait_for(lambda: page.total == expected and loaded(page))
    data.clear_filters()
    assert wait_for(lambda: not page.browse.filtered and page.total == 250)
    data.apply_cells([(kwh, 10.5)], BETWEEN)  # the other end is missing: the box waits, with the focus
    box = page.header.boxes["kwh"]
    assert box.text() == "BETWEEN 10.5 AND " and box.hasFocus() and not page.browse.filtered
    box.insert("12")
    box.returnPressed.emit()
    expected = _count(readings, "SELECT count(*) FROM readings WHERE kwh BETWEEN 10.5 AND 12")
    assert wait_for(lambda: page.total == expected and loaded(page))


def test_ctrl_space_takes_whole_columns_shift_space_rows_and_ctrl_shift_c_adds_the_headers(readings):
    from qgis.PyQt.QtTest import QTest

    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page) and page.total == 250)
    grid = page.grid
    grid.setFocus()
    grid.setCurrentIndex(page.model.index(1, 1))
    QTest.keyClick(grid, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)
    rows = {i.row() for i in grid.selectedIndexes()}
    assert rows == {1} and len(grid.selectedIndexes()) == page.model.columnCount()
    QTest.keyClick(
        grid, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    )
    assert QApplication.clipboard().text() == "id\tname\tzone\tkwh\n1\tclient 1\tNorth\t1.5"
    grid.setCurrentIndex(page.model.index(0, 1))
    QTest.keyClick(grid, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert page.data.whole_columns() == [1]
    QApplication.clipboard().clear()
    QTest.keyClick(grid, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)  # all its rows, no header
    assert wait_for(lambda: QApplication.clipboard().text().count("\n") == 249)
    assert QApplication.clipboard().text().startswith("client 0\nclient 1\n")


def test_a_wide_result_of_tens_of_thousands_of_rows_is_copied_whole(coordinator):  # noqa: F811
    """43,028 rows × 45 columns fit: the cap is one million rows, whatever the columns."""
    columns = ", ".join(f"'text ' || (range % 97) AS c{i}" for i in range(44))
    run(coordinator, f"CREATE TABLE totals AS SELECT range AS id, {columns} FROM range(43028);")
    _ws, page = open_table(coordinator, "totals")
    assert wait_for(lambda: loaded(page) and page.total == 43028)
    clipboard = QApplication.clipboard()
    clipboard.clear()
    next(a for a in page.export_menu.actions() if a.data() == "copy:tsv").trigger()
    assert wait_for(lambda: clipboard.text().count("\n") == 43028, 60)
    assert clipboard.text().split("\n", 1)[0].split("\t")[:2] == ["id", "c0"]
    assert not page.export_menu.isVisible()


def test_the_cell_menu_stays_narrow_with_many_columns_chosen(coordinator):  # noqa: F811
    columns = ", ".join(f"'v' || range AS col_long_{i}" for i in range(30))
    run(coordinator, f"CREATE TABLE wide AS SELECT {columns} FROM range(20);")
    _ws, page = open_table(coordinator, "wide")
    assert wait_for(lambda: loaded(page))
    page.grid.selectAll()
    menu = page.data.cell_menu(page.grid.visualRect(page.model.index(0, 0)).center())
    caption = menu.actions()[0].defaultWidget()
    assert caption.text().endswith(tr("and {} more").format(27)) and "col_long_29" in caption.toolTip()
    assert menu.sizeHint().width() < 600
    menu.close()


def test_the_menu_key_opens_the_cell_menu_for_the_chosen_cells(readings):
    from qgis.PyQt.QtTest import QTest

    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    grid, data = page.grid, page.data
    grid.setFocus()
    grid.setCurrentIndex(page.model.index(3, 1))
    grid.selectionModel().select(page.model.index(4, 1), QItemSelectionModel.SelectionFlag.Select)
    data.last_menu = None
    QTest.keyClick(grid, Qt.Key.Key_Menu)  # the menu key: what is selected, not the first cell
    assert data.last_menu is not None
    caption = data.last_menu.actions()[0].defaultWidget().text()
    assert caption.startswith(tr("{} cells").format(2)) and len(grid.selectedIndexes()) == 2
    data.last_menu.close()
    data.last_menu = None
    QTest.keyClick(grid, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)  # Shift+F10, the same
    assert data.last_menu is not None
    data.last_menu.close()
    from qgis.PyQt.QtCore import QPoint
    from qgis.PyQt.QtGui import QContextMenuEvent

    data.last_menu = None  # Windows sends the menu event, with the position in a corner
    QApplication.sendEvent(grid, QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(5, 5)))
    assert data.last_menu is not None and len(grid.selectedIndexes()) == 2
    data.last_menu.close()
    first = data.last_menu
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # the closed menu no longer exists
    QTest.keyClick(grid, Qt.Key.Key_Menu)  # it opens again, without an error from the deleted menu
    assert data.last_menu is not None and data.last_menu is not first
    data.last_menu.close()


def test_the_data_structure_switch_keeps_its_size(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    QApplication.processEvents()
    width, left = page.mode.width(), page.mode.x()
    page.mode.buttons[1].click()
    QApplication.processEvents()
    # in «Structure» the footer is not spread: the control stays on the left, at its size
    assert (page.mode.width(), page.mode.x()) == (width, left)


def test_more_than_a_million_rows_are_copied_too(coordinator):  # noqa: F811
    """No row cap: DuckDB writes the text, as in DB Browser or marimo."""
    run(coordinator, "CREATE TABLE many AS SELECT range AS id, range % 7 AS g FROM range(1200000);")
    _ws, page = open_table(coordinator, "many")
    assert wait_for(lambda: loaded(page) and page.total == 1_200_000, 60)
    clipboard = QApplication.clipboard()
    clipboard.clear()
    next(a for a in page.export_menu.actions() if a.data() == "copy:csv").trigger()
    assert wait_for(lambda: clipboard.text().count("\n") == 1_200_000, 120)
    text = clipboard.text()
    assert text.startswith("id,g\n0,0\n1,1\n") and text.endswith("\n1199999,3")


def test_the_where_bar_folds_to_one_line_and_unfolds_up_to_five_with_its_own_scroll(readings):
    from qgis.PyQt.QtTest import QTest

    from geoduck.ui.pro.grid import WHERE_LINES

    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    data = page.data
    data.set_filters_open(True)
    edit = data.where_edit
    one = edit.height()
    edit.setFocus()
    QTest.keyClicks(edit, "zone = 'South'")
    QTest.keyClick(edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)  # new line: it expands
    QTest.keyClicks(edit, "AND kwh > 10")
    assert edit.expanded and edit.text() == "zone = 'South'\nAND kwh > 10"
    assert edit.height() >= one + edit.fontMetrics().lineSpacing()  # two lines
    QTest.keyClick(edit, Qt.Key.Key_Return)  # Enter applies, does not type
    expected = _count(readings, "SELECT count(*) FROM readings WHERE zone = 'South' AND kwh > 10")
    assert wait_for(lambda: page.total == expected and loaded(page))
    edit.setText("\n".join(f"AND kwh > {i}" for i in range(12)))
    tall = edit.height()
    line = edit.fontMetrics().lineSpacing()
    assert edit.lines() == 12 and 5 * line <= tall < 7 * line  # stays at 5 lines
    data.where_fold.click()  # ⌃: collapsed, one line
    assert not edit.expanded and edit.height() == one and not data.where_fold.isChecked()
    data.where_fold.click()  # ⌄
    assert edit.expanded and edit.height() == tall and edit.lines() > WHERE_LINES
    assert edit.verticalScrollBar().maximum() > 0  # its own scrolling
    from qgis.PyQt.QtCore import QEvent
    from qgis.PyQt.QtGui import QFocusEvent

    # like Power BI: a click outside collapses it; the completion list does not count as outside
    QApplication.sendEvent(edit, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.PopupFocusReason))
    assert edit.expanded
    QApplication.sendEvent(edit, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert not edit.expanded and edit.height() == one


def test_each_filter_clears_with_its_x_or_esc_and_clear_filters_lists_each_group(readings):
    from qgis.PyQt.QtTest import QTest

    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page) and page.total == 250)
    data = page.data
    assert not page.clear_button.isVisible()  # no filters, not needed
    data.apply_box("zone", "=South")
    assert wait_for(lambda: page.browse.box("zone") == "=South" and loaded(page))
    data.apply_box("kwh", "> 10")
    assert wait_for(lambda: page.browse.box("kwh") == "> 10" and loaded(page))
    page.search.edit.setText("client")
    page.search.edit.returnPressed.emit()
    data.where_edit.setText("id < 200")
    data.apply_where()
    assert wait_for(lambda: page.browse.where == "id < 200" and loaded(page))
    assert page.header.filtered == {"zone", "kwh"}  # their names, in teal with ⏷
    assert (
        page.clear_button.isVisible()
        and page.clear_button.text() == tr("Clear filters ({})").format(4) + " ▾"
    )
    box = page.header.boxes["kwh"]
    assert box.isClearButtonEnabled()  # Qt's ✕, only with text
    box.setFocus()
    QTest.keyClick(box, Qt.Key.Key_Escape)  # Esc with text: like the ✕, removes that filter at once
    assert box.text() == "" and wait_for(lambda: page.browse.box("kwh") == "" and loaded(page))
    assert page.browse.box("zone") == "=South" and data.filter_count() == 3  # the others stay
    page.clear_button.click()  # the menu: each active group and «All filters»
    titles = [a.text() for a in data.clear_menu.actions() if a.text()]
    assert titles == [tr("Column filters"), tr("WHERE condition"), tr("Search"), tr("All filters")]
    data.clear_menu.close()
    data.clear_columns()  # only the boxes: WHERE and the search stay
    assert wait_for(lambda: not page.browse.boxes and page.header.boxes["zone"].text() == "" and loaded(page))
    assert page.browse.where == "id < 200" and page.browse.search == "client"
    assert data.where_edit.clear_button.isVisibleTo(data.where_edit)
    data.where_edit.clear_button.click()  # the WHERE bar's ✕
    assert wait_for(lambda: page.browse.where == "" and loaded(page))
    assert not data.where_edit.clear_button.isVisibleTo(data.where_edit)
    data.clear_search()  # «Search» in the menu: also empties its box
    assert wait_for(lambda: not page.browse.filtered and loaded(page))
    assert page.search.edit.text() == "" and not page.clear_button.isVisible()


def test_export_and_load_are_on_top_like_a_query_and_copying_a_value_shows_a_check(readings):
    _ws, page = open_table(readings, "readings")
    assert wait_for(lambda: loaded(page))
    tools = page.data.tools
    order = [tools.itemAt(i).widget() for i in range(tools.count())]
    # at the top, right of the filter bar, in the same order as the «Result» bar
    assert order.index(page.export_button) < order.index(page.load_button) < order.index(page.detail_button)
    page.detail_button.setChecked(True)
    QApplication.processEvents()
    copy = next(b for b in page.detail.findChildren(QPushButton) if b.toolTip() == tr("Copy value"))
    copy.click()
    assert copy.property("copied") is True and QApplication.clipboard().text()
