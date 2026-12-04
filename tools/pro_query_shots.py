# SPDX-License-Identifier: GPL-2.0-or-later
"""Screenshots of Workspace Pro's query tab (G9 · E4a).

    QT_QPA_PLATFORM=offscreen python tools/pro_query_shots.py <folder>

With a real DuckDB session and sample SQL, in Spanish QGIS: result (light and dark), messages with an error
and GeoDuck without DuckDB started. Writes `query-<screen>-<theme>-<qt>.png`. Preferences go to a
dictionary and the recovery copy to a temporary folder, never to the QGIS profile.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import QT_VERSION_STR

from tools.pro_shots import Store, shoot, theme, wait

SETUP = """
CREATE TABLE municipalities AS SELECT * FROM (VALUES
  ('0201', 'El Alto'), ('0202', 'La Paz'), ('0203', 'Viacha'), ('0204', 'Achocalla'), ('0205', 'Mecapaca'),
  ('0206', 'Palca'), ('0207', 'Laja'), ('0208', 'Pucarani')) t(code, name);
CREATE TABLE readings AS SELECT
  lpad(((range % 8) + 201)::VARCHAR, 4, '0') AS code, DATE '2025-11-01' AS month,
  round(80 + (range * 37 % 200) / 1.3, 1) AS kwh FROM range(20000);
"""

SQL = """-- Average consumption per municipality, November
SELECT m.name,
       count(*)    AS meters,
       avg(l.kwh)  AS kwh_avg
FROM readings l
JOIN municipalities m USING (code)
WHERE l.month >= '2025-11-01'
GROUP BY ALL
ORDER BY kwh_avg DESC;
"""

ERRORS = """CREATE TABLE zones_draft AS SELECT 1 AS id;
SELECT kwh_month FROM readings;
SELECT 3;
"""


def main() -> None:  # noqa: PLR0915 - all the screenshots, in order
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
    out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("GEODUCK_RECOVERY_DIR", tempfile.mkdtemp())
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
    from geoduck.ui.pro.query_page import MESSAGES
    from geoduck.ui.pro.workspace import ProWorkspace

    qt = "qt" + QT_VERSION_STR[0]
    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher())
    coordinator.start_memory_session()
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    coordinator.execute_sql(SETUP, RunScope.ALL)
    wait(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    wait(lambda: any(o.name == "readings" for o in coordinator.catalog.objects))
    for dark in (False, True):
        name = "dark" if dark else "light"
        theme(dark)
        ws = ProWorkspace(coordinator, lambda: None, Store())
        ws.resize(1440, 900)
        ws.show()
        ws.new_query()
        page = ws.tabs.page(0)
        page.editor.setText(SQL)
        page.execute(RunScope.ALL)
        wait(lambda p=page: p.run is None and coordinator.state is SessionState.READY and p.results)
        shoot(ws, out / f"query-result-{name}-{qt}.png")
        if not dark:
            page.editor.setText(ERRORS)
            page.execute(RunScope.ALL)
            wait(lambda p=page: p.run is None and coordinator.state is SessionState.READY)
            page.view.set_current(MESSAGES)
            page._show_view(MESSAGES)
            shoot(ws, out / f"query-messages-{name}-{qt}.png")
        ws.detach_coordinator()
        ws.deleteLater()
    coordinator.shutdown(10)
    theme(False)
    idle = SessionCoordinator(make_memory_engine, QtDispatcher())
    ws = ProWorkspace(idle, lambda: None, Store())
    ws.resize(1440, 900)
    ws.show()
    shoot(ws, out / f"query-no-duckdb-light-{qt}.png")
    settings.remove("locale/overrideFlag")
    settings.remove("locale/userLocale")
    app.exitQgis()
    sys.stdout.flush()
    os._exit(0)  # like pro_shots: without PyQt5's cleanup on exit (Qt 5 crashes)


if __name__ == "__main__":
    main()
