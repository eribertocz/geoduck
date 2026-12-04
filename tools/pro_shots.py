# SPDX-License-Identifier: GPL-2.0-or-later
"""Screenshots of the Workspace Pro structure (G9 · E2).

    QT_QPA_PLATFORM=offscreen python tools/pro_shots.py <folder>

With a real DuckDB session and sample data, in Spanish QGIS: window (light and dark), Ctrl+K, docked panel
and «no session». Writes `<screen>-<theme>-<qt>.png`. Preferences go to a dictionary, never to the QGIS
profile.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import QT_VERSION_STR, QCoreApplication
from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import QApplication, QVBoxLayout, QWidget

SAMPLE = """
CREATE TABLE customers AS SELECT range AS id, 'Customer ' || range AS name FROM range(10);
CREATE TABLE readings (id INTEGER, kwh DOUBLE);
CREATE TABLE meters (id INTEGER);
CREATE TABLE towns (code VARCHAR, name VARCHAR);
CREATE TABLE zones (id INTEGER);
CREATE VIEW usage_by_town AS SELECT * FROM towns;
CREATE VIEW readings_2025 AS SELECT * FROM readings;
CREATE SCHEMA sales;
CREATE TABLE sales.invoices (id INTEGER);
CREATE TABLE sales.clients (id INTEGER);
CREATE TEMP TABLE temp_result AS SELECT 1 AS x;
"""


class Store(dict):
    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, defaultValue)

    def setValue(self, key, value):  # noqa: N802
        self[key] = value


def wait(predicate, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise TimeoutError


def settle(seconds: float = 0.3) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def theme(dark: bool) -> None:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#16181d" if dark else "#f0f0f0"))
    QApplication.setPalette(palette)


def session(folder: Path):
    from geoduck.app.coordinator import SessionCoordinator
    from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
    from geoduck.domain.session import SessionState
    from geoduck.domain.sql import RunScope
    from geoduck.plugin import make_memory_engine
    from geoduck.ui.dispatcher import QtDispatcher

    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher())
    coordinator.start_memory_session()
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    path = folder / "db.duckdb"
    coordinator.attach_database(AttachRequest(str(path), AccessMode.READ_WRITE, OpenAction.CREATE_NEW, "db"))
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog.get("db") is not None)
    coordinator.execute_sql("USE db;\n" + SAMPLE + "USE memory;", RunScope.ALL)
    wait(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    wait(lambda: any(o.name == "zones" for o in coordinator.catalog.objects))
    return coordinator


def shoot(widget: QWidget, path: Path) -> None:
    settle()
    widget.grab().save(str(path))
    print(path)


def main() -> None:  # noqa: PLR0915 - all the screenshots, in order
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
    out.mkdir(parents=True, exist_ok=True)
    app = QgsApplication([], True)
    app.initQgis()
    settings = QgsSettings()
    settings.setValue("locale/overrideFlag", True)
    settings.setValue("locale/userLocale", "en_US")
    from geoduck.ui import i18n

    i18n.install()
    from geoduck.ui.pro.places import Place
    from geoduck.ui.pro.shell import DockHeader
    from geoduck.ui.pro.workspace import ProWorkspace

    qt = "qt" + QT_VERSION_STR[0]
    with tempfile.TemporaryDirectory() as tmp:
        coordinator = session(Path(tmp))
        for dark in (False, True):
            name = "dark" if dark else "light"
            theme(dark)
            store = Store()
            ws = ProWorkspace(coordinator, lambda: None, store)
            ws.resize(1440, 900)
            ws.show()
            ws.places.toggle_favorite(Place("table", "customers", "db", "main"))
            for table in ("readings", "customers"):
                ws.open_place(Place("table", table, "db", "main"))
            ws.new_query()
            ws.tabs.bar.setCurrentIndex(1)
            ws.notify("Database «db» opened")
            shoot(ws, out / f"window-{name}-{qt}.png")
            ws.command_palette.open()
            ws.command_palette.edit.setText("lec")
            shoot(ws, out / f"ctrl-k-{name}-{qt}.png")
            ws.command_palette.close_palette()
            if not dark:
                for index in reversed(range(len(ws.tabs))):
                    ws.tabs.close_tab(index)
                shoot(ws, out / f"no-tabs-{name}-{qt}.png")
                ws.open_place(Place("table", "customers", "db", "main"))
                dock = QWidget()
                dock.setObjectName("dock")
                box = QVBoxLayout(dock)
                box.setContentsMargins(0, 0, 0, 0)
                box.setSpacing(0)
                header = DockHeader(ws)
                box.addWidget(header)
                box.addWidget(ws, 1)
                ws.set_presentation(wide=False)
                dock.show()
                settle()
                dock.resize(420, 900)  # after showing it: when shown it keeps the width the workspace had
                shoot(dock, out / f"panel-{name}-{qt}.png")
            ws.detach_coordinator()
            ws.deleteLater()
        coordinator.shutdown(10)
        theme(False)
        from geoduck.app.coordinator import SessionCoordinator
        from geoduck.plugin import make_memory_engine
        from geoduck.ui.dispatcher import QtDispatcher

        idle = SessionCoordinator(make_memory_engine, QtDispatcher())
        ws = ProWorkspace(idle, lambda: None, Store())
        ws.resize(1440, 900)
        ws.show()
        shoot(ws, out / f"no-session-light-{qt}.png")
        ws.detach_coordinator()
        ws.close()
        ws.deleteLater()
    settings.remove("locale/overrideFlag")
    settings.remove("locale/userLocale")
    # widgets are deleted before closing QGIS: otherwise Python destroys them on exit and Qt 5 crashes
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    import gc

    gc.collect()
    app.exitQgis()
    # On return from `main`, Python would destroy its QGIS objects in the wrong order and Qt 5 crashes (it
    # does not affect the screenshots, already written): exit here, without that cleanup.
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
