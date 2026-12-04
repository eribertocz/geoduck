# SPDX-License-Identifier: GPL-2.0-or-later
"""Screenshots of «QGIS layers → DuckDB» (F-131) and of Workspace Pro dragging.

    QT_QPA_PLATFORM=offscreen python tools/pro_send_shots.py <folder>

In Spanish QGIS: the highlighted database on drop, the three steps (layers, where, progress and summary),
the footer line, the final notice with «×» and the mini menu when dropping tables on the map (the other
direction). Writes `add-<screen>-<qt>.png` and `send-drop-on-map-<qt>.png`.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import QT_VERSION_STR

from tools.pro_shots import Store, settle, shoot, theme, wait


def layer(name: str, kind: str, wkt: str, count: int) -> QgsVectorLayer:
    item = QgsVectorLayer(f"{kind}?crs=EPSG:4326&field=id:integer&field=name:string", name, "memory")
    feats = []
    for i in range(count):
        feature = QgsFeature(item.fields())
        feature.setAttributes([i, f"{name} {i}"])
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(feature)
    item.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(item)
    return item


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
    from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
    from geoduck.domain.session import SessionState
    from geoduck.plugin import make_memory_engine
    from geoduck.qgis_bridge.importer import LayerSender
    from geoduck.ui.dispatcher import QtDispatcher
    from geoduck.ui.i18n import tr
    from geoduck.ui.pro.drag import PlacesDropHandler
    from geoduck.ui.pro.places import TABLE, Place
    from geoduck.ui.pro.sidebar import DATABASE, ROLE
    from geoduck.ui.pro.widgets import lines_html
    from geoduck.ui.pro.workspace import ProWorkspace

    qt = "qt" + QT_VERSION_STR[0]
    theme(False)
    tmp = tempfile.mkdtemp()
    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher(), None, LayerSender())
    coordinator.start_memory_session()
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    request = AttachRequest(f"{tmp}/test.duckdb", AccessMode.READ_WRITE, OpenAction.CREATE_NEW, "test")
    coordinator.attach_database(request)
    wait(lambda: coordinator.state is SessionState.READY and coordinator.catalog.get("test") is not None)
    meters = layer("meters", "Point", "POINT (-68.13 -16.5)", 200000)
    network = layer("lv_network", "LineString", "LINESTRING (-68.1 -16.5, -68.2 -16.6)", 340)
    zones = layer("zones", "Polygon", "POLYGON ((-68.1 -16.5, -68.2 -16.5, -68.2 -16.6, -68.1 -16.5))", 48)
    clients = QgsVectorLayer("None?field=id:integer", "clients", "memory")
    QgsProject.instance().addMapLayer(clients)

    ws = ProWorkspace(coordinator, lambda: None, Store())
    ws.resize(1440, 900)
    ws.show()
    settle()
    tree = ws.sidebar.tree
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    base = next(i for i in items if (i.data(0, ROLE) or ("",))[0] == DATABASE and i.text(0) == "test")
    # Layers dragged over «test»: accent border and the footer says where they will go
    tree.drop_item = base
    tree.viewport().update()
    ws.notify(tr("Drop to send {0} layer(s) to «{1}»").format(3, "test"))
    settle()
    shoot(ws, out / f"add-drop-on-database-{qt}.png")
    tree.drop_item = None
    # 1. «Add QGIS layers to DuckDB…»: all the layers, grouped; those selected in QGIS, checked
    ws.add_layers([meters.id(), network.id(), zones.id()])
    flow = ws.to_duckdb
    window = flow.window
    settle(0.3)
    shoot(window, out / f"add-step1-{qt}.png")
    # 2. Where: the database, the schema and what will happen
    flow.next_button.click()
    wait(lambda: window.send_dialog is not None and window.send_dialog.target_ready)
    dialog = window.send_dialog
    dialog.destination.setCurrentIndex([d for d, _s in dialog.destinations].index("test"))
    wait(lambda: dialog.target_ready)
    flow._sync_add()
    settle(0.3)
    shoot(window, out / f"add-step2-{qt}.png")
    # 3. Progress layer by layer
    flow.add_button.click()
    big = next(i for i, state in enumerate(flow.states) if state["name"] == "meters")
    wait(lambda: flow.states[big]["state"] == "running" and flow.states[big]["rows"] > 0, 60)
    waiting = [i for i, state in enumerate(flow.states) if state["state"] == "waiting"]
    if waiting:
        flow.remove(waiting[-1])  # a layer removed while waiting
    settle(0.2)
    shoot(window, out / f"add-step3-{qt}.png")
    shoot(ws, out / f"add-footer-{qt}.png")
    wait(lambda: not flow.running, 120)
    settle(0.3)
    shoot(window, out / f"add-step3-ready-{qt}.png")
    window.hide()
    ws.toast(lines_html(flow.done_lines()), [(tr("Open"), lambda: None), (tr("Undo"), lambda: None)], 0)
    settle(0.4)
    shoot(ws, out / f"add-notice-{qt}.png")
    # DuckDB tables dropped on the map: the mini menu (the other direction)
    handler = PlacesDropHandler(lambda: ws)
    places = [Place(TABLE, name, "test", "main") for name in ("meters", "lv_network")]
    handler.show_menu(ws, places, ws.mapToGlobal(ws.rect().center()))
    settle()
    shoot(handler.menu, out / f"send-drop-on-map-{qt}.png")
    handler.menu.close()
    ws.detach_coordinator()
    coordinator.shutdown(10)
    sys.stdout.flush()
    os._exit(0)  # like pro_shots: without PyQt5's cleanup on exit


if __name__ == "__main__":
    main()
