# SPDX-License-Identifier: GPL-2.0-or-later
"""Screenshots of Workspace Pro's «Load into QGIS» (G9 · E4b).

    QT_QPA_PLATFORM=offscreen python tools/pro_load_shots.py <folder>

In Spanish QGIS: the table tab with «Export» and «Load into QGIS», its menu (Copy / Connected), the CRS
window (only if missing) and the notice when saving the project with copies.
Writes `load-<screen>-<qt>.png`.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import QgsApplication, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import QT_VERSION_STR

from tools.pro_shots import Store, settle, shoot, theme, wait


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
    from geoduck.ui.pro.load import CrsDialog
    from geoduck.ui.pro.places import Place
    from geoduck.ui.pro.project_copies import SaveCopiesDialog
    from geoduck.ui.pro.table_page import GRID
    from geoduck.ui.pro.workspace import ProWorkspace

    qt = "qt" + QT_VERSION_STR[0]
    theme(False)
    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher())
    coordinator.start_memory_session()
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    coordinator.execute_sql(
        "CREATE TABLE customers AS SELECT 100000 + range AS customer,"
        " 'CLIENT ' || range AS company_name,"
        " round(20 + range * 1.7, 1) AS usage_kwh,"
        " ('POINT (' || (-68.2 + range / 1000) || ' -16.5)')::GEOMETRY('OGC:CRS84') AS geom FROM range(500);",
        RunScope.ALL,
    )
    wait(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    wait(lambda: any(o.name == "customers" for o in coordinator.catalog.objects))
    ws = ProWorkspace(coordinator, lambda: None, Store())
    ws.resize(1440, 900)
    ws.show()
    ws.open_place(Place("table", "customers", "memory", "main"))
    page = ws.tabs.page(0)
    wait(lambda: page.body.currentIndex() == GRID and page.model.rowCount() > 0)
    page.set_detail_open(False)
    page.detail_button.setChecked(False)
    shoot(ws, out / f"load-table-{qt}.png")
    menu = page.load_menu
    menu.popup(page.load_button.mapToGlobal(page.load_button.rect().bottomLeft()))
    settle()
    shoot(menu, out / f"load-menu-{qt}.png")
    menu.close()
    # «More options…» (E6b): Copy with «Reproject to…» and Connected with «Split by type»
    from geoduck.app.events import LoadPrepared
    from geoduck.ui.pro.load_options import LoadOptionsDialog

    coordinator.execute_sql(
        "CREATE TABLE parcels AS SELECT range AS id,"
        " 'POLYGON ((0 0, 1 0, 1 1, 0 0))'::GEOMETRY('OGC:CRS84') AS geom,"
        " 'POINT (0.5 0.5)'::GEOMETRY AS centre, 'POINT (1 2)' AS wkt_origin FROM range(10);",
        RunScope.ALL,
    )
    wait(lambda: coordinator.state is SessionState.READY)
    plans: list = []
    unsubscribe = coordinator.subscribe(
        lambda e: plans.append(e.plan) if isinstance(e, LoadPrepared) else None
    )
    coordinator.prepare_load('SELECT * FROM "parcels"')
    wait(lambda: plans)
    unsubscribe()
    for index, name in ((0, "copy"), (1, "connected")):
        dialog = LoadOptionsDialog(plans[0], "parcels", index, ws)
        dialog.show()
        (dialog.reproject if index == 0 else dialog.separate).setChecked(True)
        settle()
        shoot(dialog, out / f"load-options-{name}-{qt}.png")
        dialog.close()
    crs = CrsDialog(["geom", "geom_centre"], ws)
    crs.show()
    shoot(crs, out / f"load-crs-{qt}.png")
    crs.close()
    layers = [QgsVectorLayer("Point?crs=EPSG:4326", name, "memory") for name in ("customers", "Query 1")]
    save = SaveCopiesDialog(layers, Path("/projects/usage_geoduck.gpkg"), ws)
    save.show()
    shoot(save, out / f"load-save-copies-{qt}.png")
    save.close()
    ws.detach_coordinator()
    coordinator.shutdown(10)
    settings.remove("locale/overrideFlag")
    settings.remove("locale/userLocale")
    app.exitQgis()


if __name__ == "__main__":
    main()
