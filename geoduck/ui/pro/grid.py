# SPDX-License-Identifier: GPL-2.0-or-later
"""The Workspace Pro data grid: the table tab's and a query result's (workspace-pro-spec §4, §5; #144).

Pages of 100 rows that DuckDB reads on demand (never everything), with the type under each column, the row
number, the row detail on the right and, since #144, filters (boxes, «Clear filters ▾», right-click and the
`WHERE` bar), spreadsheet-like selection, Ctrl+C with DuckDB, sorting with ⇅ and the summary of the chosen
column. `domain.browse` (and `domain.filters`) build the SQL; here it is only requested and shown.
"""

from __future__ import annotations

import contextlib
import csv
import dataclasses
import io
import math
import re
from collections.abc import Callable
from typing import Any

from qgis.core import QgsApplication
from qgis.PyQt import sip
from qgis.PyQt.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QSize,
    QStringListModel,
    Qt,
    QTimer,
    pyqtSignal,
)
from qgis.PyQt.QtGui import QColor, QGuiApplication, QKeySequence, QPainter, QTextCursor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QShortcut,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from geoduck.domain import browse as kinds
from geoduck.domain.browse import PAGE, Browse, Filter, geometry_family, geometry_summary, type_family
from geoduck.domain.catalog import ColumnInfo
from geoduck.domain.errors import GeoDuckError
from geoduck.domain.filters import (
    BETWEEN,
    CONTAINS,
    EXCLUDE,
    FILTER,
    GREATER,
    GREATER_EQ,
    LESS,
    LESS_EQ,
    NO_EMPTY,
    NOT_CONTAINS,
    ONLY_EMPTY,
    FilterError,
    box_condition,
    cell_filters,
    comparable,
    preview,
    textual,
    where_condition,
)
from geoduck.domain.i18n import decimal as decimal_text
from geoduck.domain.i18n import get_language
from geoduck.domain.i18n import number as number_text
from geoduck.domain.i18n import rows as rows_text
from geoduck.domain.sql_text import quote_identifier
from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import METRICS, Colors
from geoduck.ui.pro.widgets import button, icon_button, label, spacer

#: Clipboard formats: TSV (Excel, Google Sheets) and comma-separated CSV.
TSV, CSV = "tsv", "csv"
#: Pause after typing stops in a filter box or in the `WHERE` bar before validating it.
TYPING_MS = 600
#: Pause before requesting the chosen column's summary (not one per click in a row).
SUMMARY_MS = 250
#: Height of the row of filter boxes under the headers.
FILTER_ROW = 30
GRID, MESSAGE = 0, 1
#: Words of the `WHERE` bar besides the columns (autocompletion).
WHERE_WORDS = (
    "AND",
    "OR",
    "NOT",
    "IN",
    "LIKE",
    "ILIKE",
    "BETWEEN",
    "IS NULL",
    "IS NOT NULL",
    "TRUE",
    "FALSE",
    "lower",
    "upper",
    "length",
    "contains",
    "starts_with",
    "regexp_matches",
    "coalesce",
    "abs",
    "round",
    "year",
    "month",
    "date_trunc",
    "ST_Area",
    "ST_Length",
    "ST_Intersects",
    "ST_Contains",
    "ST_Within",
    "ST_DWithin",
    "ST_IsValid",
    "ST_X",
    "ST_Y",
    "ST_GeomFromText",
    "ST_Point",
)


def filter_help() -> str:
    """What a filter box accepts (its tooltip)."""
    return tr(
        "Text: contains · >50, 10..50, =Sur · empty / not empty · /regex/ or /regex/i · "
        "SQL that starts with an operator: > 50 AND < 100, IN (1, 5), LIKE 'a%', BETWEEN, IS NULL"
    )


_NUMERIC = re.compile(
    r"^(U?(TINY|SMALL|BIG|HUGE)?INT|INTEGER|DOUBLE|FLOAT|REAL|DECIMAL|NUMERIC)", re.IGNORECASE
)
#: Characters of a cell in the grid (the full value is in the detail).
CELL = 300
#: Row blocks kept near what is visible (#170): never more than a few thousand in the interface.
KEEP_BLOCKS = 20
#: Wait between scrolling and reading the missing blocks: when dragging fast, only those where it stops
#: are requested.
FETCH_MS = 30
#: Maximum steps of our own scroll bar: with more rows, each step is several (a Qt int goes no further).
SCROLL_MAX = 1_000_000_000
#: Rows per mouse-wheel step.
WHEEL_ROWS = 3
#: Rows measured for the column width.
FIT_ROWS = 25
#: The type icon before the name (mockup `tipo-columna`): width and spacing.
ICON_SIZE = 16
ICON_AREA = ICON_SIZE + 6
#: QGIS geometry icons (only read from its theme; ADR-0011).
QGIS_GEOMETRY_ICONS = {
    kinds.POINT: "/mIconPointLayer.svg",
    kinds.LINE: "/mIconLineLayer.svg",
    kinds.POLYGON: "/mIconPolygonLayer.svg",
    kinds.MIXED: "/mIconGeometryCollectionLayer.svg",
}


def type_glyph(family: str) -> str:
    """The icon text for families drawn with letters («123», «1,2» depending on the language, «Aa»…); empty
    for those with a drawing (dates and geometries)."""
    glyphs = {
        kinds.INTEGER: "123",
        kinds.DECIMAL: decimal_text(1.2),
        kinds.TEXT: "Aa",
        kinds.BOOLEAN: "✓",
        kinds.NESTED: "{}",
        kinds.BINARY: "01",
        kinds.OTHER: "?",
    }
    return glyphs.get(family, "")


def is_numeric(data_type: str) -> bool:
    return bool(_NUMERIC.match(data_type.strip()))


def short_type(data_type: str) -> str:
    """The type in the header, lowercase and without long parameters («geometry», «decimal(10,2)»)."""
    text = data_type.strip().lower()
    return text if len(text) <= 18 else text.split("(", 1)[0]


def fit_columns(grid: QTableView, model: PageModel) -> None:
    """Width of each column: its content's or its header's (name and type), between 90 and 360 px."""
    if not model.columns:
        return
    # Measure only the first rows (performance-spec §5: measuring the 100 rows of each column was most of the
    # pause when showing a page); the width is capped at 360 px and the cell can be widened
    grid.horizontalHeader().setResizeContentsPrecision(FIT_ROWS)
    grid.resizeColumnsToContents()
    metrics = grid.horizontalHeader().fontMetrics()
    for i, column in enumerate(model.columns):
        title = metrics.horizontalAdvance(column.name) + 48 + ICON_AREA  # the type no longer widens (icon)
        grid.setColumnWidth(i, min(max(grid.columnWidth(i), title, 90), 360))


def cell_text(value: object) -> str:
    """The value in the grid: NULL, binaries in hexadecimal, real numbers with 15 significant digits
    (159.232 and not 159.23199999999972) and text, abbreviated."""
    if value is None:
        return "NULL"
    if isinstance(value, float):
        return format(value, ".15g")
    text = value.hex() if isinstance(value, (bytes, bytearray)) else str(value)
    return text if len(text) <= CELL else text[:CELL] + "…"


# -- grilla ----------------------------------------------------------------------------------------------


class PageModel(QAbstractTableModel):
    """A window over the rows (#170, continuous scrolling): `top` is the first visible row and `visible` how
    many fit; the model only has those rows (Qt cannot scroll a billion rows: their height in pixels does
    not fit in an int). Rows are kept in blocks of `PAGE` near what is visible (never more than
    `KEEP_BLOCKS`); those that have not arrived yet show in light grey. It never asks DuckDB for anything:
    `DataGrid` gives it the blocks."""

    def __init__(self, colors: Colors) -> None:
        super().__init__()
        self.colors = colors
        self.columns: tuple[ColumnInfo, ...] = ()
        self.blocks: dict[int, tuple[tuple[object, ...], ...]] = {}
        #: Rows there are (the total; or, while counting, the known ones plus a block if there may be more).
        self.count = 0
        self.top = 0
        self.visible = PAGE
        #: Those fully visible (the bottom one may be half visible): at the end, the last row is shown whole.
        self.full = PAGE
        self.mono = ui_font(METRICS.font_small, mono=True)
        self.italic = ui_font()
        self.italic.setItalic(True)
        # Per column, computed once (data() is called thousands of times when painting)
        self._numeric: tuple[bool, ...] = ()
        #: Each column's family for its icon; for geometry columns, what is in the first block.
        self.families: tuple[str, ...] = ()
        self._align: tuple[int, ...] = ()
        self._texts: dict[tuple[int, int], str] = {}
        self._null = QColor(colors.null)
        self._muted = QColor(colors.muted)

    # -- compatibility: «the page» is what is visible -------------------------------------------------

    @property
    def offset(self) -> int:
        return self.top

    @property
    def rows(self) -> tuple[tuple[object, ...], ...]:
        """The visible rows already read, in order (missing ones are skipped)."""
        out = []
        for r in range(self.rowCount()):
            values = self.row(r)
            if values is not None:
                out.append(values)
        return tuple(out)

    # -- data ----------------------------------------------------------------------------------------

    def set_page(
        self,
        columns: tuple[ColumnInfo, ...],
        rows: tuple[tuple[object, ...], ...],
        offset: int = 0,
        count: int | None = None,
    ) -> None:
        """Starts again with a block (`offset`, a multiple of `PAGE`) and `count` rows (if unknown, the known
        ones and one more block if this one came full)."""
        self.beginResetModel()
        self.columns = columns
        self.blocks = {offset // PAGE: rows} if rows or offset else {}
        self.top = offset
        known = offset + len(rows)
        self.count = count if count is not None else known + (PAGE if len(rows) == PAGE else 0)
        self._numeric = tuple(is_numeric(c.data_type) for c in columns)
        self.families = tuple(
            geometry_family([row[i] for row in rows]) if c.is_geometry else type_family(c.data_type)
            for i, c in enumerate(columns)
        )
        right = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        left = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._align = tuple(right if n else left for n in self._numeric)
        self._texts = {}
        self.endResetModel()

    def value_row(self, absolute: int) -> tuple[object, ...] | None:
        block = self.blocks.get(absolute // PAGE)
        if block is None:
            return None
        index = absolute % PAGE
        return block[index] if index < len(block) else None

    def row(self, view_row: int) -> tuple[object, ...] | None:
        return self.value_row(self.top + view_row)

    def missing(self) -> list[int]:
        """The missing visible blocks, from first to last."""
        if not self.columns or self.count <= 0:
            return []
        first = self.top // PAGE
        last = max(first, (min(self.count, self.top + self.visible) - 1) // PAGE)
        return [b for b in range(first, last + 1) if b not in self.blocks]

    def put(self, block: int, rows: tuple[tuple[object, ...], ...], *, exact: bool) -> None:
        """A block arrives. If it came short, the rows end there; if the total is unknown (`exact` false)
        and it came full, there may be one more. Blocks far from what is visible are released."""
        self.blocks[block] = rows
        if not exact:
            end = block * PAGE + len(rows)
            known = max(end, max((b * PAGE + len(r) for b, r in self.blocks.items()), default=0))
            grow = PAGE if len(rows) == PAGE and end >= known else 0
            if len(rows) < PAGE:
                self.set_count(end)
            elif known + grow > self.count:
                self.set_count(known + grow)
        center = self.top // PAGE
        for far in [b for b in self.blocks if abs(b - center) > KEEP_BLOCKS // 2]:
            del self.blocks[far]
        self._texts = {}
        self._changed()

    def set_count(self, count: int) -> None:
        self.set_view(self.top, self.visible, count=max(0, count), full=self.full)

    def set_view(self, top: int, visible: int, *, count: int | None = None, full: int | None = None) -> None:
        """Moves the window: `top` is the first absolute row visible. `visible` also counts the half-visible
        bottom one; `full`, only the whole ones: the last row is never cut at the bottom. If the number of
        visible rows changes, the model is rebuilt; if not, it is only repainted."""
        count = self.count if count is None else count
        full = max(1, min(visible, full if full is not None else visible))
        top = max(0, min(top, max(0, count - full)))
        before = self.rowCount()
        self.top, self.visible, self.count, self.full = top, max(1, visible), count, full
        self._texts = {}
        if self.rowCount() != before:
            self.beginResetModel()
            self.endResetModel()
        else:
            self._changed()

    def _changed(self) -> None:
        rows, cols = self.rowCount(), self.columnCount()
        if rows and cols:
            self.dataChanged.emit(self.index(0, 0), self.index(rows - 1, cols - 1))
        if rows:
            self.headerDataChanged.emit(Qt.Orientation.Vertical, 0, rows - 1)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008 - Qt API
        if parent.isValid() or not self.columns:
            return 0
        return max(0, min(self.visible, self.count - self.top))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        """Text, alignment (numbers to the right), colour (NULL and geometries in grey) and font (NULL in
        italics; numbers and geometries monospaced). A row that has not arrived yet: light grey."""
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        values = self.row(row)
        if values is None:
            return "" if role == Qt.ItemDataRole.DisplayRole else None
        value = values[col]
        column = self.columns[col]
        numeric = self._numeric[col]
        answer: Any = None
        if role == Qt.ItemDataRole.DisplayRole:
            key = (row, col)
            answer = self._texts.get(key)
            if answer is None:
                answer = self._texts[key] = cell_text(value)
        elif role == Qt.ItemDataRole.TextAlignmentRole:
            answer = self._align[col]
        elif role == Qt.ItemDataRole.ForegroundRole and (value is None or column.is_geometry):
            answer = self._null if value is None else self._muted
        elif role == Qt.ItemDataRole.FontRole and (value is None or numeric or column.is_geometry):
            answer = self.italic if value is None else self.mono
        return answer

    def headerData(  # noqa: N802
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            if section >= len(self.columns):
                return None
            column = self.columns[section]  # the full type, no longer next to the name
            return f"{column.name} · {column.data_type.lower()}"
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.columns[section].name if section < len(self.columns) else None
        return number_text(self.top + section + 1)


class WaitingDelegate(QStyledItemDelegate):
    """A row that has not arrived yet: a light grey bar in each cell (mockup `scroll`, #170)."""

    def __init__(self, model: PageModel, colors: Colors) -> None:
        super().__init__()
        self.page_model = model
        self.color = QColor(colors.line)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        if self.page_model.row(index.row()) is not None:
            super().paint(painter, option, index)
            return
        rect = option.rect.adjusted(8, 0, -8, 0)  # type: ignore[attr-defined]
        bar = QRect(rect.left(), rect.center().y() - 4, max(8, rect.width()), 9)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawRoundedRect(bar, 3, 3)
        painter.restore()


class TypeHeader(QHeaderView):
    """Grid header: a grey icon of the type's family and the name in bold; the full type, in the tooltip
    (mockup `tipo-columna`; geometries with the QGIS icons). On hover, ⇅ on the right sorts (#144: sorting
    moves to the icon; clicking the name selects the whole column); the sorted column carries its teal
    arrow. With `set_filters_visible(True)`, under each name its filter box (#144, item 36):
    `box_edited(column, text)` on Enter or when typing stops."""

    sort_requested = pyqtSignal(int)
    box_edited = pyqtSignal(str, str)

    def __init__(self, model: PageModel, colors: Colors) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.page_model = model
        self.colors = colors
        self.order: tuple[str, bool] | None = None
        self.sortable = True
        self.filters_visible = False
        self.boxes: dict[str, QLineEdit] = {}
        self._hover = -1
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setDefaultSectionSize(160)
        self.setMinimumSectionSize(60)
        self.setMouseTracking(True)
        self.bold = ui_font(bold=True)
        self.mono = ui_font(METRICS.font_tiny, mono=True)
        self._arrows = {
            True: icons.pixmap("arrow-up", colors.accent, 12),
            False: icons.pixmap("arrow-down", colors.accent, 12),
        }
        self._sort_icon = icons.pixmap("sort", colors.faint, 13)
        self._funnel = icons.pixmap("filter", colors.accent, 12)
        #: The columns that filter (their box): the name in teal with ⏷, even if the row is hidden.
        self.filtered: set[str] = set()
        self._drawn = {
            kinds.DATE: icons.pixmap("type-date", colors.faint, 14),
            kinds.DATETIME: icons.pixmap("type-time", colors.faint, 14),
        }
        for family, name in QGIS_GEOMETRY_ICONS.items():
            theme = QgsApplication.getThemeIcon(name)
            self._drawn[family] = (
                icons.pixmap("geometry", colors.faint, 14)
                if theme.isNull()
                else theme.pixmap(ICON_SIZE, ICON_SIZE)
            )
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(TYPING_MS)
        self._typing.timeout.connect(self._typed)
        self._typed_box: QLineEdit | None = None
        for signal in (self.sectionResized, self.sectionMoved, self.geometriesChanged):
            signal.connect(lambda *_a: self.place_boxes())

    # -- filter boxes -----------------------------------------------------------------------------

    def set_filters_visible(self, visible: bool) -> None:
        self.filters_visible = visible
        self.updateGeometries()
        self.place_boxes()
        self.viewport().update()

    def set_columns(self, texts: dict[str, str]) -> None:
        """One box per model column, with its filter text (those of other columns go away)."""
        names = [c.name for c in self.page_model.columns]
        for name in [n for n in self.boxes if n not in names]:
            self.boxes.pop(name).deleteLater()
        for name in names:
            box = self.boxes.get(name)
            if box is None:
                box = QLineEdit(self.viewport())
                box.setProperty("pro", "filter-box")
                box.setPlaceholderText(tr("filter…"))
                box.setAccessibleName(tr("Filter of {}").format(name))
                box.setClearButtonEnabled(True)  # the ✕ only with text: clears and removes that filter
                box.returnPressed.connect(lambda b=box, n=name: self._commit(n, b))
                box.textEdited.connect(lambda _t, b=box: self._edited(b))
                box.textChanged.connect(lambda t, b=box, n=name: self._emptied(n, b, t))
                box.installEventFilter(self)
                self.boxes[name] = box
            # The box being typed in is not overwritten: the result arriving is for what was typed before.
            self.set_box(name, None if box.hasFocus() else texts.get(name, ""))
        self.place_boxes()

    def set_box(self, name: str, text: str | None, *, error: str = "") -> None:
        """The text of `name`'s box (`None`: leaves it) and its state: teal if it filters, red with `error`
        (the last valid filter stays applied)."""
        box = self.boxes.get(name)
        if box is None:
            return
        if text is not None and box.text() != text:
            box.setText(text)
        _set_state(box, active=bool(box.text().strip()) and not error, invalid=bool(error))
        box.setToolTip(("✕ " + error + "\n\n" if error else "") + filter_help())

    def _emptied(self, name: str, box: QLineEdit, text: str) -> None:
        """Emptied (the ✕, Esc or deleting everything): the filter is removed at once, without waiting or
        pressing Enter. If it no longer filtered (the grid emptied it), nothing happens."""
        if not text:
            self._commit(name, box)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if (
            isinstance(watched, QLineEdit)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape  # type: ignore[attr-defined]
            and watched.text()
        ):
            watched.clear()  # Esc with text: like the ✕
            return True
        return super().eventFilter(watched, event)

    def _edited(self, box: QLineEdit) -> None:
        self._typed_box = box
        self._typing.start()

    def _typed(self) -> None:
        box = self._typed_box
        name = next((n for n, b in self.boxes.items() if b is box), None)
        if box is not None and name is not None:
            self._commit(name, box)

    def _commit(self, name: str, box: QLineEdit) -> None:
        self._typing.stop()
        self.box_edited.emit(name, box.text())

    def place_boxes(self) -> None:
        """Each box under its column, with its width; hidden if the filter row is off."""
        for index, column in enumerate(self.page_model.columns):
            box = self.boxes.get(column.name)
            if box is None:
                continue
            if not self.filters_visible or self.isSectionHidden(index):
                box.hide()
                continue
            x = self.sectionViewportPosition(index)
            width = max(20, self.sectionSize(index) - 8)
            box.setGeometry(x + 4, METRICS.header + 3, width, FILTER_ROW - 7)
            box.show()

    # -- drawing and mouse ---------------------------------------------------------------------------------

    def _sort_rect(self, index: int) -> QRect:
        x = self.sectionViewportPosition(index)
        return QRect(x + self.sectionSize(index) - 26, 0, 22, METRICS.header)

    def section_at_sort(self, pos: QPoint) -> int:
        """The column whose ⇅ is under `pos`, or -1."""
        if not self.sortable or pos.y() >= METRICS.header:
            return -1
        index = self.logicalIndexAt(pos)
        return index if index >= 0 and self._sort_rect(index).contains(pos) else -1

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        index = self.logicalIndexAt(event.pos()) if event.pos().y() < METRICS.header else -1
        if index != self._hover:
            self._hover = index
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        self._hover = -1
        self.viewport().update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if event.pos().y() >= METRICS.header:
            return  # the filter row: only its boxes
        sort = self.section_at_sort(event.pos())
        if sort >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.sort_requested.emit(sort)  # ⇅ sorts and does not select the column
            return
        super().mousePressEvent(event)

    def paintSection(self, painter: QPainter, rect: QRect, index: int) -> None:  # noqa: N802
        if index >= len(self.page_model.columns):
            return
        c = self.colors
        column = self.page_model.columns[index]
        chosen = self._column_selected(index)
        painter.save()
        painter.fillRect(rect, QColor(c.head))
        top = QRect(rect.left(), rect.top(), rect.width(), METRICS.header)
        if chosen:
            painter.fillRect(top, QColor(c.accent_soft))
        painter.setPen(QColor(c.border))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.setPen(QColor(c.line))
        painter.drawLine(rect.topLeft(), rect.bottomLeft())
        inner = top.adjusted(10, 0, -8, 0)
        if self.order is not None and self.order[0] == column.name:
            arrow = self._arrows[self.order[1]]
            painter.drawPixmap(inner.right() - 12, inner.center().y() - 6, arrow)
            inner.setRight(inner.right() - 16)
        elif self.sortable and index == self._hover:
            painter.drawPixmap(inner.right() - 13, inner.center().y() - 6, self._sort_icon)
            inner.setRight(inner.right() - 16)
        families = self.page_model.families
        family = families[index] if index < len(families) else kinds.OTHER
        inner.setLeft(inner.left() + self._paint_type(painter, inner, family))
        filtering = column.name in self.filtered
        if filtering:
            painter.drawPixmap(inner.right() - 12, inner.center().y() - 6, self._funnel)
            inner.setRight(inner.right() - 16)
        painter.setFont(self.bold)
        painter.setPen(QColor(c.accent if chosen or filtering else c.text))
        metrics = painter.fontMetrics()
        name = metrics.elidedText(column.name, Qt.TextElideMode.ElideRight, inner.width())
        painter.drawText(inner, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), name)
        painter.restore()

    def _paint_type(self, painter: QPainter, inner: QRect, family: str) -> int:
        """The family icon to the left of `inner`; returns how much it takes (with its spacing)."""
        drawn = self._drawn.get(family)
        if drawn is not None:
            ratio = drawn.devicePixelRatio() or 1.0
            width, height = round(drawn.width() / ratio), round(drawn.height() / ratio)
            painter.drawPixmap(
                inner.left() + (ICON_SIZE - width) // 2, inner.center().y() - height // 2, drawn
            )
            return ICON_AREA
        painter.setFont(self.mono)
        painter.setPen(QColor(self.colors.faint))
        glyph = type_glyph(family)
        width = max(ICON_SIZE, painter.fontMetrics().horizontalAdvance(glyph))
        painter.drawText(
            QRect(inner.left(), inner.top() + 1, width, inner.height()),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            glyph,
        )
        return width + 6

    def _column_selected(self, index: int) -> bool:
        view = self.parent()
        selection = view.selectionModel() if hasattr(view, "selectionModel") else None
        return bool(
            selection is not None and self.page_model.rowCount() and selection.isColumnSelected(index)
        )

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(super().sizeHint().width(), METRICS.header + (FILTER_ROW if self.filters_visible else 0))


def _set_state(widget: QWidget, **flags: bool) -> None:
    """Style properties (`active`, `invalid`) and make the stylesheet read them again."""
    for name, value in flags.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def flash_check(widget: QPushButton, colors: Colors, icon: str, size: int = 16, tip: str = "") -> None:
    """The button turns to ✓ for about 2 s (and says «Copied») and goes back to its icon."""
    widget.setIcon(icons.icon("check", colors.accent, size))
    QToolTip.showText(widget.mapToGlobal(QPoint(0, widget.height())), tip or tr("Copied"), widget)

    def back() -> None:
        with contextlib.suppress(RuntimeError):  # the button is already closed
            widget.setIcon(icons.icon(icon, colors.muted, size))

    QTimer.singleShot(2000, back)


class DetailPanel(QFrame):
    """Right panel: each field with its type and full value; the geometry, summarised; copy. It follows the
    chosen cell (click or ↑ ↓) and opens or closes only with the ◫ icon of its bar (#144, item 8)."""

    def __init__(self, colors: Colors) -> None:
        super().__init__()
        self.colors = colors
        self.setProperty("pro", "rule-left")
        self.setFixedWidth(METRICS.detail)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        head = QFrame()
        head.setProperty("pro", "rule-bottom")
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 8, 8, 8)
        self.title = label("", "title")
        row.addWidget(self.title, 1)  # no ✕: shown or hidden with its ◫ icon (#144, item 8)
        box.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setProperty("pro", "plain")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.scroll, 1)
        self.fields: list[tuple[str, str]] = []
        self._shown: tuple[Any, ...] | None = None
        self._pending: tuple[Any, ...] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._build)

    def _copy_value(self, widget: QPushButton, text: str) -> None:
        """«Copy value»: to the clipboard and the icon turns to ✓ for a few seconds."""
        QGuiApplication.clipboard().setText(text)
        widget.setProperty("copied", True)
        flash_check(widget, self.colors, "copy", 14)

    def show_row(self, number: int, columns: tuple[ColumnInfo, ...], values: tuple[object, ...]) -> None:
        """Shows the row on the next turn of the event loop (performance-spec §5): first the grid is painted
        and then the detail, in two short pauses and not one long one. If several rows arrive in a row, only
        the last is built, and the same row is not rebuilt."""
        self.title.setText(tr("Row {}").format(number_text(number)))
        key = (number, columns, values)
        if key == self._shown:
            return
        self._pending = key
        if not self._timer.isActive():
            self._timer.start()

    def _build(self) -> None:
        if self._pending is None:
            return
        number, columns, values = self._pending
        self._pending = None
        self._shown = (number, columns, values)
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(14, 6, 10, 10)
        box.setSpacing(0)
        self.fields = []
        for column, value in zip(columns, values, strict=False):
            box.addWidget(self._field(column, value))
        box.addStretch(1)
        self.scroll.setWidget(body)

    def _field(self, column: ColumnInfo, value: object) -> QWidget:
        cell = QFrame()
        cell.setProperty("pro", "rule-bottom")
        box = QVBoxLayout(cell)
        box.setContentsMargins(0, 8, 0, 8)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        name = label(column.name, "muted")
        name.setFont(ui_font(METRICS.font_small))
        top.addWidget(name)
        kind = label(short_type(column.data_type), "faint")
        kind.setFont(ui_font(METRICS.font_tiny, mono=True))
        top.addWidget(kind)
        top.addStretch(1)
        text = "" if value is None else (value.hex() if isinstance(value, (bytes, bytearray)) else str(value))
        copy = icon_button("copy", tr("Copy value"), self.colors, size=14)
        copy.setFixedSize(22, 22)
        copy.setEnabled(value is not None)
        copy.clicked.connect(lambda _=False, t=text, w=copy: self._copy_value(w, t))
        top.addWidget(copy)
        box.addLayout(top)
        if value is None:
            shown = label("NULL", "null")
        elif column.is_geometry:
            kind_name, crs, vertices = geometry_summary(text, column.data_type)
            count = tr("1 vertex") if vertices == 1 else tr("{} vertices").format(number_text(vertices))
            summary = " · ".join([kind_name, crs or tr("no CRS"), count])
            shown = label(
                summary + (f"\n{text}" if len(text) <= 120 else ""), "mono"
            )  # a short geometry, whole
            shown.setToolTip(text[:500])
        else:
            shown = label(text[:5000], "mono" if is_numeric(column.data_type) else None)
        shown.setWordWrap(True)
        shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(shown)
        self.fields.append((column.name, shown.text().split("\n", 1)[0]))
        return cell


# -- the grid with filters, selection and detail (#144) ---------------------------------------------------


class _MenuRow(QFrame):
    """A right-click option on cells: what it does and, below, the exact condition it will apply."""

    picked = pyqtSignal()

    def __init__(self, title: str, detail: str, *, enabled: bool = True) -> None:
        super().__init__()
        self.setProperty("pro", "menu-row")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setEnabled(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.setAccessibleName(f"{title}: {detail}" if detail else title)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 6, 14, 6)
        box.setSpacing(1)
        name = label(title, None if enabled else "faint")
        box.addWidget(name)
        if detail:
            short = detail if len(detail) <= 70 else detail[:69] + "…"
            text = label(short, "mono" if enabled else "faint")
            text.setFont(ui_font(METRICS.font_tiny, mono=enabled))
            text.setToolTip(detail)
            box.addWidget(text)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if self.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit()


#: The expanded `WHERE` bar: up to how many lines it grows before getting its own scrolling.
WHERE_LINES = 5


class WhereEdit(QPlainTextEdit):
    """The `WHERE` bar (#144, item 36): free SQL with autocompletion of columns, words and functions
    (Ctrl+Space, or while typing). Collapsed, one line; expanded (⌄), the whole text in lines, up to
    `WHERE_LINES` and then with its own scrolling, like Power BI's formula bar; a click outside collapses
    it. Enter applies; Shift+Enter, new line (and expands it)."""

    textEdited = pyqtSignal(str)  # noqa: N815 - as in QLineEdit
    returnPressed = pyqtSignal()  # noqa: N815
    expanded_changed = pyqtSignal(bool)
    #: The ✕ or Esc with text: clear the condition and remove it.
    cleared = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("pro", "where")
        self.setPlaceholderText(tr("SQL condition… (Ctrl+Space: columns and functions)"))
        self.setAccessibleName(tr("WHERE condition"))
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(2)
        self.expanded = False
        self._quiet = False
        self.words = QStringListModel(list(WHERE_WORDS), self)
        self.completer = QCompleter(self.words, self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.activated.connect(self._insert)
        self.clear_button = QToolButton(self)
        self.clear_button.setAutoRaise(True)
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setToolTip(tr("Clear"))
        self.clear_button.setAccessibleName(tr("Clear the condition"))
        self.clear_button.setFixedSize(18, 18)
        self.clear_button.clicked.connect(self._clear)
        self.clear_button.hide()
        self.setViewportMargins(0, 0, 20, 0)
        self.textChanged.connect(self._changed)
        self.set_expanded(False)

    def set_clear_icon(self, icon: Any) -> None:
        self.clear_button.setIcon(icon)

    def _clear(self) -> None:
        self.setText("")
        self.cleared.emit()

    # -- like a QLineEdit ----------------------------------------------------------------------------------

    def text(self) -> str:
        return str(self.toPlainText())

    def setText(self, text: str) -> None:  # noqa: N802 - as in QLineEdit
        self._quiet = True
        try:
            self.setPlainText(text)
        finally:
            self._quiet = False
        self.moveCursor(QTextCursor.MoveOperation.End)

    def cursorPosition(self) -> int:  # noqa: N802
        return int(self.textCursor().position())

    def _changed(self) -> None:
        self.clear_button.setVisible(bool(self.text()))
        self._fit()
        if not self._quiet:
            self.textEdited.emit(self.text())

    # -- collapse and expand ------------------------------------------------------------------------------

    def set_expanded(self, expanded: bool) -> None:
        """Collapsed: one line, not wrapped (scrolls with the cursor). Expanded: the whole text, wrapped in
        lines."""
        self.expanded = expanded
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if expanded else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if expanded else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._fit()
        self.ensureCursorVisible()
        self.expanded_changed.emit(expanded)

    def lines(self) -> int:
        """The lines the text takes (wrapped if expanded). Counted with the font metrics, without waiting for
        Qt to lay out the text (it does so after painting)."""
        rows = self.text().split("\n")
        if not self.expanded:
            return len(rows)
        metrics = self.fontMetrics()
        width = max(1, self.viewport().width() - 2 * round(self.document().documentMargin()) - 2)
        return sum(max(1, math.ceil(metrics.horizontalAdvance(row) / width)) for row in rows)

    def _fit(self) -> None:
        shown = min(self.lines(), WHERE_LINES) if self.expanded else 1
        line = self.fontMetrics().lineSpacing()
        margins = self.contentsMargins()
        extra = 2 * round(self.document().documentMargin()) + margins.top() + margins.bottom() + 6
        self.setFixedHeight(shown * line + extra)

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        """Like Power BI's formula bar: a click outside collapses it (the completion list does not count as
        outside)."""
        super().focusOutEvent(event)
        if self.expanded and event.reason() != Qt.FocusReason.PopupFocusReason:
            self.set_expanded(False)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.clear_button.move(self.width() - self.clear_button.width() - 4, 4)
        self._fit()  # when the width changes, the text wraps onto other lines

    # -- autocompletion and keys -------------------------------------------------------------------------

    def set_columns(self, names: list[str]) -> None:
        quoted = [n if re.match(r"^[a-z_][a-z0-9_]*$", n) else quote_identifier(n) for n in names]
        self.words.setStringList(quoted + list(WHERE_WORDS))

    def _word(self) -> tuple[int, str]:
        text = self.text()[: self.cursorPosition()]
        found = re.search(r'[\w"]+$', text)
        return (found.start(), found.group(0)) if found else (len(text), "")

    def _insert(self, word: str) -> None:
        start, current = self._word()
        cursor = self.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(start + len(current), QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(word)
        self.setTextCursor(cursor)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        popup = self.completer.popup()
        key = event.key()
        if popup.isVisible() and key in (
            Qt.Key.Key_Enter,
            Qt.Key.Key_Return,
            Qt.Key.Key_Escape,
            Qt.Key.Key_Tab,
        ):
            event.ignore()  # the list uses them
            return
        if key == Qt.Key.Key_Escape and self.text():
            self._clear()  # Esc with text: like the ✕
            return
        if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if not self.expanded:
                    self.set_expanded(True)
                self.textCursor().insertText("\n")
            else:
                self.returnPressed.emit()
            return
        forced = key == Qt.Key.Key_Space and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if not forced:
            super().keyPressEvent(event)
        _start, word = self._word()
        if forced or len(word) >= 2:
            self.completer.setCompletionPrefix(word)
            if self.completer.completionCount():
                rect = self.cursorRect()
                rect.setWidth(260)
                self.completer.complete(rect)
                return
        popup.hide()


class DataGrid(QWidget):
    """The data grid of the table tab and of a query result (#144): pages of 100 rows that DuckDB reads on
    demand, and on top of them

    - **filters** (item 36): the row of boxes under the headers (funnel to show it), «Clear filters ▾»,
      right-click on cells and the `WHERE` bar; everything is joined with AND, DuckDB validates it before
      applying it
      (an error stays red and the last valid filter remains) and DuckDB runs it page by page;
    - **spreadsheet-like selection** (item 9): cell, column (click on its name), row (click on its number),
      Shift/Ctrl and Ctrl+A; selecting whole columns is logical (it does not fetch the data); Ctrl+C copies
      the selection and, with whole columns, DuckDB reads it (no row
      cap: DuckDB writes the text); sorting, with the header's ⇅;
    - **row detail** (item 8): follows the chosen cell (click or ↑ ↓), without ✕;
    - **summary of the chosen column** (item 11): sum, average, minimum, maximum and nulls, from DuckDB over
      all filtered rows (`summary`).

    `read(sql, rows, done)` asks the engine for a read and returns `False` if it is busy; `done` gets the
    result or the exception. `changed()` tells the host (footer, buttons) about a new page, total or
    filter."""

    changed = pyqtSignal()
    #: «Clear all filters»: the tab also empties its search.
    filters_cleared = pyqtSignal()
    #: Copied to the clipboard: how many rows (the «Export» button marks it with ✓).
    copied = pyqtSignal(int)

    def __init__(  # noqa: PLR0915 - the grid assembles its parts and timers
        self,
        colors: Colors,
        read: Callable[[str, int, Callable[[Any], None]], bool],
        *,
        name: str = "",
        notify: Callable[[str], None] | None = None,
        view_sql: Callable[[str], object] | None = None,
        always_show_bar: bool = True,
        copy: Callable[[str, str, bool, Callable[[Any], None]], object] | None = None,
    ) -> None:
        super().__init__()
        self.colors = colors
        self._read_fn = read
        self._copy_fn = copy
        self._notify = notify or (lambda _text: None)
        self._view_sql = view_sql
        self.always_show_bar = always_show_bar
        self.last_filter_menu: QMenu | None = None
        self.last_menu: QMenu | None = None
        self.browse: Browse | None = None
        self.total: int | None = None
        #: The total estimated at once (metadata of an unfiltered table), while counting (#170).
        self.estimate: int | None = None
        #: The table's `rowid`s are consecutive: blocks are read by position (performance-spec §9).
        self.dense = False
        self._fetching = False
        self._scale = 1
        self.base_total: int | None = None
        self.replayable = True
        self.detail_open = False  # collapsed: opens with ◫
        self.filters_open = True  # no toggle: the row of boxes and the WHERE bar, always
        self.pending = False
        self.closed = False
        self.compact = False
        self.summary = ""
        self.empty_text = tr("This table has no rows.")
        self.error_text = tr("The table could not be read.")
        self.busy_text = tr("The session is busy; the table will load when it finishes.")
        self._generation = 0
        self._where_typing = QTimer(self)
        self._where_typing.setSingleShot(True)
        self._where_typing.setInterval(TYPING_MS)
        self._where_typing.timeout.connect(self.apply_where)
        self._summary_timer = QTimer(self)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.setInterval(SUMMARY_MS)
        self._summary_timer.timeout.connect(self._read_summary)
        # #170: when scrolling, the missing blocks are requested when it stops (and retried if busy)
        self._fetch_timer = QTimer(self)
        self._fetch_timer.setSingleShot(True)
        self._fetch_timer.setInterval(FETCH_MS)
        self._fetch_timer.timeout.connect(self._fetch_missing)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._build_bar())
        middle = QWidget()
        side = QHBoxLayout(middle)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(0)
        self.body = QStackedWidget()
        self.body.addWidget(self._build_grid(name))
        self.body.addWidget(self._build_message())
        self.no_rows = self._build_no_rows()
        side.addWidget(self.body, 1)
        self.detail = DetailPanel(colors)
        self.detail.hide()
        side.addWidget(self.detail)
        box.addWidget(middle, 1)
        self.set_filters_open(self.filters_open)

    # -- construction ---------------------------------------------------------------------------------

    def _build_where(self) -> None:
        """The `WHERE` bar: the word, the condition (collapsible, with its ✕) and ⌄ / ⌃."""
        self.where_row = QWidget()
        where = QHBoxLayout(self.where_row)
        where.setContentsMargins(0, 0, 0, 0)
        where.setSpacing(8)
        keyword = label("WHERE", "accent")
        keyword.setFont(ui_font(METRICS.font_small, mono=True, bold=True))
        where.addWidget(keyword)
        self.where_edit = WhereEdit()
        self.where_edit.textEdited.connect(lambda _t: self._where_typing.start())
        self.where_edit.returnPressed.connect(self.apply_where)
        self.where_edit.set_clear_icon(icons.icon("close", self.colors.muted, 12))
        self.where_edit.cleared.connect(self.apply_where)
        where.addWidget(self.where_edit, 1, Qt.AlignmentFlag.AlignTop)
        self.where_fold = icon_button("chevron-down", tr("Expand the condition"), self.colors)
        self.where_fold.setCheckable(True)
        self.where_fold.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # ⌃ collapses, no auto-collapse first
        self.where_fold.clicked.connect(self._toggle_where)
        self.where_edit.expanded_changed.connect(self._where_folded)
        where.addWidget(self.where_fold, 0, Qt.AlignmentFlag.AlignTop)
        keyword.setContentsMargins(0, 5, 0, 0)
        where.setAlignment(keyword, Qt.AlignmentFlag.AlignTop)
        self.where_edit.set_expanded(False)

    def _build_bar(self) -> QWidget:
        self.filter_bar = QFrame()
        self.filter_bar.setProperty("pro", "rule-bottom")
        outer = QVBoxLayout(self.filter_bar)
        outer.setContentsMargins(16, 8, 12, 8)
        outer.setSpacing(6)
        self._build_where()
        outer.addWidget(self.where_row)
        self.where_error = label("", "error")
        self.where_error.setWordWrap(True)
        self.where_error.hide()
        outer.addWidget(self.where_error)
        self.tools_row = QWidget()
        row = QHBoxLayout(self.tools_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        outer.addWidget(self.tools_row)
        self.count_label = label("", "muted")
        row.addWidget(self.count_label)
        self.clear_menu = QMenu(self)
        self.clear_menu.setProperty("pro", "load-menu")
        self.clear_button = button(tr("Clear filters"), "clear-filters")
        self.clear_button.setIcon(icons.icon("filter-off", self.colors.accent, 14))
        self.clear_button.clicked.connect(self._open_clear_menu)
        self.clear_button.hide()
        row.addWidget(self.clear_button)
        # «View SQL», only in a table's tab: the host puts it next to Export and Load
        self.sql_button = icon_button(
            "sql",
            tr("View SQL: opens the query of this table, with its filters and order, in a new tab"),
            self.colors,
        )
        self.sql_button.setParent(self.tools_row)
        self.sql_button.clicked.connect(self.view_sql)
        self.sql_button.hide()
        row.addWidget(spacer(), 1)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(8)
        row.addLayout(self.tools)
        self._sync_tools_row()
        return self.filter_bar

    def add_tool(self, widget: QWidget) -> None:
        """A host control to the right of the counter row (search, structure, detail)."""
        self.tools.addWidget(widget)
        self._sync_tools_row()

    def _sync_tools_row(self) -> None:
        """The counter row only takes height if it has something: host tools, the counter with filters or
        «Clear filters». In a query without filters it does not appear."""
        shown = self.tools.count() > 0 or not self.count_label.isHidden() or not self.clear_button.isHidden()
        self.tools_row.setVisible(shown)

    def _build_grid(self, name: str) -> QWidget:
        self.model = PageModel(self.colors)
        self.grid = QTableView()
        self.grid.setProperty("pro", "grid")
        self.grid.setModel(self.model)
        self.header = TypeHeader(self.model, self.colors)
        self.grid.setHorizontalHeader(self.header)
        self.header.sort_requested.connect(self.sort_by)
        self.header.box_edited.connect(self.apply_box)
        self.grid.horizontalScrollBar().valueChanged.connect(lambda _v: QTimer.singleShot(0, self._place))
        self.grid.setShowGrid(False)
        self.grid.setWordWrap(False)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self.cell_menu)
        if name:
            self.grid.setAccessibleName(tr("Rows of {}").format(name))
        vertical = self.grid.verticalHeader()
        vertical.setDefaultSectionSize(METRICS.row)
        vertical.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vertical.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        vertical.setMinimumWidth(48)
        vertical.setHighlightSections(True)
        selection = self.grid.selectionModel()
        selection.currentRowChanged.connect(lambda current, _prev: self._row_changed(current.row()))
        selection.selectionChanged.connect(lambda *_a: self._selection_changed())
        copy = QShortcut(QKeySequence(QKeySequence.StandardKey.Copy), self.grid)
        copy.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy.activated.connect(self.copy_selection)
        copy_headers = QShortcut(QKeySequence("Ctrl+Shift+C"), self.grid)
        copy_headers.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy_headers.activated.connect(lambda: self.copy_selection(headers=True))
        # #170: continuous scrolling with our own bar (Qt's does not reach a billion rows)
        self.grid.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._waiting = WaitingDelegate(self.model, self.colors)
        self.grid.setItemDelegate(self._waiting)
        self.vbar = QScrollBar(Qt.Orientation.Vertical)
        self.vbar.setAccessibleName(tr("Scroll the rows"))
        self.vbar.valueChanged.connect(lambda value: self.scroll_to(value * self._scale, from_bar=True))
        self.vbar.sliderMoved.connect(self._slider_tip)
        self.grid.installEventFilter(self)
        self.grid.viewport().installEventFilter(self)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.grid, 1)
        row.addWidget(self.vbar)
        return holder

    def _build_no_rows(self) -> QWidget:
        """«No rows with these filters», inside the grid, under the headers."""
        box = QWidget(self.grid.viewport())
        column = QVBoxLayout(box)
        column.addStretch(1)
        text = label(tr("No rows match these filters."), "muted")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(text)
        hint = label(tr("Fix or clear one above (✕), or use «Clear filters»."), "faint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(hint)
        column.addStretch(1)
        box.hide()
        return box

    def _place_no_rows(self) -> None:
        self.no_rows.setGeometry(self.grid.viewport().rect())

    def _build_message(self) -> QWidget:
        message = QWidget()
        box = QVBoxLayout(message)
        box.addStretch(1)
        self.message = label("", "muted")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        actions = QHBoxLayout()
        box.addLayout(actions)
        actions.addStretch(1)
        self.retry_button = button(tr("Try again"))
        self.retry_button.clicked.connect(lambda: self.reload(keep_offset=True))
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        box.addStretch(1)
        return message

    # -- reads ----------------------------------------------------------------------------------------

    def _read(
        self,
        sql: str,
        max_rows: int,
        done: Callable[[Any], None],
        fresh: Callable[[], bool] | None = None,
        *,
        quiet: bool = False,
    ) -> bool:
        """Requests a read; `done` only gets it if it is still valid (`fresh`; by default, if there was no
        other page, filter or sort afterwards). An error in a page read is shown in the grid; with `quiet`,
        `done` also gets the exception."""
        generation = self._generation
        still = fresh or (lambda: generation == self._generation)

        def answer(result: Any) -> None:
            if self.closed or not still():
                return
            if isinstance(result, BaseException) and not quiet:
                text = result.message if isinstance(result, GeoDuckError) else str(result)
                self.show_message(self.error_text + f"\n{text}", retry=True)
                return
            done(result)

        try:
            return bool(self._read_fn(sql, max_rows, answer))
        except GeoDuckError:
            return False

    def set_browse(
        self,
        browse: Browse,
        *,
        rows: tuple[tuple[object, ...], ...] | None = None,
        total: int | None = None,
        replayable: bool = True,
        count: bool = True,
    ) -> None:
        """Shows `browse`. With `rows` (the first rows a query run brought), without reading anything; the
        total, if unknown, is counted by DuckDB separately (except `count=False`: an expensive query being
        saved, #170; the total comes from the saved result)."""
        self.replayable = replayable
        self.browse = browse
        self.header.sortable = replayable
        self.set_filters_open(replayable)  # boxes always in view, except for what cannot be repeated
        self.where_edit.set_columns([c.name for c in browse.columns])
        if rows is None or browse.filtered or browse.order is not None:
            self.reload()
            return
        self.total = total
        self.base_total = total
        self.estimate = None
        self.dense = False
        self._generation += 1
        self._render_filters()
        known = total if total is not None else (None if replayable else len(rows))
        self._show_page(browse, rows, 0, known)
        if total is None and replayable and count:
            self.count_total()
        self.changed.emit()

    def count_total(self) -> None:
        """Counts the total with the current filters (separately, without blocking)."""
        browse = self.browse
        if browse is not None and self.replayable:
            self._read(browse.count_sql(), 1, self._counted, fresh=lambda: self.browse is browse, quiet=True)

    def reload(self, *, keep_offset: bool = False) -> None:
        """Re-reads what is visible (and the total) with the current filters and order."""
        browse = self.browse
        if browse is None or self.closed:
            return
        top = self.offset if keep_offset else 0
        self._generation += 1
        self.total = None
        self.estimate = None
        self.dense = False
        self._fetching = False
        self._render_filters()
        if not self.replayable:
            return
        start = top // PAGE * PAGE
        if self._read(browse.page_sql(start), PAGE, lambda r: self._first_read(browse, start, top, r)):
            fresh = lambda: self.browse is browse  # noqa: E731 - the total holds while the filter does not change
            estimate = browse.estimate_sql()
            if estimate is not None:  # «of ≈ N» at once, from the metadata (#170)
                self._read(estimate, 1, self._estimated, fresh, quiet=True)
            self._read(browse.count_sql(), 1, self._counted, fresh, quiet=True)
            if browse.filtered and self.base_total is None:
                self._read(browse.total_sql(), 1, self._base_counted, quiet=True, fresh=lambda: True)
            self.pending = False
        else:
            self.pending = True
            self.show_message(self.busy_text)
        self.changed.emit()

    @property
    def offset(self) -> int:
        """The first visible row (#170: there are no pages any more, only what is visible)."""
        return self.model.top

    def go(self, offset: int) -> None:
        """Moves the view to row `offset` (compatibility with the old pages)."""
        self.scroll_to(offset)

    def _first_read(self, browse: Browse, start: int, top: int, result: Any) -> None:
        if not result.rows and start > 0:
            self.reload()  # no rows there any more (they were deleted): from the start
            return
        self._show_page(browse, result.rows, start, self.total)
        if top != start:
            self.scroll_to(top)
        self.changed.emit()

    def _show_page(
        self, browse: Browse, rows: tuple[tuple[object, ...], ...], start: int = 0, count: int | None = None
    ) -> None:
        # Same columns (a filter, the order, reload): widths and the column in view stay, or
        # each letter in a filter box would send the grid back to the first column.
        same = bool(self.model.columns) and self.model.columns == browse.columns and self.model.count > 0
        bar = self.grid.horizontalScrollBar()
        x, left = (bar.value(), max(0, self.grid.columnAt(0))) if same else (0, 0)
        widths = [self.grid.columnWidth(i) for i in range(len(browse.columns))] if same else []
        self.model.set_page(browse.columns, rows, start, count)
        self._set_view(start)
        self._update_bar_range()
        for i, width in enumerate(widths):
            self.grid.setColumnWidth(i, width)
        if not widths:
            fit_columns(self.grid, self.model)
        self.header.set_columns(dict(browse.boxes))
        self.no_rows.hide()
        if rows:
            self.body.setCurrentIndex(GRID)
            self.grid.setCurrentIndex(self.model.index(0, left))  # the detail shows the first row
            self.grid.clearSelection()
        elif browse.filtered:
            # No rows with these filters: the headers and their boxes stay so they can be fixed
            self.body.setCurrentIndex(GRID)
            self.detail.hide()
            self._place_no_rows()
            self.no_rows.show()
        else:
            self.show_message(self.empty_text)
        bar.setValue(x)
        self._place()
        self._row_changed(0 if rows else -1)

    def _counted(self, result: Any) -> None:
        if isinstance(result, BaseException):
            return  # no total: the footer keeps «of …» (or «of ≈ N»)
        self.total = int(result.rows[0][0]) if result.rows else 0
        browse = self.browse
        if browse is not None and not browse.filtered:
            self.base_total = self.total
        self.model.set_count(self.total)
        self._update_bar_range()
        self._update_count()
        if browse is not None and browse.plain_table and self.total > PAGE:
            # Are the `rowid`s consecutive? Then each block is read by position, without `OFFSET`
            total = self.total
            self._read(
                browse.last_rowid_sql(),
                1,
                lambda r: self._dense_checked(total, r),
                fresh=lambda: self.browse is browse,
                quiet=True,
            )
        self._fetch_timer.start()
        self.changed.emit()

    def _estimated(self, result: Any) -> None:
        if isinstance(result, BaseException) or not result.rows or result.rows[0][0] is None:
            return
        self.estimate = int(result.rows[0][0])
        if self.total is None and self.estimate > self.model.count:
            self.model.set_count(self.estimate)  # can go anywhere already; the exact one corrects
            self._update_bar_range()
        self.changed.emit()

    def _dense_checked(self, total: int, result: Any) -> None:
        if not isinstance(result, BaseException) and result.rows and result.rows[0][0] is not None:
            self.dense = int(result.rows[0][0]) == total - 1

    # -- continuous scrolling (#170) ------------------------------------------------------------------

    def _visible_rows(self) -> int:
        height = self.grid.viewport().height()
        return max(1, (height + METRICS.row - 1) // METRICS.row) if height > 0 else PAGE

    def _full_rows(self) -> int:
        """The rows that fit whole: at the end of the table, the last one shows complete."""
        height = self.grid.viewport().height()
        return max(1, height // METRICS.row) if height > 0 else PAGE

    def _set_view(self, top: int) -> None:
        self.model.set_view(top, self._visible_rows(), full=self._full_rows())

    def _update_bar_range(self) -> None:
        """The bar goes from the first row to the last that can be at the top; with more than a billion rows,
        each bar step is several rows."""
        last_top = max(0, self.model.count - self.model.full)
        self._scale = max(1, -(-last_top // SCROLL_MAX))
        self.vbar.blockSignals(True)
        self.vbar.setRange(0, -(-last_top // self._scale))
        self.vbar.setPageStep(max(1, self.model.visible // self._scale))
        self.vbar.setSingleStep(1)
        self.vbar.setValue(self.model.top // self._scale)
        self.vbar.blockSignals(False)
        self.vbar.setVisible(last_top > 0)

    def scroll_to(self, top: int, *, from_bar: bool = False) -> None:
        """The first visible row becomes `top`. The chosen cell stays on the same data row if it is still
        visible; the missing blocks are requested when scrolling stops."""
        if self.browse is None or not self.model.columns:
            return
        current = self.grid.currentIndex()
        absolute = self.model.top + current.row() if current.isValid() else -1
        column = max(0, current.column())
        before = self.model.top
        self._set_view(top)
        if self.model.top == before and not from_bar:
            return
        if not from_bar:
            self._update_bar_range()
        row = absolute - self.model.top
        if 0 <= row < self.model.rowCount():
            self.grid.selectionModel().setCurrentIndex(
                self.model.index(row, column), self.grid.selectionModel().SelectionFlag.NoUpdate
            )
        self._fetch_timer.start()

    def _slider_tip(self, value: int) -> None:
        """When dragging the bar: «row 482 301» (mockup `scroll`)."""
        row = min(value * self._scale, max(0, self.model.count - 1)) + 1
        QToolTip.showText(
            self.vbar.mapToGlobal(QPoint(-8, self.vbar.height() // 2)),
            tr("row {0}").format(number_text(row)),
            self.vbar,
        )

    def _fetch_missing(self) -> None:
        """Requests the first missing visible block (one at a time; when it arrives, the next)."""
        browse = self.browse
        if browse is None or self.closed or self._fetching or not self.replayable:
            self.changed.emit()
            return
        missing = self.model.missing()
        if not missing:
            self.changed.emit()
            return
        block = missing[0]
        generation = self._generation
        self._fetching = True

        def arrived(result: Any) -> None:
            self._fetching = False
            if isinstance(result, BaseException):
                return
            self.model.put(block, result.rows, exact=self.total is not None)
            self._update_bar_range()
            if self.grid.currentIndex().isValid():
                self._row_changed(self.grid.currentIndex().row())
            self._fetch_missing()

        sql = browse.page_sql(block * PAGE, by_rowid=self.dense)
        if not self._read(sql, PAGE, arrived, fresh=lambda: generation == self._generation, quiet=True):
            self._fetching = False
            self._fetch_timer.start(200)  # busy: retried

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        """Wheel, keys and size: the grid scrolls with our own bar (#170)."""
        kind = event.type()
        if watched is self.grid.viewport():
            if kind == QEvent.Type.Wheel:
                steps = event.angleDelta().y() / 120  # type: ignore[attr-defined]
                if steps:
                    self.scroll_to(self.model.top - round(steps * WHEEL_ROWS))
                    return True
            elif kind == QEvent.Type.Resize and self.model.columns:
                self._place_no_rows()
                self._set_view(self.model.top)
                self._update_bar_range()
                self._fetch_timer.start()
        elif watched is self.grid and kind == QEvent.Type.KeyPress:
            return self._key(event)
        elif (
            watched is self.grid
            and kind == QEvent.Type.ContextMenu
            and event.reason() == event.Reason.Keyboard
        ):
            self.keyboard_menu()  # the menu key or Shift+F10 (Windows): on the selection, not in the corner
            return True
        return super().eventFilter(watched, event)

    def keyboard_menu(self) -> None:
        """Right-click from the keyboard: the selection's menu, next to the current cell."""
        menu = self.last_menu
        if menu is not None and not sip.isdeleted(menu) and menu.isVisible():
            return  # the key already opened it (some systems send the key and also the menu event)
        current = self.grid.currentIndex()
        if current.isValid():
            self.grid.scrollTo(current)
            self.cell_menu(self.grid.visualRect(current).center())

    def _key(self, event: Any) -> bool:
        key = event.key()
        current = self.grid.currentIndex()
        row = current.row() if current.isValid() else 0
        page = max(1, self.model.full - 1)
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Space and (ctrl or shift):  # as in a spreadsheet
            self.select_whole(columns=ctrl)
            return True
        if key == Qt.Key.Key_Menu or (shift and key == Qt.Key.Key_F10):  # the menu, from the keyboard
            self.keyboard_menu()
            return True
        target = None
        if key == Qt.Key.Key_Down and row >= self.model.full - 1:
            target = self.model.top + 1
        elif key == Qt.Key.Key_Up and row == 0 and self.model.top > 0:
            target = self.model.top - 1
        elif key == Qt.Key.Key_PageDown:
            target = self.model.top + page
        elif key == Qt.Key.Key_PageUp:
            target = self.model.top - page
        elif ctrl and key == Qt.Key.Key_End:
            target = self.model.count
        elif ctrl and key == Qt.Key.Key_Home:
            target = 0
        if target is None:
            return False
        before = self.model.top
        self.scroll_to(target)
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            # the chosen cell moves down (or up) one data row, even if the view moved
            moved = self.model.top - before
            step = 1 if key == Qt.Key.Key_Down else -1
            new = min(max(0, row - moved + step), self.model.rowCount() - 1)
            self.grid.setCurrentIndex(self.model.index(new, max(0, current.column())))
        return True

    def _base_counted(self, result: Any) -> None:
        if not isinstance(result, BaseException):
            self.base_total = int(result.rows[0][0]) if result.rows else 0
            self._update_count()

    def show_message(self, text: str, *, retry: bool = False) -> None:
        self.message.setText(text)
        self.retry_button.setVisible(retry)
        self.no_rows.hide()
        self.body.setCurrentIndex(MESSAGE)
        self.detail.hide()

    def clear(self, text: str = "") -> None:
        """No data (another session, a query without a table): the grid empty and the message."""
        self._generation += 1
        self.browse = None
        self.total = self.base_total = self.estimate = None
        self.dense = False
        self.model.set_page((), (), 0)
        self.header.set_columns({})
        self._render_filters()
        self.show_message(text)

    # -- filters --------------------------------------------------------------------------------------

    def _toggle_where(self) -> None:
        """⌄ expands and leaves the cursor in the condition (so a click outside collapses it again); ⌃
        collapses."""
        expanded = not self.where_edit.expanded
        self.where_edit.set_expanded(expanded)
        if expanded:
            self.where_edit.setFocus()

    def _where_folded(self, expanded: bool) -> None:
        """⌄ / ⌃ of the `WHERE` bar."""
        self.where_fold.setIcon(
            icons.icon("chevron-up" if expanded else "chevron-down", self.colors.muted, 16)
        )
        tip = tr("Collapse the condition") if expanded else tr("Expand the condition")
        self.where_fold.setToolTip(tip)
        self.where_fold.setAccessibleName(tip)
        self.where_fold.setChecked(expanded)

    def set_filters_open(self, open_: bool) -> None:
        """The row of boxes under the headers and the `WHERE` bar: always in view, except in a result that
        cannot be repeated."""
        self.filters_open = open_ and self.replayable
        self.header.set_filters_visible(self.filters_open)
        self.where_row.setVisible(self.filters_open)
        self.where_error.setVisible(self.filters_open and bool(self.where_error.text()))
        self._update_bar()
        QTimer.singleShot(0, self._place)

    def _place(self) -> None:
        if not self.closed:
            self.header.place_boxes()

    def apply_box(self, name: str, text: str) -> None:
        """`name`'s box: if DuckDB understands it, it filters; if not, it stays red with the reason and the
        last valid filter remains."""
        browse = self.browse
        column = next((c for c in browse.columns if c.name == name), None) if browse else None
        if browse is None or column is None:
            return
        text = text.strip()
        if text == browse.box(name):
            self.header.set_box(name, None)
            return
        try:
            condition = box_condition(column, text)
        except FilterError as exc:
            self.header.set_box(name, None, error=exc.message)
            return

        def apply() -> None:
            if self.browse is not None:
                self.header.set_box(name, None)
                self.browse = self.browse.with_box(name, text)
                self.reload()

        if condition is None:
            apply()
        else:
            self._validate(condition.sql, apply, lambda error: self.header.set_box(name, None, error=error))

    def apply_where(self) -> None:
        """The `WHERE` bar: DuckDB validates it; with an error, red and with the last valid filter."""
        self._where_typing.stop()
        browse = self.browse
        if browse is None:
            return
        text = self.where_edit.text().strip()
        if text == browse.where:
            self._where_state("")
            return
        try:
            condition = where_condition(text)
        except FilterError as exc:
            self._where_state(exc.message)
            return

        def apply() -> None:
            if self.browse is not None:
                self._where_state("")
                self.browse = self.browse.with_where(text)
                self.reload()

        if condition is None:
            apply()
        else:
            self._validate(condition.sql, apply, self._where_state)

    def _where_state(self, error: str) -> None:
        _set_state(self.where_edit, invalid=bool(error))
        text = "✕ " + error + " · " + tr("the rows keep the last valid filter") if error else ""
        self.where_error.setText(text)
        self.where_error.setVisible(bool(error) and self.filters_open)

    def _validate(self, condition: str, ok: Callable[[], None], fail: Callable[[str], None]) -> None:
        """DuckDB says whether the condition is valid here (without reading rows)."""
        browse = self.browse
        if browse is None:
            return

        def done(result: Any) -> None:
            if isinstance(result, BaseException):
                text = result.message if isinstance(result, GeoDuckError) else str(result)
                fail(text.strip().splitlines()[0] if text.strip() else text)
            else:
                ok()

        if not self._read(browse.check_sql(condition), 1, done, fresh=lambda: True, quiet=True):
            fail(tr("GeoDuck is busy: try again when it finishes"))

    def apply_cells(self, cells: list[tuple[ColumnInfo, object]], action: str) -> None:
        """Right-click on cells (#144): their boxes take the condition; excluding from several columns is a
        separate condition."""
        if self.browse is None:
            return
        try:
            boxes, extra = cell_filters(cells, action)
        except FilterError as exc:
            self._notify(exc.message)
            return
        if action == BETWEEN:  # the other end is missing: the box, open with the cursor at the end
            name, text = next(iter(boxes.items()))
            self.set_filters_open(True)
            self.header.set_box(name, text)
            box = self.header.boxes.get(name)
            if box is not None:
                box.setFocus()
                box.end(False)
            return
        browse = self.browse
        for name, text in boxes.items():
            browse = browse.with_box(name, text)
        if extra is not None:  # exclude from several columns: to the `WHERE` bar
            where = f"({browse.where}) AND {extra.sql}" if browse.where else extra.sql
            browse = browse.with_where(where)
            self.where_edit.setText(where)
        self.browse = browse
        self.reload()

    def add_filter(self, item: Filter) -> None:
        """A one-column filter: written in its box (a single place per filter)."""
        column, op, value = item.label
        self.apply_box(column, f"{op} {value}".strip())

    def clear_filters(self) -> None:
        """«Clear all filters»: boxes, `WHERE` bar, right-click and search."""
        if self.browse is not None:
            self.where_edit.setText("")
            self._where_state("")
            self.browse = self.browse.cleared()
            self.filters_cleared.emit()
            self.reload()

    def sort_by(self, section: int) -> None:
        if self.browse is not None and self.replayable and 0 <= section < len(self.browse.columns):
            self.browse = self.browse.next_order(self.browse.columns[section].name)
            self.reload()

    def view_sql(self) -> None:
        if self.browse is not None and self._view_sql is not None:
            self._view_sql(self.browse.display_sql())

    def _render_filters(self) -> None:
        """The filters are in their place (boxes, `WHERE`, search): here, the order, the filtering columns (in
        teal), «Clear filters (N) ▾» and the counter."""
        browse = self.browse
        self.header.order = browse.order if browse else None
        self.header.filtered = {name for name, _text in browse.boxes} if browse else set()
        self.header.viewport().update()
        if browse is None:
            self._update_bar()
            return
        if self.where_edit.text().strip() != browse.where and not self.where_edit.hasFocus():
            self.where_edit.setText(browse.where)
        self._update_count()
        self._update_bar()

    def filter_count(self) -> int:
        """How many filters there are: one per box, the `WHERE` condition and the search (and the API's)."""
        browse = self.browse
        if browse is None:
            return 0
        boxes = len(browse.boxes) + len(browse.filters)
        return boxes + bool(browse.where or browse.extra) + bool(browse.search)

    def _update_clear_button(self) -> None:
        count = self.filter_count()
        self.clear_button.setVisible(bool(count))
        self._sync_tools_row()
        tip = tr("Clear filters ({})").format(count)
        self.clear_button.setText((str(count) if self.compact else tip) + " ▾")
        self.clear_button.setToolTip(tip)
        self.clear_button.setAccessibleName(tip)

    def _open_clear_menu(self) -> None:
        """«Clear filters ▾»: each active group (columns, `WHERE`, search) and «All filters»."""
        menu = self.clear_menu
        menu.clear()
        browse = self.browse
        if browse is None:
            return
        columns = [name for name, _text in browse.boxes] + [f.column for f in browse.filters]
        if columns:
            shown = ", ".join(columns[:3]) + ("…" if len(columns) > 3 else "")
            self._menu_row(menu, tr("Column filters"), f"{shown} · {len(columns)}", True, self.clear_columns)
        if browse.where or browse.extra:
            where = " ".join(browse.where.split()) or tr("excluded values")
            self._menu_row(menu, tr("WHERE condition"), where[:40], True, self._remove_where)
        if browse.search:
            self._menu_row(menu, tr("Search"), f"«{browse.search}»", True, self.clear_search)
        menu.addSeparator()
        self._menu_row(menu, tr("All filters"), str(self.filter_count()), True, self.clear_filters)
        menu.popup(self.clear_button.mapToGlobal(QPoint(0, self.clear_button.height())))

    def clear_columns(self) -> None:
        """Only the header boxes: `WHERE` and the search stay."""
        if self.browse is not None:
            browse = self.browse
            for name, _text in browse.boxes:
                browse = browse.with_box(name, "")
            self.browse = dataclasses.replace(browse, filters=())
            self.reload()

    def clear_search(self) -> None:
        if self.browse is not None:
            self.browse = self.browse.with_search("")
            self.filters_cleared.emit()
            self.reload()

    def _remove_box(self, name: str) -> None:
        if self.browse is not None:
            self.header.set_box(name, "")
            self.browse = self.browse.with_box(name, "")
            self.reload()

    def _remove_where(self) -> None:
        if self.browse is not None:
            self.where_edit.setText("")
            self._where_state("")
            self.browse = dataclasses.replace(self.browse.with_where(""), extra=())
            self.reload()

    def _update_count(self) -> None:
        """«1 234 of 1 000 000 rows», only with filters (without them, the footer says it)."""
        browse = self.browse
        if browse is None or not browse.filtered or self.total is None:
            self.count_label.setText("")
            self.count_label.hide()
            self._sync_tools_row()
            return
        shown = number_text(self.total)
        if self.base_total is None:
            text = rows_text(self.total)
        else:
            text = tr("{0} of {1} rows").format(shown, number_text(self.base_total))
        self.count_label.setText(text)
        self.count_label.show()
        self._sync_tools_row()

    def _update_bar(self) -> None:
        filtered = self.browse is not None and self.browse.filtered
        self.filter_bar.setVisible(self.always_show_bar or self.filters_open or filtered)
        self._update_clear_button()

    # -- selection, copy and summary ---------------------------------------------------------------------

    def whole_columns(self) -> list[int]:
        """Whole columns chosen (click on the name, Ctrl+A): a logical selection of all rows."""
        selection = self.grid.selectionModel()
        if not self.model.rowCount():
            return []
        return [c for c in range(self.model.columnCount()) if selection.isColumnSelected(c, QModelIndex())]

    def selected_cells(self) -> list[tuple[ColumnInfo, object]]:
        indexes = sorted(self.grid.selectedIndexes(), key=lambda i: (i.row(), i.column()))
        out = []
        for i in indexes:
            values = self.model.row(i.row())
            if values is not None:  # a row that has not arrived yet does not count
                out.append((self.model.columns[i.column()], values[i.column()]))
        return out

    def select_whole(self, *, columns: bool) -> None:
        """Ctrl+Space: the whole columns of the selection (all their rows); Shift+Space: the rows."""
        selection = self.grid.selectionModel()
        indexes = selection.selectedIndexes() or [self.grid.currentIndex()]
        indexes = [i for i in indexes if i.isValid()]
        if not indexes:
            return
        flag = selection.SelectionFlag.Select | (
            selection.SelectionFlag.Columns if columns else selection.SelectionFlag.Rows
        )
        selection.clearSelection()
        for line in sorted({i.column() if columns else i.row() for i in indexes}):
            selection.select(self.model.index(0, line) if columns else self.model.index(line, 0), flag)

    def copy_selection(self, *, headers: bool = False) -> None:
        """Ctrl+C (no headers) or Ctrl+Shift+C (with them): the selection, as TSV like a spreadsheet. Whole
        columns of a result longer than what is visible: DuckDB reads them. With nothing selected, the
        whole result."""
        whole = self.whole_columns()
        longer = self.total is None or self.total > self.model.rowCount() or self.offset > 0
        if whole and longer and self.browse is not None and self.replayable:
            self._copy_read(tuple(self.model.columns[c].name for c in whole), TSV, headers)
            return
        indexes = sorted(self.grid.selectedIndexes(), key=lambda i: (i.row(), i.column()))
        if not indexes:
            self.copy_all(TSV, headers=headers)
            return
        rows: dict[int, list[object]] = {}
        for index in indexes:
            values = self.model.row(index.row())
            if values is not None:
                rows.setdefault(index.row(), []).append(values[index.column()])
        columns = sorted({i.column() for i in indexes})
        names = [tuple(self.model.columns[c].name for c in columns)] if headers else []
        _clipboard([*names, *(tuple(values) for values in rows.values())], TSV)
        self.copied.emit(len(rows))

    def copy_all(self, fmt: str = TSV, *, headers: bool = True) -> None:
        """«Export ▾ › Copy to clipboard»: the whole result, with its filters and order, read by DuckDB, with
        no row cap."""
        names = tuple(c.name for c in self.model.columns)
        if not names:
            return
        if self.browse is not None and self.replayable:
            self._copy_read(names, fmt, headers)
            return
        rows = list(self.model.rows)  # a result that cannot be repeated: what arrived
        _clipboard([names, *rows] if headers else rows, fmt)
        self.copied.emit(len(rows))

    def _copy_read(self, names: tuple[str, ...], fmt: str, headers: bool) -> None:
        """The whole result (or those whole columns), no row cap: DuckDB writes the text in the background and
        it arrives ready for the clipboard."""
        browse = self.browse
        if browse is None:
            raise RuntimeError("browse is not set")
        if self._copy_fn is None:
            return
        rows = self.total

        def copied(result: Any) -> None:
            if self.closed:
                return
            if isinstance(result, BaseException):
                self._notify(result.message if isinstance(result, GeoDuckError) else str(result))
                return
            QGuiApplication.clipboard().setText(result)
            self.copied.emit(rows if rows is not None else max(0, result.count("\n") + (0 if headers else 1)))

        delimiter = "\t" if fmt == TSV else ","
        try:
            started = self._copy_fn(browse.copy_sql(names), delimiter, headers, copied)
        except GeoDuckError as exc:
            self._notify(exc.message)
            return
        if started is None:
            self._notify(tr("GeoDuck is busy: try again when it finishes"))
        elif rows is not None and rows > PAGE:
            self._notify(tr("Copying {} rows…").format(number_text(rows)))

    def _selection_changed(self) -> None:
        self.header.viewport().update()  # the chosen column's name, in teal
        whole = self.whole_columns()
        if len(whole) == 1 and self.replayable and self.browse is not None:
            self._summary_timer.start()
        elif self.summary:
            self.summary = ""
            self.changed.emit()

    def _read_summary(self) -> None:
        """Summary of the chosen column (#144, item 11), over all filtered rows."""
        whole = self.whole_columns()
        browse = self.browse
        if len(whole) != 1 or browse is None:
            return
        column = self.model.columns[whole[0]]

        def done(result: Any) -> None:
            if isinstance(result, BaseException) or not result.rows or self.whole_columns() != whole:
                return
            self.summary = summary_text(column, result.rows[0])
            self.changed.emit()

        self._read(browse.summary_sql(column), 1, done, quiet=True)

    # -- right-click ----------------------------------------------------------------------------------

    def cell_menu(self, pos: QPoint) -> QMenu | None:
        """Filter or exclude these values, greater or smaller, empty and copy; each option shows the exact
        condition before applying it. On a cell outside the selection, only that cell."""
        index = self.grid.indexAt(pos)
        if not index.isValid():
            return None
        if not self.grid.selectionModel().isSelected(index):
            self.grid.setCurrentIndex(index)
            self.grid.selectionModel().select(index, self.grid.selectionModel().SelectionFlag.ClearAndSelect)
        values = self.model.row(index.row())
        if values is None:
            return None  # the row has not arrived yet
        cells = self.selected_cells() or [(self.model.columns[index.column()], values[index.column()])]
        names = list(dict.fromkeys(column.name for column, _v in cells))
        menu = QMenu(self)
        menu.setProperty("pro", "load-menu")
        count = tr("1 cell") if len(cells) == 1 else tr("{} cells").format(len(cells))
        head = QWidgetAction(menu)
        shown = ", ".join(names[:3]) + (
            " " + tr("and {} more").format(len(names) - 3) if len(names) > 3 else ""
        )
        caption = label(f"{count} · {shown}", "faint")  # with many columns, the menu does not stretch
        caption.setToolTip(", ".join(names))
        caption.setContentsMargins(12, 6, 12, 4)
        head.setDefaultWidget(caption)
        head.setEnabled(False)
        menu.addAction(head)
        one = len(names) == 1
        some = any(v is not None for _c, v in cells)
        compare = one and comparable(cells[0][0]) and some
        text = one and textual(cells[0][0]) and any(v is not None and str(v) != "" for _c, v in cells)
        many = len(cells) > 1
        options = [
            (FILTER, tr("Equal to these values") if many else tr("Equal to"), True),
            (EXCLUDE, tr("Not equal to these values") if many else tr("Not equal to"), True),
            (CONTAINS, tr("Contains"), text),
            (NOT_CONTAINS, tr("Does not contain"), text),
            None,
            (GREATER, tr("Greater than"), compare),
            (LESS, tr("Less than"), compare),
            (GREATER_EQ, tr("Greater or equal"), compare),
            (LESS_EQ, tr("Less or equal"), compare),
            (BETWEEN, tr("Between…"), compare),
            None,
            (ONLY_EMPTY, tr("Only empty"), True),
            (NO_EMPTY, tr("Without empty"), True),
        ]
        filters = QMenu(tr("Filter"), menu)
        filters.setProperty("pro", "load-menu")
        filters.setEnabled(self.replayable)
        for option in options:
            if option is None:
                filters.addSeparator()
                continue
            action_name, title, enabled = option
            enabled = enabled and self.replayable
            detail = preview(cells, action_name) if enabled else ""
            self._menu_row(filters, title, detail, enabled, lambda a=action_name: self.apply_cells(cells, a))
        menu.addMenu(filters)
        menu.addSeparator()
        copy = menu.addAction(tr("Copy") + "\tCtrl+C")
        copy.triggered.connect(lambda _c=False: self.copy_selection())
        with_headers = menu.addAction(tr("Copy with headers") + "\tCtrl+Shift+C")
        with_headers.triggered.connect(lambda _c=False: self.copy_selection(headers=True))
        self.last_filter_menu = filters
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.grid.viewport().mapToGlobal(pos))
        self.last_menu = menu
        return menu

    @staticmethod
    def _menu_row(menu: QMenu, title: str, detail: str, enabled: bool, run: Callable[[], None]) -> None:
        row = _MenuRow(title, detail, enabled=enabled)
        action = QWidgetAction(menu)
        action.setDefaultWidget(row)
        action.setText(title)
        action.setEnabled(enabled)
        action.triggered.connect(lambda _c=False: run())
        row.picked.connect(action.trigger)
        row.picked.connect(menu.close)
        menu.addAction(action)

    # -- detail ---------------------------------------------------------------------------------------

    def set_detail_open(self, open_: bool) -> None:
        """When opened with no chosen cell (it scrolled far from it), shows the first visible row."""
        self.detail_open = open_
        current = self.grid.currentIndex()
        self._row_changed(current.row() if current.isValid() else 0)

    def _row_changed(self, row: int) -> None:
        browse = self.browse
        values = self.model.row(row) if 0 <= row < self.model.rowCount() else None
        if not self.detail_open or values is None or browse is None:
            if values is None and row >= 0 and self.detail_open:
                return  # the row has not arrived yet: the detail keeps the previous one until it does
            self.detail.hide()
            return
        if self.body.currentIndex() != GRID:
            self.detail.hide()
            return
        self.detail.show()
        absolute = self.offset + row
        self.detail.show_row(absolute + 1, self.model.columns, values)
        if self.replayable and any(c.is_geometry for c in self.model.columns):

            def done(result: Any) -> None:  # the whole geometry, to summarise it well
                current = self.offset + self.grid.currentIndex().row() == absolute
                if not isinstance(result, BaseException) and result.rows and current:
                    self.detail.show_row(absolute + 1, browse.columns, result.rows[0])

            self._read(browse.row_sql(absolute), 1, done, quiet=True)

    # -- compact mode ---------------------------------------------------------------------------------

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        self.filter_bar.layout().setContentsMargins(8 if compact else 16, 8, 8 if compact else 12, 8)
        self.tools.setSpacing(4 if compact else 8)  # Export and Load also fit at the top in the panel
        self._update_clear_button()  # compact: only the crossed-out funnel and the number

    def close_grid(self) -> None:
        self.closed = True
        self._where_typing.stop()
        self._summary_timer.stop()


def clipboard_text(lines: list[tuple[object, ...]], fmt: str = TSV) -> str:
    """The rows as TSV or CSV (quotes only where needed: separator, quotes or line breaks)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t" if fmt == TSV else ",", lineterminator="\n")
    writer.writerows(["" if v is None else v for v in values] for values in lines)
    return out.getvalue().removesuffix("\n")


def _clipboard(lines: list[tuple[object, ...]], fmt: str = TSV) -> None:
    QGuiApplication.clipboard().setText(clipboard_text(lines, fmt))


def copied_text(rows: int) -> str:
    return tr("1 row copied") if rows == 1 else tr("{} rows copied").format(number_text(rows))


def _number(value: object) -> str:
    if isinstance(value, float):
        text = format(value, ",.6g") if abs(value) >= 1e15 else f"{value:,.4f}".rstrip("0").rstrip(".")
    elif isinstance(value, int):
        text = f"{value:,}"
    else:
        text = str(value)
    if get_language() != "es":
        return text
    return text.replace(",", " ").replace(".", ",")  # «1 234,5» (#149)


def summary_text(column: ColumnInfo, row: tuple[object, ...]) -> str:
    """«kwh · Σ 1,234.5 · x̄ 61.7 · min 1 · max 99 · nulls 0» (#144, item 11)."""
    total, mean, low, high, nulls = row
    parts = [column.name]
    if total is not None:
        parts.append("Σ " + _number(float(total) if not isinstance(total, int) else total))
    if mean is not None:
        parts.append("x̄ " + _number(float(mean)))  # type: ignore[arg-type]
    if low is not None:
        parts.append(tr("min {}").format(_number(low)))
    if high is not None:
        parts.append(tr("max {}").format(_number(high)))
    parts.append(tr("nulls {}").format(_number(nulls)))
    return " · ".join(parts)
