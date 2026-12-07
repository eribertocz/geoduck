# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro query tab (workspace-pro-spec §5; GD-WSP-004; AT-WSP-005).

A single thin bar: «▶ Run» (everything or the selection, Ctrl+Enter; the statement under the cursor,
Ctrl+Shift+Enter), «Cancel», the query's database and «⋯» (open, save, save as). Below, the QGIS SQL editor
(with the G6 autocompletion and GeoDuck's colours) and the result, with a draggable splitter: **Result**
(the E3 grid; one tab per statement with a table, no tabs if there is one) and **Messages** (✓ or ✕ per
statement, with the line and word of the error and «Go»; on an error it opens by itself and the editor
marks each statement with ✓, ✕ or –, #139). «Export ▾» exports the
full query of the chosen result.

The coordinator runs the SQL (`execute_sql`, with the query's database); this page only shows it. Saving
writes the SQL as it is to a `.sql`; a query with a file autosaves after every change.
"""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qgis.PyQt.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import (
    QAction,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QShortcut,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from geoduck.app.events import (
    AppEvent,
    CatalogChanged,
    ColumnsListed,
    ConfirmationNeeded,
    PreviewsInvalidated,
    ScriptFinished,
    ScriptRejected,
    SessionStateChanged,
    SpatialActivated,
    SpatialActivationFailed,
    SpatialChecked,
    StatementFinished,
    VocabularyChanged,
)
from geoduck.domain.browse import PAGE, Browse, page_label
from geoduck.domain.catalog import CatalogSnapshot, ColumnInfo
from geoduck.domain.errors import GeoDuckError, OperationCancelledError
from geoduck.domain.export import ExportFormat
from geoduck.domain.files import editor_readable, format_for, from_sql, gdal_readable
from geoduck.domain.i18n import decimal
from geoduck.domain.i18n import number as number_text
from geoduck.domain.i18n import rows as rows_text
from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope, StatementResult, StatementStatus, error_token, result_title
from geoduck.domain.sql_errors import (
    CHOOSE_FILE,
    INSERT,
    LOAD_EXTENSION,
    OPEN_FOLDER,
    ErrorCard,
    Fix,
    char_offset,
    explain,
    syntax_error,
)
from geoduck.domain.sql_risk import RiskKind, extension_name
from geoduck.domain.sql_text import load_sql, quote_string_literal
from geoduck.domain.statements import current_span, statement_spans
from geoduck.ui.i18n import tr
from geoduck.ui.pro import editor as pro_editor
from geoduck.ui.pro import icons
from geoduck.ui.pro.confirm_sql import ConfirmSqlDialog
from geoduck.ui.pro.editor_tools import SHORTCUTS, EditorTools, FindBar
from geoduck.ui.pro.error_card import ErrorCardView
from geoduck.ui.pro.grid import DataGrid, copied_text
from geoduck.ui.pro.load import (
    CONNECTED,
    export_menu,
    export_query,
    flash_copied,
    layer_name,
    load_menu,
    popup_under,
)
from geoduck.ui.pro.places import QUERY, Place
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.table_page import tighten
from geoduck.ui.pro.tokens import METRICS, Colors
from geoduck.ui.pro.widgets import Lake, Segmented, button, icon_button, label, spacer
from geoduck.ui.widgets import line_index_from, offset_from

#: A query that took longer than this is expensive: its result is saved once (#170, performance-spec §8:
#: «the total is counted in ≤ 300 ms» separates cheap from expensive).
SAVE_MS = 300


def SAVE_HELP() -> str:  # noqa: N802 - fixed text, translated when requested
    """The tooltip of «Preparing…» (#170)."""
    return tr("The result is saved once: scrolling, sorting, exporting and loading do not repeat the query")


#: How often «Preparing… 64 %» is updated.
SAVE_TICK_MS = 300
#: Unique names of the results saved in the session (`temp.geoduck_result_<n>`).
_SAVED = itertools.count(1)
#: Pause after typing stops before DuckDB's syntax notice (#145).
SYNTAX_MS = 500
#: More characters than this are not parsed while typing (it shows when running).
SYNTAX_MAX = 200_000
#: Wait after the last change before autosaving to the query's file.
AUTOSAVE_MS = 1500
#: Result or messages.
RESULT, MESSAGES = 0, 1
#: Wait after moving the cursor or typing before marking again the statement that will run.
MARK_MS = 60
#: The «Running…» strip only appears if the query takes longer than this (#138: no flicker).
RUNNING_MS = 300
#: The ▶ of the query bar: square and compact (px).
RUN_SIZE = 28


def _seconds(ms: float) -> str:
    return f"{ms:.0f} ms" if ms < 1000 else f"{decimal(ms / 1000, 2)} s"


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _count(n: int) -> str:
    return number_text(n)


@dataclass
class Run:
    """A run: the editor text when it was requested and what keeps arriving."""

    run_id: int
    text: str
    results: list[StatementResult] = field(default_factory=list)
    #: What was asked to run, to repeat it as it is if it must be confirmed (security.md §2 and §3).
    request: tuple[str, RunScope, int, int] | None = None


class QueryPage(QWidget):
    """A query's tab. `changed()` when editing (for the recovery copy and the autosave); `renamed(Place)`
    when saving under another name; `open_requested()` with Ctrl+O."""

    changed = pyqtSignal()
    #: «Don't ask again for …» an unofficial extension (security.md §2): its name.
    extension_trusted = pyqtSignal(str)
    renamed = pyqtSignal(object)  # Place
    open_requested = pyqtSignal()
    #: Notice for the workspace footer.
    notice = pyqtSignal(str)
    #: A notice of this query shown in its tab (#177).
    said = pyqtSignal(str)
    #: Files dropped on the editor that are not read with SQL (Arrow, unsupported): to the workspace.
    import_files_requested = pyqtSignal(list)
    #: «Active database ▾» (#168): the user chose another database; the workspace activates it everywhere.
    activate_requested = pyqtSignal(str)
    #: A query saved with another database (#168): the workspace offers «Activate «db»» without changing it.
    other_database = pyqtSignal(str)
    #: Ctrl+click on a table or view in the SQL (#146): (database, schema, object) in the explorer.
    reveal_requested = pyqtSignal(tuple)

    def __init__(  # noqa: PLR0915 - the query tab, in one place
        self,
        place: Place,
        coordinator: Any,
        colors: Colors,
        *,
        sql: str = "",
        database: str | None = None,
        ask_path: Callable[[str, str, str], str] | None = None,
        loader: Callable[..., None] | None = None,
    ) -> None:
        super().__init__()
        self.place = place
        self.colors = colors
        self._coordinator = coordinator
        self._ask_path = ask_path or self._file_dialog
        self._loader = loader
        self.run_text = ""
        self._closed = False
        self.run: Run | None = None
        self.results: list[StatementResult] = []
        self._epochs: dict[int, int] = {}
        #: Page of each result with a table (by `id`): offset, rows and total (None: not counted).
        #: Filters and order of each shown result (by `id`), until it is run again (#144).
        self._browses: dict[int, Browse] = {}
        #: #170: this tab's saved results: result id → name, operation and whether it is still going.
        self._saves: dict[int, dict[str, Any]] = {}
        self._save_clock = QTimer(self)
        self._save_clock.setInterval(SAVE_TICK_MS)
        self._save_clock.timeout.connect(self._show_save)
        self._database: str | None = None
        self.detail_open = False
        self.compact = False
        self._started = 0.0  # query running (#138): when it started
        self._running_timer = QTimer(self, timeout=self._tick_running)
        self.saved_text = sql if place.path else None  # what is in the file
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._build_bar())
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.editor = pro_editor.make(colors, dark=colors.dark)
        self.editor.setAccessibleName(tr("SQL editor"))
        self.editor.setText(sql)
        self.editor.textChanged.connect(self._text_changed)
        self.editor.layer_drops.on_files = self.drop_files
        # Ctrl+Enter / Ctrl+Shift+Enter from the editor, before any shortcut and with the completion list
        # open (#139); the shortcuts below cover the rest of the page (result, bar)
        self._run_keys = pro_editor.RunKeys(
            self.editor,
            lambda statement: self.execute(RunScope.CURRENT if statement else RunScope.ALL),
            self._escape_cancels,
        )
        self.editor.installEventFilter(self._run_keys)
        self._wire_mark()
        # the modern editor (#146): find/replace over the text and the writing tools
        self.editor_box = QWidget()
        editor_column = QVBoxLayout(self.editor_box)
        editor_column.setContentsMargins(0, 0, 0, 0)
        editor_column.setSpacing(0)
        self.find_bar = FindBar(self.editor, colors)
        editor_column.addWidget(self.find_bar)
        editor_column.addWidget(self.editor, 1)
        self.tools = EditorTools(
            self.editor,
            colors,
            find_bar=self.find_bar,
            lookup=lambda: (coordinator.catalog, coordinator.known_columns(), coordinator.vocabulary()),
            read_rows=self._read_rows,
            reveal=lambda target: self.reveal_requested.emit(target.source),
        )
        self.split.addWidget(self.editor_box)
        self._head_clicks = _DoubleClicks(self.toggle_result)
        self.result_panel = self._build_results()
        self.split.addWidget(self.result_panel)
        self.result_open = True
        self._result_height = _saved_result_height()
        self.split.setSizes([360, self._result_height])
        self.split.splitterMoved.connect(lambda _pos, _index: self._split_moved())
        box.addWidget(self.split, 1)
        self.completer: Any = None
        with contextlib.suppress(Exception):  # G6: the same autocompletion as the G6 editor
            from geoduck.ui.completer import SqlCompleter  # noqa: PLC0415

            self.completer = SqlCompleter(self.editor, coordinator)
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(AUTOSAVE_MS)
        self._autosave.timeout.connect(self.save_if_saved)
        # notice while typing (#145): DuckDB's parser, ½ s after typing stops
        self._syntax = QTimer(self)
        self._syntax.setSingleShot(True)
        self._syntax.setInterval(SYNTAX_MS)
        self._syntax.timeout.connect(self.check_syntax)
        self._live_error = False
        self._shortcuts()
        self.show_databases(coordinator.catalog)
        catalog = coordinator.catalog
        #: The database the query was saved with, if it is not the active one (#168): only a notice.
        self.saved_database = (
            database
            if database and catalog is not None and catalog.get(database) and database != catalog.default
            else None
        )
        self._unsubscribe = coordinator.subscribe(self._on_event)
        self._render_state()
        self.mark_statement()
        self._show_results()

    def _shortcuts(self) -> None:
        for keys, slot in (
            ("Ctrl+Return", lambda: self.execute(RunScope.ALL)),
            ("Ctrl+Enter", lambda: self.execute(RunScope.ALL)),
            ("Ctrl+Shift+Return", lambda: self.execute(RunScope.CURRENT)),
            ("Ctrl+Shift+Enter", lambda: self.execute(RunScope.CURRENT)),
            ("Ctrl+S", self.save),
            ("Ctrl+J", self.toggle_result),
            ("Escape", self.cancel),
        ):  # Ctrl+O belongs to the workspace (opens in a new tab)
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        # Esc cancels only while running (#143): the rest of the time it is the editor's (autocompletion…)
        self._escape = shortcut
        self._escape.setEnabled(False)

    # -- construction ---------------------------------------------------------------------------------

    def _build_bar(self) -> QWidget:
        bar = QFrame()
        bar.setProperty("pro", "rule-bottom")
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(6)
        # One idea per area: this bar is «run the SQL»: ▶ (icon only; the
        # tooltip says what runs and its shortcut) and the database. File in the tab; rows in the result.
        self.run_button = button("", "primary", icon="play")
        # filled ▶, square and compact: 28 × 28, 12 px icon
        self.run_button.setProperty("square", True)
        self.run_button.setFixedSize(RUN_SIZE, RUN_SIZE)
        self.run_button.setIcon(self._icon("play", self.colors.on_accent, 12))
        self.run_button.setIconSize(QSize(12, 12))
        self.run_button.clicked.connect(lambda: self.execute(RunScope.ALL))
        row.addWidget(self.run_button)
        row.addSpacing(6)
        # A single active database for the whole session (#168): this drop-down and the
        # explorer show the same one; changing it here changes it everywhere
        self.runs_in_label = label(tr("Active database"), "muted")
        row.addWidget(self.runs_in_label)
        self.base = QComboBox()
        self.base.setAccessibleName(tr("Active database"))
        self.base.setToolTip(tr("The same active database everywhere: «Run» and everything new go here"))
        self.base.setMinimumWidth(110)
        self.base.activated.connect(self._base_chosen)
        row.addWidget(self.base)
        row.addWidget(spacer(), 1)
        # «Run statement» marked: Ctrl+Shift+Enter and the editor's right-click
        self.statement_action = QAction(tr("Run statement") + "\tCtrl+Shift+Enter", self)
        self.statement_action.triggered.connect(lambda: self.execute(RunScope.CURRENT))
        return bar

    def _icon(self, name: str, color: str, size: int = 16) -> Any:
        from geoduck.ui.pro import icons  # noqa: PLC0415

        return icons.icon(name, color, size)

    def _build_results(self) -> QWidget:  # noqa: PLR0915 - the results panel, in one place
        panel = QWidget()
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        head = QFrame()
        head.setProperty("pro", "rule-bottom")
        self.result_head = head
        head.installEventFilter(self._head_clicks)
        row = QHBoxLayout(head)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(10)
        # collapse the result (#144, item 10): ⌄ open, ⌃ collapsed; also Ctrl+J and double click on the bar
        self.fold_button = icon_button("chevron-down", tr("Hide the result · Ctrl+J"), self.colors)
        self.fold_button.clicked.connect(self.toggle_result)
        row.addWidget(self.fold_button)
        self.view = Segmented([tr("Result"), tr("Messages")], accessible_name=tr("Result or messages"))
        self.view.changed.connect(self._show_view)
        row.addWidget(self.view)
        self.summary = label("", "muted")
        row.addWidget(self.summary)
        # «✕ Error on line N, near «word»»: a click takes the cursor there (#139)
        self.error_link = label("", "error")
        self.error_link.setTextFormat(Qt.TextFormat.RichText)
        self.error_link.linkActivated.connect(lambda _l: self._go_to_error())
        self.error_link.hide()
        row.addWidget(self.error_link)
        # #177: this query's notices stay here, in its tab (never in the application footer)
        self.hint = label("", "error")
        self.hint.hide()
        row.addWidget(self.hint)
        # in a narrow window, the summary and the link are trimmed; «Result | Messages» never (#145)
        self.view.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        for text in (self.summary, self.error_link):
            text.setMinimumWidth(1)  # below its text: trimmed instead of squeezing the rest
        # Query running (#143, item 1): the duck swimming in the lake, «Running… 12 s» and
        # ■ Cancel · Esc, only if it takes longer than `RUNNING_MS` (no flicker on fast ones)
        self.running = QWidget()
        strip = QHBoxLayout(self.running)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(10)
        self.lake = Lake(self.colors, accessible_name=tr("Running"))
        self.lake.setMinimumWidth(120)
        self.lake.setMaximumWidth(220)
        strip.addWidget(self.lake, 1)
        self.elapsed_label = label("", "muted")
        strip.addWidget(self.elapsed_label)
        self.stop_button = button(tr("Cancel · Esc"), "ghost", icon="stop", colors=self.colors)
        self.stop_button.setToolTip(tr("Stops the running SQL (Esc)"))
        self.stop_button.clicked.connect(self.cancel)
        strip.addWidget(self.stop_button)
        self.running.hide()
        row.addWidget(self.running, 1)
        row.addWidget(spacer(), 1)
        # The rows (#143, item 3): icons only, with a tooltip saying what it does and on what
        self.export_button = icon_button("export", tr("Copy or export the full result ▾"), self.colors)
        self.export_menu = export_menu(self, self.export, self.copy_all)
        self.export_button.clicked.connect(lambda: popup_under(self.export_menu, self.export_button))
        row.addWidget(self.export_button)
        self.load_button = icon_button("layers", tr("Load the full result in QGIS ▾"), self.colors)
        self.load_menu = load_menu(
            self, self.colors, self.load_in_qgis, more=True, name=self._proposed_layer_name
        )
        self.load_button.clicked.connect(lambda: popup_under(self.load_menu, self.load_button))
        row.addWidget(self.load_button)
        self.detail_button = icon_button("dock", tr("Show or hide the row detail"), self.colors)
        self.detail_button.setIcon(icons.toggle("dock", self.colors.muted, self.colors.accent))
        self.detail_button.setCheckable(True)
        self.detail_button.toggled.connect(self.set_detail_open)
        row.addWidget(self.detail_button)
        box.addWidget(head)
        self.result_body = QWidget()  # what collapses: result tabs, grid or messages and footer
        body = QVBoxLayout(self.result_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        box.addWidget(self.result_body, 1)
        box = body
        self.result_tabs = QTabBar()
        self.result_tabs.setProperty("pro", "tabs")
        self.result_tabs.setDocumentMode(True)
        self.result_tabs.setDrawBase(False)
        self.result_tabs.setExpanding(False)
        self.result_tabs.setAccessibleName(tr("Results"))
        self.result_tabs.currentChanged.connect(lambda _i: self._show_grid())
        box.addWidget(self.result_tabs)
        self.stack = QStackedWidget()
        # the grid shared with the table tab (#144): filters, selection, detail and summary
        self.data = DataGrid(
            self.colors,
            self._read_rows,
            notify=self.notice.emit,
            always_show_bar=False,
            copy=self._copy_text,
        )
        self.data.empty_text = tr("The query returned no rows.")
        self.data.error_text = tr("The result could not be read.")
        self.data.busy_text = tr("GeoDuck is busy: the result will be read when it finishes.")
        self.data.changed.connect(self._data_changed)
        self.data.copied.connect(self._copied)
        self.stack.addWidget(self.data)
        self.empty = label("", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.stack.addWidget(self.empty)
        self.messages = QScrollArea()
        self.messages.setProperty("pro", "plain")
        self.messages.setWidgetResizable(True)
        self.stack.addWidget(self.messages)
        box.addWidget(self.stack, 1)
        box.addWidget(self._build_footer())
        return panel

    def _build_footer(self) -> QWidget:
        """The result footer: «Rows 1–100 of N · time» and ‹ ›. Export and load are in the result bar, next
        to the rows."""
        foot = QFrame()
        foot.setProperty("pro", "rule-top")
        foot.setFixedHeight(METRICS.bar - 4)
        row = QHBoxLayout(foot)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(10)
        self.range_label = label("", "muted")
        row.addWidget(self.range_label)
        # #170: no ‹ ›; rows are walked by scrolling (the counter says which are visible). While an
        # expensive query's result is saved: «⟳ Preparing… 64 % · Cancel» (the detail, in the tooltip)
        self.save_status = label("", "accent")
        self.save_status.hide()
        row.addWidget(self.save_status)
        self.save_cancel = label(f"<a href='#'>{tr('Cancel')}</a>", "link")
        self.save_cancel.setTextFormat(Qt.TextFormat.RichText)
        self.save_cancel.linkActivated.connect(lambda _l: self.cancel_save())
        self.save_cancel.hide()
        row.addWidget(self.save_cancel)
        # the chosen column's summary (#144, item 11): sum, average, minimum, maximum and nulls
        self.column_summary = label("", "muted")
        self.column_summary.setFont(ui_font(METRICS.font_small, mono=True))
        row.addWidget(self.column_summary, 1)
        return foot

    def say(self, text: str) -> None:
        """A notice of this query (#177): in the result bar, until the next action."""
        self.hint.setText(text)
        self.hint.setToolTip(text)
        self.hint.setVisible(bool(text))
        if text:
            self.said.emit(text)

    # -- the query's database --------------------------------------------------------------------------

    @property
    def database(self) -> str | None:
        return self.base.currentData()

    # -- files dropped on the editor -------------------------

    def drop_files(self, paths: list[str], *, any_format: bool = False) -> bool:
        """Files dropped on the editor or «Write query» (#146, item 14): one
        `FROM 'path';` statement per file (or `FROM ST_Read('path');` for GDAL ones), ready to run or to add
        parameters, without running it. Those not read with SQL (Arrow, unsupported) go on to «Import files».
        With `spatial` not loaded, the first line loads it (visible: the user decides when running,
        ADR-0011)."""
        readable = [p for p in paths if editor_readable(p) or (any_format and gdal_readable(p))]
        rest = [p for p in paths if p not in readable]
        if rest:
            self.import_files_requested.emit(rest)
        if not readable:
            return False

        def write(spatial: str) -> None:
            pro_editor.insert_sql(self.editor, from_sql(readable, spatial=spatial))

        if not any(format_for(p).needs_spatial or gdal_readable(p) for p in readable):
            write("")
            return True

        def checked(out: Any) -> None:
            row = out.rows[0] if not isinstance(out, BaseException) and out.rows else (False, False)
            write("" if row[1] else "load" if row[0] else "install")

        try:
            self._coordinator.read_rows(
                "SELECT installed, loaded FROM duckdb_extensions() WHERE extension_name = 'spatial'",
                1,
                checked,
            )
        except GeoDuckError:
            write("install")
        return True

    def show_databases(self, catalog: CatalogSnapshot | None) -> None:
        """The session's databases in the drop-down, with the active one selected (#168: the single truth)."""
        self.base.blockSignals(True)
        self.base.clear()
        if catalog is not None:
            for db in catalog.databases:
                self.base.addItem(db.name, db.name)
            self.base.setCurrentIndex(max(self.base.findData(catalog.default), 0))
        self.base.blockSignals(False)

    def _base_chosen(self, _index: int) -> None:
        """Another database in «Active database ▾»: activation is requested; the drop-down stays on the active
        one until DuckDB changes it (the new catalog updates it)."""
        chosen = self.base.currentData()
        self.show_databases(self._coordinator.catalog)
        if chosen and chosen != self.base.currentData():
            self.activate_requested.emit(chosen)

    # -- run ------------------------------------------------------------------------------------------

    def execute(self, scope: RunScope) -> None:
        """«Run» (the selection, or the marked statement) or «Run all». What is marked is exactly what runs:
        the statement is computed here (`domain.statements`), the same with DuckDB 1.5 and 2.0."""
        blocked = self._blocked()
        if blocked:
            self.say(blocked)  # never silently (#139)
            return
        text = self.editor.text()
        if not text.strip():
            self.say(tr("There is no SQL to run"))
            return
        cursor, base = 0, 0
        sql = text
        if scope in (RunScope.CURRENT, RunScope.ALL) and self.editor.hasSelectedText():
            scope = RunScope.SELECTION
            line_from, index_from, _l, _i = self.editor.getSelection()
            base = offset_from(text, line_from, index_from)
            sql = self.editor.selectedText()
        elif scope is RunScope.CURRENT:
            span = self.current_span()
            if span is None:
                self.say(tr("There is no SQL to run"))
                return
            scope, base, sql = RunScope.SELECTION, span[0], text[span[0] : span[1]]
        self._start_run(text, (sql, scope, cursor, base))

    def _start_run(
        self, text: str, request: tuple[str, RunScope, int, int], *, confirmed: bool = False
    ) -> None:
        sql, scope, cursor, base = request
        try:
            run_id = self._coordinator.execute_sql(
                sql,
                scope,
                cursor=cursor,
                base=base,
                preview_limit=PAGE,  # the first page arrives with the run
                database=self.database,
                ask_first=not confirmed,
            )
        except GeoDuckError as exc:
            self.say(exc.message)
            return
        self.say("")  # the next action clears the previous notice (#177)
        self.forget_saved()  # #170: the saved result of the previous run is deleted
        self.run = Run(run_id, text, request=request)
        self.set_result_open(True)  # when running, the result opens by itself (#144, item 10)
        self.editor.status.clear()  # the marks belong to the previous run (#139)
        self.error_link.hide()
        self.summary.setText("")
        self._started = time.monotonic()
        self._running_timer.start(RUNNING_MS)
        self._render_state()

    def _blocked(self) -> str:
        """Why «Run» cannot run now, or empty if it can."""
        if self.run is not None:
            return tr("A query is already running · «Cancel» stops it")
        state = self._coordinator.state
        if state is SessionState.READY:
            return ""
        if state is SessionState.BUSY:
            return tr(
                "GeoDuck is finishing another task (loading, exporting or importing): run it when it ends"
            )
        if state is SessionState.CONNECTING:
            return tr("GeoDuck is starting: run it in a moment")
        if state is SessionState.ERROR_RECOVERABLE:
            return tr("The transaction failed: run ROLLBACK (or close it) before running more SQL")
        return tr("GeoDuck is not started: start it to run SQL")

    def _tick_running(self) -> None:
        """Shows or updates «Running… N s» while the query continues (#143, item 1)."""
        if self.run is None:
            self._stop_running()
            return
        seconds = int(time.monotonic() - self._started)
        self.elapsed_label.setText(
            tr("{} s").format(seconds) if self.compact else tr("Running… {} s").format(seconds)
        )
        if self.running.isHidden():
            self.running.show()
            for widget in (self.summary, self.error_link):
                widget.hide()
            self._running_timer.start(1000)

    def _confirm(self, event: ConfirmationNeeded) -> None:
        """What deletes data or installs an unofficial extension: it asks and, if accepted, runs it as it is
        (security.md §2 and §3). If not, nothing ran and it says so."""
        run = self.run
        if run is None or event.run_id != run.run_id or run.request is None:
            return
        self.run = None
        self._stop_running()
        self._render_state()
        dialog = ConfirmSqlDialog(event.risks, self)
        accepted = self._ask_confirmation(dialog)
        if not accepted:
            self.say(tr("Nothing was run."))
            return
        if dialog.never.isChecked():
            if dialog.risk.kind is RiskKind.EXTENSION:
                name = extension_name(dialog.risk.target)
                self._coordinator.trusted_extensions.add(name)
                self.extension_trusted.emit(name)  # the workspace stores it in the settings
            else:
                self._coordinator.skip_destructive_warnings = True
        self._start_run(run.text, run.request, confirmed=True)

    def _ask_confirmation(self, dialog: ConfirmSqlDialog) -> bool:
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _stop_running(self) -> None:
        """Ends the «Running…» strip; the result summary goes back to its place."""
        self._running_timer.stop()
        self.running.hide()
        self.summary.show()
        self._started = 0.0

    def copy_result(self) -> None:
        """Ctrl+C: the selection as in a spreadsheet (whole columns, DuckDB reads them); with nothing
        selected, the whole result."""
        self.data.copy_selection()

    def copy_all(self, fmt: str) -> None:
        """«Export ▾ › Copy to clipboard»: the whole chosen result, with headers."""
        self.data.copy_all(fmt)

    def _copied(self, rows: int) -> None:
        flash_copied(self.export_button, self.colors, copied_text(rows))

    # -- collapsible result (#144, item 10) ---------------------------------------------------------------

    def toggle_result(self) -> None:
        self.set_result_open(not self.result_open)

    def set_result_open(self, open_: bool) -> None:
        """Collapsed, only the «Result» bar remains (rows, time and icons at hand) and the editor uses the
        full height; when opened it goes back to the height it had."""
        if open_ == self.result_open:
            return
        head = self.result_head.sizeHint().height()
        sizes = self.split.sizes()
        total = sum(sizes)
        if open_:
            self.result_body.show()
            self.result_panel.setMaximumHeight(16777215)
            height = min(max(self._result_height, head + 120), max(head, total - 80))
            self.split.setSizes([total - height, height])
        else:
            if sizes[1] > head + 24:
                self._result_height = sizes[1]
            self.result_body.hide()
            self.result_panel.setMaximumHeight(head)
            self.split.setSizes([total - head, head])
        self.result_open = open_
        self.fold_button.setIcon(icons.icon("chevron-down" if open_ else "chevron-up", self.colors.muted))
        tip = tr("Hide the result · Ctrl+J") if open_ else tr("Show the result · Ctrl+J")
        self.fold_button.setToolTip(tip)
        self.fold_button.setAccessibleName(tip)

    def _split_moved(self) -> None:
        """Dragging the splitter to the bottom collapses the result; otherwise its height is remembered
        (between sessions)."""
        height = self.split.sizes()[1]
        head = self.result_head.sizeHint().height()
        floor = max(head + 24, self.result_panel.minimumSizeHint().height() + 4)  # splitter limit
        if self.result_open and height <= floor:
            self.set_result_open(False)
        elif self.result_open:
            self._result_height = height
            _save_result_height(height)

    def set_compact(self, compact: bool) -> None:
        """Compact mode (docked panel or narrow window): the database without «Runs
        in», «12 s» instead of «Running… 12 s» and the row detail closed. Everything is still there."""
        self.compact = compact
        self.runs_in_label.setVisible(not compact)
        self.base.setMinimumWidth(80 if compact else 110)
        if compact:  # widening does not open it by itself: the detail starts collapsed
            self.detail_button.setChecked(False)
        self.view.set_compact(compact)
        for widget in self.result_head.findChildren(QPushButton):  # the bar's icons, closer together
            if widget.property("pro") == "icon":
                widget.setProperty("compact", compact)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self.summary.setVisible(not compact or bool(self.summary.text()))
        self.stop_button.setText("" if compact else tr("Cancel · Esc"))  # compact: only ■, with its tooltip
        self.stop_button.setAccessibleName(tr("Cancel · Esc"))
        self.lake.setMinimumWidth(60 if compact else 120)
        self.lake.setMaximumWidth(120 if compact else 220)
        tighten(self.range_label.parentWidget().layout(), compact, (16, 0, 16, 0), 10)
        tighten(self.run_button.parentWidget().layout(), compact, (12, 8, 12, 8), 6)
        tighten(self.view.parentWidget().layout(), compact, (12, 6, 12, 6), 10, tight=(6, 0))
        self.mark_statement()
        self._update_range(self.current_result if self.view.current == RESULT else None)

    def _wire_mark(self) -> None:
        """Every cursor move, selection or text change marks again (after `MARK_MS`)."""
        self._mark_timer = QTimer(self)
        self._mark_timer.setSingleShot(True)
        self._mark_timer.setInterval(MARK_MS)
        self._mark_timer.timeout.connect(self.mark_statement)
        editor = self.editor
        for signal in (editor.cursorPositionChanged, editor.selectionChanged, editor.textChanged):
            signal.connect(lambda *_a: self._mark_timer.start())
        pro_editor.prepare_mark(editor, self.colors)
        pro_editor.prepare_play(editor, self.colors, self._play_line)
        self._context = _EditorMenu(self)
        editor.viewport().installEventFilter(self._context)

    def _play_line(self, line: int) -> None:
        """The margin's ▶: runs that line's statement (the cursor goes there; no selection)."""
        self.editor.setCursorPosition(line, 0)
        self.mark_statement()
        self.execute(RunScope.CURRENT)

    def current_span(self) -> tuple[int, int] | None:
        """(start, end) of the marked statement in the editor text."""
        text = self.editor.text()
        line, index = self.editor.getCursorPosition()
        return current_span(text, offset_from(text, line, index))

    def mark_statement(self) -> None:
        """The bar to the left of the statement «Run» will run, and the button that says so: «Run · line 5» or
        «Run selection». With a selection there is no bar (two marks would confuse)."""
        if self._closed:
            return
        text = self.editor.text()
        count = len(statement_spans(text))
        span = None if self.editor.hasSelectedText() else self.current_span()
        lines = None
        if span is not None:
            lines = (line_index_from(text, span[0])[0], line_index_from(text, span[1])[0])
        pro_editor.mark_lines(self.editor, lines)
        selection = self.editor.hasSelectedText()
        if selection:
            what = tr("Run selection")
        elif count > 1:
            what = tr("Run all ({} statements)").format(count)
        else:
            what = tr("Run")
        statement = tr("Run statement · line {}").format(lines[0] + 1) if lines is not None else ""
        # only the ▶ icon: the tooltip says what runs and its shortcuts
        self.run_button.setAccessibleName(what)
        self.run_button.setToolTip(
            "\n".join([what + " · Ctrl+Enter"] + ([statement + " · Ctrl+Shift+Enter"] if statement else []))
        )
        pro_editor.mark_play(self.editor, lines[0] if lines is not None else None)
        self.statement_action.setText((statement or tr("Run statement")) + "\tCtrl+Shift+Enter")

    def _escape_cancels(self) -> bool:
        """Esc in the editor: cancels if a query is running (#143); if not, the key goes on its way."""
        if self.run is None:
            return False
        self.cancel()
        return True

    def cancel(self) -> None:
        if self.run is not None:
            self._coordinator.cancel_current_operation()

    def _statement(self, event: StatementFinished) -> None:
        if self.run is None or event.run_id != self.run.run_id:
            return
        self.run.results.append(event.result)
        self._epochs[id(event.result)] = event.epoch

    def _finished(self, event: ScriptFinished | ScriptRejected) -> None:
        run = self.run
        if run is None:
            return
        if isinstance(event, ScriptFinished):
            if event.run.run_id != run.run_id:
                return
            self.results = list(event.run.results) or run.results
            parse_error, parse_offset = event.run.parse_error, event.run.parse_error_offset
            self._parse_detail = event.run.parse_error_detail or parse_error
        else:
            self.results = []
            parse_error, parse_offset = event.message, None
            self._parse_detail = ""
        self._failed = bool(parse_error) or any(
            r.status in (StatementStatus.FAILED, StatementStatus.CANCELLED) for r in self.results
        )
        self._messages(run.text, self.results, parse_error, parse_offset)
        self.run = None
        self._stop_running()
        self.run_text = run.text
        self._mark_run(run.text, self.results, parse_error, parse_offset)
        self._show_results(run.text)
        self._render_state()

    def _mark_run(
        self, text: str, results: list[StatementResult], parse_error: str, parse_offset: int | None
    ) -> None:
        """The run's marks in the editor and the link to the first error (#139). Only if the text is still the
        one that ran: if it changed while running, the positions would no longer hold."""
        self._error_at: tuple[int, int] | None = None
        status = self.editor.status
        status.clear()
        self.error_link.hide()
        if self.editor.text() != text:
            return
        marks: list[tuple[int, int]] = []
        errors: list[tuple[int, int, str]] = []
        first: tuple[int, str, int | None] | None = None  # (line, word, position) of the first error
        if parse_error:
            first = self._error_place(text, parse_offset, parse_error, errors)
        for result in results:
            line = line_index_from(text, self._code_start(text, result.statement.start))[0]
            if result.status is StatementStatus.OK:
                marks.append((line, pro_editor.OK_MARK))
            elif result.status is StatementStatus.SKIPPED:
                marks.append((line, pro_editor.SKIPPED_MARK))
            elif result.status is StatementStatus.FAILED:
                marks.append((line, pro_editor.ERROR_MARK))
                offset = result.error_offset
                if offset is None:  # no location: the whole statement is the error
                    errors.append(
                        (self._code_start(text, result.statement.start), result.statement.end, result.message)
                    )
                    place: tuple[int, str, int | None] = (line, "", None)
                else:
                    place = self._error_place(text, offset, result.message, errors)
                first = first or place
        if parse_error and first is not None:
            marks.append((first[0], pro_editor.ERROR_MARK))
        status.show(marks, errors)
        if first is None:
            return
        line, word, offset = first
        self._error_at = (line, line_index_from(text, offset)[1] if offset is not None else 0)
        where = (
            tr("Error on line {0}, near «{1}»").format(line + 1, word)
            if word
            else tr("Error on line {0}").format(line + 1)
        )
        self.error_link.setText(f'✕ <a href="#" style="color: {self.colors.error};">{_html(where)}</a>')
        self.error_link.setToolTip(tr("Goes to the error in the editor"))
        self.error_link.show()

    @staticmethod
    def _code_start(text: str, start: int) -> int:
        """The first code character of a statement (without the spaces or comments before it)."""
        for first, last in statement_spans(text):
            if first <= last and start <= first:
                return first
        return start

    @staticmethod
    def _error_place(
        text: str, offset: int | None, message: str, errors: list[tuple[int, int, str]]
    ) -> tuple[int, str, int | None]:
        if offset is None or not 0 <= offset < len(text):
            return (0, "", None) if not errors else (line_index_from(text, errors[-1][0])[0], "", None)
        word = error_token(text, offset, message)
        errors.append((offset, offset + max(1, len(word)), message.split("\n", 1)[0]))
        return line_index_from(text, offset)[0], word, offset

    def _go_to_error(self) -> None:
        if getattr(self, "_error_at", None) is not None:
            self.go_to(*self._error_at)

    def _show_results(self, text: str = "") -> None:
        """One tab per statement with a table (no tabs if there is one); if none has a table, the messages."""
        tabular = [r for r in self.results if r.preview is not None]
        self._browses = {}
        self.result_tabs.blockSignals(True)
        while self.result_tabs.count():
            self.result_tabs.removeTab(0)
        for result in tabular:
            self.result_tabs.addTab(result_title(text, result.statement) if text else "")
        self.result_tabs.blockSignals(False)
        self.result_tabs.setVisible(len(tabular) > 1)
        self._tabular = tabular
        # on any error, also a syntax one that let nothing run, «Messages» opens (#139)
        failed = getattr(self, "_failed", False) or any(
            r.status in (StatementStatus.FAILED, StatementStatus.CANCELLED) for r in self.results
        )
        if tabular and not failed:
            self.result_tabs.setCurrentIndex(len(tabular) - 1)
            self.view.set_current(RESULT)
        elif self.results or failed:
            self.view.set_current(MESSAGES)
        self._show_view(self.view.current)

    def _show_view(self, index: int) -> None:
        if index == MESSAGES:
            self.stack.setCurrentWidget(self.messages)
            self.result_tabs.hide()
            self.export_button.setEnabled(False)
            self.load_button.setEnabled(False)
            self._summarize_messages()
            self._update_range(None)
        else:
            self.result_tabs.setVisible(len(getattr(self, "_tabular", [])) > 1)
            self._show_grid()
        self._render_state()

    def _show_grid(self) -> None:
        """The chosen result in the grid: its first page arrives with the run; DuckDB reads filters, order and
        other pages over the query (`SELECT … FROM (query)`). Each result remembers its filters until it is
        run again."""
        result = self.current_result
        if result is None:
            self.data.clear()
            self.empty.setText(tr("Run a query to see its result here."))
            self.stack.setCurrentWidget(self.empty)
            self.summary.setText("")
            self.export_button.setEnabled(False)
            self.load_button.setEnabled(False)
            self._update_range(None)
            return
        preview = result.preview
        if preview is None:
            raise RuntimeError("preview is not set")
        self.stack.setCurrentWidget(self.data)
        self.summary.setText("")  # the summary goes in the footer, as in the table tab
        browse = self._browses.get(id(result))
        replayable = result.statement.replayable
        self._database = result.database
        if browse is None:
            columns = tuple(
                ColumnInfo(n, t, None) for n, t in zip(preview.columns, preview.types, strict=False)
            )
            browse = Browse("", "", "", columns, has_rowid=False, subquery=load_sql(result.statement.text))
            self._browses[id(result)] = browse
        total = None if preview.truncated else len(preview.rows)
        # #170: an expensive query (took longer than `SAVE_MS`) is saved once and not counted by re-running it
        expensive = replayable and total is None and bool(browse.subquery) and result.duration_ms > SAVE_MS
        # (once saved, `browse` reads from `temp` and the total is counted at once)
        self.data.set_browse(
            browse, rows=preview.rows, total=total, replayable=replayable, count=not expensive
        )
        if expensive and id(result) not in self._saves:
            self._start_save(result, browse)
        usable = replayable and self._coordinator.state is SessionState.READY
        self.export_button.setEnabled(usable)
        self.load_button.setEnabled(usable and self._loader is not None)
        self._update_range(result)

    # -- saved result (#170, performance-spec §8) -------------------------------------------------------

    def _start_save(self, result: StatementResult, browse: Browse) -> None:
        """Saves the result once in `temp.geoduck_result_<n>`, in the background and with «Cancel»."""
        name = f"geoduck_result_{next(_SAVED)}"
        try:
            op_id = self._coordinator.save_result(
                name,
                browse.subquery,
                lambda outcome: self._saved(result, name, outcome),
                database=result.database,
            )
        except GeoDuckError:
            self.data.count_total()  # not saved: counted like a cheap query
            return
        self._saves[id(result)] = {"name": name, "op": op_id, "saving": True}
        self._save_clock.start()
        self._show_save()

    def _show_save(self) -> None:
        saving = [s for s in self._saves.values() if s["saving"]]
        result = self.current_result
        mine = result is not None and self._saves.get(id(result), {}).get("saving", False)
        if not saving or not mine:
            self.save_status.hide()
            self.save_cancel.hide()
            if not saving:
                self._save_clock.stop()
            return
        progress = self._coordinator.query_progress()
        text = "⟳ " + tr("Preparing…")
        if progress:  # at the start DuckDB does not know it yet: then only «Preparing…»
            text += f" {round(progress)} %"
        self.save_status.setText(text)
        self.save_status.setToolTip(SAVE_HELP())
        self.save_status.show()
        self.save_cancel.show()

    def cancel_save(self) -> None:
        result = self.current_result
        save = self._saves.get(id(result)) if result is not None else None
        if save is not None and save["saving"]:
            self._coordinator.cancel_operation(save["op"])

    def _saved(self, result: StatementResult, name: str, outcome: Any) -> None:
        save = self._saves.get(id(result))
        if save is None or save["name"] != name or self._closed:
            self._coordinator.drop_result(name)  # no longer needed (another run or tab closed)
            return
        save["saving"] = False
        self._show_save()
        browse = self._browses.get(id(result))
        if isinstance(outcome, BaseException) or browse is None:
            del self._saves[id(result)]
            if isinstance(outcome, OperationCancelledError):
                self.say(tr("Saving the result was cancelled: rows are read by running the query again"))
            elif isinstance(outcome, BaseException):
                text = outcome.message if isinstance(outcome, GeoDuckError) else str(outcome)
                self.say(tr("The result could not be saved: {0}").format(text))
            if result is self.current_result:
                self.data.count_total()
            return
        saved = dataclasses.replace(
            browse, database="temp", schema="main", name=name, has_rowid=True, subquery=""
        )
        self._browses[id(result)] = saved
        if result is self.current_result:  # from now on, everything is read from the saved result
            self.data.browse = saved
            self.data.reload(keep_offset=True)

    def forget_saved(self) -> None:
        """Deletes this tab's saved results (when running again or closing it)."""
        for save in self._saves.values():
            if save["saving"]:
                self._coordinator.cancel_operation(save["op"])
            self._coordinator.drop_result(save["name"])
        self._saves = {}
        self._show_save()

    def _data_changed(self) -> None:
        """The grid changed page, total or filters: the footer, the summary and what the result remembers."""
        result = self.current_result
        if result is not None and self.data.browse is not None and id(result) in self._browses:
            self._browses[id(result)] = self.data.browse
        self._update_range(result if self.view.current == RESULT else None)

    def _copy_text(self, sql: str, delimiter: str, headers: bool, done: Callable[[Any], None]) -> int | None:
        if self._closed:
            return None
        database = getattr(self, "_database", None)
        return int(self._coordinator.copy_text(sql, delimiter, headers, done, database=database))

    def _read_rows(self, sql: str, max_rows: int, done: Callable[[Any], None]) -> bool:
        if self._closed:
            return False
        try:
            self._coordinator.read_rows(sql, max_rows, done, database=getattr(self, "_database", None))
        except GeoDuckError:
            return False
        return True

    # -- pages and total (same as the table tab) ---------------------------

    def _offset(self) -> int:
        return self.data.offset

    def go(self, offset: int) -> None:
        """Takes the result to row `offset` (#170: continuous scrolling; re-runs the query with a window while
        the result is not saved, E2b)."""
        if self.current_result is not None:  # not repeated: only the rows it brought are walked
            self.data.go(offset)

    def _update_range(self, result: StatementResult | None) -> None:
        """«Rows 1–100 of 1 000 000 · 0,4 s»; ‹ › only if there is another page and the query can be
        repeated; on the right, the chosen column's summary (#144)."""
        data = self.data
        if result is None or data.browse is None or self.stack.currentWidget() is not self.data:
            self.range_label.setText("")
            self.column_summary.setText("")
            return
        shown = min(data.model.rowCount(), data.model.full)  # those fully visible
        if data.total is None and not result.statement.replayable:
            # a write (`DELETE … RETURNING`) is not repeated: neither counted nor paged
            # (#170: only the rows the run brought are walked)
            span = f"{number_text(data.offset + 1)}–{number_text(data.offset + shown)}"
            text = tr("Rows {} of more than {}").format(span, _count(data.model.count))
        else:
            text = page_label(data.offset, shown, data.total)
        if self._coordinator.is_stale(self._epochs.get(id(result), 0)):
            text += " · " + tr("may be out of date")
        full = f"{text} · {_seconds(result.duration_ms)}"
        self.range_label.setText(text if self.compact else full)
        self.range_label.setToolTip(full)
        self.column_summary.setText(data.summary)
        self.column_summary.setToolTip(data.summary)

    # -- row detail -----------------------------------------------------------------------------

    def set_detail_open(self, open_: bool) -> None:
        self.detail_open = open_
        self.data.set_detail_open(open_)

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
    def current_result(self) -> StatementResult | None:
        tabular = getattr(self, "_tabular", [])
        if not tabular:
            return None
        index = self.result_tabs.currentIndex() if len(tabular) > 1 else len(tabular) - 1
        return tabular[index] if 0 <= index < len(tabular) else None

    def _messages(
        self, text: str, results: list[StatementResult], parse_error: str, parse_offset: int | None
    ) -> None:
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(16, 10, 28, 10)
        box.setSpacing(6)
        self._log: list[tuple[bool, str]] = []
        self.cards: list[ErrorCardView] = []
        if parse_error:
            detail = getattr(self, "_parse_detail", "") or parse_error
            self._log.append((False, parse_error))
            kind = "ParserException" if detail.startswith("Parser") else ""
            card = explain(kind, detail, text, parse_offset)
            box.addWidget(self._card(card, text))
        for result in results:
            if result.status is StatementStatus.SKIPPED:
                continue
            if result.status is StatementStatus.FAILED:  # first level (#145): what, where and how to fix it
                self._log.append((False, result.message))
                card = explain(
                    result.error_kind,
                    result.error_detail or result.message,
                    text,
                    result.error_offset,
                    statement_start=self._code_start(text, result.statement.start),
                    statement_end=result.statement.end,
                )
                box.addWidget(self._card(card, text))
                continue
            ok = result.status is StatementStatus.OK
            if ok:
                what = result_title(text, result.statement)
                if result.preview is not None:
                    what += " · " + rows_text(len(result.preview.rows))
                message = f"{what} · {_seconds(result.duration_ms)}"
            elif result.status is StatementStatus.CANCELLED:
                message = tr("Cancelled")
            else:
                message = result.message
            box.addLayout(self._line(ok, message, text, None if ok else result.error_offset))
        box.addStretch(1)  # what did not run is already said by the «–» mark and the summary (#139)
        self.messages.setWidget(body)

    def check_syntax(self) -> None:
        """The notice while typing (#145, item 13): DuckDB parses the text with `json_serialize_sql` —syntax
        only: it runs nothing and reads no data— and an error is underlined at once, with its message on
        hover. Only with the session ready and nothing running."""
        text = self.editor.text()
        if (
            self._closed
            or not text.strip()
            or len(text) > SYNTAX_MAX
            or self.run is not None
            or self._coordinator.state is not SessionState.READY
            or self.editor.status.shown
        ):
            return

        def done(outcome: Any) -> None:
            if self._closed or isinstance(outcome, BaseException) or not outcome.rows:
                return
            if self.editor.text() != text or self.run is not None:
                return  # the text changed: another parse is coming
            try:
                found = syntax_error(json.loads(str(outcome.rows[0][0])))
            except (TypeError, ValueError):
                return
            if found is None or found[1] is None:
                return
            message, position = found
            offset = char_offset(text, position)
            word = error_token(text, offset, message)
            end = offset + max(1, len(word))
            line = text.count("\n", 0, offset)
            note = message + "\n" + tr("SQL check · not run yet")
            self.editor.status.show([(line, pro_editor.ERROR_MARK)], [(offset, end, note)])
            self._live_error = True

        with contextlib.suppress(GeoDuckError):
            self._coordinator.read_rows(f"SELECT json_serialize_sql({quote_string_literal(text)})", 1, done)

    def _card(self, card: ErrorCard, text: str) -> ErrorCardView:
        view = ErrorCardView(card, self.colors)
        view.fix_requested.connect(lambda fix, t=text: self.apply_fix(fix, t))
        if card.line is not None:
            offset = card.offset if card.offset is not None else 0
            line, index = line_index_from(text, offset) if card.offset is not None else (card.line, 0)
            view.go_requested.connect(lambda ln=line, ix=index: self.go_to(ln, ix))
        self.cards.append(view)
        return view

    def apply_fix(self, fix: Fix, text: str) -> None:
        """A fix from the card (#145). It only changes the editor text (can be undone with Ctrl+Z); it never
        runs anything. Loading `spatial` asks for permission; opening the folder only shows it."""
        if fix.kind == OPEN_FOLDER:
            self._open_folder(fix.value)
            return
        if fix.kind == LOAD_EXTENSION:
            self.load_extension(fix.value)
            return
        if self.editor.text() != text:  # the positions are those of the text that ran
            self.say(tr("The SQL changed since it ran: run it again to fix this error"))
            return
        replacement = fix.text
        if fix.kind == CHOOSE_FILE:
            path = self._ask_path(tr("Choose file"), "", tr("All files (*)"))
            if not path:
                return
            replacement = "'" + path.replace("'", "''") + "'"
        start = fix.start if fix.start >= 0 else 0
        end = fix.end if fix.kind != INSERT and fix.end >= 0 else start
        first, first_index = line_index_from(text, start)
        last, last_index = line_index_from(text, end)
        self.editor.setSelection(first, first_index, last, last_index)
        self.editor.replaceSelectedText(replacement)
        self.editor.setFocus()

    def _open_folder(self, folder: str) -> None:
        from qgis.PyQt.QtCore import QUrl  # noqa: PLC0415
        from qgis.PyQt.QtGui import QDesktopServices  # noqa: PLC0415

        if not folder or not Path(folder).is_dir():
            self.say(tr("The folder «{}» does not exist either").format(folder))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def load_extension(self, name: str) -> None:
        """«Load «spatial»» (#145): installs it (if needed) and loads it. Normally it is already loaded from
        the start (#193). It never runs the query again: the user decides that."""
        if name != "spatial":
            return
        try:
            self._loading_extension = True
            self._coordinator.check_spatial()  # installed or not: the answer decides INSTALL + LOAD or LOAD
        except GeoDuckError as exc:
            self._loading_extension = False
            self.say(exc.message)

    def _line(self, ok: bool, message: str, text: str, offset: int | None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        mark = label("✓" if ok else "✕", None if ok else "error")
        mark.setStyleSheet(f"color: {self.colors.ok}; font-weight: 600;" if ok else "font-weight: 600;")
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        place = ""
        if not ok and offset is not None and 0 <= offset < len(text):
            line, _index = line_index_from(text, offset)
            word = error_token(text, offset, message)
            place = (
                tr("Line {0} · near «{1}»").format(line + 1, word)
                if word
                else tr("Line {0}").format(line + 1)
            )
        body = label(
            f"<b>{_html(place)}</b> · {_html(message)}" if place else message, None if ok else "error"
        )
        if place:
            body.setTextFormat(Qt.TextFormat.RichText)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(body, 1)
        self._log.append((ok, message))
        if not ok and offset is not None and 0 <= offset <= len(text):
            line, index = line_index_from(text, offset)
            link = f'<a href="#" style="color: {self.colors.accent}; text-decoration: none;">{tr("Go")}</a>'
            go = label(link, "link")
            go.setTextFormat(Qt.TextFormat.RichText)
            go.linkActivated.connect(lambda _l, ln=line, ix=index: self.go_to(ln, ix))
            row.addWidget(go, 0, Qt.AlignmentFlag.AlignTop)
        return row

    def _summarize_messages(self) -> None:
        log = getattr(self, "_log", [])
        errors = sum(not ok for ok, _ in log)
        if not log:
            self.summary.setText("")
        elif errors:
            skipped = sum(r.status is StatementStatus.SKIPPED for r in self.results)
            text = tr("{} OK · {} with error").format(len(log) - errors, errors)
            if skipped:
                text += " · " + tr("{} not run").format(skipped)
            self.summary.setText(text)
        else:
            self.summary.setText(tr("{} OK").format(len(log)))

    def go_to(self, line: int, index: int) -> None:
        """«Go»: the cursor to the error location."""
        self.editor.setCursorPosition(line, index)
        self.editor.ensureLineVisible(line)
        self.editor.setFocus()

    # -- export ---------------------------------------------------------------------------------------

    def export(self, fmt: ExportFormat) -> None:
        """«Export ▾»: the chosen result's query, with its filters and order, to a file."""
        result = self.current_result
        if result is None or not result.statement.replayable:
            return
        export_query(
            self._coordinator,
            self._result_sql(result),
            result.database,
            self.place.name,
            fmt,
            self._ask_path,
            self.notice.emit,
        )
        self.editor.setFocus()  # the keyboard returns to the editor: Ctrl+Enter keeps working (#139)

    def _result_sql(self, result: StatementResult, *, connected: bool = False) -> str:
        """The query for «Export» and «Load into QGIS»: the result's; with filters or order in the grid
        (#144), the full query that applies them."""
        browse = self.data.browse if self.current_result is result else None
        saved = browse is not None and browse.database == "temp" and not browse.subquery
        if browse is not None and saved and connected:
            # «Connected» always reads from the original query: the saved result is deleted when running again
            # or closing the tab, and the layer would be left without data (#170)
            browse = dataclasses.replace(
                browse,
                database="",
                schema="",
                name="",
                has_rowid=False,
                subquery=load_sql(result.statement.text),
            )
            saved = False
        if browse is not None and (browse.filtered or browse.order is not None or saved):
            return browse.display_sql()  # #170: the saved result, without running the query again
        return result.statement.text

    def _proposed_layer_name(self) -> str:
        """The name proposed for the layer (#148): the tab's (or the chosen result's)."""
        result = self.current_result
        if result is not None and self.run_text:
            return result_title(self.run_text, result.statement)
        return self.place.name

    def load_in_qgis(self, kind: str) -> None:
        """«Load into QGIS ▾»: the chosen result as «Copy» or «Connected» (re-runs the query)."""
        result = self.current_result
        if result is None or not result.statement.replayable or self._loader is None:
            return
        name = layer_name(self.load_menu, self._proposed_layer_name())
        sql = self._result_sql(result, connected=kind == CONNECTED)
        self._loader(sql, name, kind, database=result.database, rows=self.data.total)  # #172
        self.editor.setFocus()  # the keyboard returns to the editor: Ctrl+Enter keeps working (#139)

    # -- file -----------------------------------------------------------------------------------------

    def set_sql(self, text: str) -> None:
        """The SQL of «View SQL» (table tab) in a new query."""
        self.editor.setText(text)

    @property
    def modified(self) -> bool:
        return self.editor.text() != (self.saved_text or "") if self.place.path else bool(self.editor.text())

    def _text_changed(self) -> None:
        if self.editor.status.shown:  # the marks were for another text (#139)
            self.editor.status.clear()
            self.error_link.hide()
            self._error_at = None
        self._live_error = False
        self.changed.emit()
        self._syntax.start()
        if self.place.path:
            self._autosave.start()

    def save_if_saved(self) -> None:
        if self.place.path and self.modified:
            self._write(self.place.path)

    def save(self) -> bool:
        """Ctrl+S: to its file, or «Save as…» if it has none yet. When saving on purpose (not in the autosave,
        which would run while typing) trailing spaces are removed and a final newline is kept (#146,
        item 30)."""
        if not self.place.path:
            return self.save_as()
        self.tools.clean_for_save()
        return self._write(self.place.path)

    def save_as(self) -> bool:
        path = self._ask_path(tr("Save query"), _file_name(self.place.name) + ".sql", tr("SQL files (*.sql)"))
        if not path:
            return False
        if not path.lower().endswith(".sql"):
            path += ".sql"
        self.tools.clean_for_save()
        if not self._write(path):
            return False
        old = self.place
        self.place = Place(QUERY, Path(path).name, path=path)
        self.renamed.emit(old)
        return True

    def rename(self, name: str) -> str:
        """Double click on the tab name (#143, item 6). With a file, the `.sql` is renamed in the same folder;
        without one, only the name changes (proposed when saving). It never overwrites: if a file with that
        name exists, nothing changes. Returns the reason if it could not, or empty."""
        name = name.strip()
        if not name or name == self.place.name:
            return ""
        if any(ch in name for ch in '/\\:*?"<>|'):
            return tr("A file name cannot have / \\ : * ? < > | or quotes")
        old = self.place
        if old.path:
            source = Path(old.path)
            target = source.with_name(name if name.lower().endswith(".sql") else name + ".sql")
            same = target.exists() and target.resolve() == source.resolve()  # only case (Windows)
            if target.exists() and not same:
                return tr("«{}» already exists in that folder: the query keeps its name").format(target.name)
            self.save_if_saved()
            try:
                source.rename(target)
            except OSError as exc:
                return tr("The file could not be renamed: {}").format(exc.strerror or str(exc))
            self.place = Place(QUERY, target.name, path=str(target))
        else:
            self.place = Place(QUERY, name)
        self.renamed.emit(old)
        return ""

    def _write(self, path: str) -> bool:
        from geoduck.ui.notebook_store import write_text  # noqa: PLC0415 - atomic write (G7)

        text = self.editor.text()
        try:
            write_text(Path(path), text)
        except OSError as exc:
            self.say(tr("The query could not be saved: {}").format(exc.strerror or str(exc)))
            return False
        self.saved_text = text
        self.changed.emit()
        self.say(tr("Query saved in {}").format(Path(path).name))
        return True

    def _file_dialog(self, title: str, name: str, pattern: str) -> str:
        folder = str(Path(self.place.path).parent) if self.place.path else str(Path.home())
        if title == tr("Save query") or title == tr("Export"):
            path, _ = QFileDialog.getSaveFileName(self, title, str(Path(folder) / name), pattern)
        else:
            path, _ = QFileDialog.getOpenFileName(self, title, folder, pattern)
        return path

    # -- state and events -----------------------------------------------------------------------------

    def _render_state(self) -> None:
        state = self._coordinator.state
        ready = state is SessionState.READY
        for widget in (self.run_button, self.base):
            widget.setEnabled(ready and self.run is None)
        self.statement_action.setEnabled(ready and self.run is None)
        running = self.run is not None
        self._escape.setEnabled(running)
        self.stop_button.setEnabled(running and state is SessionState.BUSY)
        for widget in (self.export_button, self.load_button, self.detail_button):
            widget.setVisible(not running)  # while running there are no rows to copy or export (#143)
        usable = (
            self.current_result is not None
            and self.view.current == RESULT
            and ready
            and self.current_result.statement.replayable
        )
        self.export_button.setEnabled(usable)
        self.load_button.setEnabled(usable and self._loader is not None)
        if hasattr(self, "range_label"):
            self._update_range(self.current_result if self.view.current == RESULT else None)

    def _on_event(self, event: AppEvent) -> None:
        if self._closed:
            return
        if isinstance(event, StatementFinished):
            self._statement(event)
        elif isinstance(event, (ScriptFinished, ScriptRejected)):
            self._finished(event)
        elif isinstance(event, ConfirmationNeeded):
            self._confirm(event)
        elif isinstance(event, SessionStateChanged):
            if event.current is SessionState.DISCONNECTED:
                self.run = None  # the session closed: the run will not finish
                self._stop_running()
            self._render_state()
        elif isinstance(event, (ColumnsListed, VocabularyChanged)):
            if self.completer is not None:
                self.completer.refresh()  # the columns or words the list was waiting for arrived
        elif isinstance(event, CatalogChanged):
            with contextlib.suppress(Exception):
                self._coordinator.vocabulary()  # requested now, so the autocompletion has it in time
            self.show_databases(event.catalog)
        elif isinstance(event, PreviewsInvalidated) and self.view.current == RESULT:
            self._show_grid()
        elif isinstance(event, (SpatialChecked, SpatialActivated, SpatialActivationFailed)):
            self._on_spatial(event)

    def _on_spatial(self, event: AppEvent) -> None:
        """The answer to a card's «Load «spatial»…»: load, or say how it ended."""
        if not getattr(self, "_loading_extension", False):
            return
        if isinstance(event, SpatialChecked):
            if event.loaded:
                self._loading_extension = False
                self.say(tr("«spatial» is already loaded: run the query again"))
                return
            try:
                self._coordinator.activate_spatial(install=not event.installed)
            except GeoDuckError as exc:
                self._loading_extension = False
                self.say(exc.message)
        elif isinstance(event, SpatialActivated):
            self._loading_extension = False
            self.say(tr("«spatial» is loaded: run the query again"))
        elif isinstance(event, SpatialActivationFailed):
            self._loading_extension = False
            self.say(tr("«spatial» could not be loaded: {}").format(event.message))

    def close_page(self) -> None:
        """The tab closes: stops listening; anything pending is saved to its file."""
        self._closed = True
        self._autosave.stop()
        self._save_clock.stop()
        self.forget_saved()
        self.save_if_saved()
        self._unsubscribe()


class _EditorMenu(QObject):
    """Right-click in the editor: on top «▶ Run · line N» and «Run all (N statements)»; below, the editor's
    usual menu (undo, cut, copy, paste…)."""

    def __init__(self, page: QueryPage) -> None:
        super().__init__(page)
        self._page = page
        #: The last menu shown (for the tests).
        self.menu: QMenu | None = None

    def build(self) -> QMenu:
        page = self._page
        editor = page.editor
        standard = getattr(editor, "createStandardContextMenu", None)
        menu = standard() if standard is not None else None
        if menu is None:
            menu = QMenu(editor)
        first = menu.actions()[0] if menu.actions() else None
        run = QAction(page.run_button.accessibleName() + "\tCtrl+Enter", menu)
        run.setEnabled(page.run_button.isEnabled())
        run.triggered.connect(lambda: page.execute(RunScope.ALL))
        menu.insertAction(first, run)
        menu.insertAction(first, page.statement_action)
        if first is not None:
            menu.insertSeparator(first)
        self._editing(menu, page)
        self.menu = menu
        return menu

    @staticmethod
    def _editing(menu: QMenu, page: QueryPage) -> None:
        """The editor tools with their shortcut (#146, item 30: shortcuts show in the menu)."""
        tools = page.tools
        menu.addSeparator()
        for text, key, slot in (
            (tr("Find…"), "find", lambda: page.find_bar.open(replace=False)),
            (tr("Replace…"), "replace", lambda: page.find_bar.open(replace=True)),
            (tr("Go to line…"), "line", page.find_bar.open_line),
            (tr("Comment or uncomment"), "comment", tools.toggle_comment),
            (tr("Format SQL"), "format", tools.format),
            (tr("Upper or lower case"), "upper", tools.toggle_case),
            (tr("Show parameters"), "params", tools.show_parameters),
        ):
            action = QAction(text + "\t" + SHORTCUTS[key], menu)
            action.triggered.connect(lambda _c=False, f=slot: f())
            menu.addAction(action)
        menu.addSeparator()
        wrap = QAction(tr("Wrap long lines") + "\t" + SHORTCUTS["wrap"], menu)
        wrap.setCheckable(True)
        wrap.setChecked(tools.wrap)
        wrap.toggled.connect(tools.set_wrap)
        menu.addAction(wrap)
        upper = QAction(tr("Keywords in upper case while typing"), menu)
        upper.setCheckable(True)
        upper.setChecked(tools.upper_keywords)
        upper.toggled.connect(tools.set_upper_keywords)
        menu.addAction(upper)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.ContextMenu:
            self.build().popup(event.globalPos())
            return True
        return False


def _file_name(title: str) -> str:
    """File name from a title («Usage by town» → «Usage by town»), without characters that
    file systems do not allow."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in title).strip(" .")
    return Path(cleaned or "query").stem


class _DoubleClicks(QObject):
    """Double click on the «Result» bar: collapses or opens the result (#144, item 10)."""

    def __init__(self, toggle: Callable[[], None]) -> None:
        super().__init__()
        self._toggle = toggle

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self._toggle()
            return True
        return False


#: The result height, remembered between sessions (#144, item 10).
RESULT_HEIGHT_KEY = "geoduck/pro/result_height"


def _saved_result_height() -> int:
    from qgis.core import QgsSettings  # noqa: PLC0415

    try:
        value = int(QgsSettings().value(RESULT_HEIGHT_KEY, 400))
    except (TypeError, ValueError):
        value = 400
    return value if 80 <= value <= 4000 else 400


def _save_result_height(height: int) -> None:
    from qgis.core import QgsSettings  # noqa: PLC0415

    QgsSettings().setValue(RESULT_HEIGHT_KEY, int(height))
