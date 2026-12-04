# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro: structure of the new interface (workspace-pro-spec §3, §6, §8, §11; GD-WSP-002, 005, 007).

`ProWorkspace` is the single content shown by the own window and the docked panel (`shell`). It has the
sidebar (`sidebar`), the header with the tabs (`tabs`), «Search» (Ctrl+K, `palette`) and «Dock into QGIS»,
the tab area with its states (no session, starting, error, no tab) and the footer with the last notice. It
listens to the coordinator and asks it for actions; it never runs SQL on its own.

Wide («window») and compact («panel»): the panel has no sidebar; the panel header (`DockHeader`, in `shell`)
carries the session and a search that opens Ctrl+K, and no action disappears.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QGuiApplication, QIcon, QKeySequence
from qgis.PyQt.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QShortcut,
    QSizePolicy,
    QStackedWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from geoduck.app.events import (
    ActivationFailed,
    AppEvent,
    AttachFailed,
    CatalogChanged,
    CatalogUnavailable,
    CloseConfirmationRequiredError,
    ColumnsListed,
    ColumnsUnavailable,
    DatabaseAttached,
    DatabaseDetached,
    DatabaseSaved,
    DetachFailed,
    DropFailed,
    ExportFailed,
    ExportFinished,
    ExportStarted,
    ObjectDropped,
    SaveDatabaseFailed,
    SendFinished,
    SessionFailed,
    SessionInvalidated,
    SessionRestored,
    SessionStarted,
    SessionStateChanged,
    SpatialActivated,
    SpatialActivationFailed,
    SpatialIndexChanged,
    SpatialIndexFailed,
    TransactionFailed,
    VocabularyChanged,
)
from geoduck.domain.bridge_types import INTEGER_KEY_TYPES
from geoduck.domain.catalog import (
    MEMORY_ALIAS,
    AccessMode,
    AttachRequest,
    DropFacts,
    ObjectKind,
    OpenAction,
    catalog_key,
)
from geoduck.domain.diagnostics import CheckStatus, DiagnosticReport
from geoduck.domain.errors import GeoDuckError
from geoduck.domain.files import OTHER, file_filters, format_for, gdal_readable, unsupported_lines
from geoduck.domain.resources import size_text
from geoduck.domain.session import ErrorCause, SessionState
from geoduck.ui import guide
from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons, style
from geoduck.ui.pro.add_layers import AddLayers
from geoduck.ui.pro.confirm_sql import trust_extension, trusted_extensions
from geoduck.ui.pro.drag import accepts, drop_hint, file_paths, layer_ids, menu_title, place_job
from geoduck.ui.pro.drop_dialog import DropDialog
from geoduck.ui.pro.export_progress import ExportProgress
from geoduck.ui.pro.grid import flash_check
from geoduck.ui.pro.history import History, HistoryPage
from geoduck.ui.pro.load import (
    SPATIAL_MISSING,
    QuickLoad,
    finished_lines,
    is_temporary,
    layer_name,
    load_menu,
)
from geoduck.ui.pro.load_window import LoadWindow
from geoduck.ui.pro.open_files import open_in_qgis
from geoduck.ui.pro.palette import CommandPalette, Entry
from geoduck.ui.pro.places import (
    HISTORY,
    QUERY,
    VIEW,
    Place,
    Places,
    RecentDatabase,
    Store,
    clear_recent_databases,
    icon_name,
    missing_reason,
    place_of,
    read_recent_databases,
    read_tabs,
    remember_database,
    save_tabs,
)
from geoduck.ui.pro.project_copies import ProjectCopies
from geoduck.ui.pro.query_page import QueryPage
from geoduck.ui.pro.recovery import QueryRecovery, read_query
from geoduck.ui.pro.sidebar import Sidebar
from geoduck.ui.pro.table_page import TablePage
from geoduck.ui.pro.tabs import TabArea
from geoduck.ui.pro.timeline import seconds_text
from geoduck.ui.pro.tokens import METRICS
from geoduck.ui.pro.widgets import LOGO, Toast, button, icon_button, label, lines_html, relayout

#: Body pages: session state, tabs, or «open a table» (session ready without tabs).
STATE, TABS, WELCOME = 0, 1, 2
#: Below this width (or in the docked panel), the pages switch to compact mode.
COMPACT_WIDTH = 640
#: Seconds of the unsupported-files notice (it has an action: «Open in QGIS»).
UNSUPPORTED_SECONDS = 20
#: Width of the explorer opened on top of the content in the panel.
OVERLAY_WIDTH = 272
#: The explorer pinned in the docked panel (#147): narrower than in the window.
PINNED_WIDTH = 240
#: Pinned or floating in the docked panel (#147); remembered between sessions.
PINNED_KEY = "geoduck/pro/explorer_pinned"
#: Dragging something over ☰, how long to wait before opening the explorer (#147).
HOLD_MS = 500
#: A footer info notice clears by itself after 6 s (#177).
NOTICE_MS = 6000
#: The name in the session header: the brand, without the engine version (#149).
NAME = "GeoDuck"


def session_parts(coordinator: Any) -> tuple[str, str, str]:
    """State dot (`ok`, `busy`, `error`, `off`), name («GeoDuck») and state («Active») of the session (§3).
    Without the database: the active database shows in the explorer; the DuckDB version only goes in
    «About» (#149)."""
    state: SessionState = coordinator.state
    info = coordinator.engine_info
    if state is SessionState.DISCONNECTED or info is None:
        if state is SessionState.CONNECTING:
            return "busy", NAME, tr("Starting…")
        if getattr(coordinator, "failure", None) is not None:
            return "error", NAME, tr("Stopped by an error")
        return "off", NAME, tr("Stopped")
    known = {
        SessionState.READY: ("ok", tr("Active")),
        SessionState.BUSY: ("busy", tr("Busy")),
        SessionState.ERROR_RECOVERABLE: ("error", tr("With error")),
        SessionState.DETACHING: ("busy", tr("Closing database…")),
    }
    dot, text = known.get(state, ("busy", tr("Closing the session…")))
    return dot, NAME, text


def session_text(coordinator: Any) -> tuple[str, str]:
    """Session state dot and text: «Active»."""
    dot, _name, status = session_parts(coordinator)
    return dot, status


RECENT_PATH_WIDTH = 300  # px: the path is shortened in the middle; the full one goes in the tooltip


class ProWorkspace(QWidget):
    """GeoDuck content (new interface). Hosted by `shell.ProWindow` and `shell.ProDock`."""

    #: «+» › «Send QGIS layers to DuckDB…» and its Ctrl+K action (the plugin opens the G8 dialog).
    send_layers_requested = pyqtSignal()
    #: «Dock into QGIS» (window) or «Window» (panel): the controller switches the presentation.
    presentation_requested = pyqtSignal(bool)  # True = window
    #: The sidebar was opened or collapsed (Ctrl+B): the controller remembers it.
    sidebar_changed = pyqtSignal(bool)
    #: The session state changed: dot and text (for the panel header).
    status_changed = pyqtSignal(str, str)

    def __init__(  # noqa: PLR0915 - the structure is assembled in one place
        self,
        coordinator: Any,
        run_diagnostics: Callable[[], DiagnosticReport],
        settings: Store | None = None,
        *,
        ask_attach: Callable[[OpenAction, QWidget], AttachRequest | None] | None = None,
        ask_close: Callable[[CloseConfirmationRequiredError, QWidget], Any] | None = None,
        page_factory: Callable[[Place], QWidget] | None = None,
        ask_path: Callable[[str, str, str], str] | None = None,
        confirm_close: Callable[[str], str] | None = None,
        recovery: Any = None,
        ask_crs: Any = None,
        ask_load_options: Any = None,
        ask_save_copies: Any = None,
        copies_bridge: Any = None,
        ask_files: Callable[[str, list[str]], list[str]] | None = None,
        ask_lose: Callable[[str, int], bool] | None = None,
        ask_save_memory: Callable[[str, list[str], int, bool], str | None] | None = None,
        tell_blocked: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__()
        #: #183: saving an in-memory database that Connected layers read, and «Cannot close…».
        self._ask_save_memory = ask_save_memory or self._save_memory_dialog
        self._tell_blocked = tell_blocked or self._blocked_dialog
        #: #150: opens a guide page (page, section) → whether it could; the tests replace it.
        self._open_page: Callable[[str, str], bool] = guide.open_page
        #: #154: the warning before creating a spatial index (table, database, with integer key) → yes/no.
        self._ask_spatial_index: Callable[[str, str, bool], bool] = self._spatial_index_dialog
        #: Confirm «Delete table/view» (name, database, view, rows and columns, layers that read it).
        self._ask_drop: Callable[[str, str, bool, DropFacts, list[str]], bool] = self._drop_dialog
        #: QGIS message bar (text, level, [(button, action)]); the plugin sets it.
        self.push_bar: Callable[[str, str, list[tuple[str, Callable[[], None]]]], None] | None = None
        self._close_after_save = False
        self._closing = False
        #: Layers unavailable after the last catalog, and the database being closed from the menu.
        self._unavailable: set[str] = set()
        self._bases: dict[str, Any] = {}
        self._detaching: str | None = None
        self._retrying_spatial = False
        #: The `spatial` file for «Install from a file…» (the tests replace it).
        self._ask_spatial_file: Callable[[], str] = self._spatial_file_dialog
        self._resave_project: Callable[[], None] | None = None
        #: #168: the alias of a new in-memory database, and confirming closing one that has tables.
        self._ask_lose = ask_lose
        self._ask_files = ask_files or self._files_dialog
        self._pending_query: tuple[str, str | None] | None = None
        self._ask_path = ask_path or self._file_dialog
        self._confirm_close = confirm_close or self._confirm
        self._coordinator = coordinator
        self._run_diagnostics = run_diagnostics
        self._report: DiagnosticReport | None = None
        self._settings: Store = settings if settings is not None else QgsSettings()
        coordinator.trusted_extensions = trusted_extensions(self._settings)  # security.md §2
        self._ask_attach = ask_attach
        self._ask_close = ask_close
        self.wide = True
        self.sidebar_open = True
        #: Compact mode (docked panel or narrow window): icons with a tooltip where the text does not fit.
        self.compact = False
        #: In the panel, the explorer opens on top of the content and closes when something is chosen.
        self.overlay_open = False
        #: Window width the page asked for without compacting (see `decide_compact`).
        self._wide_need = 0
        #: In the docked panel, the explorer pinned beside (True) or floating on top (#147).
        self.pinned = False
        self._action_rows: list[QBoxLayout] = []
        self.colors = style.apply(self)
        self.places = Places(self._settings)

        self.sidebar = Sidebar(self.colors, self.places)
        self.pinned = str(self._settings.value(PINNED_KEY, False)).lower() in ("true", "1")
        self.recovery = QueryRecovery(self, recovery)
        self.loader = QuickLoad(coordinator, self, self.notify, ask_crs, ask_load_options)
        #: What ran in the session (E6): the «History» tab shows it.
        self.history = History(coordinator, self)
        #: «Show on map» (E6): selects the layers and zooms; the plugin sets it (it needs `iface`).
        self.on_view_map: Callable[[list[str]], str | None] | None = None
        self.loader.on_loaded = self._loaded
        #: QGIS layers dropped on GeoDuck (E5): no dialog if there is nothing to decide.
        self.to_duckdb = AddLayers(coordinator, self)
        #: GeoDuck → QGIS with names and timeline (#148): «Rename…» with several tables.
        self.to_qgis = LoadWindow(self, coordinator, self.loader)
        self.last_toast: Toast | None = None
        self.aborted_toast: Toast | None = None
        self.setAcceptDrops(True)
        #: «Save the copies next to the project»: only with `copies_bridge` (`qgis_bridge.copies`, given by
        #: the plugin; the interface does not import the bridge, ADR-0010).
        self.project_copies = (
            ProjectCopies(self, self.notify, copies_bridge, ask_save_copies)
            if copies_bridge is not None
            else None
        )
        factory = page_factory or self._make_page
        self.tabs = TabArea(self.colors, lambda place: self._with_mode(factory(place)), self)
        self.tabs.can_close = self._ask_save
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.sidebar)
        self.divider = QFrame()
        self.divider.setProperty("pro", "divider")
        self.divider.setFixedWidth(1)
        outer.addWidget(self.divider)
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        outer.addLayout(main, 1)
        main.addWidget(self._build_head())
        self.body = QStackedWidget()
        # `decide_compact` sets the minimum width, not the page: so the window can narrow until
        # the page switches to compact mode (#147, item 28)
        policy = self.body.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.body.setSizePolicy(policy)
        self.body.addWidget(self._build_state_page())
        self.body.addWidget(self.tabs.stack)
        self.body.addWidget(self._build_welcome())
        main.addWidget(self.body, 1)
        main.addWidget(self._build_footer())
        self.command_palette = CommandPalette(self, self.colors, self.palette_entries)

        self._connect_sidebar()
        self.tabs.changed.connect(self._tabs_changed)
        # A user click (not on restore) on the tab of a closed recent database: opens it
        self.tabs.bar.tabBarClicked.connect(self._tab_clicked)
        self._shortcut("Ctrl+K", self.open_palette)
        self._shortcut("Ctrl+B", self.toggle_sidebar)
        self._shortcut("Ctrl+W", self.tabs.close_current)
        self._shortcut("Ctrl+O", self.open_query_file)
        self._shortcut("F1", self.open_contextual_guide)
        tabs, current = read_tabs(self._settings)
        for place in tabs:
            if place.is_query and missing_reason(place, None) is not None:
                continue  # its file no longer exists
            self.tabs.open_place(place, activate=False)
        if tabs:
            self.tabs.bar.setCurrentIndex(current)
        #: «Export ▾» notices in progress, by id (with their trace).
        self._exports: dict[int, Any] = {}
        self._unsubscribe = coordinator.subscribe(self._on_event)
        self._unsubscribe_exports = coordinator.subscribe(
            lambda e: (
                self._export_trace(e)
                if isinstance(e, (ExportStarted, ExportFinished, ExportFailed))
                else None
            )
        )
        self.sidebar.render(coordinator.catalog)  # a session already open (e.g. when switching interface)
        self.refresh_environment()
        self.recovery.offer()
        restored = self.recovery.restore_kept()
        if restored:  # GD-CFG-001: the unsaved queries from last time come back
            self.notify(
                tr("1 unsaved query was recovered.")
                if restored == 1
                else tr("{0} unsaved queries were recovered.").format(restored)
            )

    # -- construction ---------------------------------------------------------------------------------

    def _build_head(self) -> QWidget:
        head = QFrame()
        head.setProperty("pro", "head")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        head.setFixedHeight(METRICS.bar)
        policy = head.sizePolicy()  # like the body: `decide_compact` counts its width (#147)
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        head.setSizePolicy(policy)
        self.head = head
        row = QHBoxLayout(head)
        row.setContentsMargins(8, 0, 12, 0)
        row.setSpacing(4)
        self.sidebar_button = icon_button("sidebar", tr("Show or hide the sidebar (Ctrl+B)"), self.colors)
        self.sidebar_button.clicked.connect(self.toggle_sidebar)
        # dragging layers or files: holding over ☰ for half a second opens the explorer (#147)
        self.hold_to_open = HoldToOpen(self.sidebar_button, self._open_for_drop, self.dropEvent)
        row.addWidget(self.sidebar_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.tabs.bar, 0, Qt.AlignmentFlag.AlignBottom)
        self.new_query_button = icon_button("plus", tr("New query"), self.colors)
        self.new_query_button.clicked.connect(self.new_query)
        row.addWidget(self.new_query_button, 0, Qt.AlignmentFlag.AlignVCenter)
        # At the end of the tabs, «⋮»: open an SQL file and close all tabs
        self.tabs_button = icon_button("more-vertical", tr("Tabs"), self.colors)
        self.tabs_button.clicked.connect(self._show_tabs_menu)
        row.addWidget(self.tabs_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tabs.bar.customContextMenuRequested.connect(self._tab_menu)
        self.tabs.rename_requested.connect(self._rename_tab)
        row.addStretch(1)
        # Icons only, in the window and in the panel; the tooltip says what they do
        self.search_button = icon_button("search", tr("Go to a table or run an action (Ctrl+K)"), self.colors)
        self.search_button.clicked.connect(self.open_palette)
        row.addWidget(self.search_button, 0, Qt.AlignmentFlag.AlignVCenter)
        # #150: the guide and help («?»; mockup `150`)
        self.help_button = icon_button("help", tr("Help: user guide, shortcuts and more (F1)"), self.colors)
        self.help_button.clicked.connect(self._show_help_menu)
        row.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.dock_button = icon_button(
            "dock", tr("Shows GeoDuck as a QGIS panel, with the same session"), self.colors
        )
        self.dock_button.clicked.connect(lambda: self.presentation_requested.emit(False))
        row.addWidget(self.dock_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return head

    def _load_menu_for(self, parent: QWidget, places: list[Any]) -> QMenu:
        """Right-click on one or more tables › «Load into QGIS ▸»: the same menu as when dropping them on the
        map; with only one, also «More options…»."""
        jobs = [place_job(place) for place in places]
        single = len(places) == 1
        menu = load_menu(
            parent,
            self.colors,
            lambda kind: self.to_qgis.quick(
                [dict(jobs[0], name=layer_name(menu, jobs[0]["name"]))] if single else jobs, kind
            ),
            title="" if single else menu_title(len(places)),
            more=single,
            name=(lambda: jobs[0]["name"]) if single else None,
            rename=None if single else lambda: self.to_qgis.open(jobs),
            temporary=is_temporary([place.database for place in places]),
        )
        return menu

    def _rename_tab(self, page: QWidget, name: str) -> None:
        """Double click on a query's name and Enter (#143, item 6): renames the tab and its file, never
        overwriting; if it cannot, the footer says why."""
        if not isinstance(page, QueryPage):
            return
        if not page.place.path:
            twin = self.tabs.index_of(Place(QUERY, name.strip()))
            if twin >= 0 and self.tabs.page(twin) is not page:
                self.notify(tr("A tab named «{}» is already open").format(name.strip()))
                return
        reason = page.rename(name)
        if reason:
            self.notify(reason)

    def tabs_menu(self) -> QMenu:
        """«⋮» at the end of the tabs: «Open SQL file…» and «Close all tabs»."""
        menu = QMenu(self)
        open_file = menu.addAction(tr("Open SQL file…") + "\tCtrl+O", self.open_query_file)
        open_file.setEnabled(self.new_query_button.isEnabled())
        menu.addSeparator()
        close_all = menu.addAction(tr("Close all tabs"), self.tabs.close_all)
        close_all.setEnabled(len(self.tabs) > 0)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return menu

    def _show_tabs_menu(self) -> None:
        menu = self.tabs_menu()
        self._last_tabs_menu = menu
        menu.popup(self.tabs_button.mapToGlobal(QPoint(0, self.tabs_button.height())))

    def _tab_menu(self, pos: Any) -> None:
        """Right-click on a tab (#143, item 4): Save, Save as…, Open SQL file… and Close. Save and Save as,
        only on a query; «Open SQL file…» opens another tab."""
        index = self.tabs.bar.tabAt(pos)
        if index < 0:
            return
        page = self.tabs.page(index)
        query = page if isinstance(page, QueryPage) else None
        menu = QMenu(self)
        if query is not None:
            menu.addAction(tr("Save") + "\tCtrl+S", query.save)
            menu.addAction(tr("Save as…"), query.save_as)
        menu.addAction(tr("Open SQL file…") + "\tCtrl+O", self.open_query_file)
        menu.addSeparator()
        menu.addAction(tr("Close") + "\tCtrl+W", lambda: self.tabs.close_tab(self.tabs.index_of_page(page)))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.tabs.bar.mapToGlobal(pos))
        self._last_tab_menu = menu

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.decide_compact()
        if self.floating:
            self._place_overlay()
        if self.command_palette.isVisible():
            self.command_palette.refresh(self.command_palette.edit.text())

    def _empty_page(self, icon: str, buttons: list[QWidget]) -> tuple[QWidget, QLabel, QLabel, QLabel]:
        """State page: icon, title, text (word-wrapped) and buttons, centred. The columns go in a max-width
        container without layout alignment, so the text computes its height correctly."""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(560)  # the longest button row fits (with «Diagnostics»)
        box = QVBoxLayout(column)
        box.setContentsMargins(16, 0, 16, 0)
        box.setSpacing(8)
        glyph = label("")
        if icon == "logo":  # no session: the big logo in grey (brand, 2026-11-07)
            glyph.setPixmap(QIcon(LOGO).pixmap(64, 64, QIcon.Mode.Disabled))
        else:
            glyph.setPixmap(icons.pixmap(icon, self.colors.faint, 36))
        title = label("", "title")
        text = label("", "muted")
        text.setWordWrap(True)
        title.setWordWrap(True)
        for wrapped in (title, text):
            wrapped.setMinimumWidth(160)  # they wrap: in the narrow panel they do not fix the width
        for widget in (glyph, title, text):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(widget)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.setContentsMargins(0, 10, 0, 0)
        actions.addStretch(1)
        for widget in buttons:
            actions.addWidget(widget)
        actions.addStretch(1)
        self._action_rows.append(actions)  # in compact mode, buttons one below the other
        box.addLayout(actions)
        row.addWidget(column, 1)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        return page, glyph, title, text

    def _build_state_page(self) -> QWidget:
        self.start_button = button(
            tr("Start GeoDuck"),
            "primary",
            tooltip=tr("Starts GeoDuck with a database in memory, in its own thread"),
        )
        self.start_button.clicked.connect(self.start)
        self.open_button = button(tr("Open database…"), tooltip=tr("Opens a .duckdb file"))
        self.open_button.clicked.connect(lambda: self.attach(OpenAction.OPEN_EXISTING))
        self.create_button = button(tr("Create database…"), tooltip=tr("Creates a new .duckdb file"))
        self.create_button.clicked.connect(lambda: self.attach(OpenAction.CREATE_NEW))
        self.diagnostics_button = button(tr("Diagnostics"), tooltip=tr("What is missing and what to do"))
        self.diagnostics_button.clicked.connect(self.show_diagnostics)
        self.diagnostics_button.setVisible(False)
        # after an engine crash: restart with the same databases and copy DuckDB's error
        self.restart_button = button(
            tr("Restart GeoDuck"),
            "primary",
            icon="restart",
            tooltip=tr("Starts GeoDuck again and opens the same databases, in the same mode"),
            colors=self.colors,
        )
        self.restart_button.clicked.connect(self.restart)
        self.copy_error_button = button(tr("Copy the error"), icon="copy", colors=self.colors)
        self.copy_error_button.clicked.connect(self._copy_failure)
        for widget in (self.restart_button, self.copy_error_button):
            widget.setVisible(False)
        page, _, self.state_title, self.state_text = self._empty_page(
            "logo",
            [
                self.start_button,
                self.open_button,
                self.create_button,
                self.diagnostics_button,
                self.restart_button,
                self.copy_error_button,
            ],
        )
        self.recents_box = QWidget()
        self.recents_layout = QVBoxLayout(self.recents_box)
        self.recents_layout.setContentsMargins(0, 14, 0, 0)
        self.recents_layout.setSpacing(2)
        self.recents_box.setVisible(False)
        self._recents_shown: list[RecentDatabase] = []
        self.failure_text = label("", "error-box")
        self.failure_text.setWordWrap(True)
        self.failure_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.failure_text.setVisible(False)
        self.state_text.parentWidget().layout().insertWidget(3, self.failure_text)
        self.state_text.parentWidget().layout().addWidget(self.recents_box)
        return page

    def _build_welcome(self) -> QWidget:
        search = button(tr("Search…"), icon="search", tooltip="Ctrl+K", colors=self.colors)
        search.clicked.connect(self.open_palette)
        query = button(tr("New query"), icon="sql", colors=self.colors)
        query.clicked.connect(self.new_query)
        page, _, title, self.welcome_text = self._empty_page("table", [search, query])
        title.setText(tr("Open a table"))
        # #150: «First time? Start here · 5 min», below the buttons
        self.start_link = QPushButton(tr("First time? Start here · 5 min"))
        self.start_link.setProperty("pro", "link-accent")
        self.start_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_link.clicked.connect(lambda: self.open_guide(guide.START))
        self.start_link.setVisible(guide.available())
        layout = page.layout()
        if isinstance(layout, QVBoxLayout):  # below the button row, before the bottom space
            layout.insertWidget(layout.count() - 1, self.start_link, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def _build_footer(self) -> QWidget:
        foot = QFrame()
        foot.setProperty("pro", "rule-top")
        foot.setFixedHeight(30)
        row = QHBoxLayout(foot)
        row.setContentsMargins(16, 0, 16, 0)
        self.notice = label("", "muted")
        self.notice.setFont(style.ui_font(METRICS.font_small))
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.notice, 1)
        # #154: an action next to the notice («Cancel» while a spatial index is created)
        self.notice_action = QPushButton()
        self.notice_action.setProperty("pro", "ghost")
        self.notice_action.setAccessibleName(tr("Cancel"))
        self.notice_action.setToolTip(tr("Cancel"))
        self.notice_action.hide()
        self.notice_action.clicked.connect(self._notice_clicked)
        self._notice_callback: Callable[[], None] | None = None
        row.addWidget(self.notice_action)
        # #177: ✕ closes a footer error; info notices clear by themselves after `NOTICE_MS`
        self.notice_close = icon_button("close", tr("Close the message"), self.colors, size=12)
        self.notice_close.clicked.connect(lambda: self.notify(""))
        self.notice_close.hide()
        row.addWidget(self.notice_close)
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(lambda: self.notify(""))
        # E5: send progress in the footer, with «Cancel»; no other window
        self.progress = QProgressBar()
        self.progress.setProperty("pro", "thin")
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(140)
        self.progress.setVisible(False)
        row.addWidget(self.progress)
        # the progress line: a click goes back to step 3 of «QGIS layers → DuckDB» (F-131)
        self.progress_button = QPushButton()
        self.progress_button.setProperty("pro", "ghost")
        self.progress_button.setToolTip(tr("Show the progress"))
        self.progress_button.setAccessibleName(tr("Show the progress"))
        self.progress_button.setVisible(False)
        self.progress_button.clicked.connect(self.to_duckdb.show_window)
        row.addWidget(self.progress_button)
        return foot

    # -- sending from QGIS (E5) ---------------------------------------------------------------------------

    def show_progress(self, text: str, _total: int = 0) -> None:
        self.progress.setRange(0, 0)  # running; each layer's detail, in step 3
        self.progress.setVisible(True)
        self.set_progress(text)
        self.progress_button.setVisible(True)

    def set_progress(self, text: str) -> None:
        self.progress_button.setText(text)

    def hide_progress(self) -> None:
        self.progress.setVisible(False)
        self.progress_button.setVisible(False)

    def toast(
        self, text: str, actions: list[tuple[str, Callable[[], None]]], seconds: int, *, kind: str = "ok"
    ) -> None:
        if self.last_toast is not None:
            with contextlib.suppress(RuntimeError):
                self.last_toast.dismiss()
        toast = Toast(self, text, kind=kind, seconds=seconds)
        for name, callback in actions:
            toast.add_action(name, callback)
        toast.show_at_corner(bottom=40)
        self.last_toast = toast

    def _loaded(self, report: Any) -> bool:
        """Layer loaded: a single notice, with «Show on map» (if the plugin knows how to show it), the source,
        the access and the warnings. Returns whether it showed it."""
        if self.to_qgis.showing():  # the timeline already says it, with its «Show on map»
            return True
        if self.on_view_map is None:
            return False
        ids = [layer_id for layer_id, _ in report.layers] or [report.layer_id]
        self.toast(lines_html(finished_lines(report)), [(tr("View on map"), lambda: self.view_map(ids))], 12)
        return True

    def view_map(self, layer_ids: list[str]) -> None:
        if self.on_view_map is not None:
            message = self.on_view_map(layer_ids)
            if message:
                self.notify(message)

    def open_table(self, table: Any) -> None:
        """The notice's «Open»: the table (or view) just sent."""
        kind = ObjectKind.VIEW if table.view else ObjectKind.TABLE
        self.open_place(place_of(table.database, table.schema, table.name, kind))

    def send_layers(self, layer_ids_: list[str], destination: tuple[str, str] | None = None) -> None:
        """Dragged QGIS layers (or from the right-click): «QGIS layers → DuckDB», step 1 with those layers; in
        step 2, the database where they were dropped or, without `destination`, the current one (F-131)."""
        self.to_duckdb.open(
            layer_ids_, destination if destination is not None else self.sidebar.current_target()
        )

    def import_files(
        self, destination: tuple[str, str] | None = None, paths: list[str] | None = None
    ) -> None:
        """«Import files…» (qgis-import-spec §10): the picker with the supported formats and, with the chosen
        files (or dropped: `paths`), «Files → DuckDB» into the given database, or the current one."""
        if self._coordinator.state is not SessionState.READY:
            self.notify(tr("Start GeoDuck to import files."))
            return
        if paths is None:
            paths = self._ask_files(tr("Import files"), file_filters())
        if not paths:
            return
        # A format that is not in the list does not enter the dialog: a clear notice and «Open in QGIS»;
        # the supported ones go on to the three steps.
        unsupported = [p for p in paths if format_for(p) is OTHER]
        supported = [p for p in paths if p not in unsupported]
        if unsupported:
            readable = [p for p in unsupported if gdal_readable(p)]
            actions: list[tuple[str, Callable[[], None]]] = []
            if readable:  # DuckDB's GDAL reads it: SQL for those who know it, QGIS for the rest
                actions = [
                    (tr("Write query"), lambda: self.write_query(readable)),
                    (tr("Open in QGIS"), lambda: self.open_in_qgis(readable)),
                ]
            self.toast(
                lines_html(unsupported_lines(unsupported, len(supported))),
                actions,
                UNSUPPORTED_SECONDS,
                kind="busy",  # amber: a warning, not an error
            )
        if supported:
            self.to_duckdb.open_files(
                supported, destination if destination is not None else self.sidebar.current_target()
            )

    def write_query(self, paths: list[str]) -> None:
        """«Write query»: a new tab with one `FROM ST_Read('path');` per file, without running (the same as
        dropping them on the editor)."""
        self.new_query()
        page = self.tabs.page(self.tabs.bar.currentIndex())
        if isinstance(page, QueryPage):
            page.drop_files(paths, any_format=True)

    def _export_trace(self, event: Any) -> None:
        """«Export ▾» with its timeline (#148, item 19): Query → DuckDB writes the file → File, with «Cancel ·
        Esc» and, at the end, «Open folder», «Load into QGIS» and «Close»."""
        if isinstance(event, ExportStarted):
            self._exports[event.export_id] = ExportProgress(
                self,
                event,
                cancel=self._coordinator.cancel_current_operation,
                load=lambda path: self.open_in_qgis([path]),
                progress=self._coordinator.query_progress,
            )
            return
        progress = self._exports.pop(event.export_id, None)
        if progress is not None:
            with contextlib.suppress(RuntimeError):
                progress.finish(event)

    def open_in_qgis(self, paths: list[str]) -> None:
        """«Open in QGIS» for files GeoDuck does not import: QGIS opens them (all their layers); then they are
        added to DuckDB as QGIS layers (right-click › «Add to DuckDB…» or by dragging them)."""
        opened, failed = open_in_qgis(paths)
        if failed:
            names = ", ".join(os.path.basename(p) for p in failed)
            self.notify(tr("QGIS could not open: {0}").format(names))
        elif opened:
            self.notify(
                tr("{0} layer(s) opened in QGIS: now add them to GeoDuck from the layers panel").format(
                    opened
                )
            )

    def add_layers(self, checked: list[str] | None = None) -> None:
        """«+» or Ctrl+K › «Add QGIS layers to DuckDB…»: step 1 with all the project's layers."""
        self.to_duckdb.open(None, self.sidebar.current_target(), checked=checked)

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        """Layers or files dropped anywhere in GeoDuck (also in the panel): to the current database."""
        if accepts(event.mimeData()) and self._coordinator.state is SessionState.READY:
            event.setDropAction(Qt.DropAction.CopyAction)  # never «move»: QGIS would delete the layer
            event.accept()
            target = self.sidebar.current_target()
            where = target[0] if target else tr("the current database")
            self.notify(drop_hint(event.mimeData(), where))
        else:
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if accepts(event.mimeData()) and self._coordinator.state is SessionState.READY:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        ids = layer_ids(event.mimeData())
        files = file_paths(event.mimeData())
        if not ids and not files:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if files:
            self.import_files(paths=files)
        else:
            self.send_layers(ids)

    def _connect_sidebar(self) -> None:
        side = self.sidebar
        side.open_requested.connect(self.open_place)
        side.open_requested.connect(
            lambda _p: self.set_overlay_open(False)
        )  # in the panel: once chosen, it closes
        side.make_load_menu = self._load_menu_for
        side.favorite_requested.connect(self.toggle_favorite)
        side.detach_requested.connect(self.detach)
        side.refresh_requested.connect(self.refresh)
        side.close_session_requested.connect(self.close_session)
        side.open_database_requested.connect(lambda: self.attach(OpenAction.OPEN_EXISTING))
        side.create_database_requested.connect(lambda: self.attach(OpenAction.CREATE_NEW))
        side.activate_requested.connect(self.activate_database)
        side.close_reason = self._coordinator.close_reason
        side.spatial_ready = lambda: bool(
            self._coordinator.engine_info is not None and self._coordinator.engine_info.spatial
        )
        side.spatial_index_requested.connect(self.spatial_index)
        side.drop_requested.connect(self.drop)
        side.recent_databases = self.recent_databases
        side.open_recent_requested.connect(self.open_recent)
        side.clear_recents_requested.connect(self.clear_recents)
        side.send_layers_requested.connect(self.send_layers_requested.emit)
        side.diagnostics_requested.connect(self.show_diagnostics)
        side.about_requested.connect(self.show_about)
        side.start_requested.connect(self.start)
        side.tree.layers_dropped.connect(self.send_layers)
        side.tree.files_dropped.connect(lambda paths, target: self.import_files(target, paths))
        side.import_files_requested.connect(self.import_files)
        side.tree.drop_hint.connect(lambda text: self.notify(text) if text else None)
        side.pin_toggled.connect(self.set_pinned)
        side.columns_wanted.connect(self._list_columns)
        side.columns_requested.connect(self.write_columns)

    def _shortcut(self, keys: str, slot: Callable[[], object]) -> None:
        shortcut = QShortcut(QKeySequence(keys), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(slot)

    # -- presentation ---------------------------------------------------------------------------------

    def set_presentation(self, *, wide: bool) -> None:
        """Window (`wide`) or panel. In the panel: the session and the search go in its header; the explorer
        opens **on top** of the content with the sidebar button (Ctrl+B) and closes when something is
        chosen, with Esc or with a click outside; the pages switch to compact mode."""
        self.wide = wide
        layout = self.layout()
        beside = wide or self.pinned
        self.sidebar.setFixedWidth(
            METRICS.sidebar if wide else PINNED_WIDTH if self.pinned else OVERLAY_WIDTH
        )
        self.sidebar.set_docked(not wide, pinned=self.pinned)
        if beside and layout.indexOf(self.sidebar) < 0:
            layout.insertWidget(0, self.sidebar)
            self.sidebar.setGraphicsEffect(None)
        elif not beside and layout.indexOf(self.sidebar) >= 0:
            layout.removeWidget(self.sidebar)
            shadow = QGraphicsDropShadowEffect(self.sidebar)
            shadow.setBlurRadius(24)
            shadow.setOffset(4, 0)
            shadow.setColor(QColor(0, 0, 0, 70))
            self.sidebar.setGraphicsEffect(shadow)
        for widget in (self.dock_button, self.search_button):
            widget.setVisible(wide)  # in the panel, the search is in its header
        self.overlay_open = False
        self._apply_sidebar()
        self._wide_need = 0
        self.decide_compact()
        self._render()

    def decide_compact(self) -> None:
        """Compact mode (#147, item 28): always in the panel; in the window, below `COMPACT_WIDTH` or when the
        page does not fit with its texts. The width the page asked for without compacting is remembered: it
        does not leave compact mode until it fits again (it neither gets stuck nor jumps between modes)."""
        if not self.wide:
            self.set_compact(True)
            return
        if self.compact:
            if self.width() >= max(COMPACT_WIDTH, self._wide_need):
                self.set_compact(False)
            else:
                return
        side = self.sidebar.width() + 1 if self.sidebar.isVisibleTo(self) else 0
        relayout(self.head)
        need = max(self._page_need(), self.head.minimumSizeHint().width()) + side
        if self.width() < COMPACT_WIDTH or need > self.width():
            self._wide_need = need
            self.set_compact(True)

    def _page_need(self) -> int:
        """The minimum width of what shows in the body (the tab's page, or the state page)."""
        page = self.body.currentWidget()
        if page is self.tabs.stack and self.tabs.stack.currentWidget() is not None:
            page = self.tabs.stack.currentWidget()
        if page is None:
            return 0
        relayout(page)
        return int(page.minimumSizeHint().width())

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        direction = QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        for actions in self._action_rows:
            actions.setDirection(direction)
            actions.invalidate()
        for index in range(len(self.tabs)):
            self._with_mode(self.tabs.page(index))
        relayout(self)

    def _with_mode(self, page: QWidget) -> QWidget:
        """Each new page enters the current mode (compact or not)."""
        if hasattr(page, "set_compact"):
            page.set_compact(self.compact)
            relayout(page)
        return page

    @property
    def floating(self) -> bool:
        """The explorer floats on top of the content (docked panel, not pinned; #147)."""
        return not self.wide and not self.pinned

    def set_pinned(self, pinned: bool) -> None:
        """The explorer's 📌 in the panel (#147): pinned, it stays beside and does not close by itself;
        floating, it closes with a click outside or Esc. Remembered between sessions; nothing changes in the
        window."""
        self.pinned = pinned
        self._settings.setValue(PINNED_KEY, pinned)
        if self.wide:
            self.sidebar.set_docked(False, pinned=pinned)
            return
        self.sidebar_open = True
        self.set_presentation(wide=False)
        if not pinned:
            self.set_overlay_open(True)

    def _apply_sidebar(self) -> None:
        if not self.floating:
            self.sidebar.setVisible(self.sidebar_open)
            self.divider.setVisible(self.sidebar_open)
            QApplication.instance().removeEventFilter(self)
            return
        self.divider.setVisible(False)
        self.sidebar.setVisible(self.overlay_open)
        if self.overlay_open:
            self._place_overlay()
            self.sidebar.raise_()
            self.sidebar.search.edit.setFocus()
            QApplication.instance().installEventFilter(self)
        else:
            QApplication.instance().removeEventFilter(self)

    def _place_overlay(self) -> None:
        if self.overlay_open:
            self.sidebar.setGeometry(0, 0, min(OVERLAY_WIDTH, max(self.width() - 48, 200)), self.height())

    def set_sidebar_open(self, open_: bool) -> None:
        self.sidebar_open = open_
        self._apply_sidebar()

    def set_overlay_open(self, open_: bool) -> None:
        if open_ != self.overlay_open:
            self.overlay_open = open_
            self._apply_sidebar()

    def reveal(self, source: tuple[str, str, str]) -> None:
        """A table or view in the explorer (#146: Ctrl+click in the SQL), opening it if it was closed."""
        self.open_explorer()
        self.sidebar.reveal(*source)

    def open_explorer(self) -> None:
        """Opens the explorer (beside or on top, depending on how it is)."""
        if not self.floating and not self.sidebar_open:
            self.set_sidebar_open(True)
            if self.wide:
                self.sidebar_changed.emit(True)
        elif self.floating and not self.overlay_open:
            self.set_overlay_open(True)

    def _open_for_drop(self) -> None:
        """Dragging over ☰ (#147): the explorer opens with the «Drop on a database…» hint."""
        self.open_explorer()
        self.sidebar.show_drop_guide(True)

    def toggle_sidebar(self) -> None:
        """Ctrl+B or the button: in the window it collapses or opens the sidebar; in the panel, it opens or
        closes the explorer on top of the content."""
        if self.floating:
            self.set_overlay_open(not self.overlay_open)
            return
        self.set_sidebar_open(not self.sidebar_open)
        if self.wide:
            self.sidebar_changed.emit(self.sidebar_open)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        """With the explorer open in the panel: a click outside or Esc closes it (without swallowing the
        click)."""
        if not self.overlay_open or not self.floating:
            return False
        kind = event.type()
        if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.set_overlay_open(False)
            return True
        if kind == QEvent.Type.MouseButtonPress and isinstance(watched, QWidget):
            inside = self.sidebar.isAncestorOf(watched) or watched is self.sidebar
            toggle = watched is self.sidebar_button or self.sidebar_button.isAncestorOf(watched)
            popup = watched.window() is not self.window()  # the explorer's own menus
            if not inside and not toggle and not popup:
                self.set_overlay_open(False)
        return False

    def status(self) -> tuple[str, str]:
        """Session dot and text, for the panel header."""
        return session_text(self._coordinator)

    def notify(
        self,
        text: str,
        *,
        error: bool = False,
        action: tuple[str, Callable[[], None]] | None = None,
    ) -> None:
        """Application notice in the footer (§3; #177): info clears by itself after `NOTICE_MS`; an error
        stays until the next notice or until closed with ✕. A query's notices go to its tab. With `action`
        (#154: «Cancel») the notice stays until the next one."""
        self._notice_callback = action[1] if action is not None else None
        if action is not None:
            self.notice_action.setText(action[0])
            self.notice_action.setAccessibleName(action[0])
            self.notice_action.setToolTip(action[0])
        self.notice_action.setVisible(action is not None)
        self.notice.setText(text)
        self.notice.setToolTip(text)
        self.notice.setProperty("pro", "error" if error and text else "muted")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.notice_close.setVisible(error and bool(text))
        self._notice_timer.stop()
        if text and not error and action is None:
            self._notice_timer.start(NOTICE_MS)

    def _notice_clicked(self) -> None:
        callback = self._notice_callback
        if callback is not None:
            callback()

    # -- spatial index (#154; mockup `154`) ---------------------------------------------------------

    def spatial_index(self, source: tuple[str, str, str], column: str) -> None:
        """«Create spatial index…» (with its warning) or «Drop spatial index» (without asking)."""
        catalog = self._coordinator.catalog
        existing = catalog.spatial_index(*source, column) if catalog is not None else None
        table = source[2]
        if existing is None:
            keys = [c for c in self.sidebar.columns.get(source, ()) if c.primary_key]
            integer_key = len(keys) == 1 and keys[0].data_type.upper() in INTEGER_KEY_TYPES
            if not self._ask_spatial_index(table, source[0], integer_key):
                return
            text = tr("Creating spatial index on «{0}»…").format(table)
        else:
            text = tr("Removing spatial index from «{0}»…").format(table)
        self._guard(lambda: self._coordinator.spatial_index(source, column))
        if self._coordinator.state is SessionState.BUSY:
            action = (tr("Cancel"), self._coordinator.cancel_spatial_index) if existing is None else None
            self.notify(text, action=action)

    # -- deleting a table or a view --------------------------------------------------------------

    def drop(self, place: Place) -> None:
        """«Delete table…» / «Delete view…»: not with unsaved layers of that table; otherwise it asks to
        confirm with its rows and columns and with the Connected layers that read it."""
        source = (place.database, place.schema, place.name)
        view = place.kind == VIEW
        unsaved = self._coordinator.unsaved_layers_of(source)
        if unsaved:
            self._tell_blocked(tr("«{0}» cannot be deleted").format(place.name), _unsaved_text(unsaved))
            return

        def confirm(facts: DropFacts | BaseException) -> None:
            if isinstance(facts, BaseException):
                message = getattr(facts, "message", None) or str(facts)
                self.notify(tr("«{0}» was not deleted.").format(place.name) + f" {message}", error=True)
                return
            layers = self._coordinator.layers_reading_object(source)
            if self._ask_drop(place.name, place.database, view, facts, layers):
                self._guard(lambda: self._coordinator.drop_object(source, view))

        self._guard(lambda: self._coordinator.drop_facts(source, view, confirm))

    def _drop_dialog(self, name: str, database: str, view: bool, facts: DropFacts, layers: list[str]) -> bool:
        dialog = DropDialog(name, database, facts, layers, view=view, parent=self)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _dropped(self, source: tuple[str, str, str], view: bool) -> None:
        place = place_of(*source, ObjectKind.VIEW if view else ObjectKind.TABLE)
        index = self.tabs.index_of(place)
        if index >= 0:
            self.tabs.close_tab(index)
        self.notify(tr("«{0}» deleted").format(source[2]))

    def _spatial_index_dialog(self, table: str, database: str, integer_key: bool) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("GeoDuck"))
        box.setText(tr("Create spatial index on «{0}»").format(table))
        box.setInformativeText(
            tr(
                "The map of the Connected layers of «{0}» will be drawn faster when you zoom in. The index "
                "takes up space in the database «{1}» and is updated automatically when the table is edited."
            ).format(table, database)
            if integer_key
            else tr(
                "«{0}» has no integer key: its Connected layers will not use the index. Queries in the "
                "editor do use it. The index takes up space in the database «{1}»."
            ).format(table, database)
        )
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        go = box.addButton(tr("Create index"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(go)
        box.exec()
        return box.clickedButton() is go

    def _render(self) -> None:
        state = self._coordinator.state
        dot, engine, status = session_parts(self._coordinator)
        _, text = session_text(self._coordinator)
        ready = state is SessionState.READY
        self.sidebar.set_session(dot, engine, status, ready=ready)
        self.status_changed.emit(dot, text)
        has_session = self._coordinator.engine_info is not None and state is not SessionState.DISCONNECTED
        self.tabs_button.setVisible(len(self.tabs) > 0 or has_session)
        for widget in (self.new_query_button, self.search_button):
            widget.setEnabled(has_session)
        self.tabs.bar.setVisible(len(self.tabs) > 0)
        if not has_session or state is SessionState.CLOSING:
            self._render_state(state)
            self.body.setCurrentIndex(STATE)
        elif len(self.tabs):
            self.body.setCurrentIndex(TABS)
        else:
            self.welcome_text.setText(
                tr("Double-click a table on the left, press Ctrl+K to search, or + for a new query.")
                if self.wide
                else tr("Press Ctrl+K to search, or + for a new query.")
            )
            self.body.setCurrentIndex(WELCOME)
        self._render_aborted()

    def transaction_aborted(self) -> bool:
        return (
            self._coordinator.state is SessionState.ERROR_RECOVERABLE
            and self._coordinator.error_cause is ErrorCause.TRANSACTION_ABORTED
        )

    def _render_aborted(self) -> None:
        """Aborted transaction (E6): a notice that does not go away by itself, with «Roll back» (ROLLBACK).
        Without it, the session cannot be used again except by closing it."""
        aborted = self.transaction_aborted()
        if aborted and self.aborted_toast is None:
            toast = Toast(
                self,
                tr("The transaction failed. «Roll back» discards its changes and GeoDuck is ready again."),
                kind="error",
                seconds=0,
            )
            toast.add_action(tr("Roll back"), self.rollback)
            toast.show_at_corner(bottom=40)
            self.aborted_toast = toast
        elif not aborted and self.aborted_toast is not None:
            with contextlib.suppress(RuntimeError):
                self.aborted_toast.dismiss()
            self.aborted_toast = None

    def rollback(self) -> None:
        self.aborted_toast = None  # the notice closes with its button
        self._guard(self._coordinator.rollback_transaction)

    def _render_state(self, state: SessionState) -> None:
        idle = state is SessionState.DISCONNECTED or (
            state is SessionState.ERROR_RECOVERABLE and self._coordinator.engine_info is None
        )
        if state is SessionState.CONNECTING:
            self.state_title.setText(tr("Starting GeoDuck…"))
            self.state_text.setText(tr("It takes a moment the first time."))
        elif state is SessionState.CLOSING:
            self.state_title.setText(tr("Closing the session…"))
            self.state_text.setText("")
        elif idle and self._coordinator.failure is not None:
            self._render_failure()
            return
        elif not self.environment_ok:  # AT-BOOT-002: opens, explains and does not allow starting
            checks = self._report.checks if self._report is not None else ()
            failing = [c.title for c in checks if c.status is CheckStatus.FAIL]
            self.state_title.setText(tr("The environment is not ready for GeoDuck"))
            self.state_text.setText(
                tr("Missing: {}. Press «Diagnostics» to see how to install it.").format(", ".join(failing))
            )
        else:
            self.state_title.setText(tr("GeoDuck is not started"))
            self.state_text.setText(tr("Start GeoDuck in memory, or open a database file."))
        for widget in (self.start_button, self.open_button, self.create_button):
            widget.setVisible(idle)
            widget.setEnabled(idle and self._coordinator.can_start and self.environment_ok)
        self.diagnostics_button.setVisible(idle and not self.environment_ok)
        for widget in (self.restart_button, self.copy_error_button, self.failure_text):
            widget.setVisible(False)
        self._render_recents(idle and self.environment_ok and self._coordinator.can_start)

    def recent_databases(self) -> list[RecentDatabase]:
        """The recent file databases that still exist (GD-CFG-001; mockup `recientes`)."""
        return [r for r in read_recent_databases(self._settings) if Path(r.path).is_file()]

    def _render_recents(self, shown: bool) -> None:
        """«RECENT» under «Start GeoDuck»: one click starts GeoDuck with that database, in its mode."""
        recent = self.recent_databases() if shown else []
        if recent == self._recents_shown:
            return  # no changes: not rebuilt on every session notice
        self._recents_shown = recent
        while self.recents_layout.count():
            item = self.recents_layout.takeAt(0)
            old = item.widget()
            if old is not None:
                old.hide()
                old.setParent(None)  # out now: the new list does not mix with the old one
                old.deleteLater()
        self.recents_box.setVisible(bool(recent))
        if not recent:
            return
        self.recents_layout.addWidget(label(tr("RECENT"), "section"))
        for item in recent:
            mode = " · " + tr("read-only") if item.access == AccessMode.READ_ONLY.value else ""
            entry = button("", icon="database", colors=self.colors)
            entry.setProperty("pro", "recent")
            where = entry.fontMetrics().elidedText(item.path, Qt.TextElideMode.ElideMiddle, RECENT_PATH_WIDTH)
            entry.setText(f"{item.alias}   {where}{mode}")
            entry.setToolTip(tr("Start GeoDuck with «{0}»").format(item.alias) + "\n" + item.path)
            entry.clicked.connect(lambda _checked=False, r=item: self.open_recent(r))
            self.recents_layout.addWidget(entry)

    def open_recent(self, recent: RecentDatabase) -> None:
        """A recent database: starts GeoDuck with it or opens it next to those already open, in its mode."""
        access = (
            AccessMode.READ_ONLY if recent.access == AccessMode.READ_ONLY.value else AccessMode.READ_WRITE
        )
        self.reopen(AttachRequest(recent.path, access, OpenAction.OPEN_EXISTING, alias=recent.alias))

    def clear_recents(self) -> None:
        clear_recent_databases(self._settings)
        self._render()

    def _open_recent_base(self, database: str) -> bool:
        """A favorite or a tab of a recent database that is not open: opens it. True if it did."""
        catalog = self._coordinator.catalog
        if catalog is not None and any(
            catalog_key(d.name) == catalog_key(database) for d in catalog.databases
        ):
            return False
        usable = self._coordinator.state is SessionState.READY or self._coordinator.can_start
        for recent in self.recent_databases():
            if usable and catalog_key(recent.alias) == catalog_key(database):
                self.open_recent(recent)
                return True
        return False

    def _remember_new_bases(self, catalog: Any) -> None:
        """GD-CFG-001: every file database opened (with «Open database…» or with `ATTACH` in the editor) goes
        to the recents; only alias, path and mode."""
        if catalog is None:
            return
        for database in catalog.databases:
            if database.path and database.name not in self._bases:
                remember_database(self._settings, database.name, database.path, database.access.value)

    def _tab_clicked(self, index: int) -> None:
        page = self.tabs.page(index) if index >= 0 else None
        place = getattr(page, "place", None)
        if isinstance(page, TablePage) and place is not None:
            self._open_recent_base(place.database)

    def _render_failure(self) -> None:
        """«GeoDuck stopped because of an error» (mockup `caida`): what is kept, which databases come back on
        restart and DuckDB's error as it is."""
        failure = self._coordinator.failure
        lost = self._coordinator.lost_databases
        self.state_title.setText(tr("GeoDuck stopped because of an error"))
        kept = tr("Your tabs and your queries are still here.")
        gone = tr("What was only in memory was lost.")
        if lost:
            names = ", ".join(f"«{name}»" for name in lost)
            again = tr("Restarting opens your databases again ({0}).").format(names)
            self.state_text.setText(f"{kept} {again} {gone}")
        else:
            self.state_text.setText(f"{kept} {gone}")
        self.failure_text.setText((failure.detail or failure.message) if failure is not None else "")
        for widget in (self.start_button, self.open_button, self.create_button, self.diagnostics_button):
            widget.setVisible(False)
        for widget in (self.restart_button, self.copy_error_button, self.failure_text):
            widget.setVisible(True)
        self.restart_button.setEnabled(self._coordinator.can_start and self.environment_ok)

    def _restored(self, event: SessionRestored) -> None:
        """The footer says which databases came back; if one did not, which and DuckDB's message (stays until
        closed)."""
        text = tr("GeoDuck restarted.")
        if event.reopened:
            names = ", ".join(f"«{name}»" for name in event.reopened)
            text = tr("GeoDuck restarted and opened again: {0}.").format(names)
        for name, message in event.failed:
            text += " " + tr("«{0}» was not opened:").format(name) + f" {message}"
        self.notify(text, error=bool(event.failed))

    def restart(self) -> None:
        """«Restart GeoDuck»: a new session with the same file databases."""
        self.notify("")
        self._guard(self._coordinator.restart_after_failure)

    def _copy_failure(self) -> None:
        failure = self._coordinator.failure
        if failure is None:
            return
        QApplication.clipboard().setText(failure.detail or failure.message)  # DuckDB's message, as it is
        flash_check(self.copy_error_button, self.colors, "copy", tip=tr("Copied"))

    # -- actions --------------------------------------------------------------------------------------

    def start(self) -> None:
        self._guard(self._coordinator.start_memory_session)

    def attach(self, action: OpenAction) -> None:
        """«Open database…» or «Create database…»: without a session, starts one with that database; with a
        session, attaches it. In «Open database…», `:memory:` is an in-memory database with the next free
        alias."""
        ask = self._ask_attach
        if ask is None:
            from geoduck.ui.attach_dialog import AttachDialog  # noqa: PLC0415

            catalog = self._coordinator.catalog
            proposed = catalog.next_alias() if catalog is not None else MEMORY_ALIAS
            ask = functools.partial(AttachDialog.ask, memory_alias=proposed)
        request = ask(action, self)
        if request is None:
            return
        if (
            self._coordinator.can_start
            and request.action is OpenAction.IN_MEMORY
            and (catalog_key(request.effective_alias) == catalog_key(MEMORY_ALIAS))
        ):
            self.start()  # the session already starts with that in-memory database
        elif self._coordinator.can_start:
            self._guard(lambda: self._coordinator.start_file_session(request))
        else:
            self._guard(lambda: self._coordinator.attach_database(request))

    def detach(self, name: str) -> None:
        """«Close database» (#168, #183). With unsaved changes, it does not close. An in-memory database that
        Connected layers read is saved as a file; with tables and no layers, it asks to confirm: they are
        lost."""
        unsaved = self._coordinator.unsaved_layers(name)
        if unsaved:
            self._tell_blocked(tr("The database «{0}» cannot be closed").format(name), _unsaved_text(unsaved))
            return
        catalog = self._coordinator.catalog
        db = catalog.get(name) if catalog is not None else None
        if db is not None and db.in_memory and catalog is not None:
            layers = self._coordinator.layers_reading(db.name)
            if layers:
                self.save_memory(db.name)
                return
            count = self._table_count(db.name)
            if count and not self._confirm_lose(db.name, count):
                return
        self._detaching = name
        self._guard(lambda: self._coordinator.detach_database(name))
        if self._coordinator.state is not SessionState.DETACHING:
            self._detaching = None  # did not start: the reason was already reported

    def _table_count(self, name: str) -> int:
        catalog = self._coordinator.catalog
        if catalog is None:
            return 0
        key = catalog_key(name)
        return sum(1 for o in catalog.objects if not o.temporary and catalog_key(o.database) == key)

    def save_memory(
        self,
        name: str,
        *,
        confirm: bool = True,
        then_close: bool = False,
        then: Callable[[], None] | None = None,
    ) -> None:
        """Window 3 of #183: the in-memory database `name` is saved as a file, with the same alias, and its
        layers keep working. `confirm=False` goes straight to choosing the file; `then_close`: «Close session»
        follows; `then`: another action at the end."""
        layers = self._coordinator.layers_reading(name)
        path = self._ask_save_memory(name, layers, self._table_count(name), confirm)
        if not path:
            self._close_after_save = False
            return
        self._close_after_save = then_close
        self._resave_project = then
        self._guard(lambda: self._coordinator.save_database_as(name, path))

    def _save_memory_dialog(self, name: str, layers: list[str], tables: int, confirm: bool) -> str | None:
        if confirm and not self._confirm_save_memory(name, layers, tables):
            return None
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Save the database «{0}» as").format(name),
            f"{name}.duckdb",
            tr("Database") + " (*.duckdb)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path and not path.lower().endswith((".duckdb", ".ddb", ".db")):
            path += ".duckdb"
        return path or None

    def _confirm_save_memory(self, name: str, layers: list[str], tables: int) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("GeoDuck"))
        box.setText(tr("Save the database «{0}» before closing it").format(name))
        box.setInformativeText(_save_memory_text(layers, tables))
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        go = box.addButton(tr("Save as file and close…"), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(go)
        box.exec()
        return box.clickedButton() is go

    def _blocked_dialog(self, title: str, text: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("GeoDuck"))
        box.setText(title)
        box.setInformativeText(text)
        box.addButton(tr("Understood"), QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _bar(
        self, text: str, level: str = "info", actions: list[tuple[str, Callable[[], None]]] | None = None
    ) -> None:
        """Notice in the QGIS message bar (non-blocking); without it, in the footer."""
        if self.push_bar is not None:
            self.push_bar(text, level, actions or [])
        else:
            self.notify(text)

    def _detached(self, database: Any) -> None:
        """Situation 1 of #183: the database closed; if Connected layers read it, they became unavailable and
        «Open again» reopens it the same way (path, alias and access)."""
        layers = self._coordinator.layers_reading(database.name)
        if not layers:
            self.notify(tr("Database «{}» closed").format(database.name))
            return
        text = tr("Database «{0}» closed. {1}").format(database.name, _left_unavailable(layers))
        actions: list[tuple[str, Callable[[], None]]] = []
        if database.path:
            request = AttachRequest(
                database.path, database.access, OpenAction.OPEN_EXISTING, alias=database.name
            )
            actions.append((tr("Open again"), lambda: self.reopen(request)))
        self._bar(text, "info", actions)

    def reopen(self, request: AttachRequest) -> None:
        """Reopens a database (or starts GeoDuck with it)."""
        if self._coordinator.can_start:
            self._guard(lambda: self._coordinator.start_file_session(request))
        else:
            self._guard(lambda: self._coordinator.attach_database(request))

    def _track_unavailable(self, catalog: Any) -> None:
        """A database closed with `DETACH` in the editor: the same notice as «Close database», with «Open
        again». Other layers that became unavailable are reported in the footer."""
        bases = {d.name: d for d in catalog.databases} if catalog is not None else {}
        closed = [d for name, d in self._bases.items() if name not in bases]
        self._bases = bases
        now = set(self._coordinator.unavailable_layers())
        lost = now - self._unavailable
        self._unavailable = now
        if not lost or self._detaching is not None or self._closing:
            return
        for database in closed:
            told = set(self._coordinator.layers_reading(database.name))
            if told & lost:
                self._detached(database)
                lost -= told
        if lost:
            self.notify(_left_unavailable(sorted(lost)))

    def _spatial_missing(self, message: str) -> None:
        """#193: GeoDuck loads `spatial` at start; if it could not (no internet), it says so with «Retry».
        Everything else works as always."""
        self._bar(
            f"{SPATIAL_MISSING()} {message}",
            "warning",
            [(tr("Retry"), self.retry_spatial), (tr("Install from a file…"), self.install_spatial_from_file)],
        )

    def install_spatial_from_file(self) -> None:
        """A network without internet access: the `spatial` file downloaded on another machine («Diagnostics»
        says which)."""
        path = self._ask_spatial_file()
        if not path:
            return
        self._retrying_spatial = True
        self._guard(lambda: self._coordinator.install_spatial_from(path))

    def _spatial_file_dialog(self) -> str:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Install the «spatial» extension"),
            "",
            tr("«spatial» extension") + " (*.duckdb_extension *.duckdb_extension.gz)",
        )
        return path

    def retry_spatial(self) -> None:
        self._retrying_spatial = True
        self._guard(lambda: self._coordinator.activate_spatial(install=True))

    def _session_closed(self) -> None:
        """Situation 5 of #183: Connected layers come back when GeoDuck starts and opens their databases."""
        layers = self._coordinator.unavailable_layers()
        if layers:
            count = len(layers)
            text = (
                tr(
                    "GeoDuck session closed. 1 layer is now unavailable; it comes back when you start "
                    "GeoDuck and open its database."
                )
                if count == 1
                else tr(
                    "GeoDuck session closed. {0} layers are now unavailable; they come back when you "
                    "start GeoDuck and open their databases."
                ).format(count)
            )
            self._bar(text)

    def _confirm_lose(self, name: str, count: int) -> bool:
        """«Close the «memory» database?»: its tables only exist in memory (mockup `bases`)."""
        if self._ask_lose is not None:
            return self._ask_lose(name, count)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("GeoDuck"))
        box.setText(tr("Close the database «{0}»?").format(name))
        tables = tr("1 table") if count == 1 else tr("{0} tables").format(count)
        box.setInformativeText(tr("It has {0} that only exist in memory: they will be lost.").format(tables))
        lose = box.addButton(tr("Close and lose {0}").format(tables), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is lose

    def activate_database(self, name: str) -> None:
        """«Use as active database» (#168): a single one for the whole session (explorer, editor and new
        things)."""
        self._guard(lambda: self._coordinator.activate_database(name))

    def refresh(self) -> None:
        self._guard(self._coordinator.refresh_catalog)

    def close_session(self) -> None:
        """«Close session» (#183): all or nothing. With unsaved changes it does not close; each in-memory
        database that Connected layers read is saved as a file first (cancelling closes nothing)."""
        unsaved = self._coordinator.unsaved_layers()
        if unsaved:
            self._tell_blocked(tr("The session cannot be closed"), _unsaved_text(unsaved))
            return
        catalog = self._coordinator.catalog
        for db in catalog.databases if catalog is not None else ():
            if db.in_memory and self._coordinator.layers_reading(db.name):
                self.save_memory(db.name, then_close=True)
                return
        self._closing = True
        self._guard(self._coordinator.request_close)

    def _guard(self, action: Callable[[], object]) -> None:
        try:
            action()
        except GeoDuckError as exc:
            self.notify(exc.message, error=True)

    def open_place(self, place: Place) -> None:
        """Double click, Enter or Ctrl+K: opens the table, view or query in its tab (or the open one)."""
        reason = missing_reason(place, self._coordinator.catalog)
        if reason is not None and not (not place.is_query and self._open_recent_base(place.database)):
            self.notify(f"{place.name}: {reason}")
            return
        self.tabs.open_place(place)  # recent database opening: loads when the catalog arrives
        self.places.touch(place)  # the explorer shows no recents: no need to rebuild it
        self._render()

    def _make_page(self, place: Place) -> QWidget:
        """Each tab's page: the table page for tables and views (E3), the query page (E4)."""
        if place.kind == HISTORY:
            return HistoryPage(place, self.history, self.colors, self.open_sql)
        if not place.is_query:
            return TablePage(
                place,
                self._coordinator,
                self.colors,
                view_sql=self.open_sql,
                loader=self.to_qgis.quick_one,
                ask_path=self._ask_path,
                notify=self.notify,
            )
        sql, database = self._pending_query or ("", None)
        self._pending_query = None
        if place.path and not sql:
            sql, database = read_query(place.path)
        page = QueryPage(
            place,
            self._coordinator,
            self.colors,
            sql=sql,
            database=database,
            ask_path=self._ask_path,
            loader=self.to_qgis.quick_one,
        )
        page.changed.connect(lambda p=page: self._query_changed(p))
        page.renamed.connect(lambda old, p=page: self._query_renamed(p, old))
        page.open_requested.connect(self.open_query_file)
        page.extension_trusted.connect(lambda name: trust_extension(self._settings, name))
        page.notice.connect(self.notify)
        page.activate_requested.connect(self.activate_database)
        if page.saved_database:  # #168: the query was saved with another database; it is offered, not changed
            other = page.saved_database
            self.toast(
                tr("This query was saved with «{0}»; the active database is «{1}».").format(
                    other, self._coordinator.catalog.default if self._coordinator.catalog else ""
                ),
                [(tr("Activate «{0}»").format(other), lambda: self.activate_database(other))],
                12,
            )
        page.import_files_requested.connect(lambda paths: self.import_files(paths=paths))
        page.reveal_requested.connect(self.reveal)  # Ctrl+click on a table in the SQL (#146)
        return page

    def _query_changed(self, page: QueryPage) -> None:
        self.tabs.retitle(page, modified=page.modified)
        self.recovery.schedule()

    def _query_renamed(self, page: QueryPage, old: Place) -> None:
        self.places.rename_query(old, page.place)
        self.places.touch(page.place)
        self.tabs.retitle(page, modified=page.modified)
        self.sidebar.render(self._coordinator.catalog)

    def open_query_file(self, path: str = "") -> None:
        """Ctrl+O: opens a `.sql` in a tab (a G7 notebook, as a single query)."""
        if not path:
            path = self._ask_path(tr("Open query"), "", tr("SQL files (*.sql)"))
        if not path:
            return
        try:
            self._pending_query = read_query(path)
        except (OSError, UnicodeDecodeError) as exc:
            self.notify(
                tr("The query could not be opened: {}").format(getattr(exc, "strerror", "") or str(exc))
            )
            return
        place = Place(QUERY, Path(path).name, path=str(Path(path)))
        self.tabs.open_place(place)
        self._pending_query = None
        self.places.touch(place)
        self.sidebar.render(self._coordinator.catalog)
        self._render()

    def _ask_save(self, page: QWidget) -> bool:
        """Before closing a query with changes and no file: save, don't save or keep editing."""
        if not isinstance(page, QueryPage):
            return True
        page.save_if_saved()
        if page.place.path or not page.modified:
            return True
        choice = self._confirm_close(page.place.name)
        if choice == "save":
            return page.save()
        return choice == "discard"

    def _confirm(self, name: str) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("GeoDuck"))
        box.setText(tr("Save the changes to «{}»?").format(name))
        box.setInformativeText(tr("If you do not save them, they are lost."))
        save = box.addButton(tr("Save…"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(tr("Don't save"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        return "save" if clicked is save else "discard" if clicked is discard else "cancel"

    def _files_dialog(self, title: str, filters: list[str]) -> list[str]:
        paths, _ = QFileDialog.getOpenFileNames(self, title, str(Path.home()), ";;".join(filters))
        return list(paths)

    def _file_dialog(self, title: str, name: str, pattern: str) -> str:
        if title == tr("Open query"):
            path, _ = QFileDialog.getOpenFileName(self, title, str(Path.home()), pattern)
        else:
            path, _ = QFileDialog.getSaveFileName(self, title, str(Path.home() / name), pattern)
        return path

    def open_recovered(self, name: str, sql: str, database: str | None, path: str | None) -> None:
        """A query from the recovery copy, in a tab (with unsaved changes)."""
        place = Place(QUERY, name, path=path or "")
        if self.tabs.index_of(place) >= 0:
            place = Place(QUERY, tr("{} (recovered)").format(name), path="")
        self._pending_query = (sql, database)
        page = self.tabs.open_place(place)
        self._pending_query = None
        if isinstance(page, QueryPage):
            if path and Path(path).is_file():
                with contextlib.suppress(OSError, UnicodeDecodeError):
                    page.saved_text = read_query(path)[0]
            self.tabs.retitle(page, modified=page.modified)
        self._render()

    def query_pages(self) -> list[QueryPage]:
        return [p for p in (self.tabs.page(i) for i in range(len(self.tabs))) if isinstance(p, QueryPage)]

    def open_sql(self, text: str, database: str | None = None) -> None:
        """«View SQL» or a history line: the SQL, in a new query tab (without running it)."""
        self._pending_query = (text, database)
        self.tabs.new_query()
        self._pending_query = None
        self._render()

    def open_history(self) -> None:
        """Ctrl+K › «Execution history»: the tab with what ran in the session."""
        self.tabs.open_place(Place(HISTORY, tr("History")))
        self._render()

    def new_query(self) -> None:
        if self._coordinator.engine_info is None:
            return
        self.tabs.new_query()
        self._render()

    def toggle_favorite(self, place: Place) -> None:
        marked = self.places.toggle_favorite(place)
        self.sidebar.render(self._coordinator.catalog)
        self.notify(
            (tr("«{}» added to favorites") if marked else tr("«{}» removed from favorites")).format(
                place.name
            )
        )

    def _tabs_changed(self) -> None:
        save_tabs(self._settings, self.tabs.places(), self.tabs.bar.currentIndex())
        self._wide_need = 0  # another page: measured again
        self.decide_compact()
        if self._coordinator.engine_info is not None:
            self._render()

    @property
    def environment_ok(self) -> bool:
        return self._report is None or self._report.ok

    def refresh_environment(self) -> DiagnosticReport:
        """Checks Python, QGIS, DuckDB and PyArrow (when opening and in «Diagnostics»)."""
        self._report = self._run_diagnostics()
        self._render()
        return self._report

    def show_diagnostics(self) -> None:
        from geoduck.ui.diagnostics_dialog import DiagnosticsDialog  # noqa: PLC0415

        report = self.refresh_environment()
        info = self._coordinator.engine_info
        if info is not None and info.temp_directory:  # #172: where DuckDB uses disk and up to how much
            facts = dict(report.facts)
            facts[tr("Session temporary files")] = tr("{0} · up to {1}").format(
                info.temp_directory, size_text(info.temp_limit)
            )
            report = dataclasses.replace(report, facts=facts)
        DiagnosticsDialog(report, self).exec()

    # -- user guide (#150; mockup `150`) ------------------------------------------------------------

    def open_guide(self, page: str = guide.START, section: str = "") -> None:
        """The guide in the browser; if this installation does not include it, the footer says so."""
        if not self._open_page(page, section):
            self.notify(tr("The user guide is not included in this installation."), error=True)

    def open_contextual_guide(self) -> None:
        """F1: the page of what is being viewed (the editor, a table or, without tabs, «Start here»)."""
        page = self.tabs.page(self.tabs.bar.currentIndex()) if len(self.tabs) else None
        if isinstance(page, QueryPage):
            self.open_guide(guide.SQL_EDITOR)
        elif isinstance(page, TablePage):
            self.open_guide(guide.EXPLORE_TABLE)
        else:
            self.open_guide(guide.START)

    def help_actions(self) -> list[tuple[str, Callable[[], None]] | None]:
        """The «?» menu (None = separator)."""
        return [
            (tr("User guide") + "\tF1", self.open_contextual_guide),
            (tr("Start here (5 min)"), lambda: self.open_guide(guide.START)),
            (tr("Keyboard shortcuts"), lambda: self.open_guide(guide.SHORTCUTS)),
            (tr("What's new"), lambda: self.open_guide(guide.WHATS_NEW)),
            None,
            (tr("Report a problem…"), self.report_problem),
            (tr("Environment diagnostics"), self.show_diagnostics),
            (tr("About GeoDuck"), self.show_about),
        ]

    def _show_help_menu(self) -> None:
        menu = QMenu(self)
        for item in self.help_actions():
            if item is None:
                menu.addSeparator()
            else:
                menu.addAction(item[0], item[1])
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.help_button.mapToGlobal(self.help_button.rect().bottomLeft()))

    def report_problem(self) -> None:
        """«Report a problem…»: copies the diagnostics (versions, never data) and opens the page that explains
        what to send."""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.refresh_environment().to_text())
        self.open_guide(guide.REPORT)
        self.notify(tr("Environment diagnostics copied: paste it in the report."))

    def show_about(self) -> None:
        from geoduck.ui.about_dialog import AboutDialog  # noqa: PLC0415

        AboutDialog(self._report, self._coordinator.engine_info, self).exec()

    # -- Ctrl+K ---------------------------------------------------------------------------------------

    def open_palette(self) -> None:
        if self._coordinator.engine_info is not None:
            self.command_palette.open()

    def palette_entries(self) -> list[Entry]:
        """Open tabs, recents, actions and, at the end, all the session's tables and views."""
        entries: list[Entry] = []
        seen: set[tuple[str, ...]] = set()
        catalog = self._coordinator.catalog
        for index, place in enumerate(self.tabs.places()):
            seen.add(place.key)
            entries.append(
                Entry(
                    place.name,
                    tr("Open tab"),
                    icon_name(place),
                    lambda i=index: self.tabs.bar.setCurrentIndex(i),
                )
            )
        for place in self.places.recents:
            if place.key not in seen and missing_reason(place, catalog) is None:
                seen.add(place.key)
                entries.append(
                    Entry(place.name, place.location, icon_name(place), lambda p=place: self.open_place(p))
                )
        entries.extend(self._actions())
        if catalog is not None:
            for obj in catalog.objects:
                place = place_of(obj.database, obj.schema, obj.name, obj.kind)
                if place.key in seen:
                    continue
                kind = tr("view") if obj.kind is ObjectKind.VIEW else tr("table")
                meta = f"{tr('temporary')} · {kind}" if obj.temporary else f"{place.location} · {kind}"
                entries.append(Entry(obj.name, meta, icon_name(place), lambda p=place: self.open_place(p)))
        return entries

    def _actions(self) -> list[Entry]:
        action = tr("Action")
        ready = self._coordinator.state is SessionState.READY
        found = [
            Entry(tr("New query"), action, "plus", self.new_query),
            Entry(tr("Open SQL file…"), "Ctrl+O", "sql", self.open_query_file),
            Entry(tr("Execution history"), action, "history", self.open_history),
        ]
        if self.transaction_aborted():
            found.append(Entry(tr("Roll back transaction"), action, "warning", self.rollback))
        if self.to_duckdb.running:
            found.append(
                Entry(
                    tr("Show progress: QGIS layers → GeoDuck"), action, "layers", self.to_duckdb.show_window
                )
            )
        if ready:
            found += [
                Entry(
                    tr("Open database…"), action, "database", lambda: self.attach(OpenAction.OPEN_EXISTING)
                ),
                Entry(tr("Create database…"), action, "database", lambda: self.attach(OpenAction.CREATE_NEW)),
                Entry(tr("Import files…"), action, "layers", self.import_files),
                Entry(tr("Add QGIS layers to GeoDuck…"), action, "layers", self.send_layers_requested.emit),
                Entry(tr("Refresh databases"), action, "refresh", self.refresh),
            ]
            catalog = self._coordinator.catalog
            for db in catalog.databases if catalog is not None else ():
                if catalog is not None and db.key != catalog_key(catalog.default):  # #168
                    found.append(
                        Entry(
                            tr("Use «{0}» as active database").format(db.name),
                            action,
                            "database",
                            lambda name=db.name: self.activate_database(name),
                        )
                    )
        found.append(Entry(tr("Show or hide the sidebar"), action, "sidebar", self.toggle_sidebar))
        if self.wide:
            found.append(
                Entry(tr("Dock to QGIS"), action, "dock", lambda: self.presentation_requested.emit(False))
            )
        else:
            found.append(
                Entry(
                    tr("Open in a window"), action, "window", lambda: self.presentation_requested.emit(True)
                )
            )
        found.append(Entry(tr("Environment diagnostics"), action, "info", self.show_diagnostics))
        return found

    # -- coordinator events ----------------------------------------------------------------------

    def _on_event(self, event: AppEvent) -> None:  # noqa: PLR0912, PLR0915 - one case per event
        if isinstance(event, (SessionStateChanged, SessionStarted)):
            self._render()
            if self._closing and self._coordinator.state is SessionState.DISCONNECTED:
                self._closing = False
                self._session_closed()
            if isinstance(event, SessionStarted) and event.info.spatial_error:
                self._spatial_missing(event.info.spatial_error)
        elif isinstance(event, SpatialActivated) and self._retrying_spatial:
            self._retrying_spatial = False
            self._bar(tr("The «spatial» extension is loaded: spatial analysis is available."), "success")
        elif isinstance(event, SpatialActivationFailed) and self._retrying_spatial:
            self._retrying_spatial = False
            self._spatial_missing(event.message)
        elif isinstance(event, CatalogChanged):
            self.sidebar.render(event.catalog)
            self._remember_new_bases(event.catalog)
            self._render()
            self._track_unavailable(event.catalog)
        elif isinstance(event, ColumnsListed):
            self.sidebar.set_columns(event.source, event.columns)
        elif isinstance(event, ColumnsUnavailable):
            self.sidebar.set_columns(event.source, None)
        elif isinstance(event, VocabularyChanged):
            vocabulary = self._coordinator.vocabulary()
            self.sidebar.reserved = vocabulary.reserved if vocabulary is not None else None
        elif isinstance(event, SendFinished):  # what is new, highlighted in the explorer (#147)
            self.sidebar.mark_new([(t.database, t.schema, t.name) for t in event.report.tables if t.name])
        elif isinstance(event, CatalogUnavailable):
            self.notify(tr("The catalog could not be read.") + f" {event.message}")
        elif isinstance(event, DatabaseAttached):
            self.notify(tr("Database «{}» open").format(event.database.name))
        elif isinstance(event, DatabaseDetached):
            self._detaching = None
            self._detached(event.database)
        elif isinstance(event, DatabaseSaved):
            self.notify(tr("Database «{0}» saved as {1}").format(event.database.name, event.database.path))
            again, self._resave_project = self._resave_project, None
            if again is not None:
                again()
            if self._close_after_save:
                self._close_after_save = False
                self.close_session()
        elif isinstance(event, SpatialIndexChanged):
            table = event.source[2]
            self.notify(
                tr("Spatial index created on «{0}» ({1})").format(table, seconds_text(event.seconds))
                if event.created
                else tr("Spatial index removed from «{0}»").format(table)
            )
        elif isinstance(event, ObjectDropped):
            self._dropped(event.source, event.view)
        elif isinstance(event, DropFailed):
            self.notify(
                tr("«{0}» was not deleted.").format(event.source[2]) + f" {event.message}", error=True
            )
        elif isinstance(event, SpatialIndexFailed):
            self.notify(
                (
                    tr("The spatial index was not created.")
                    if event.created
                    else tr("The spatial index was not removed.")
                )
                + f" {event.message}",
                error=True,
            )
        elif isinstance(event, SaveDatabaseFailed):
            self._close_after_save = False
            self._resave_project = None
            self.notify(tr("The database was not saved.") + f" {event.message}", error=True)
        elif isinstance(event, AttachFailed):
            self.notify(tr("The database was not opened.") + f" {event.message}", error=True)
        elif isinstance(event, DetachFailed):
            self._detaching = None
            self.notify(tr("The database was not closed.") + f" {event.message}", error=True)
        elif isinstance(event, ActivationFailed):
            self.notify(tr("The active database did not change.") + f" {event.message}", error=True)
        elif isinstance(event, CloseConfirmationRequiredError):
            ask = self._ask_close
            if ask is None:
                from geoduck.ui.close_dialog import CloseTransactionDialog  # noqa: PLC0415

                ask = CloseTransactionDialog.ask
            self._coordinator.resolve_close(ask(event, self))
        elif isinstance(event, SessionInvalidated):
            self.notify("")  # the centre page explains it (mockup `caida`), not the footer
            self.sidebar.restart_names = self._coordinator.lost_databases
            self.sidebar.render(None)
            self._render()
        elif isinstance(event, SessionRestored):
            self.sidebar.restart_names = []
            self._restored(event)
        elif isinstance(event, TransactionFailed):
            self.notify(tr("The transaction operation did not complete.") + f" {event.message}")
        elif isinstance(event, SessionFailed):
            self.notify(tr("The operation could not be completed.") + f" {event.message}")

    def _list_columns(self, source: tuple[str, str, str]) -> None:
        """The columns of an explorer table (#147): `duckdb_columns()`, without reading data."""
        try:
            self._coordinator.list_columns(source)
        except GeoDuckError:
            self.sidebar.set_columns(source, None)

    def write_columns(self, text: str) -> None:
        """Double click on explorer columns (#147): their names at the cursor of the current query (or a new
        one). Nothing ever runs."""
        if not text:
            return
        page = self.tabs.stack.currentWidget() if len(self.tabs) else None
        if not isinstance(page, QueryPage):
            self.new_query()
            page = self.tabs.stack.currentWidget()
        if not isinstance(page, QueryPage):
            return
        page.editor.insert(text)
        line, index = page.editor.getCursorPosition()
        page.editor.setCursorPosition(line, index + len(text))
        page.editor.setFocus()
        if self.floating:
            self.set_overlay_open(False)

    def detach_coordinator(self) -> None:
        """When GeoDuck unloads: stops listening to the coordinator."""
        with contextlib.suppress(Exception):
            self._unsubscribe()
        with contextlib.suppress(Exception):
            self._unsubscribe_exports()
        for index in range(len(self.tabs)):
            page = self.tabs.page(index)
            if hasattr(page, "close_page"):
                page.close_page()  # a query with a file saves what is pending
        self.recovery.stop(keep_unsaved=True)
        self.loader.detach()
        self.to_qgis.detach()
        self.history.detach()
        self.to_duckdb.detach()
        if self.project_copies is not None:
            self.project_copies.detach()


class HoldToOpen(QObject):
    """☰ with something dragged over it (#147, mockup `explorador-lago`): the button lights up, says «Hold to
    open the explorer» and opens it after `HOLD_MS`. Dropping on the button is like dropping on GeoDuck."""

    def __init__(
        self, button: QPushButton, opened: Callable[[], None], dropped: Callable[[Any], None]
    ) -> None:
        super().__init__(button)
        self.button = button
        self._opened = opened
        self._dropped = dropped
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(HOLD_MS)
        self.timer.timeout.connect(self._hold)
        button.setAcceptDrops(True)
        button.installEventFilter(self)

    def _light(self, on: bool) -> None:
        self.button.setProperty("drop", on)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)

    def _hold(self) -> None:
        self._light(False)
        QToolTip.hideText()
        self._opened()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        kind = event.type()
        if kind == QEvent.Type.DragEnter:
            if not accepts(event.mimeData()):
                return False
            event.acceptProposedAction()
            self._light(True)
            QToolTip.showText(
                self.button.mapToGlobal(QPoint(0, self.button.height())),
                tr("Hold to open the explorer"),
                self.button,
            )
            self.timer.start()
            return True
        if kind == QEvent.Type.DragMove:
            event.acceptProposedAction()
            return True
        if kind == QEvent.Type.DragLeave:
            self.timer.stop()
            self._light(False)
            QToolTip.hideText()
            return True
        if kind == QEvent.Type.Drop:
            self.timer.stop()
            self._light(False)
            QToolTip.hideText()
            self._dropped(event)
            return True
        return False


def _names(layers: list[str], limit: int = 5) -> str:
    shown = ", ".join(layers[:limit])
    return shown + (tr(" and {0} more").format(len(layers) - limit) if len(layers) > limit else "")


def _left_unavailable(layers: list[str]) -> str:
    if len(layers) == 1:
        return tr("1 layer is now unavailable: {0}.").format(layers[0])
    return tr("{0} layers are now unavailable: {1}.").format(len(layers), _names(layers))


def _unsaved_text(layers: list[str]) -> str:
    if len(layers) == 1:
        return tr("The layer {0} has unsaved changes. Save or discard them in QGIS and try again.").format(
            layers[0]
        )
    return tr("The layers {0} have unsaved changes. Save or discard them in QGIS and try again.").format(
        _names(layers)
    )


def _save_memory_text(layers: list[str], tables: int) -> str:
    used = (
        tr("It only exists in memory and the layer {0} uses it.").format(layers[0])
        if len(layers) == 1
        else tr("It only exists in memory and the layers {0} use it.").format(_names(layers))
    )
    kept = tr("the layer keeps working") if len(layers) == 1 else tr("the layers keep working")
    if tables == 1:
        saved = tr("It will be saved as a file, with its table, and {0}.").format(kept)
    else:
        saved = tr("It will be saved as a file, with its {0} tables, and {1}.").format(tables, kept)
    return f"{used} {saved}"
