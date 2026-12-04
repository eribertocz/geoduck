# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro table tab (workspace-pro-spec §4; GD-WSP-003; AT-WSP-003, 004).

Read-only. **Data:** the shared grid (`grid.DataGrid`, #144): pages of 100 rows that DuckDB reads on demand,
filters (boxes, «Clear filters ▾», right-click, `WHERE` bar), sorting with ⇅, spreadsheet-like selection,
row detail and column summary; here, also, the search in text columns, «1–100 of 48 312» with the total
counted separately, «View SQL», export and load. **Structure:** columns (name, type, nulls, key), rows,
approximate size and the `CREATE` statement.

Every read goes to the worker through `SessionCoordinator.read_rows` (SQL from `domain.browse`) and comes back
on the interface thread; an old answer (from before another filter or order) is discarded.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication, QKeySequence
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QShortcut,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from geoduck.app.events import (
    AppEvent,
    CatalogChanged,
    ColumnsListed,
    ColumnsUnavailable,
    PreviewsInvalidated,
    SessionStateChanged,
)
from geoduck.domain.browse import Browse, Filter, page_label, size_sql, structure_sql
from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.errors import GeoDuckError
from geoduck.domain.export import ExportFormat
from geoduck.domain.i18n import decimal
from geoduck.domain.i18n import rows as rows_text
from geoduck.domain.operations import StatementOutcome
from geoduck.domain.session import SessionState
from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons
from geoduck.ui.pro.grid import GRID, DataGrid, copied_text
from geoduck.ui.pro.load import (
    export_menu,
    export_query,
    flash_copied,
    is_temporary,
    layer_name,
    load_menu,
    popup_under,
)
from geoduck.ui.pro.places import VIEW, Place
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import METRICS, Colors
from geoduck.ui.pro.widgets import SearchField, Segmented, button, icon_button, label

# -- structure -------------------------------------------------------------------------------------------


class StructureView(QWidget):
    """«Structure»: columns (name, type, nulls, key), rows, approximate size and `CREATE`."""

    def __init__(self, colors: Colors) -> None:
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(10)
        self.summary = label("", "muted")
        box.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setProperty("pro", "list")
        self.table.setHorizontalHeaderLabels([tr("Column"), tr("Type"), tr("Nulls"), tr("Key")])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        self.table.verticalHeader().setDefaultSectionSize(METRICS.row)
        box.addWidget(self.table, 3)
        row = QHBoxLayout()
        row.addWidget(label(tr("Definition"), "section"))
        row.addStretch(1)
        self.copy_button = button(tr("Copy"), "ghost", icon="copy", colors=colors)
        self.copy_button.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self.create.toPlainText())
        )
        row.addWidget(self.copy_button)
        box.addLayout(row)
        self.create = QPlainTextEdit()
        self.create.setProperty("pro", "code")
        self.create.setReadOnly(True)
        self.create.setAccessibleName(tr("Definition"))
        box.addWidget(self.create, 2)

    def show_structure(
        self,
        columns: tuple[ColumnInfo, ...],
        keys: dict[str, str],
        rows: int | None,
        size: int | None,
        sql: str,
    ) -> None:
        self.table.setRowCount(len(columns))
        for i, column in enumerate(columns):
            nulls = "" if column.nullable is None else (tr("yes") if column.nullable else tr("no"))
            for j, text in enumerate((column.name, column.data_type, nulls, keys.get(column.name, ""))):
                self.table.setItem(i, j, QTableWidgetItem(text))
        parts = [tr("{} columns").format(len(columns))]
        if rows is not None:
            parts.append(rows_text(rows))
        if size:
            parts.append(tr("about {}").format(_size(size)))
        self.summary.setText(" · ".join(parts))
        self.create.setPlainText(sql)


def _size(rows_bytes: int) -> str:
    value = float(rows_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{decimal(value)} {unit}"
        value /= 1024
    return ""


# -- the tab ------------------------------------------------------------------------------------------


class TablePage(QWidget):
    """The tab of a table or view. `view_sql(text)` opens «View SQL» in a new query.

    The data, its filters, the selection and the detail are the `DataGrid` (#144); the tab sets the table's
    columns, the search, the structure, the footer (pages, export, load) and listens to the session."""

    def __init__(
        self,
        place: Place,
        coordinator: Any,
        colors: Colors,
        view_sql: Callable[[str], object] | None = None,
        *,
        loader: Callable[..., None] | None = None,
        ask_path: Callable[[str, str, str], str] | None = None,
        notify: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__()
        self.place = place
        self.colors = colors
        self._coordinator = coordinator
        self._view_sql = view_sql
        self._loader = loader
        self._ask_path = ask_path
        self._notify = notify or (lambda _text: None)
        self.source = (place.database, place.schema, place.name)
        self.is_view = place.kind == VIEW
        self._closed = False
        self._structure_loaded = False
        self.compact = False
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.data = DataGrid(
            colors,
            self._read_rows,
            name=place.name,
            notify=self._notify,
            view_sql=view_sql,
            copy=self._copy_text,
        )
        self.data.changed.connect(self._update_range)
        self.data.filters_cleared.connect(self._search_cleared)
        self.data.copied.connect(
            lambda rows: flash_copied(self.export_button, self.colors, copied_text(rows))
        )
        self._build_tools()
        self.views = QStackedWidget()
        self.views.addWidget(self.data)
        self.structure = StructureView(colors)
        self.views.addWidget(self.structure)
        box.addWidget(self.views, 1)
        box.addWidget(self._build_footer())
        # the filter bar also goes on top in «Structure» (its structure and detail buttons)
        box.insertWidget(0, self.data.filter_bar)
        self._unsubscribe = coordinator.subscribe(self._on_event)
        self.data.show_message(tr("Loading…"))
        self.load()

    # -- what the tests and the work area see of the grid ---------------------------------------

    @property
    def browse(self) -> Browse | None:
        return self.data.browse

    @browse.setter
    def browse(self, value: Browse | None) -> None:
        self.data.browse = value

    @property
    def total(self) -> int | None:
        return self.data.total

    @property
    def offset(self) -> int:
        return self.data.offset

    @property
    def grid(self) -> Any:
        return self.data.grid

    @property
    def model(self) -> Any:
        return self.data.model

    @property
    def header(self) -> Any:
        return self.data.header

    @property
    def detail(self) -> Any:
        return self.data.detail

    @property
    def body(self) -> Any:
        return self.data.body

    @property
    def message(self) -> Any:
        return self.data.message

    @property
    def retry_button(self) -> Any:
        return self.data.retry_button

    @property
    def clear_button(self) -> Any:
        return self.data.clear_button

    @property
    def sql_button(self) -> Any:
        return self.data.sql_button

    @property
    def detail_open(self) -> bool:
        return self.data.detail_open

    # -- construction ---------------------------------------------------------------------------------

    def _build_tools(self) -> None:
        """To the right of the counter: the search, «Structure» (compact), «View SQL», Export ▾, Load into
        QGIS ▾ and the ◫ detail."""
        self.search = SearchField(
            tr("Search in text columns…"), self.colors, accessible_name=tr("Search in the table")
        )
        self.search.setFixedWidth(240)
        self.search.edit.setClearButtonEnabled(True)  # the ✕ only with text: clears and removes the search
        escape = QShortcut(QKeySequence("Escape"), self.search.edit)
        escape.setContext(Qt.ShortcutContext.WidgetShortcut)
        escape.activated.connect(self.search.edit.clear)  # Esc with text: like the ✕
        self.search.edit.returnPressed.connect(self._search_changed)
        self.search.edit.textChanged.connect(lambda text: self._search_changed() if not text else None)
        self.data.add_tool(self.search)
        # «Structure» as an icon, only in compact mode (the footer has no room for «Data | Structure»)
        self.structure_button = icon_button("info", tr("Structure: columns, types and keys"), self.colors)
        self.structure_button.setCheckable(True)
        self.structure_button.toggled.connect(self._structure_toggled)
        self.structure_button.hide()
        self.data.add_tool(self.structure_button)
        # «View SQL», Export and Load into QGIS together: all three take the table somewhere else
        self.data.sql_button.setVisible(True)
        self.data.add_tool(self.data.sql_button)
        # Export and Load into QGIS on top, as in a query's «Result» bar (same order)
        self.export_button = icon_button(
            "export", tr("Copy or export the table with its filters, search and order ▾"), self.colors
        )
        self.export_menu = export_menu(self, self.export, self.data.copy_all)
        self.export_button.clicked.connect(lambda: popup_under(self.export_menu, self.export_button))
        self.data.add_tool(self.export_button)
        self.load_button = icon_button(
            "layers", tr("Loads the table into QGIS (with its filters and search, if any)"), self.colors
        )
        self.load_menu = load_menu(
            self,
            self.colors,
            self.load_in_qgis,
            more=True,
            name=lambda: self.place.name,
            temporary=is_temporary([self.place.database]),
        )
        self.load_button.clicked.connect(lambda: popup_under(self.load_menu, self.load_button))
        self.data.add_tool(self.load_button)
        self.detail_button = icon_button("dock", tr("Show or hide the row detail"), self.colors)
        self.detail_button.setIcon(icons.toggle("dock", self.colors.muted, self.colors.accent))
        self.detail_button.setCheckable(True)
        self.detail_button.toggled.connect(self.set_detail_open)
        self.data.add_tool(self.detail_button)

    def _build_footer(self) -> QWidget:
        foot = QFrame()
        foot.setProperty("pro", "rule-top")
        foot.setFixedHeight(METRICS.bar - 4)
        row = QHBoxLayout(foot)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(10)
        self.mode = Segmented([tr("Data"), tr("Structure")], accessible_name=tr("Data or structure"))
        self.mode.changed.connect(self.show_mode)
        row.addWidget(self.mode)
        self.range_label = label("", "muted")
        row.addWidget(self.range_label)
        # #170: no ‹ ›; rows are walked by scrolling (the counter says which are visible)
        self.column_summary = label("", "muted")
        self.column_summary.setFont(ui_font(METRICS.font_small, mono=True))
        row.addWidget(self.column_summary, 1)
        # The gap that pushes the icons to the right stays even if the summary is hidden («Structure»)
        row.addStretch(1)
        return foot

    def _query_sql(self) -> str:
        """The query for «Load into QGIS» and «Export»: the table with its filters, search and order."""
        return self.browse.display_sql() if self.browse is not None else ""

    def load_in_qgis(self, kind: str) -> None:
        """«Load into QGIS ▾». Without filters or search, the table itself (a «Connected» one can be edited);
        with filters or search, only those rows."""
        if self.browse is None or self._loader is None:
            return
        whole = not self.browse.filtered
        self._loader(
            self._query_sql(),
            layer_name(self.load_menu, self.place.name),
            kind,
            source=self.source if whole else None,
            source_kind=("view" if self.is_view else "table") if whole else None,
            rows=self.total,  # #172: to know beforehand whether a Copy fits in memory
        )

    def export(self, fmt: ExportFormat) -> None:
        if self.browse is None or self._ask_path is None:
            return
        export_query(
            self._coordinator, self._query_sql(), None, self.place.name, fmt, self._ask_path, self._notify
        )

    # -- reads ----------------------------------------------------------------------------------------

    def _copy_text(self, sql: str, delimiter: str, headers: bool, done: Callable[[Any], None]) -> int | None:
        if self._closed:
            return None
        return int(self._coordinator.copy_text(sql, delimiter, headers, done))

    def _read_rows(self, sql: str, max_rows: int, done: Callable[[Any], None]) -> bool:
        if self._closed:
            return False
        try:
            self._coordinator.read_rows(sql, max_rows, done)
        except GeoDuckError:
            return False
        return True

    def _read(
        self,
        sql: str,
        max_rows: int,
        done: Callable[[StatementOutcome], None],
        fresh: Callable[[], bool] | None = None,
    ) -> bool:
        """Structure reads (data reads belong to the grid)."""
        return self.data._read(sql, max_rows, done, fresh)

    def load(self) -> None:
        """Columns (if not known yet) and the current page."""
        if self._closed:
            return
        self.data.pending = True
        state = self._coordinator.state
        if self._coordinator.engine_info is None or state is SessionState.DISCONNECTED:
            self.data.show_message(tr("Start GeoDuck to see this table."))
            self._update_range()
            return
        if state is not SessionState.READY:
            self.data.show_message(self.data.busy_text)
            return
        known = self._coordinator.known_columns().get(self.source)
        if known is not None:
            self._columns_ready(known)
            return
        self.data.show_message(tr("Loading…"))
        try:
            self._coordinator.list_columns(self.source)
        except GeoDuckError:
            self.data.show_message(self.data.busy_text)

    def _columns_ready(self, columns: tuple[ColumnInfo, ...]) -> None:
        old = self.browse
        if old is None or old.columns != columns:
            names = {c.name for c in columns}
            browse = Browse(*self.source, columns, has_rowid=not self.is_view)
            if old is not None:  # the filters and order of the columns that are still there
                browse = replace(
                    browse,
                    filters=tuple(f for f in old.filters if f.column in names),
                    search=old.search,
                    order=old.order if old.order and old.order[0] in names else None,
                    boxes=tuple((n, t) for n, t in old.boxes if n in names),
                    where=old.where,
                )
            self.data.browse = browse
            self.data.where_edit.set_columns([c.name for c in columns])
        self.reload(keep_offset=True)

    def reload(self, *, keep_offset: bool = False) -> None:
        """Re-reads the page (and the total) with the current filters, search and order."""
        if self.browse is None:
            self.load()
            return
        self.data.reload(keep_offset=keep_offset)
        if self._structure_loaded:
            self._structure_loaded = False
            if self.mode.current == 1:
                self._load_structure()

    def go(self, offset: int) -> None:
        self.data.go(offset)

    def _update_range(self) -> None:
        shown = min(self.model.rowCount(), self.model.full)  # those fully visible
        browse = self.browse
        if browse is None or self.body.currentIndex() != GRID:
            self.range_label.setText("" if browse is None or not browse.filtered else self.range_label.text())
        else:
            text = page_label(self.offset, shown, self.total, estimate=self.data.estimate)
            self.range_label.setText(text)
            self.range_label.setToolTip(text)
        self.column_summary.setText(self.data.summary)
        self.column_summary.setToolTip(self.data.summary)

    # -- actions --------------------------------------------------------------------------------------

    def add_filter(self, item: Filter) -> None:
        self.data.add_filter(item)

    def clear_filters(self) -> None:
        self.data.clear_filters()

    def _search_cleared(self) -> None:
        """«Clear all filters» also empties the search (already removed from the query)."""
        self.search.edit.blockSignals(True)
        self.search.edit.clear()
        self.search.edit.blockSignals(False)

    def _search_changed(self) -> None:
        if self.browse is not None and self.browse.search != self.search.edit.text().strip():
            self.data.browse = self.browse.with_search(self.search.edit.text())
            self.reload()

    def view_sql(self) -> None:
        self.data.view_sql()

    def set_detail_open(self, open_: bool) -> None:
        self.data.set_detail_open(open_)

    def copy_selection(self) -> None:
        self.data.copy_selection()

    def _structure_toggled(self, on: bool) -> None:
        index = 1 if on else 0
        if self.mode.current != index:
            self.mode.set_current(index)
        if self.views.currentIndex() != index:
            self.show_mode(index)

    def set_compact(self, compact: bool) -> None:
        """Compact mode (docked panel or narrow window): the same options, with an icon and a tooltip where
        the text does not fit; «Structure» becomes an icon on top; the detail, closed. «Export», «Load into
        QGIS» and «View SQL» are always icons only."""
        self.compact = compact
        self.data.set_compact(compact)
        self.search.setFixedWidth(84 if compact else 240)
        self.mode.setVisible(not compact)
        self.structure_button.setVisible(compact)
        self.structure_button.setChecked(self.mode.current == 1)
        if compact:  # widening does not open it by itself: the detail starts collapsed
            self.detail_button.setChecked(False)
        self.column_summary.setVisible(not compact)
        tighten(self.range_label.parentWidget().layout(), compact, (16, 0, 16, 0), 10)

    def show_mode(self, index: int) -> None:
        """«Data» or «Structure»."""
        self.views.setCurrentIndex(index)
        if self.structure_button.isChecked() != (index == 1):
            self.structure_button.setChecked(index == 1)
        data = index == 0
        for widget in (self.search, self.data.sql_button, self.detail_button):
            widget.setVisible(data)
        self.data.where_row.setVisible(data and self.data.filters_open)
        self.data.clear_button.setVisible(data and bool(self.data.filter_count()))
        self.data.count_label.setVisible(data and bool(self.data.count_label.text()))
        for widget in (self.range_label, self.column_summary):
            widget.setVisible(data)
        if index == 1 and not self._structure_loaded:
            self._load_structure()

    def _load_structure(self) -> None:
        browse = self.browse
        if browse is None:
            return
        self._structure_loaded = True
        found: dict[str, Any] = {"keys": {}, "definition": "", "rows": None, "size": None}

        def show() -> None:
            self.structure.show_structure(
                browse.columns, found["keys"], found["rows"], found["size"], found["definition"]
            )

        def described(result: StatementOutcome) -> None:
            for kind, text, _value, columns in result.rows:
                if kind == "definition":
                    found["definition"] = str(text or "")
                elif columns:
                    for name in columns:  # type: ignore[attr-defined]
                        keys = found["keys"]
                        keys[str(name)] = (keys.get(str(name), "") + " " + _key_text(str(text))).strip()
            show()

        def counted(result: StatementOutcome) -> None:
            found["rows"] = int(result.rows[0][0]) if result.rows else None
            show()

        def measured(result: StatementOutcome | BaseException) -> None:
            if (
                not self._closed
                and not isinstance(result, BaseException)
                and result.rows
                and result.rows[0][0]
            ):
                found["size"] = int(result.rows[0][0])
                show()

        fresh = lambda: self.browse is browse  # noqa: E731 - same table, filters and order
        self._read(structure_sql(*self.source), 200, described, fresh)
        self._read(Browse(*self.source, browse.columns).count_sql(), 1, counted, fresh)  # table rows
        if not self.is_view:  # size on disk; in memory or not saved yet, not shown
            with contextlib.suppress(GeoDuckError):
                self._coordinator.read_rows(size_sql(*self.source), 1, measured)

    # -- events ---------------------------------------------------------------------------------------

    def _on_event(self, event: AppEvent) -> None:
        if self._closed:
            return
        if isinstance(event, ColumnsListed) and event.source == self.source:
            self._columns_ready(event.columns)
        elif isinstance(event, ColumnsUnavailable) and event.source == self.source:
            self.data.show_message(tr("The table could not be read.") + f"\n{event.message}", retry=True)
        elif isinstance(event, PreviewsInvalidated) and self.browse is not None:
            self.reload(keep_offset=True)  # user SQL changed data
        elif isinstance(event, CatalogChanged):
            self.data.pending = True  # the columns may have changed: re-read
            if event.catalog is not None and self._coordinator.state is SessionState.READY:
                self.load()
        elif isinstance(event, SessionStateChanged):
            if event.current is SessionState.READY and self.data.pending:
                self.load()
            elif event.current is SessionState.DISCONNECTED:
                self.data.clear(tr("Start GeoDuck to see this table."))
                self._update_range()

    def close_page(self) -> None:
        """The tab closes: stops listening and discards answers that arrive later."""
        self._closed = True
        self.data.close_grid()
        self._unsubscribe()


def _key_text(kind: str) -> str:
    return {"PRIMARY KEY": tr("primary"), "UNIQUE": tr("unique")}.get(kind, kind.lower())


def tighten(
    layout: Any,
    compact: bool,
    margins: tuple[int, int, int, int],
    spacing: int,
    *,
    tight: tuple[int, int] = (8, 4),
) -> None:
    """In compact mode, shorter margins and spacing (`tight`: side margin and spacing), so the panel goes down
    to 320 px without anything overlapping (#147, item 28)."""
    left, top, right, bottom = margins
    if compact:
        side, gap = tight
        layout.setContentsMargins(side, top, side, bottom)
        layout.setSpacing(gap)
    else:
        layout.setContentsMargins(left, top, right, bottom)
        layout.setSpacing(spacing)
