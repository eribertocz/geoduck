# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro sidebar (workspace-pro-spec §3, §8; GD-WSP-002, 007).

From top to bottom: the session (state dot, «GeoDuck» and «Active»), the filter and «+» (open or create a
database, add QGIS layers), **★ Favorites** and **Databases** (databases, schemas, tables, views and
temporaries), and at the bottom «Diagnostics», «About» and the version. Double click or Enter opens a table or
view; the context menu marks favorites and closes databases. It runs nothing: it emits signals the
workspace handles.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable
from typing import Any

from qgis.PyQt.QtCore import (
    QMimeData,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from qgis.PyQt.QtGui import QColor, QDrag, QFont, QFontMetrics, QIcon, QPainter, QPen
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from geoduck import __version__
from geoduck.domain.catalog import AccessMode, CatalogSnapshot, ColumnInfo, ObjectKind, catalog_key
from geoduck.domain.sql_text import sql_name
from geoduck.ui.i18n import tr
from geoduck.ui.pro import fuzzy, icons
from geoduck.ui.pro.drag import (
    PLACES_MIME,
    accepts,
    drag_pixmap,
    drop_hint,
    file_paths,
    layer_ids,
    places_mime,
)
from geoduck.ui.pro.places import (
    TABLE,
    VIEW,
    Place,
    Places,
    RecentDatabase,
    icon_name,
    missing_reason,
    place_of,
)
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import METRICS, Colors
from geoduck.ui.pro.widgets import (
    LOGO,
    ElidedLabel,
    SearchField,
    StatusDot,
    icon_button,
    label,
    reduced_motion,
)

#: What each tree row is (role `ROLE`): a section, a database, a schema, a group or a place.
ROLE = Qt.ItemDataRole.UserRole
#: Secondary text of a row, in grey on the right («db», «read-only»).
META = Qt.ItemDataRole.UserRole + 1
#: (database, schema) where layers dropped on this row are sent (only writable databases and schemas).
TARGET = Qt.ItemDataRole.UserRole + 2
#: The secondary text in teal (the geometry) instead of grey.
ACCENT_META = Qt.ItemDataRole.UserRole + 3
#: The active database (#168): teal stripe and name, with the «active» label.
ACTIVE = Qt.ItemDataRole.UserRole + 4
#: The objects of a collapsed database, schema or group, added when it is expanded (#174: with 10,000
#: tables, the explorer does not create what is not visible).
PENDING = Qt.ItemDataRole.UserRole + 5
SECTION, DATABASE, SCHEMA, GROUP, PLACE = "section", "database", "schema", "group", "place"
#: A column of a table or view (#147): (source, ColumnInfo).
COLUMN = "column"
#: A waiting row while the columns are read.
LOADING = "loading"
#: At most this many tables have their columns requested when searching (search also finds columns).
SEARCH_COLUMNS_LIMIT = 200
#: How long a new table's highlight lasts (#147: «new», which fades).
NEW_SECONDS = 2.0
#: The lake: looping ripples (1.2 s) and the splash on drop (0.4 s).
WAVE_MS = 1200
SPLASH_MS = 400


def column_icon(column: ColumnInfo) -> str:  # noqa: PLR0911 - one icon per type family
    """A column's icon by its type (#147): key, geometry, text, number, date, yes/no or other."""
    if column.primary_key:
        return "key"
    if column.is_geometry:
        return "geometry"
    kind = column.data_type.upper()
    if kind.startswith(("VARCHAR", "CHAR", "TEXT", "STRING", "UUID", "ENUM")):
        return "type-text"
    if kind.startswith(
        ("INT", "BIGINT", "SMALLINT", "TINYINT", "HUGEINT", "UBIGINT", "UINTEGER", "USMALLINT", "UTINYINT",
         "UHUGEINT", "DOUBLE", "FLOAT", "REAL", "DECIMAL", "NUMERIC")
    ):  # fmt: skip
        return "type-number"
    if kind.startswith(("DATE", "TIME", "TIMESTAMP", "INTERVAL")):
        return "type-date"
    if kind.startswith("BOOL"):
        return "type-bool"
    return "type-other"


def column_type_text(column: ColumnInfo) -> str:
    """The type on the right, short: «VARCHAR», «DECIMAL(10,2)», «GEOMETRY»."""
    text = column.data_type.strip()
    return text if len(text) <= 18 else text.split("(", 1)[0]


def _access_text(access: AccessMode, in_memory: bool) -> str:
    if in_memory:
        return tr("in memory")
    return tr("read only") if access is AccessMode.READ_ONLY else tr("read and write")


class _NavDelegate(QStyledItemDelegate):
    """Tree row with its secondary text (`META`) in grey on the right; the name is trimmed first."""

    def __init__(self, colors: Colors, parent: QObject) -> None:
        super().__init__(parent)
        self.colors = colors
        self.small = ui_font(METRICS.font_small)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        tree = option.widget  # type: ignore[attr-defined]
        target = getattr(tree, "drop_item", None)
        item = tree.itemFromIndex(index) if tree is not None else None
        splash = getattr(tree, "splash_item", None)
        lake = item is not None and (item is target or item is splash)  # drop target
        box = QRectF(option.rect).adjusted(1, 1, -1, -1)  # type: ignore[attr-defined]
        fresh = tree.fresh(item) if item is not None and hasattr(tree, "fresh") else 0.0
        if fresh > 0:  # a new table (#147): teal with a bar on the left, which fades
            painter.save()
            soft = QColor(self.colors.accent_soft)
            soft.setAlphaF(fresh)
            painter.fillRect(option.rect, soft)  # type: ignore[attr-defined]
            bar = QColor(self.colors.accent)
            bar.setAlphaF(fresh)
            rect = option.rect  # type: ignore[attr-defined]
            painter.fillRect(QRect(0, rect.y(), 3, rect.height()), bar)
            painter.restore()
        if index.data(ACTIVE) and not lake:  # the active database (#168): light teal with its stripe
            painter.save()
            rect = option.rect  # type: ignore[attr-defined]
            painter.fillRect(
                QRect(0, rect.y(), rect.right() + 1, rect.height()), QColor(self.colors.accent_soft)
            )
            painter.fillRect(QRect(0, rect.y(), 3, rect.height()), QColor(self.colors.accent))
            painter.restore()
        if lake:  # «the lake» (brand): the database is painted light teal, with the duck on the right
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors.accent_soft))
            painter.drawRoundedRect(box, 5, 5)
            painter.restore()
        self._lake = lake  # in the lake, the duck takes the place of the right-hand text
        self._fresh = fresh > 0
        self._paint(painter, option, index)
        self._lake = False
        self._fresh = False
        if lake and item is not None:
            self._paint_lake(painter, option, item, box, tree)

    def _paint_lake(
        self, painter: QPainter, option: QStyleOptionViewItem, item: Any, box: QRectF, tree: Any
    ) -> None:
        """The lake (#147, mockup `explorador-lago`): teal border, «Drop here · schema», the duck with ripples
        that expand in a loop and, on drop, a ring that crosses the row and a small hop."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(self.colors.accent)
        pen = QPen(accent)
        pen.setWidthF(1.5)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 5, 5)
        target = item.data(0, TARGET)
        if target:
            name_width = QFontMetrics(item.font(0)).horizontalAdvance(item.text(0))
            rect = option.rect  # type: ignore[attr-defined]
            left = rect.x() + 26 + name_width + 10
            painter.setFont(self.small)
            painter.setPen(accent)
            painter.drawText(
                QRect(left, rect.y(), max(0, int(box.right()) - 40 - left), rect.height()),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                QFontMetrics(self.small).elidedText(
                    tr("Drop here · {}").format(target[1]),
                    Qt.TextElideMode.ElideRight,
                    max(0, int(box.right()) - 40 - left),
                ),
            )
        side = 16
        splash = getattr(tree, "splash", 0.0) if item is getattr(tree, "splash_item", None) else 0.0
        x = int(box.right()) - side - 6
        hop = round(4 * math.sin(math.pi * splash)) if splash else 0
        y = int(box.center().y()) - side // 2 - 1 - hop
        phase = getattr(tree, "phase", 0.0)
        ripple = QColor(accent)
        for k in range(2):  # the ripples under the duck, expanding and fading in a loop
            t = (phase + k / 2) % 1.0
            ripple.setAlphaF(max(0.0, 0.65 * (1 - t)))
            wave = QPen(ripple)
            wave.setWidthF(1.2)
            painter.setPen(wave)
            grow = 3 + 9 * t
            painter.drawArc(QRectF(x - grow, y + hop + side - 3, side + 2 * grow, 6), 200 * 16, 140 * 16)
        if splash:  # the big ring that leaves the duck and crosses the row
            ring = QColor(accent)
            ring.setAlphaF(max(0.0, 0.7 * (1 - splash)))
            wave = QPen(ring)
            wave.setWidthF(1.5)
            painter.setPen(wave)
            radius = 8 + splash * box.width()
            center = box.right() - side / 2 - 6
            painter.setClipRect(box)
            painter.drawEllipse(
                QRectF(center - radius, box.center().y() - radius * 0.35, 2 * radius, radius * 0.7)
            )
            painter.setClipping(False)
        painter.drawPixmap(x, y, QIcon(LOGO).pixmap(side, side))
        painter.restore()

    def _paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        meta = index.data(META) or (tr("new") if getattr(self, "_fresh", False) else None)
        if not meta:
            super().paint(painter, option, index)
            return
        rect = option.rect  # type: ignore[attr-defined]
        width = QFontMetrics(self.small).horizontalAdvance(meta) + (20 if index.data(ACTIVE) else 10)
        full = QStyleOptionViewItem(option)
        self.initStyleOption(full, index)
        full.text = ""
        full.icon = QIcon()
        style = full.widget.style() if full.widget is not None else None
        if style is not None:  # the background (hover, selected) across the whole row
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, full, painter, full.widget)
        narrow = QStyleOptionViewItem(option)
        narrow.rect = QRect(rect.x(), rect.y(), max(0, rect.width() - width), rect.height())
        super().paint(painter, narrow, index)
        if getattr(self, "_lake", False):
            return
        if index.data(ACTIVE):  # «active»: a teal pill (mockup `bases`)
            self._paint_pill(painter, QRect(rect.right() - width, rect.y(), width - 4, rect.height()), meta)
            return
        painter.save()
        painter.setFont(self.small)
        tone = (
            self.colors.accent
            if index.data(ACCENT_META) or getattr(self, "_fresh", False)
            else self.colors.faint
        )
        painter.setPen(QColor(tone))
        painter.drawText(
            QRect(rect.right() - width, rect.y(), width - 4, rect.height()),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
            meta,
        )
        painter.restore()

    def _paint_pill(self, painter: QPainter, area: QRect, text: str) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bold = QFont(self.small)
        bold.setBold(True)
        painter.setFont(bold)
        width = QFontMetrics(bold).horizontalAdvance(text) + 12
        pill = QRectF(area.right() - width, area.center().y() - 8, width, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.colors.accent_fill))  # `on_accent` reads on it (≥ 4.5:1), also in dark
        painter.drawRoundedRect(pill, 8, 8)
        painter.setPen(QColor(self.colors.on_accent))
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        hint = super().sizeHint(option, index)
        return QSize(hint.width(), max(hint.height(), 28))


class NavTree(QTreeWidget):
    """The sidebar tree, with dragging in both directions (E5, workspace-pro-spec §9): QGIS layers dropped
    on a database (highlighted with a border) and tables dragged towards QGIS."""

    #: (layer ids, (database, schema) or None = the current database)
    layers_dropped = pyqtSignal(list, object)
    #: Dropped files (qgis-import-spec §10): paths and the database where they were dropped.
    files_dropped = pyqtSignal(list, object)
    #: Footer text while dragging («Drop to send 3 layers to «db»»); "" on leave.
    drop_hint = pyqtSignal(str)
    #: Something droppable enters (True) or leaves or is dropped (False): the «Drop on a database…» hint.
    drag_active = pyqtSignal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.drop_item: QTreeWidgetItem | None = None
        self.current_target: Callable[[], tuple[str, str] | None] = lambda: None
        #: The lake (#147): the ripple phase (0–1, looping) and the splash on drop.
        self.phase = 0.0
        self.splash = 0.0
        self.splash_item: QTreeWidgetItem | None = None
        #: (database, schema, name) → when its new-table highlight started.
        self.new_since: dict[tuple[str, str, str], float] = {}
        self._wave = QVariantAnimation(self)
        self._wave.setStartValue(0.0)
        self._wave.setEndValue(1.0)
        self._wave.setDuration(WAVE_MS)
        self._wave.setLoopCount(-1)
        self._wave.valueChanged.connect(self._waved)
        self._splash = QVariantAnimation(self)
        self._splash.setStartValue(0.0)
        self._splash.setEndValue(1.0)
        self._splash.setDuration(SPLASH_MS)
        self._splash.valueChanged.connect(self._splashed)
        self._splash.finished.connect(self._splash_done)
        self._fade = QTimer(self)
        self._fade.setInterval(50)
        self._fade.timeout.connect(self._faded)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    # -- the lake and what is new (#147) ------------------------------------------------------------------

    def _waved(self, value: Any) -> None:
        self.phase = float(value)
        self.viewport().update()

    def _splashed(self, value: Any) -> None:
        self.splash = float(value)
        self.viewport().update()

    def _splash_done(self) -> None:
        self.splash = 0.0
        self.splash_item = None
        self.viewport().update()

    def start_splash(self, item: QTreeWidgetItem | None) -> None:
        """On drop: the ring and the duck's hop; without animations, nothing moves."""
        if item is None or reduced_motion(self):
            return
        self.splash_item = item
        self._splash.stop()
        self._splash.start()

    def fresh(self, item: QTreeWidgetItem) -> float:
        """How much a new table is highlighted (1 → 0 in `NEW_SECONDS`); with fewer animations, fixed and then
        nothing."""
        data = item.data(0, ROLE)
        if not self.new_since or not data or data[0] != PLACE:
            return 0.0
        place = data[1]
        since = self.new_since.get((place.database, place.schema, place.name))
        if since is None:
            return 0.0
        elapsed = time.monotonic() - since
        if elapsed >= NEW_SECONDS:
            return 0.0
        return 1.0 if reduced_motion(self) else 1.0 - elapsed / NEW_SECONDS

    def start_fade(self) -> None:
        if not self._fade.isActive():
            self._fade.start()

    def _faded(self) -> None:
        now = time.monotonic()
        self.new_since = {k: v for k, v in self.new_since.items() if now - v < NEW_SECONDS}
        if not self.new_since:
            self._fade.stop()
        self.viewport().update()

    # -- to QGIS --------------------------------------------------------------------------------------

    def mimeTypes(self) -> list[str]:  # noqa: N802 - Qt API
        return [PLACES_MIME, "text/plain"]

    def mimeData(self, items: Any) -> QMimeData:  # noqa: N802 - Qt API
        places = []
        for item in items:
            data = item.data(0, ROLE)
            if data and data[0] == PLACE and not data[1].is_query:
                places.append(data[1])
        return places_mime(places)

    #: The chosen columns as text for the editor (the sidebar sets them, quoted if needed).
    column_text: Callable[[list[QTreeWidgetItem]], str] = staticmethod(  # type: ignore[assignment]
        lambda _items: ""
    )

    def startDrag(self, actions: Any) -> None:  # noqa: N802 - Qt API
        """Dragging tables to the map: GeoDuck's duck is dragged (with how many it carries) towards QGIS.
        Dragging columns (#147): their name, as text, is written where it is dropped in the editor."""
        items = self.selectedItems()
        columns = [i for i in items if (d := i.data(0, ROLE)) and d[0] == COLUMN]
        if columns:
            data = QMimeData()
            data.setText(self.column_text(columns))
            drag = QDrag(self)
            drag.setMimeData(data)
            drag.exec(Qt.DropAction.CopyAction)
            return
        count = sum(1 for i in items if (d := i.data(0, ROLE)) and d[0] == PLACE and not d[1].is_query)
        if not count:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        drag.setPixmap(drag_pixmap(count))
        drag.setHotSpot(QPoint(14, 34))
        drag.exec(Qt.DropAction.CopyAction)

    # -- from QGIS ------------------------------------------------------------------------------------

    def target_item(self, pos: QPoint) -> QTreeWidgetItem | None:
        """The writable database (or schema) under `pos`; a table counts as its database."""
        item = self.itemAt(pos)
        while item is not None:
            if item.data(0, TARGET):
                return item
            item = item.parent()
        return None

    def _target(self, pos: QPoint) -> tuple[QTreeWidgetItem | None, tuple[str, str] | None]:
        item = self.target_item(pos)
        if item is not None:
            return item, tuple(item.data(0, TARGET))
        return None, self.current_target()

    def _set_drop(self, item: QTreeWidgetItem | None) -> None:
        if item is not self.drop_item:
            self.drop_item = item
            if item is not None and not reduced_motion(self):
                if self._wave.state() != QVariantAnimation.State.Running:
                    self._wave.start()
            else:
                self._wave.stop()
                self.phase = 0.0
            self.viewport().update()

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if accepts(event.mimeData()) and self.isEnabled():
            event.acceptProposedAction()
            self.drag_active.emit(True)
            self.dragMoveEvent(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if not accepts(event.mimeData()):
            event.ignore()
            return
        item, target = self._target(_pos(event))
        self._set_drop(item)
        where = target[0] if target else tr("the current database")
        self.drop_hint.emit(drop_hint(event.mimeData(), where))
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragLeaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        self._set_drop(None)
        self.drop_hint.emit("")
        self.drag_active.emit(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        ids = layer_ids(event.mimeData())
        files = file_paths(event.mimeData())
        item, target = self._target(_pos(event))
        self._set_drop(None)
        self.drop_hint.emit("")
        self.drag_active.emit(False)
        if ids or files:
            self.start_splash(item)
        if not ids and not files:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if files:
            self.files_dropped.emit(files, target)
        else:
            self.layers_dropped.emit(ids, target)


def _pos(event: Any) -> QPoint:
    """Position of a drag event in Qt5 (`pos`) and Qt6 (`position`)."""
    return event.position().toPoint() if hasattr(event, "position") else event.pos()


class Sidebar(QFrame):
    """The sidebar. `render(catalog)` rebuilds it from the catalog; `places` gives recents and favorites."""

    open_requested = pyqtSignal(object)  # Place
    #: The «Load into QGIS ▸» menu for some tables (the workspace sets it: Copy / Connected / More options…).
    make_load_menu: Callable[[QWidget, list[Place]], QMenu] | None = None
    favorite_requested = pyqtSignal(object)  # Place
    detach_requested = pyqtSignal(str)
    refresh_requested = pyqtSignal()
    close_session_requested = pyqtSignal()
    open_database_requested = pyqtSignal()
    create_database_requested = pyqtSignal()
    #: «Use as active database» (#168): the database name.
    activate_requested = pyqtSignal(str)
    send_layers_requested = pyqtSignal()
    #: «Import files…» (qgis-import-spec §10): (database, schema) where, or None = the current database.
    import_files_requested = pyqtSignal(object)
    diagnostics_requested = pyqtSignal()
    about_requested = pyqtSignal()
    start_requested = pyqtSignal()
    #: The docked panel's 📌 (#147): pin beside (True) or float on top (False).
    pin_toggled = pyqtSignal(bool)
    #: The columns of (database, schema, object) are needed: the workspace requests them (#147).
    columns_wanted = pyqtSignal(tuple)
    #: Double click on columns (#147): their names, already quoted if needed, for the editor.
    columns_requested = pyqtSignal(str)
    #: «Create spatial index…» or «Drop spatial index» (#154): (database, schema, table), column.
    spatial_index_requested = pyqtSignal(tuple, str)
    #: «Delete table…» or «Delete view…»: the place of the table or view.
    drop_requested = pyqtSignal(object)
    #: «+ › Open recent ▸»: the chosen `RecentDatabase`; and «Clear the list».
    open_recent_requested = pyqtSignal(object)
    clear_recents_requested = pyqtSignal()

    def __init__(self, colors: Colors, places: Places) -> None:
        super().__init__()
        self.colors = colors
        self.places = places
        self.catalog: CatalogSnapshot | None = None
        #: After an engine crash: the databases «Restart GeoDuck» will open again (hint without a session).
        self.restart_names: list[str] = []
        #: The recent file databases that exist (the workspace gives it).
        self.recent_databases: Callable[[], list[RecentDatabase]] = list
        #: Why a database cannot be closed (#168), or None; the workspace sets it (`close_reason`).
        self.close_reason: Callable[[str], str | None] | None = None
        #: Whether the spatial extension is loaded (#154: no spatial index without it); from the workspace.
        self.spatial_ready: Callable[[], bool] | None = None
        #: A right-click waiting for its table's columns to build the menu (#154).
        self._menu_waiting: tuple[tuple[str, str, str], QPoint] | None = None
        #: Known columns per object (from the catalog shown) and the objects open in the tree.
        self.columns: dict[tuple[str, str, str], tuple[ColumnInfo, ...]] = {}
        self._tables_open: set[tuple[str, str, str]] = set()
        self._asked: set[tuple[str, str, str]] = set()
        #: Words that force quoting a name (the workspace sets them when DuckDB gives them).
        self.reserved: frozenset[str] | None = None
        #: New tables not yet in the tree (highlighted when they appear).
        self._pending_new: set[tuple[str, str, str]] = set()
        self._collapsed: set[tuple[str, ...]] = set()
        self._opened: set[tuple[str, ...]] = set()
        self._quiet = False
        self.setProperty("pro", "side")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(METRICS.sidebar)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        #: The session on top («GeoDuck», «Active», «⋯»); in the panel, its header has it.
        self.session_head = self._build_header()
        box.addWidget(self.session_head)
        self.dock_head = self._build_dock_head()
        box.addWidget(self.dock_head)
        box.addLayout(self._build_filter())
        self.tree = self._build_tree()
        trees = QVBoxLayout()
        trees.setContentsMargins(8, 2, 8, 4)
        trees.setSpacing(6)
        box.addLayout(trees, 1)  # before its widgets: without a parent, a visible one would be a loose window
        # the hint while dragging (#147): where to drop
        self.drop_guide = label(tr("Drop on a database to bring it to GeoDuck"), "drop-guide")
        self.drop_guide.setWordWrap(True)
        self.drop_guide.hide()
        trees.addWidget(self.drop_guide)
        trees.addWidget(self.tree)
        box.addWidget(self._build_footer())
        self.render(None)

    # -- parts ----------------------------------------------------------------------------------------

    def _build_header(self) -> QWidget:
        head = QFrame()
        head.setProperty("pro", "rule-bottom")
        head.setFixedHeight(METRICS.bar)
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 0, 8, 0)
        row.setSpacing(9)
        # the logo shows the session state, and a click opens its menu (brand, 2026-11-07)
        self.dot = StatusDot(self.colors, logo=True)
        self.dot.clicked.connect(lambda: self._popup(self.session_menu, self.dot))
        row.addWidget(self.dot)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = label("GeoDuck")
        self.title.setFont(ui_font(bold=True))
        self.status = ElidedLabel(tr("Stopped"), "muted")
        self.status.setFont(ui_font(METRICS.font_small))
        titles.addWidget(self.title)
        titles.addWidget(self.status)
        row.addLayout(titles, 1)
        self.session_button = icon_button("more", tr("Session"), self.colors)
        # The session menu: only what applies: without a session, «Start GeoDuck»;
        # with a session, «Close session»; never a greyed-out «Start».
        self.session_menu = QMenu(self)
        self.start_action = self.session_menu.addAction(tr("Start GeoDuck"))
        self.start_action.triggered.connect(self.start_requested.emit)
        # «⋯» is for the session; opening and creating databases, only in «+» (add)
        self.refresh_action = self.session_menu.addAction(tr("Refresh databases"))
        self.refresh_action.triggered.connect(self.refresh_requested.emit)
        self.session_menu.addSeparator()
        self.close_action = self.session_menu.addAction(tr("Close session"))
        self.close_action.triggered.connect(self.close_session_requested.emit)
        self.session_button.clicked.connect(lambda: self._popup(self.session_menu, self.session_button))
        row.addWidget(self.session_button)
        return head

    def _build_dock_head(self) -> QWidget:
        """In the docked panel (#147, mockup `explorador-lago`): «Explorer» and the 📌 to pin it beside or let
        it float on top."""
        head = QFrame()
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 10, 8, 0)
        row.setSpacing(6)
        title = label(tr("Explorer"))
        title.setFont(ui_font(bold=True))
        row.addWidget(title, 1)
        self.pin_button = icon_button("pin", "", self.colors, size=14)
        self.pin_button.setIcon(icons.toggle("pin", self.colors.muted, self.colors.accent, 14))
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self._pin_changed)
        self._pin_changed(False, emit=False)
        row.addWidget(self.pin_button)
        head.hide()
        return head

    def _pin_changed(self, pinned: bool, *, emit: bool = True) -> None:
        tip = (
            tr("Pinned: stays beside the editor. Click to let it float")
            if pinned
            else tr("Floating: closes with a click outside or Esc. Click to pin it beside the editor")
        )
        self.pin_button.setToolTip(tip)
        self.pin_button.setAccessibleName(tr("Pin the explorer"))
        if emit:
            self.pin_toggled.emit(pinned)

    def set_docked(self, docked: bool, *, pinned: bool) -> None:
        """Docked panel: the «Explorer 📌» header; in the window, the session's."""
        self.session_head.setVisible(not docked)
        self.dock_head.setVisible(docked)
        self.pin_button.blockSignals(True)
        self.pin_button.setChecked(pinned)
        self.pin_button.blockSignals(False)
        self._pin_changed(pinned, emit=False)

    def show_drop_guide(self, on: bool) -> None:
        self.drop_guide.setVisible(on and self.catalog is not None)

    def _build_filter(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(12, 10, 8, 6)
        row.setSpacing(4)
        self.search = SearchField(
            tr("Search tables and columns…"), self.colors, accessible_name=tr("Search tables and columns")
        )
        self.search.edit.textChanged.connect(self._apply_filter)
        self.search.edit.returnPressed.connect(self._open_first_match)
        row.addWidget(self.search, 1)
        self.add_button = icon_button(
            "plus", tr("Open or create a database, or send QGIS layers"), self.colors
        )
        self.add_menu = QMenu(self)
        self.open_db_action = self.add_menu.addAction(tr("Open database…"))
        self.open_db_action.triggered.connect(self.open_database_requested.emit)
        self.create_db_action = self.add_menu.addAction(tr("Create database…"))
        self.create_db_action.triggered.connect(self.create_database_requested.emit)
        self.recent_menu = self.add_menu.addMenu(tr("Open recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.add_menu.aboutToShow.connect(
            lambda: self.recent_menu.menuAction().setEnabled(bool(self.recent_databases()))
        )
        self.add_menu.addSeparator()
        self.import_action = self.add_menu.addAction(tr("Import files…"))
        self.import_action.triggered.connect(lambda: self.import_files_requested.emit(None))
        self.send_action = self.add_menu.addAction(tr("Add QGIS layers to GeoDuck…"))
        self.send_action.triggered.connect(self.send_layers_requested.emit)
        self.add_button.clicked.connect(lambda: self._popup(self.add_menu, self.add_button))
        row.addWidget(self.add_button)
        return row

    def _fill_recent_menu(self) -> None:
        """«Open recent ▸»: the recent file databases that exist, with their folder, and «Clear the list»."""
        menu = self.recent_menu
        menu.clear()
        for recent in self.recent_databases():
            action = menu.addAction(
                icons.icon("database", self.colors.muted, 14),
                f"{recent.alias}\t{os.path.dirname(recent.path)}",
                lambda r=recent: self.open_recent_requested.emit(r),
            )
            action.setToolTip(recent.path)
        menu.addSeparator()
        menu.addAction(tr("Clear the list"), self.clear_recents_requested.emit)

    def _build_tree(self) -> NavTree:
        tree = NavTree()
        tree.current_target = self.current_target
        tree.setProperty("pro", "nav")
        tree.setColumnCount(1)
        tree.setHeaderHidden(True)
        self.delegate = _NavDelegate(self.colors, tree)  # the view does not keep it: stored here
        tree.setItemDelegate(self.delegate)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tree.setIndentation(14)
        tree.setUniformRowHeights(True)
        tree.setExpandsOnDoubleClick(False)
        # several tables at once (Ctrl or Shift) to load them together into QGIS
        tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tree.setAccessibleName(tr("Databases and favorites"))
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(self._context_menu)
        tree.itemActivated.connect(self._activated)
        tree.itemExpanded.connect(lambda item: self._remember_expanded(item, True))
        tree.itemCollapsed.connect(lambda item: self._remember_expanded(item, False))
        tree.drag_active.connect(self.show_drop_guide)
        tree.column_text = self.column_text
        return tree

    def _build_footer(self) -> QWidget:
        foot = QFrame()
        foot.setProperty("pro", "rule-top")
        row = QHBoxLayout(foot)
        row.setContentsMargins(8, 6, 14, 6)
        row.setSpacing(0)
        self.diagnostics_button = self._link(
            tr("Diagnostics"), tr("Checks that GeoDuck has everything it needs")
        )
        self.diagnostics_button.clicked.connect(self.diagnostics_requested.emit)
        self.about_button = self._link(tr("About"), tr("Version, license and components"))
        self.about_button.clicked.connect(self.about_requested.emit)
        row.addWidget(self.diagnostics_button)
        row.addWidget(self.about_button)
        row.addStretch(1)
        row.addWidget(label(f"v{__version__}", "faint"))
        return foot

    def _link(self, text: str, tooltip: str) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("pro", "ghost")
        button.setToolTip(tooltip)
        button.setAccessibleName(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @staticmethod
    def _popup(menu: QMenu, under: QWidget) -> None:
        menu.popup(under.mapToGlobal(QPoint(0, under.height())))

    # -- state ----------------------------------------------------------------------------------------

    def set_session(self, dot: str, engine: str, text: str, *, ready: bool) -> None:
        """State dot, engine («GeoDuck») and state («Active»)."""
        self.dot.set_state(dot)
        self.title.setText(engine)
        self.status.setText(text)
        self.refresh_action.setEnabled(ready)
        self.refresh_action.setVisible(dot != "off")
        self.close_action.setVisible(dot != "off")
        self.start_action.setVisible(dot == "off")
        for action in (self.open_db_action, self.create_db_action):
            action.setEnabled(ready or dot == "off")
        self.send_action.setEnabled(ready)
        # Without DuckDB, everything grey except start, open or create a database, Diagnostics and About
        started = dot != "off"
        for widget in (self.search, self.tree):
            widget.setEnabled(started)

    def current_target(self) -> tuple[str, str] | None:
        """The target of new things without a hand-picked database (#168: a single truth): the active
        database, in `main` or its only schema, if writable. Dropping on a database still picks that one."""
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item is not None and item.data(0, ACTIVE):
                target = item.data(0, TARGET)
                return tuple(target) if target else None
        return None

    def render(self, catalog: CatalogSnapshot | None) -> None:
        """Rebuilds the tree (favorites and databases; no «Recent», 2026-11-06), with what is collapsed and
        the filter. A new catalog may bring changed columns (ALTER, CREATE OR REPLACE, #147): those of the
        open objects are requested again."""
        if catalog is not self.catalog:
            self.columns = {}
            self._asked = set()
        self.catalog = catalog
        tree = self.tree
        tree.setUpdatesEnabled(False)
        tree.clear()
        self._add_places("★ " + tr("Favorites"), "favorites", self.places.favorites)
        self._section(tr("Databases"), "databases")
        if catalog is None:
            text = tr("Start GeoDuck to see your databases")
            if self.restart_names:  # after a crash: what «Restart GeoDuck» will open again
                text = tr("Restarting opens again: {0}").format(", ".join(self.restart_names))
            hint = QTreeWidgetItem([text])
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setForeground(0, QColor(self.colors.faint))
            tree.addTopLevelItem(hint)
        else:
            for db in catalog.databases:
                writable = db.in_memory or db.access is not AccessMode.READ_ONLY
                self._add_database(catalog, db.name, _access_text(db.access, db.in_memory), writable)
                if catalog_key(db.name) == catalog_key(catalog.default):
                    self._mark_active(tree.topLevelItem(tree.topLevelItemCount() - 1), db.name)
            if catalog.temporaries:
                temp = self._node(None, tr("Temporary"), (GROUP, "temp"), GROUP, bold=True)
                for obj in sorted(catalog.temporaries, key=lambda o: o.name.casefold()):
                    self._add_object(temp, place_of(obj.database, obj.schema, obj.name, obj.kind))
        if self.search.edit.text().strip():  # no search: the new tree is already right
            self._apply_filter(self.search.edit.text())
        tree.setUpdatesEnabled(True)
        if self._pending_new:
            self._show_new()

    def _section(self, text: str, key: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text.upper()])
        item.setData(0, ROLE, (SECTION, key))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = ui_font(METRICS.font_tiny, bold=True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.4)
        item.setFont(0, font)
        item.setForeground(0, QColor(self.colors.muted))
        self.tree.addTopLevelItem(item)
        return item

    def _add_places(self, title: str, key: str, places: list[Place]) -> None:
        if not places:
            return
        self._section(title, key)
        for place in places:
            reason = missing_reason(place, self.catalog)
            item = QTreeWidgetItem([place.name])
            item.setData(0, META, place.location)
            item.setData(0, ROLE, (PLACE, place))
            item.setIcon(
                0, icons.icon(icon_name(place), self.colors.faint if reason else self.colors.muted, 14)
            )
            if reason:
                item.setForeground(0, QColor(self.colors.null))
                item.setToolTip(0, f"{place.name}: {reason}")
            else:
                item.setToolTip(0, f"{place.location} · {place.name}" if not place.is_query else place.path)
            self.tree.addTopLevelItem(item)

    def _node(
        self,
        parent: QTreeWidgetItem | None,
        text: str,
        key: tuple[str, ...],
        kind: str,
        *,
        bold: bool = False,
    ) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text])
        item.setData(0, ROLE, (kind, key))
        if bold:
            item.setFont(0, ui_font(bold=True))
        if parent is None:
            self.tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        self._quiet = True
        item.setExpanded(self._is_open(key))
        self._quiet = False
        return item

    def _mark_active(self, item: QTreeWidgetItem, name: str) -> None:
        """The active database (#168): a single one in the session; the editor shows the same one."""
        access = item.data(0, META)
        item.setData(0, ACTIVE, True)
        item.setData(0, META, tr("active"))
        item.setForeground(0, QColor(self.colors.accent))
        item.setIcon(0, icons.icon("database", self.colors.accent, 14))
        item.setToolTip(0, f"{name} · {access}\n" + tr("Active database: «Run» and everything new go here"))

    def _add_database(self, catalog: CatalogSnapshot, name: str, access: str, writable: bool = True) -> None:
        db = self._node(None, name, (DATABASE, catalog_key(name)), DATABASE, bold=True)
        db.setIcon(0, icons.icon("database", self.colors.muted, 14))
        db.setData(0, META, access)
        db.setToolTip(0, f"{name} · {access}")
        schemas = catalog.schemas_of(name)
        if writable and schemas:  # layers dropped on the database: to `main` or to its only schema
            db.setData(0, TARGET, (name, "main" if "main" in schemas else schemas[0]))
        for schema in schemas:
            parent = db
            if len(schemas) > 1 or schema != "main":
                parent = self._node(db, schema, (SCHEMA, catalog_key(name), schema), SCHEMA)
                if writable:
                    parent.setData(0, TARGET, (name, schema))
            objects = sorted(catalog.objects_in(name, schema), key=lambda o: o.name.casefold())
            tables = [
                place_of(o.database, o.schema, o.name, o.kind) for o in objects if o.kind is ObjectKind.TABLE
            ]
            views = [
                place_of(o.database, o.schema, o.name, o.kind) for o in objects if o.kind is ObjectKind.VIEW
            ]
            self._add_objects(parent, tables)
            if views:
                group = self._node(
                    parent,
                    tr("Views") + f" ({len(views)})",
                    (GROUP, "views", catalog_key(name), schema),
                    GROUP,
                )
                self._add_objects(group, views)

    def _add_objects(self, parent: QTreeWidgetItem, places: list[Place]) -> None:
        """The objects of `parent`: now, if expanded; if not, when expanded."""
        if not places:
            return
        if parent.isExpanded():
            for place in places:
                self._add_object(parent, place)
            return
        pending = list(parent.data(0, PENDING) or []) + places
        parent.setData(0, PENDING, pending)
        parent.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)

    def _fill_pending(self, item: QTreeWidgetItem) -> None:
        """Adds the objects that were waiting for `item` to expand (before its subgroups)."""
        pending = item.data(0, PENDING)
        if not pending:
            return
        item.setData(0, PENDING, None)
        groups = item.takeChildren()  # the «Views» group goes after the tables
        for place in pending:
            self._add_object(item, place)
        item.addChildren(groups)
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)

    def _fill_all_pending(self) -> None:
        """The whole tree created: to search, reveal or mark what is new."""

        def visit(item: QTreeWidgetItem) -> None:
            self._fill_pending(item)
            for index in range(item.childCount()):
                visit(item.child(index))

        for index in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(index))

    def _add_object(self, parent: QTreeWidgetItem, place: Place) -> None:
        item = QTreeWidgetItem([place.name])
        item.setData(0, ROLE, (PLACE, place))
        item.setIcon(0, icons.icon(icon_name(place), self.colors.muted, 14))
        item.setToolTip(0, f"{place.location} · {place.name}")
        if self._indexed(place):  # #154: a subtle mark
            item.setData(0, META, tr("index"))
            item.setData(0, ACCENT_META, True)
            item.setToolTip(0, f"{place.location} · {place.name}\n" + tr("It has a spatial index"))
        parent.addChild(item)
        # its columns, on expand (#147): from DuckDB's catalog, without reading data
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        source = (place.database, place.schema, place.name)
        if source in self._tables_open:
            self._fill_columns(item, source)
            self._quiet = True
            item.setExpanded(True)
            self._quiet = False

    # -- columns (#147) -----------------------------------------------------------------------------------

    def _fill_columns(self, item: QTreeWidgetItem, source: tuple[str, str, str]) -> None:
        """The columns under their table, or «Loading…» while DuckDB reads them."""
        item.takeChildren()
        known = self.columns.get(source)
        if known is None:
            wait = QTreeWidgetItem([tr("Loading…")])
            wait.setData(0, ROLE, (LOADING, source))
            wait.setFlags(Qt.ItemFlag.NoItemFlags)
            wait.setForeground(0, QColor(self.colors.faint))
            item.addChild(wait)
            self._want(source)
            return
        for column in known:
            child = QTreeWidgetItem([column.name])
            child.setData(0, ROLE, (COLUMN, (source, column)))
            child.setData(0, META, column_type_text(column))
            child.setData(0, ACCENT_META, column.is_geometry)
            tone = self.colors.accent if column.is_geometry else self.colors.faint
            child.setIcon(0, icons.icon(column_icon(column), tone, 13))
            child.setToolTip(
                0,
                f"{column.name} · {column.data_type}"
                + (" · " + tr("primary key") if column.primary_key else "")
                + "\n"
                + tr("Double-click or drag it to the editor"),
            )
            child.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
            )
            item.addChild(child)

    def _want(self, source: tuple[str, str, str]) -> None:
        if source not in self._asked:
            self._asked.add(source)
            self.columns_wanted.emit(source)

    def set_columns(self, source: tuple[str, str, str], columns: tuple[ColumnInfo, ...] | None) -> None:
        """The columns of `source` arrived (or `None`: they could not be read)."""
        if columns is None:
            self.columns.pop(source, None)
        else:
            self.columns[source] = columns
        for item in self._items_of(source):
            if item.isExpanded() or source in self._tables_open:
                if columns is None:
                    item.takeChildren()
                else:
                    self._fill_columns(item, source)
        if self.search.edit.text().strip():
            self._apply_filter(self.search.edit.text())
        waiting, self._menu_waiting = self._menu_waiting, None
        if waiting is not None and waiting[0] == source:
            self._context_menu(waiting[1], columns_known=True)

    def _items_of(self, source: tuple[str, str, str]) -> list[QTreeWidgetItem]:
        found: list[QTreeWidgetItem] = []

        def visit(item: QTreeWidgetItem) -> None:
            data = item.data(0, ROLE)
            if data and data[0] == PLACE and _source(data[1]) == source:
                found.append(item)
                return
            for index in range(item.childCount()):
                visit(item.child(index))

        for index in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(index))
        return found

    def column_text(self, items: list[QTreeWidgetItem]) -> str:
        """The column names for the editor: quoted if needed, separated by «, »."""
        names = []
        for item in items:
            data = item.data(0, ROLE)
            if data and data[0] == COLUMN:
                names.append(sql_name(data[1][1].name, self.reserved))
        return ", ".join(names)

    # -- what is new (#147) ----------------------------------------------------------------------------------

    def mark_new(self, sources: list[tuple[str, str, str]]) -> None:
        """Tables just brought into DuckDB: highlighted in teal with «new», which fades in 2 s, and the tree
        open down to them. If they are not in the tree yet, when the catalog arrives."""
        self._pending_new.update(s for s in sources if all(s))
        self._show_new()

    def _show_new(self) -> None:
        if self._pending_new:
            self._fill_all_pending()
        shown = set()
        last = None
        for source in self._pending_new:
            for item in self._items_of(source):
                parent = item.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
                self.tree.new_since[source] = time.monotonic()
                shown.add(source)
                last = item
        self._pending_new -= shown
        if last is not None:
            self.tree.scrollToItem(last)
            self.tree.start_fade()
            self.tree.viewport().update()

    def _is_open(self, key: tuple[str, ...]) -> bool:
        """Databases and schemas, open unless the user collapses them; view groups, the other way round."""
        if key[:2] == (GROUP, "views"):
            return key in self._opened
        return key not in self._collapsed

    def _remember_expanded(self, item: QTreeWidgetItem, expanded: bool) -> None:
        if expanded:
            self._fill_pending(item)
        data = item.data(0, ROLE)
        if data and data[0] == PLACE and not data[1].is_query and item.parent() is not None:
            source = _source(data[1])
            if expanded:
                if not self._quiet:
                    self._tables_open.add(source)
                if item.childCount() == 0 or item.child(0).data(0, ROLE)[0] == LOADING:
                    self._fill_columns(item, source)
            elif not self._quiet:
                self._tables_open.discard(source)
            return
        if self._quiet or not data or data[0] not in (DATABASE, SCHEMA, GROUP):
            return
        key = data[1]
        if key[:2] == (GROUP, "views"):
            (self._opened.add if expanded else self._opened.discard)(key)
        else:
            (self._collapsed.discard if expanded else self._collapsed.add)(key)

    # -- filter and opening ----------------------------------------------------------------------------

    def _apply_filter(self, text: str) -> None:
        """With text, only the tables and views in «Databases» that match (letters in order, no accents)."""
        query = fuzzy.fold(text.strip())
        if query:
            self._want_all_columns()
            self._fill_all_pending()
        self._quiet = True

        def matches(name: str) -> bool:
            return not query or fuzzy.score(query, fuzzy.fold(name)) is not None

        def visit(item: QTreeWidgetItem) -> bool:
            data = item.data(0, ROLE)
            if not data:
                return True
            if data[0] == PLACE:
                return show_place(item, data[1])
            if data[0] in (COLUMN, LOADING):
                return True
            any_child = False
            for index in range(item.childCount()):
                any_child = visit(item.child(index)) or any_child
            item.setHidden(bool(query) and not any_child)
            item.setExpanded(any_child if query else self._is_open(data[1]))
            return any_child

        def show_place(item: QTreeWidgetItem, place: Place) -> bool:
            """The table, if its name or one of its columns matches (search finds columns)."""
            source = _source(place)
            if query and item.parent() is not None and source in self.columns:
                hits = {c.name for c in self.columns[source] if matches(c.name)}
                if hits:
                    if item.childCount() == 0 or item.child(0).data(0, ROLE)[0] != COLUMN:
                        self._fill_columns(item, source)
                    for index in range(item.childCount()):
                        child = item.child(index)
                        child.setHidden(child.text(0) not in hits)
                    item.setHidden(False)
                    item.setExpanded(True)
                    return True
            for index in range(item.childCount()):
                item.child(index).setHidden(False)
            if not query and item.parent() is not None:
                item.setExpanded(source in self._tables_open)
            visible = matches(item.text(0))
            item.setHidden(not visible)
            if query and visible:
                item.setExpanded(False)
            return visible

        section = None
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            data = item.data(0, ROLE)
            if data and data[0] == SECTION:
                section = data[1]
                item.setHidden(bool(query) and section != "databases")
            elif section != "databases":
                item.setHidden(bool(query))
            else:
                visit(item)
        self._quiet = False

    def _want_all_columns(self) -> None:
        """When searching, the columns of tables and views not known yet (at most `SEARCH_COLUMNS_LIMIT`), so
        that search finds them too."""
        if self.catalog is None:
            return
        wanted = [
            (o.database, o.schema, o.name)
            for o in self.catalog.objects
            if (o.database, o.schema, o.name) not in self.columns
        ]
        for source in wanted[:SEARCH_COLUMNS_LIMIT]:
            self._want(source)

    def visible_places(self) -> list[Place]:
        """The visible places with the current filter, in order (for Enter and for the tests)."""
        found: list[Place] = []

        def visit(item: QTreeWidgetItem) -> None:
            if item.isHidden():
                return
            data = item.data(0, ROLE)
            if data and data[0] == PLACE:
                found.append(data[1])
            for index in range(item.childCount()):
                visit(item.child(index))

        for index in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(index))
        return found

    def reveal(self, database: str, schema: str, name: str) -> bool:
        """Ctrl+click on a table in the SQL (#146): the filter is cleared, its folders open and it stays
        selected and in view. Returns whether it was in the tree."""
        if self.search.edit.text():
            self.search.edit.clear()
        self._fill_all_pending()

        def visit(item: QTreeWidgetItem) -> QTreeWidgetItem | None:
            data = item.data(0, ROLE)
            if data and data[0] == PLACE:
                place = data[1]
                if (
                    not place.is_query
                    and catalog_key(place.database) == catalog_key(database)
                    and place.schema.casefold() == schema.casefold()
                    and place.name.casefold() == name.casefold()
                ):
                    return item
            for index in range(item.childCount()):
                found = visit(item.child(index))
                if found is not None:
                    return found
            return None

        for index in range(self.tree.topLevelItemCount()):
            found = visit(self.tree.topLevelItem(index))
            if found is not None:
                parent = found.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
                self.tree.setCurrentItem(found)
                self.tree.scrollToItem(found)
                return True
        return False

    def _open_first_match(self) -> None:
        if not self.search.edit.text().strip():
            return
        matches = self.visible_places()
        if matches:
            self.open_requested.emit(matches[0])

    def _activated(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, ROLE)
        if not data:
            return
        if data[0] == COLUMN:  # double click: its name (or those of the selected) at the cursor
            chosen = [i for i in self.tree.selectedItems() if (d := i.data(0, ROLE)) and d[0] == COLUMN]
            self.columns_requested.emit(self.column_text(chosen if item in chosen else [item]))
            return
        if data[0] == PLACE:
            self.open_requested.emit(data[1])
        elif data[0] in (DATABASE, SCHEMA, GROUP):
            item.setExpanded(not item.isExpanded())

    def selected_places(self) -> list[Place]:
        """The tables and views selected in the tree (queries are not loaded from here)."""
        places: list[Place] = []
        for item in self.tree.selectedItems():
            data = item.data(0, ROLE)
            if data and data[0] == PLACE and not data[1].is_query:
                places.append(data[1])
        return places

    def _indexed(self, place: Place) -> bool:
        return self.catalog is not None and any(
            catalog_key(i.database) == catalog_key(place.database)
            and catalog_key(i.schema) == catalog_key(place.schema)
            and catalog_key(i.table) == catalog_key(place.name)
            for i in self.catalog.spatial_indexes
        )

    def _spatial_index_actions(self, menu: QMenu, place: Place, pos: QPoint, columns_known: bool) -> bool:
        """«Create spatial index…» or «Drop spatial index» (#154; mockup `154`): tables with geometry, with
        the spatial extension loaded; greyed out, with the reason, if the database is read-only. False: the
        menu will open when the table's columns arrive (whether it has geometry must be known)."""
        source = (place.database, place.schema, place.name)
        if source not in self.columns and not columns_known:
            self._menu_waiting = (source, pos)
            self._asked.discard(source)
            self._want(source)
            return False
        columns = [c for c in self.columns.get(source, ()) if c.is_geometry]
        ready = self.spatial_ready() if self.spatial_ready is not None else False
        if not columns or not ready or self.catalog is None:
            return True
        db = self.catalog.get(place.database)
        read_only = db is not None and db.access is AccessMode.READ_ONLY
        menu.addSeparator()
        if len(columns) == 1:
            column = columns[0].name
            has = self.catalog.spatial_index(*source, column) is not None
            text = tr("Remove spatial index") if has else tr("Create spatial index…")
            target: QMenu = menu
            actions = [(target.addAction(text, lambda: self.spatial_index_requested.emit(source, column)))]
        else:
            target = menu.addMenu(tr("Spatial index"))
            actions = []
            for c in columns:
                has = self.catalog.spatial_index(*source, c.name) is not None
                text = (tr("Remove: {0}") if has else tr("Create: {0}…")).format(c.name)
                actions.append(
                    target.addAction(text, lambda n=c.name: self.spatial_index_requested.emit(source, n))
                )
        if read_only:
            reason = tr("The database «{0}» is open read-only.").format(place.database)
            for action in actions:
                action.setEnabled(False)
                action.setToolTip(reason)
            target.setToolTipsVisible(True)
            menu.setToolTipsVisible(True)
        return True

    def _drop_action(self, menu: QMenu, place: Place) -> None:
        """«Delete table…» / «Delete view…», at the end and in red; greyed out, with the reason, if the
        database is read-only."""
        menu.addSeparator()
        text = tr("Delete view…") if place.kind == VIEW else tr("Delete table…")
        action = menu.addAction(
            icons.icon("trash", self.colors.error, 14), text, lambda: self.drop_requested.emit(place)
        )
        action.setObjectName("dropAction")
        db = self.catalog.get(place.database) if self.catalog is not None else None
        if db is not None and db.access is AccessMode.READ_ONLY:
            action.setEnabled(False)
            action.setToolTip(tr("The database «{0}» is open read-only.").format(place.database))
            menu.setToolTipsVisible(True)

    def _place_menu(
        self, menu: QMenu, item: QTreeWidgetItem, place: Place, pos: QPoint, columns_known: bool
    ) -> bool:
        """The right-click of a table, view or query. False: waits for the table's columns."""
        menu.addAction(tr("Open"), lambda: self.open_requested.emit(place))
        chosen = self.selected_places() if item.isSelected() else []
        tables = chosen or ([place] if not place.is_query else [])
        if tables and self.make_load_menu is not None:
            load = self.make_load_menu(menu, tables)
            load.setTitle(
                tr("Load in QGIS") if len(tables) == 1 else tr("Load {} tables in QGIS").format(len(tables))
            )
            load.setIcon(icons.icon("layers", self.colors.muted, 14))
            menu.addMenu(load)
        if place.remembered:
            text = tr("Remove from favorites") if self.places.is_favorite(place) else tr("Add to favorites")
            menu.addAction(text, lambda: self.favorite_requested.emit(place))
        if place.kind == TABLE and not self._spatial_index_actions(menu, place, pos, columns_known):
            return False
        if place.kind in (TABLE, VIEW):
            self._drop_action(menu, place)
        return True

    def _context_menu(self, pos: QPoint, *, columns_known: bool = False) -> None:
        item = self.tree.itemAt(pos)
        data = item.data(0, ROLE) if item is not None else None
        target = item.data(0, TARGET) if item is not None else None
        if not data:
            return
        menu = QMenu(self)
        if data[0] == PLACE:
            if not self._place_menu(menu, item, data[1], pos, columns_known):
                menu.deleteLater()
                return
        elif data[0] in (DATABASE, SCHEMA) and self.catalog is not None:
            db = self.catalog.get(item.text(0)) if data[0] == DATABASE else None
            if db is not None and catalog_key(db.name) != catalog_key(self.catalog.default):
                # #168: a single active database; also from the editor's drop-down and Ctrl+K
                menu.addAction(tr("Use as active database"), lambda: self.activate_requested.emit(db.name))
            if target:  # a writable database or schema (qgis-import-spec §10)
                where = tuple(target)
                menu.addAction(tr("Import files here…"), lambda: self.import_files_requested.emit(where))
            if db is not None:
                menu.addSeparator()
                close = menu.addAction(tr("Close database"), lambda: self.detach_requested.emit(db.name))
                reason = self.close_reason(db.name) if self.close_reason is not None else None
                if reason:  # greyed out, with the reason (the active one, the last one, a database in use)
                    close.setEnabled(False)
                    close.setToolTip(tr("Cannot be closed. {0}").format(reason))
                    menu.setToolTipsVisible(True)
            if menu.isEmpty():
                return
        else:
            return
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.tree.viewport().mapToGlobal(pos))


def _source(place: Place) -> tuple[str, str, str]:
    return (place.database, place.schema, place.name)
