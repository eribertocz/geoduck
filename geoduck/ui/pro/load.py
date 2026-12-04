# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro «Load into QGIS ▾» (workspace-pro-spec §7; GD-WSP-006; AT-WSP-007).

Two options, in plain language: **Copy** (fast, independent of DuckDB) and **Connected** (live, editable in
DuckDB). One click loads; only what is missing is asked:

- «Copy» is the quick Copy (GeoPackage in `/vsimem`, ADR-0012); if GDAL does not allow it, the in-memory
  Copy, without asking. The user never chooses between the two.
- Every geometry of the query is loaded (one layer per column, spatial-spec §7); with several families in a
  Copy, one layer per family.
- The CRS comes from the column (`GEOMETRY('EPSG:4326')`). **Only if one lacks it**, a small window asks
  for one for all (with the option to choose per column); cancelling it loads nothing.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

from qgis.core import QgsCoordinateReferenceSystem
from qgis.PyQt.QtCore import QPoint, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from geoduck.app.events import (
    AppEvent,
    LoadFailed,
    LoadFinished,
    LoadPrepared,
    LoadPrepareFailed,
    LoadProgressed,
    LoadStarted,
)
from geoduck.domain.bridge_types import LoadPlan
from geoduck.domain.errors import ErrorCode, GeoDuckError
from geoduck.domain.i18n import number as number_text
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest
from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons, style
from geoduck.ui.pro.grid import flash_check
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import Colors
from geoduck.ui.pro.widgets import button, label

COPY, CONNECTED = "copy", "connected"


def TEMPORARY_TEXT() -> str:  # noqa: N802 - a fixed text, translated when requested
    return tr("Temporary tables disappear when the session closes: they only load as a Copy.")


def is_temporary(databases: list[str]) -> bool:
    """One of the databases is the session's temporary-table database."""
    return any(d.lower() == "temp" for d in databases)


#: «More options…» (E6b): the same load, with the options window first.
OPTIONS = "options"

#: Column → chosen CRS (authid or WKT; "" = no CRS). `None`: the user cancelled.
AskCrs = Callable[[list[str], QWidget], "dict[str, str] | None"]
#: (plan, name, initial mode, window) → what was chosen in «More options…» or None (cancelled).
AskOptions = Callable[[LoadPlan, str, int, QWidget], "dict[str, Any] | None"]


def copy_mode(availability: dict[LoadMode, str | None]) -> LoadMode:
    """The «Copy»: the quick one if GDAL allows it; otherwise the memory one (automatic fallback, §7)."""
    return LoadMode.SNAPSHOT if availability.get(LoadMode.SNAPSHOT) is None else LoadMode.MEMORY


def unknown_crs(plan: LoadPlan) -> list[str]:
    """Geometry columns without a declared CRS, or with one QGIS does not recognise."""
    columns = plan.geometries or ((plan.geometry,) if plan.geometry is not None else ())
    return [
        column.name
        for column in columns
        if not column.declared_crs or not QgsCoordinateReferenceSystem(column.declared_crs).isValid()
    ]


def build_request(
    plan: LoadPlan,
    sql: str,
    name: str,
    mode: LoadMode,
    overrides: dict[str, str],
    *,
    source: tuple[str, str, str] | None = None,
    source_kind: str | None = None,
    database: str | None = None,
    options: dict[str, Any] | None = None,
    expected_rows: int | None = None,
) -> LoadRequest:
    """The one-click load: every geometry, with the chosen CRS where it was missing. With `options` («More
    options…»), the chosen geometries, the WKB/WKT columns, «Reproject to…» and «Split by type»."""
    columns = [c.name for c in (plan.geometries or ((plan.geometry,) if plan.geometry is not None else ()))]
    if options is not None:
        columns = list(options["geometries"])
    geometry = columns[0] if columns else None
    return LoadRequest(
        sql=sql,
        mode=mode,
        layer_name=name,
        geometry=geometry,
        crs_override=overrides.get(geometry) if geometry is not None else None,
        source=source,
        source_kind=source_kind,
        database=database,
        geometries=tuple(columns) if len(columns) > 1 else (),
        crs_overrides=tuple(overrides.items()),
        split_families=True,
        formats=tuple(options["formats"]) if options else (),
        reproject_to=options["reproject_to"] if options else None,
        separate_types=bool(options and options["separate_types"]),
        expected_rows=expected_rows,
    )


def mode_text(mode: LoadMode) -> str:
    return tr("Connected") if mode is LoadMode.CONNECTED else tr("Copy (mode)")


def finished_headline(report: LoadReport) -> str:
    """The notice's first line: what was added and in which direction (DuckDB → QGIS)."""
    if len(report.layers) > 1:  # one layer per geometry (spatial-spec §7)
        names = ", ".join(f"«{name}»" for _, name in report.layers)
        return tr("Layers {} added to QGIS from GeoDuck").format(names)
    return tr("Layer «{}» added to QGIS from GeoDuck").format(report.layer_name)


def finished_detail(report: LoadReport) -> str:
    """How it was loaded and how many features."""
    rows = number_text(report.rows)
    if len(report.layers) > 1:
        count = tr("{} features each") if report.rows_each else tr("{} features in total")
    else:
        count = tr("{} features")
    return f"{mode_text(report.mode)} · {count.format(rows)}"


def finished_title(report: LoadReport) -> str:
    """The layer (or layers), how it was loaded and how many features, on one line."""
    return f"{finished_headline(report)} · {finished_detail(report)}"


def finished_lines(report: LoadReport) -> list[str]:
    """The notice, one idea per line: what and in which direction; how and how many; source; access;
    warnings."""
    lines = [finished_headline(report), finished_detail(report)]
    if report.origin:
        lines.append(tr("Source: {}").format(report.origin))
        if report.access:
            lines.append(tr("Access: ") + report.access)
    if report.warnings:
        lines.append("⚠ " + "; ".join(report.warnings))
    return lines


def finished_text(report: LoadReport) -> str:
    """The full notice on one line (footer): also the source and the access (decision of 2026-11-02)."""
    return " · ".join(finished_lines(report))


class _Row(QFrame):
    """A menu option: icon, title and a line that explains it; click or Enter chooses it."""

    picked = pyqtSignal()

    def __init__(self, icon: str, title: str, text: str, colors: Colors) -> None:
        super().__init__()
        self.setProperty("pro", "menu-row")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{title}: {text}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 14, 8)
        row.setSpacing(10)
        glyph = QLabel()
        glyph.setPixmap(icons.pixmap(icon, colors.muted, 18))
        row.addWidget(glyph)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        name = label(title)
        name.setFont(ui_font(bold=True))
        texts.addWidget(name)
        texts.addWidget(label(text, "muted"))
        row.addLayout(texts, 1)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit()


def load_menu(
    parent: QWidget,
    colors: Colors,
    pick: Callable[[str], None],
    *,
    title: str = "",
    more: bool = False,
    name: Callable[[], str] | None = None,
    rename: Callable[[], None] | None = None,
    temporary: bool = False,
) -> QMenu:
    """«Load into QGIS ▾»: «Copy» and «Connected», each with its one-line explanation. With `title` (tables
    dropped on the map, E5), a header on top («3 tables · how to load them?»). With `more` (E6b), a discreet
    «More options…» line at the end that calls `pick(OPTIONS)`.

    #148, item 15: with `name` (a table or a result), on top the **layer name in QGIS**, already filled with
    what `name()` proposes when the menu opens (Enter = Copy; `menu.name_edit`); with several geometries, the
    name is the prefix («Consumo · geom»). With `rename` (several tables), «Names: the tables' · Rename…»,
    which opens the single dialog."""
    menu = QMenu(parent)
    menu.setProperty("pro", "load-menu")
    menu.name_edit = None  # type: ignore[attr-defined]
    if title:
        head = QWidgetAction(menu)
        caption = label(title, "section")
        caption.setContentsMargins(10, 6, 10, 4)
        head.setDefaultWidget(caption)
        head.setEnabled(False)
        menu.addAction(head)
    if name is not None:
        menu.name_edit = _name_field(menu, name, lambda: (pick(COPY), menu.close()))  # type: ignore[attr-defined]
    if rename is not None:
        _rename_row(menu, rename)
    copy_text = tr("Copies the data into QGIS memory; it no longer depends on the database")
    connected_text = tr("Reads straight from the database without copying; edits are saved in the database")
    if temporary:
        connected_text = TEMPORARY_TEXT()
    for kind, icon, mode, text in (
        (COPY, "layers", tr("Copy (mode)"), copy_text),
        (CONNECTED, "database", tr("Connected"), connected_text),
    ):
        row = _Row(icon, mode, text, colors)
        action = QWidgetAction(menu)
        if kind == CONNECTED and temporary:  # #183: a temporary table disappears with the session
            row.setEnabled(False)
            action.setEnabled(False)
        action.setDefaultWidget(row)
        action.setText(mode)
        action.triggered.connect(lambda _c=False, k=kind: pick(k))
        row.picked.connect(action.trigger)
        row.picked.connect(menu.close)
        menu.addAction(action)
    if more:
        menu.addSeparator()
        extra = menu.addAction(tr("More options…"))
        extra.setObjectName("geoduckLoadOptions")
        extra.setToolTip(tr("Choose geometries, use a WKB/WKT column, reproject or separate by type"))
        extra.triggered.connect(lambda _c=False: pick(OPTIONS))
    return menu


def layer_name(menu: QMenu, proposed: str) -> str:
    """The name typed on top of the menu (#148), or the proposed one if there is no field or it was left
    empty."""
    edit = getattr(menu, "name_edit", None)
    text = edit.text().strip() if edit is not None else ""
    return text or proposed


def _name_field(menu: QMenu, name: Callable[[], str], enter: Callable[[], Any]) -> QLineEdit:
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(10, 8, 10, 6)
    column.setSpacing(4)
    column.addWidget(label(tr("Layer name in QGIS"), "muted"))
    edit = QLineEdit()
    edit.setAccessibleName(tr("Layer name in QGIS"))
    edit.setToolTip(tr("With several geometries, the name is the prefix: «{0} · geom»").format(tr("name")))
    column.addWidget(edit)
    hint = label(tr("Proposed: the name of the tab (or of the table). Edit it or leave it."), "faint")
    hint.setWordWrap(True)
    column.addWidget(hint)
    action = QWidgetAction(menu)
    action.setDefaultWidget(box)
    menu.addAction(action)
    menu.addSeparator()
    edit.returnPressed.connect(enter)  # Enter = Copy

    def opened() -> None:
        edit.setText(name())
        edit.selectAll()
        QTimer.singleShot(0, edit.setFocus)

    menu.aboutToShow.connect(opened)
    return edit


def _rename_row(menu: QMenu, rename: Callable[[], None]) -> None:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(10, 6, 10, 6)
    row.setSpacing(8)
    row.addWidget(label(tr("Names: those of the tables"), "muted"), 1)
    change = button(tr("Change names…"), "link")
    change.clicked.connect(lambda _c=False: (menu.close(), rename()))
    row.addWidget(change)
    action = QWidgetAction(menu)
    action.setDefaultWidget(box)
    menu.addAction(action)
    menu.addSeparator()


def popup_under(menu: QMenu, anchor: QWidget) -> None:
    menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height() + 2)))


class CrsDialog(QDialog):
    """«N layers without CRS»: one CRS for all, or one per column if expanded."""

    def __init__(self, columns: list[str], parent: QWidget | None = None) -> None:
        from qgis.gui import QgsProjectionSelectionWidget  # noqa: PLC0415

        super().__init__(parent)
        style.apply(self)
        self.setWindowTitle(tr("GeoDuck"))
        self.columns = columns
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 16)
        box.setSpacing(10)
        title = (
            tr("1 geometry has no CRS")
            if len(columns) == 1
            else tr("{} geometries have no CRS").format(len(columns))
        )
        box.addWidget(label(title, "title"))
        note = label(
            tr("Choose one so that QGIS places them on the map. Without a CRS they load anyway."), "muted"
        )
        note.setWordWrap(True)
        box.addWidget(note)

        def selector() -> Any:
            widget = QgsProjectionSelectionWidget()
            widget.setOptionVisible(QgsProjectionSelectionWidget.CrsOption.CrsNotSet, True)
            widget.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
            return widget

        self.common = selector()
        box.addWidget(self.common)
        self.each: dict[str, Any] = {}
        if len(columns) > 1:
            self.one_by_one = button(tr("Choose one per geometry…"), "ghost")
            self.per_column = QWidget()
            grid = QVBoxLayout(self.per_column)
            grid.setContentsMargins(0, 0, 0, 0)
            for column in columns:
                row = QHBoxLayout()
                row.addWidget(label(column, "mono"))
                widget = selector()
                self.each[column] = widget
                row.addWidget(widget, 1)
                grid.addLayout(row)
            self.per_column.hide()
            self.one_by_one.clicked.connect(self._one_by_one)
            box.addWidget(self.one_by_one, 0, Qt.AlignmentFlag.AlignLeft)
            box.addWidget(self.per_column)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = button(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        load = button(tr("Load"), "primary")
        load.setDefault(True)
        load.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(load)
        box.addLayout(actions)
        self.setMinimumWidth(460)

    def _one_by_one(self) -> None:
        crs = self.common.crs()
        for widget in self.each.values():
            widget.setCrs(crs)
        self.common.hide()
        self.one_by_one.hide()
        self.per_column.show()

    def choice(self) -> dict[str, str]:
        found = {}
        for column in self.columns:
            widget = self.each[column] if self.each and self.per_column.isVisible() else self.common
            crs = widget.crs()
            found[column] = (crs.authid() or crs.toWkt()) if crs.isValid() else ""
        return found

    @staticmethod
    def ask(columns: list[str], parent: QWidget) -> dict[str, str] | None:
        dialog = CrsDialog(columns, parent)
        return dialog.choice() if dialog.exec() == QDialog.DialogCode.Accepted else None


def _ask_options(plan: LoadPlan, name: str, kind_index: int, parent: QWidget) -> dict[str, Any] | None:
    from geoduck.ui.pro.load_options import LoadOptionsDialog  # noqa: PLC0415 - only when requested

    return LoadOptionsDialog.ask(plan, name, kind_index, parent)


class QuickLoad:
    """One-click load: requests the plan, asks for the CRS only if missing and loads. Reports through
    `notify`.

    Several tables at once (dropped on the map, E5): all the plans are requested, the missing CRS is asked
    **only once** for all, and they load one after another (the session loads one at a time)."""

    def __init__(
        self,
        coordinator: Any,
        parent: QWidget,
        notify: Callable[[str], None],
        ask_crs: AskCrs | None = None,
        ask_options: AskOptions | None = None,
    ) -> None:
        self._coordinator = coordinator
        self._ask_options = ask_options
        self._parent = parent
        self._notify = notify
        self._ask_crs = ask_crs or CrsDialog.ask
        #: plan token → (batch, position in the batch)
        self._pending: dict[int, tuple[dict[str, Any], int]] = {}
        #: (load, batch, position in the batch), in order.
        self._queue: list[tuple[LoadRequest, dict[str, Any], int]] = []
        self._loads: set[int] = set()
        #: load id → (batch, position): to notify whoever watches the batch (the timeline, #148).
        self._jobs: dict[int, tuple[dict[str, Any], int]] = {}
        self._next_job: tuple[dict[str, Any], int] | None = None
        #: load id → its request: to load again as Connected if the Copy does not fit (#172).
        self._requests: dict[int, LoadRequest] = {}
        self._starting = False
        self.last_report: LoadReport | None = None
        #: Called with each finished load (E6: the notice with «Show on map»). If it returns True, it already
        #: notified (and the footer does not repeat the message, which would go stale).
        self.on_loaded: Callable[[LoadReport], bool] | None = None
        self._unsubscribe = coordinator.subscribe(self._on_event)

    def start(
        self,
        sql: str,
        name: str,
        kind: str,
        *,
        source: tuple[str, str, str] | None = None,
        source_kind: str | None = None,
        database: str | None = None,
        rows: int | None = None,
    ) -> None:
        """«Copy» or «Connected» of `sql` (a table or view with its `source`, or a query result with its
        `database`), with the layer name `name`. `rows`: the total already known (#172)."""
        job = {
            "sql": sql,
            "name": name,
            "source": source,
            "source_kind": source_kind,
            "database": database,
            "rows": rows,
        }
        self.start_many([job], kind)

    def start_many(self, jobs: list[dict[str, Any]], kind: str, *, watch: Any = None) -> None:
        """Several loads with the same mode. Each `job`: `sql`, `name` and, optionally, `source`,
        `source_kind` and `database` (as in `start`). With `OPTIONS` (a single load), the «More options…»
        window chooses. `watch` (the timeline, #148) gets `job_started(i, request)`, `job_progressed(i,
        rows)`, `job_finished(i, report)`, `job_failed(i, message, cancelled)` and `batch_stopped()`
        (cancelled while asking for the CRS or the options: nothing loads)."""
        modes = self._coordinator.load_modes()
        mode = LoadMode.CONNECTED if kind == CONNECTED else copy_mode(modes)
        reason = modes.get(mode)
        if reason is not None and kind != OPTIONS:
            self._notify(tr("Cannot load: ") + reason)
            if watch is not None:
                for index in range(len(jobs)):
                    watch.job_failed(index, reason, False)
            return
        batch: dict[str, Any] = {
            "jobs": jobs,
            "mode": mode,
            "plans": [None] * len(jobs),
            "waiting": 0,
            "options": kind == OPTIONS,
            "watch": watch,
        }
        for index, job in enumerate(jobs):
            try:
                token = self._coordinator.prepare_load(job["sql"], database=job.get("database"))
            except GeoDuckError as exc:
                self._notify(tr("Cannot load: ") + exc.message)
                if watch is not None:
                    watch.job_failed(index, exc.message, False)
                continue
            self._pending[token] = (batch, index)
            batch["waiting"] += 1

    def _prepared(self, token: int, plan: LoadPlan | None) -> None:  # noqa: PLR0912 - in order
        batch, index = self._pending.pop(token)
        batch["plans"][index] = plan
        batch["waiting"] -= 1
        if batch["waiting"]:
            return
        watch = batch.get("watch")
        ready = [(job, found) for job, found in zip(batch["jobs"], batch["plans"], strict=True) if found]
        places = [i for i, found in enumerate(batch["plans"]) if found]
        if not ready:
            return
        options: dict[str, Any] | None = None
        if batch["options"]:  # «More options…»: the window first, with the plan already read
            job, found = ready[0]
            ask = self._ask_options or _ask_options
            options = ask(found, job["name"], 1 if batch["mode"] is LoadMode.CONNECTED else 0, self._parent)
            if options is None:
                if watch is not None:
                    watch.batch_stopped()
                return  # cancelled
            modes = self._coordinator.load_modes()
            batch["mode"] = LoadMode.CONNECTED if options["kind"] == CONNECTED else copy_mode(modes)
            reason = modes.get(batch["mode"])
            if reason is not None:
                self._notify(tr("Cannot load: ") + reason)
                return
        # the missing CRS, only once for all («table · column» if there are several tables)
        missing: list[tuple[int, str, str]] = []
        for i, (job, found) in enumerate(ready):
            unknown = unknown_crs(found)
            if options is not None:  # only the chosen ones; a WKB/WKT column never brings a CRS
                unknown = [c for c in unknown if c in options["geometries"]]
                unknown += [name for name, _fmt in options["formats"]]
            for column in unknown:
                missing.append((i, column, column if len(ready) == 1 else f"{job['name']} · {column}"))
        answer: dict[str, str] = {}
        if missing:
            chosen = self._ask_crs([text for _, _, text in missing], self._parent)
            if chosen is None:
                if watch is not None:
                    watch.batch_stopped()
                return  # cancelled: nothing loads
            answer = chosen
        for i, (job, found) in enumerate(ready):
            overrides = {column: answer[text] for j, column, text in missing if j == i and text in answer}
            request = build_request(
                found,
                job["sql"],
                (options or {}).get("name") or job["name"],
                batch["mode"],
                overrides,
                source=job.get("source"),
                source_kind=job.get("source_kind"),
                database=job.get("database"),
                options=options,
                expected_rows=job.get("rows"),
            )
            self._queue.append((request, batch, places[i]))
        self._next()

    def _next(self) -> None:
        """The next load in the queue, if the session is free (loads keep the session busy)."""
        if not self._queue or self._loads:
            return
        request, batch, index = self._queue.pop(0)
        self._starting = True  # `LoadStarted` arrives before `load` returns its id
        self._next_job = (batch, index)
        try:
            load_id = self._coordinator.load(request)
            self._loads.add(load_id)
            self._jobs[load_id] = (batch, index)
        except GeoDuckError as exc:
            self._notify(tr("Cannot load: ") + exc.message)
            self._tell(batch, "job_failed", index, exc.message, False)
            QTimer.singleShot(0, self._next)
        finally:
            self._starting = False
            self._next_job = None

    @staticmethod
    def _tell(batch: dict[str, Any] | None, what: str, *args: Any) -> None:
        watch = batch.get("watch") if batch is not None else None
        if watch is not None:
            getattr(watch, what)(*args)

    def _job(self, load_id: int) -> tuple[dict[str, Any] | None, int]:
        return self._jobs.get(load_id, (None, -1))

    def _on_event(self, event: AppEvent) -> None:
        if isinstance(event, LoadPrepared) and event.token in self._pending:
            self._prepared(event.token, event.plan)
        elif isinstance(event, LoadPrepareFailed) and event.token in self._pending:
            self._notify(tr("Cannot load: ") + event.message)
            batch, index = self._pending[event.token]
            self._tell(batch, "job_failed", index, event.message, False)
            self._prepared(event.token, None)
        elif isinstance(event, LoadStarted) and (self._starting or event.load_id in self._loads):
            self._loads.add(event.load_id)
            if self._next_job is not None:
                self._jobs[event.load_id] = self._next_job
            self._requests[event.load_id] = event.request
            batch, index = self._job(event.load_id)
            self._tell(batch, "job_started", index, event.request)
            self._notify(tr("Loading «{}»…").format(event.request.layer_name))
        elif isinstance(event, LoadProgressed) and event.load_id in self._loads:
            batch, index = self._job(event.load_id)
            self._tell(batch, "job_progressed", index, event.rows)
        elif isinstance(event, LoadFinished) and event.load_id in self._loads:
            self._loads.discard(event.load_id)
            batch, index = self._jobs.pop(event.load_id, (None, -1))
            self._requests.pop(event.load_id, None)
            self.last_report = event.report
            self._tell(batch, "job_finished", index, event.report)
            shown = self.on_loaded(event.report) if self.on_loaded is not None else False
            self._notify("" if shown else finished_text(event.report))
            QTimer.singleShot(0, self._next)  # once the session is ready again
        elif isinstance(event, LoadFailed) and event.load_id in self._loads:
            self._loads.discard(event.load_id)
            batch, index = self._jobs.pop(event.load_id, (None, -1))
            request = self._requests.pop(event.load_id, None)
            if (
                event.code is ErrorCode.MEMORY_BUDGET
                and request is not None
                and self._as_connected(request, event.message, batch, index)
            ):
                return
            self._tell(batch, "job_failed", index, event.message, event.cancelled)
            if event.cancelled:
                for _request, other, position in self._queue:  # «Cancel» stops the whole batch
                    self._tell(other, "job_failed", position, "", True)
                self._queue.clear()
            self._notify(
                tr("Loading cancelled.") if event.cancelled else tr("Loading error: ") + event.message
            )
            QTimer.singleShot(0, self._next)

    def _as_connected(
        self, request: LoadRequest, message: str, batch: dict[str, Any] | None, index: int
    ) -> bool:
        """#172: the Copy does not fit in memory. If «Connected» is possible, it is offered (two buttons);
        with «Load as Connected» the same layer goes back first in the queue (True). If not possible or
        cancelled, False."""
        if request.mode is LoadMode.CONNECTED or self._coordinator.load_modes().get(LoadMode.CONNECTED):
            return False
        if not ASK_CONNECTED(request.layer_name, message):
            return False
        retry = dataclasses.replace(request, mode=LoadMode.CONNECTED, reproject_to=None, expected_rows=None)
        if batch is not None:
            self._queue.insert(0, (retry, batch, index))
        else:
            self._queue.insert(0, (retry, {"jobs": [], "watch": None}, index))
        self._notify(tr("Loading «{}» as Connected…").format(request.layer_name))
        QTimer.singleShot(0, self._next)
        return True

    def detach(self) -> None:
        self._queue.clear()
        self._unsubscribe()


def flash_copied(widget: QPushButton, colors: Colors, text: str) -> None:
    """The «Export» button turns to ✓ for a few seconds, with «Copied: N rows» in view, and goes back."""
    widget.setProperty("copied", text)
    flash_check(widget, colors, "export", 16, text)


def _menu_heading(menu: QMenu, text: str) -> None:
    """The grey title of a menu group (not selectable)."""
    caption = label(text.upper(), "faint")
    caption.setContentsMargins(12, 6, 12, 2)
    head = QWidgetAction(menu)
    head.setDefaultWidget(caption)
    head.setEnabled(False)
    menu.addAction(head)


def export_menu(
    parent: QWidget, on_pick: Callable[[Any], None], on_copy: Callable[[str], None] | None = None
) -> QMenu:
    """«Export ▾»: first «Copy to clipboard» (TSV or CSV, the whole result with headers), then «Save to file»:
    Parquet, GeoPackage, CSV and FlatGeobuf in view; the rest in «More formats ▸». Each option says in its
    tooltip what will happen. DuckDB writes everything, never QGIS."""
    from geoduck.domain.export import ExportFormat  # noqa: PLC0415

    menu = QMenu(parent)
    menu.setToolTipsVisible(True)
    if on_copy is not None:
        _menu_heading(menu, tr("Copy to clipboard"))
        for fmt, title, note in (
            ("tsv", "TSV", tr("For Excel and Google Sheets")),
            ("csv", "CSV", tr("Comma-separated")),
        ):
            action = menu.addAction(f"{title}\t{note}", lambda f=fmt: on_copy(f))
            action.setData("copy:" + fmt)
            action.setToolTip(tr("The whole result, with headers"))
        menu.addSeparator()
        _menu_heading(menu, tr("Save to file"))
    more = QMenu(tr("More formats"), menu)
    more.setToolTipsVisible(True)
    for fmt in ExportFormat:
        target = menu if fmt.main else more
        text = ("⚡ " if fmt.fast else "") + fmt.label + "…"
        action = target.addAction(text, lambda f=fmt: on_pick(f))
        action.setData(fmt.value)
        action.setToolTip(fmt.note)
    menu.addSeparator()
    menu.addMenu(more)
    return menu


def SPATIAL_MISSING() -> str:  # noqa: N802 - a fixed text, translated when requested
    """#193: `spatial` is not loaded (it could not be installed at start, e.g. without internet)."""
    return tr("The «spatial» extension is required for spatial analysis. It could not be installed.")


def confirm_connected(name: str, message: str) -> bool:
    """#172: a Copy that does not fit in memory. Two buttons (interface principles): «Cancel» and «Load as
    Connected», which copies nothing. `message` says how much it would take and how much is free."""
    from qgis.PyQt.QtWidgets import QApplication, QMessageBox  # noqa: PLC0415

    box = QMessageBox(QApplication.activeWindow())
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("GeoDuck"))
    box.setText(tr("«{0}» does not fit as a Copy").format(name))
    box.setInformativeText(
        f"{message} {tr('As Connected, QGIS reads the data straight from the database, without copying it.')}"
    )
    box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    go = box.addButton(tr("Load as Connected"), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(go)
    box.exec()
    return box.clickedButton() is go


#: #172's question when the Copy does not fit (the tests replace it).
ASK_CONNECTED: Callable[[str, str], bool] = confirm_connected


def export_query(  # noqa: PLR0917 - an action with its full context
    coordinator: Any,
    sql: str,
    database: str | None,
    name: str,
    fmt: Any,
    ask_path: Callable[[str, str, str], str],
    notify: Callable[[str], None],
) -> None:
    """«Export ▾»: the full query (not the preview), in the worker, always with DuckDB. A GDAL format uses
    `spatial`, loaded at start; if it were missing, it is tried again when exporting (#193)."""
    _export(coordinator, sql, database, name, fmt, ask_path, notify, allow_spatial=fmt.needs_spatial)


def _export(  # noqa: PLR0917 - an action with its full context
    coordinator: Any,
    sql: str,
    database: str | None,
    name: str,
    fmt: Any,
    ask_path: Callable[[str, str, str], str],
    notify: Callable[[str], None],
    *,
    allow_spatial: bool,
) -> None:
    from pathlib import Path  # noqa: PLC0415

    from geoduck.domain.export import ExportRequest  # noqa: PLC0415

    suffix = fmt.suffix
    cleaned = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name).strip(" .") or "data"
    path = ask_path(tr("Export"), Path(cleaned).stem + suffix, fmt.pattern)
    if not path:
        return
    if not path.lower().endswith(suffix):
        path += suffix
    try:
        coordinator.export(ExportRequest(sql, path, fmt, database, allow_spatial=allow_spatial))
    except GeoDuckError as exc:
        notify(tr("Cannot export: ") + exc.message)
        return
    notify(tr("Exporting the full query to {0}…").format(Path(path).name))
