# SPDX-License-Identifier: GPL-2.0-or-later
"""User guide screenshots (#150), with real GeoDuck and a sample session.

    QT_QPA_PLATFORM=offscreen python tools/guide_shots.py es|en

Writes `docs/guide/<language>/img/*.png` with QGIS in that language: no tabs, a table, a query with its
result and the warning before creating a spatial index. Preferences go to a dictionary, never to the QGIS
profile. They are regenerated when the interface changes.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("GEODUCK_SPATIAL", "0")
# without the machine's recovery copies (the «N queries were not saved…» notice would cover the shot)
os.environ["GEODUCK_RECOVERY_DIR"] = tempfile.mkdtemp(prefix="geoduck-guide-")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qgis.core import QgsApplication, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

SAMPLE = """
CREATE TABLE readings AS SELECT range AS id,
    CASE range % 3 WHEN 0 THEN 'South' WHEN 1 THEN 'North' ELSE 'Centre' END AS zone,
    round(120 + (range % 3) * 35 + (range * 7919) % 500 / 10.0, 1) AS kwh,
    DATE '2025-01-01' + (range % 365)::INTEGER AS date
    FROM range(1000000);
CREATE TABLE parcels AS SELECT range AS id, 'Parcel ' || range AS name FROM range(5000);
CREATE VIEW usage_by_zone AS
    SELECT zone, count(*) AS readings, avg(kwh) AS average FROM readings GROUP BY zone;
"""
QUERY = """SELECT zone, count(*) AS readings, round(avg(kwh), 1) AS average
FROM readings
GROUP BY zone
ORDER BY average DESC;"""
SIZE = (1100, 600)


class Store(dict):
    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, defaultValue)

    def setValue(self, key, value):  # noqa: N802
        self[key] = value


def wait(predicate, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise TimeoutError


def settle(seconds: float = 0.5) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def shoot(widget: QWidget, path: Path) -> None:
    settle()
    widget.grab().save(str(path))
    print(path)


def main() -> None:  # noqa: PLR0915 - the screenshots, in order
    lang = sys.argv[1] if len(sys.argv) > 1 else "en"
    out = ROOT / "docs" / "guide" / lang / "img"
    out.mkdir(parents=True, exist_ok=True)
    app = QgsApplication([], True)
    app.initQgis()
    settings = QgsSettings()
    settings.setValue("locale/overrideFlag", True)
    settings.setValue("locale/userLocale", "en_US")
    from geoduck.ui import i18n

    i18n.install()
    from geoduck.app.coordinator import SessionCoordinator
    from geoduck.domain.session import SessionState
    from geoduck.domain.sql import RunScope
    from geoduck.plugin import make_memory_engine
    from geoduck.ui.dispatcher import QtDispatcher
    from geoduck.ui.pro.places import Place
    from geoduck.ui.pro.query_page import QueryPage
    from geoduck.ui.pro.workspace import ProWorkspace

    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher())
    coordinator.start_memory_session()
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    coordinator.execute_sql(SAMPLE, RunScope.ALL)
    wait(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    wait(lambda: any(o.name == "usage_by_zone" for o in coordinator.catalog.objects))

    ws = ProWorkspace(coordinator, lambda: None, Store())
    ws.set_presentation(wide=True)
    ws.resize(*SIZE)
    ws.show()
    shoot(ws, out / "welcome.png")

    ws.open_place(Place("table", "readings", "memory", "main"))
    settle(1.5)
    shoot(ws, out / "table.png")

    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert isinstance(page, QueryPage)
    page.editor.setText(QUERY)
    page.execute(RunScope.ALL)
    wait(lambda: coordinator.state is SessionState.READY)
    settle(1.5)
    shoot(ws, out / "query.png")

    def grab_dialog() -> None:
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                widget.grab().save(str(out / "spatial-index.png"))
                print(out / "spatial-index.png")
                widget.reject()

    QTimer.singleShot(600, grab_dialog)
    ws._spatial_index_dialog("parcels", "memory", True)

    ws.detach_coordinator()
    ws.deleteLater()
    coordinator.shutdown(10)
    settings.remove("locale/overrideFlag")
    settings.remove("locale/userLocale")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
