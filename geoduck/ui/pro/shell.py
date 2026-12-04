# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro own window and docked panel (workspace-pro-spec §3; GD-WSP-002; AT-WSP-002; ADR-0013).

A single `ProWorkspace`, two presentations: «Dock into QGIS» / «Window» moves it from one to the other
without recreating it (tabs, session and whatever is running stay the same). Closing or hiding never closes
the session. Only presentation preferences are remembered in `QgsSettings` under `geoduck/pro/`: the mode,
the window geometry, the panel area and whether the sidebar is open (Ctrl+B).
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Any

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QByteArray, QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QCloseEvent, QGuiApplication, QHideEvent, QIcon, QShowEvent
from qgis.PyQt.QtWidgets import QDockWidget, QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from geoduck.ui.i18n import tr
from geoduck.ui.pro import style
from geoduck.ui.pro.floating import MapButton
from geoduck.ui.pro.places import PREFIX, QUERY, Place, save_tabs
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import METRICS
from geoduck.ui.pro.widgets import ElidedLabel, StatusDot, button, icon_button, label
from geoduck.ui.pro.workspace import ProWorkspace

WINDOW_SIZE = (1280, 800)
ICON = str(Path(__file__).resolve().parents[2] / "resources" / "icon.svg")


class Mode(Enum):
    WINDOW = "window"  # default
    DOCK = "dock"


class _Slot(QWidget):
    """The content's place in a shell. `addWidget` changes the parent in a single step: the content is never
    left loose."""

    def __init__(self) -> None:
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)

    def put(self, content: QWidget) -> None:
        self.box.addWidget(content, 1)
        content.show()

    def take(self, content: QWidget) -> None:
        self.box.removeWidget(content)


class ProWindow(QMainWindow):
    """Own window, child of QGIS's (stays on top and minimizes with it). The X only hides it."""

    shown_changed = pyqtSignal(bool)
    minimized_changed = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setObjectName("GeoDuckProWindow")
        self.setWindowTitle(tr("GeoDuck"))
        self.setWindowIcon(QIcon(ICON))
        self.slot = _Slot()
        self.setCentralWidget(self.slot)
        self.resize(*WINDOW_SIZE)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        event.accept()  # no WA_DeleteOnClose: only hidden; the session goes on

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.minimized_changed.emit(self.isMinimized())

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not event.spontaneous():
            self.shown_changed.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(event)
        if not event.spontaneous():
            self.shown_changed.emit(False)


class DockHeader(QFrame):
    """Docked panel header (mockup `3-panel`): session, search (Ctrl+K), «Window» and hide. It is the panel's
    title bar: drag it to move the panel, like any QGIS panel."""

    def __init__(self, workspace: ProWorkspace) -> None:
        super().__init__()
        colors = style.apply(self)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        top = QFrame()
        top.setProperty("pro", "head")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        top.setFixedHeight(44)
        row = QHBoxLayout(top)
        row.setContentsMargins(12, 0, 6, 0)
        row.setSpacing(8)
        self.dot = StatusDot(colors, logo=True)  # the logo with the session state (brand, 2026-11-07)
        self.dot.clicked.connect(lambda: workspace.sidebar._popup(workspace.sidebar.session_menu, self.dot))
        row.addWidget(self.dot)
        name = label(tr("GeoDuck"))
        name.setFont(ui_font(bold=True))
        row.addWidget(name)
        self.status = ElidedLabel("", "muted")
        self.status.setFont(ui_font(METRICS.font_small))
        row.addWidget(self.status, 1)
        self.window_button = button(
            tr("Window"),
            icon="window",
            tooltip=tr("Shows GeoDuck in its own window, with the same session"),
            colors=colors,
        )
        self.window_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        row.addWidget(self.window_button)
        self.hide_button = icon_button("close", tr("Hide the panel (the session stays open)"), colors)
        row.addWidget(self.hide_button)
        box.addWidget(top)
        search_row = QFrame()
        search_row.setProperty("pro", "rule-bottom")
        inner = QHBoxLayout(search_row)
        inner.setContentsMargins(10, 8, 10, 8)
        self.search_button = button(
            tr("Open a table…"),
            icon="search",
            tooltip=tr("Go to a table or run an action (Ctrl+K)"),
            colors=colors,
        )
        self.search_button.setProperty("pro", "search-button")
        self.search_button.clicked.connect(workspace.open_palette)
        inner.addWidget(self.search_button, 1)
        box.addWidget(search_row)
        workspace.status_changed.connect(self.set_status)
        self.set_status(*workspace.status())

    def set_status(self, dot: str, text: str) -> None:
        self.dot.set_state(dot)
        self.status.setText(text)


class ProDock(QDockWidget):
    """Panel docked into QGIS with GeoDuck's header as its title bar."""

    shown_changed = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None, workspace: ProWorkspace) -> None:
        super().__init__(tr("GeoDuck"), parent)
        self.setObjectName("GeoDuckProDock")
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.header = DockHeader(workspace)
        self.header.hide_button.clicked.connect(self.close)
        self.setTitleBarWidget(self.header)
        self.slot = _Slot()
        self.setWidget(self.slot)
        self.visibilityChanged.connect(self.shown_changed)


#: Preferences of the previous interface (G5), kept when switching (workspace-pro-spec §12).
OLD_PREFIX = "geoduck/workspace/"
#: G7 notebooks open when QGIS closed (JSON list of paths) and the active one: they come back as queries.
OLD_NOTEBOOKS = "geoduck/notebooks/open"
OLD_ACTIVE_NOTEBOOK = "geoduck/notebooks/active"


def migrate_settings(settings: Any) -> None:
    """First time with the new interface (AT-WSP-011): brings the mode (window or panel), the panel area,
    whether the sidebar was open and, as query tabs, the saved notebooks that were open. It deletes nothing
    and does not repeat: it only copies what the new one does not have yet."""
    if settings.value(PREFIX + "tabs", None) is None:
        _migrate_notebooks(settings)
    if settings.value(PREFIX + "mode", None) is not None:
        return
    mode = settings.value(OLD_PREFIX + "mode", None)
    if mode in (Mode.WINDOW.value, Mode.DOCK.value):
        settings.setValue(PREFIX + "mode", mode)
    area = settings.value(OLD_PREFIX + "dock/area", None)
    if area in ("left", "right") and settings.value(PREFIX + "dock/area", None) is None:
        settings.setValue(PREFIX + "dock/area", area)
    sidebar = settings.value(OLD_PREFIX + "sidebar_open", None)
    if sidebar is not None and settings.value(PREFIX + "sidebar", None) is None:
        settings.setValue(PREFIX + "sidebar", 0 if str(sidebar) in ("0", "false") else 1)


def _migrate_notebooks(settings: Any) -> None:
    try:
        paths = json.loads(str(settings.value(OLD_NOTEBOOKS, "[]") or "[]"))
    except ValueError:
        return
    if not isinstance(paths, list):
        return
    paths = [p for p in paths if isinstance(p, str) and p and Path(p).is_file()]
    if not paths:
        return
    tabs = [Place(QUERY, Path(p).stem, path=p) for p in paths]
    active = str(settings.value(OLD_ACTIVE_NOTEBOOK, "") or "")
    save_tabs(settings, tabs, paths.index(active) if active in paths else 0)


class ProController:
    """Shows, hides and switches the workspace presentation. Never touches the session."""

    def __init__(self, iface: Any, workspace: ProWorkspace, settings: QgsSettings | None = None) -> None:
        self.iface = iface
        self.workspace = workspace
        self._settings = settings if settings is not None else QgsSettings()
        migrate_settings(self._settings)
        main = iface.mainWindow()
        self.window = ProWindow(main)
        self.dock = ProDock(main, workspace)
        self.window.hide()
        self.dock.hide()
        self._dock_added = False
        mode = self._settings.value(PREFIX + "mode", Mode.WINDOW.value)
        self.mode = Mode.DOCK if mode == Mode.DOCK.value else Mode.WINDOW
        geometry = self._settings.value(PREFIX + "window/geometry", None)
        if isinstance(geometry, (bytes, bytearray)):
            geometry = QByteArray(bytes(geometry))
        if not isinstance(geometry, QByteArray) or not self.window.restoreGeometry(geometry):
            self._center_window()
        workspace.set_sidebar_open(str(self._settings.value(PREFIX + "sidebar", "1")) != "0")
        self._shell(self.mode).slot.put(workspace)
        workspace.set_presentation(wide=self.mode is Mode.WINDOW)
        if self.mode is Mode.DOCK:
            self._add_dock()
        workspace.presentation_requested.connect(
            lambda wide: self.set_mode(Mode.WINDOW if wide else Mode.DOCK)
        )
        self.dock.header.window_button.clicked.connect(lambda: self.set_mode(Mode.WINDOW))
        workspace.sidebar_changed.connect(
            lambda open_: self._settings.setValue(PREFIX + "sidebar", int(open_))
        )
        self.dock.dockLocationChanged.connect(self._save_dock_area)
        self.map_button: MapButton | None = None
        canvas = iface.mapCanvas() if hasattr(iface, "mapCanvas") else None
        if canvas is not None:
            self.map_button = MapButton(canvas, style.colors_for(canvas), self._settings)
            self.map_button.clicked.connect(lambda: self.set_visible(True))
            workspace.status_changed.connect(self.map_button.set_status)
            self.map_button.set_status(*workspace.status())
            self.window.minimized_changed.connect(self._sync_map_button)
            self.window.shown_changed.connect(self._sync_map_button)

    def _sync_map_button(self, *_args: object) -> None:
        """The map button only exists with the own window minimized; with it open, hidden or with GeoDuck
        docked, it does not appear."""
        if self.map_button is None:
            return
        if self.mode is Mode.WINDOW and self.window.isVisible() and self.window.isMinimized():
            self.map_button.appear()
        else:
            self.map_button.hide()

    def _shell(self, mode: Mode) -> ProWindow | ProDock:
        return self.window if mode is Mode.WINDOW else self.dock

    @property
    def shell(self) -> ProWindow | ProDock:
        return self._shell(self.mode)

    def is_visible(self) -> bool:
        return self.shell.isVisible()

    def set_visible(self, visible: bool) -> None:
        shell = self.shell
        if shell is self.window and self.window.isMinimized():
            # Minimized, it is still «visible» to Qt and the button arrives unchecked: a click restores it.
            self.window.showNormal()
            visible = True
        if not visible:
            shell.hide()
            return
        if shell is self.dock:
            self._add_dock()
        shell.show()
        shell.raise_()
        shell.activateWindow()

    def minimize_for_map(self) -> None:
        """«Show on map» in the own window: GeoDuck minimizes so the map can be seen. In the docked panel
        nothing is minimized."""
        if self.mode is Mode.WINDOW and self.window.isVisible():
            self.window.showMinimized()

    def set_mode(self, mode: Mode) -> None:
        """Moves the content to the other shell and shows it; the source one is hidden (AT-WSP-002)."""
        if mode is self.mode:
            return
        source, target = self.shell, self._shell(mode)
        self._save_window_geometry()
        source.slot.take(self.workspace)
        target.slot.put(self.workspace)
        self.workspace.set_presentation(wide=target is self.window)
        if target is self.dock:
            self._add_dock()
        target.show()
        target.raise_()
        target.activateWindow()
        source.hide()
        if source is self.dock:
            self._remove_dock()
        self.mode = mode
        self._settings.setValue(PREFIX + "mode", mode.value)
        self._sync_map_button()

    def _add_dock(self) -> None:
        if not self._dock_added:
            area = Qt.DockWidgetArea.RightDockWidgetArea
            if self._settings.value(PREFIX + "dock/area", "right") == "left":
                area = Qt.DockWidgetArea.LeftDockWidgetArea
            self.iface.addDockWidget(area, self.dock)
            self._dock_added = True

    def _remove_dock(self) -> None:
        if self._dock_added:
            self.iface.removeDockWidget(self.dock)
            self._dock_added = False

    def _save_dock_area(self, area: Qt.DockWidgetArea) -> None:
        if area == Qt.DockWidgetArea.LeftDockWidgetArea:
            self._settings.setValue(PREFIX + "dock/area", "left")
        elif area == Qt.DockWidgetArea.RightDockWidgetArea:
            self._settings.setValue(PREFIX + "dock/area", "right")

    def _save_window_geometry(self) -> None:
        if self.window.isVisible():
            self._settings.setValue(PREFIX + "window/geometry", self.window.saveGeometry())

    def _center_window(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width, height = min(WINDOW_SIZE[0], area.width()), min(WINDOW_SIZE[1], area.height())
        self.window.resize(width, height)
        self.window.move(area.x() + (area.width() - width) // 2, area.y() + (area.height() - height) // 2)

    def unload(self) -> None:
        if self.map_button is not None:
            self.map_button.hide()
            self.map_button.deleteLater()
            self.map_button = None
        self._save_window_geometry()
        self.workspace.detach_coordinator()
        self.window.hide()
        self._remove_dock()
        self.dock.hide()
        self.window.deleteLater()
        self.dock.deleteLater()
