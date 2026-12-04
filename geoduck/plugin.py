# SPDX-License-Identifier: GPL-2.0-or-later
"""Composition root: the only place that connects engine, application, infrastructure and UI (ADR-0010).

`duckdb` is imported lazily (inside the factories) so the plugin loads and shows the diagnostics even if
DuckDB or PyArrow are missing or fail to load (AT-BOOT-002).
"""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from typing import Any

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from geoduck.app.coordinator import SessionCoordinator
from geoduck.app.events import LoadFinished, PreviewsInvalidated, SessionStateChanged
from geoduck.app.ports import SessionEngine
from geoduck.domain.diagnostics import DiagnosticReport, SpatialProbe
from geoduck.infra.diagnostics import collect
from geoduck.ui.dispatcher import QtDispatcher
from geoduck.ui.i18n import tr
from geoduck.ui.map_view import MapView
from geoduck.ui.pro.drag import PlacesDropHandler
from geoduck.ui.pro.shell import ProController, migrate_settings
from geoduck.ui.pro.widgets import logo_icon
from geoduck.ui.pro.workspace import ProWorkspace, session_parts

_log = logging.getLogger("geoduck")

ICON = str(Path(__file__).resolve().parent / "resources" / "icon.svg")
UNLOAD_TIMEOUT_S = 10.0


def make_memory_engine() -> SessionEngine:
    from geoduck.engine.worker import SessionWorker  # noqa: PLC0415 - intentional deferred import

    return SessionWorker(":memory:")


def probe_spatial() -> SpatialProbe:
    from geoduck.engine.probe import probe_spatial as _probe  # noqa: PLC0415

    return _probe()


def run_diagnostics() -> DiagnosticReport:
    return collect(spatial_prober=probe_spatial)


def _vector_layer_type() -> Any:
    """Vector type for layer actions (3.34: `QgsMapLayerType`; 4.x: `Qgis.LayerType`)."""
    from qgis.core import Qgis  # noqa: PLC0415

    layer_type = getattr(Qgis, "LayerType", None)
    if layer_type is not None:
        return layer_type.Vector
    from qgis.core import QgsMapLayerType  # noqa: PLC0415

    return QgsMapLayerType.VectorLayer


class GeometryValidity:
    """«Diagnose geometries…» in the menu of layers loaded by GeoDuck (spatial-spec §9, E4).

    Joins the QGIS task (`qgis_bridge.validity`) with the dialog (`ui.validity_dialog`).
    """

    def __init__(self, iface: Any, on_message: Any) -> None:
        from qgis.core import QgsProject  # noqa: PLC0415

        from geoduck.ui.validity_dialog import ValidityDialog  # noqa: PLC0415

        self.iface = iface
        self._on_message = on_message
        self.dialog_factory: Any = ValidityDialog
        self.tasks: list[Any] = []  # live references while they run
        self.action = QAction(QIcon(ICON), tr("Diagnose geometries…"), iface.mainWindow())
        self.action.setObjectName("geoduckDiagnoseGeometries")
        self.action.triggered.connect(self.diagnose_active_layer)
        self._project = QgsProject.instance()
        self._layer_api = hasattr(iface, "addCustomActionForLayerType")
        if self._layer_api:
            iface.addCustomActionForLayerType(self.action, tr("GeoDuck"), _vector_layer_type(), False)
        self._project.layersAdded.connect(self._on_layers_added)

    def register(self, layer_ids: list[str]) -> None:
        """Layers GeoDuck has just loaded: the layer menu offers the diagnosis."""
        for layer_id in layer_ids:
            layer = self._project.mapLayer(layer_id)
            if layer is not None and self._layer_api:
                self.iface.addCustomActionForLayer(self.action, layer)

    def _on_layers_added(self, layers: list[Any]) -> None:
        from geoduck.qgis_bridge.provider import KEY  # noqa: PLC0415

        self.register([lyr.id() for lyr in layers if getattr(lyr, "providerType", lambda: "")() == KEY])

    def diagnose_active_layer(self) -> None:
        layer = self.iface.activeLayer() if hasattr(self.iface, "activeLayer") else None
        if layer is not None:
            self.diagnose(layer)

    def diagnose(self, layer: Any) -> Any:
        from geoduck.qgis_bridge.validity import DiagnoseTask  # noqa: PLC0415

        layer_id = layer.id()
        task = DiagnoseTask(layer, lambda result: self._diagnosed(layer_id, task, result))
        return self._start(task, tr("Diagnosing geometries of «{}»…").format(layer.name()))

    def _start(self, task: Any, message: str) -> Any:
        self.tasks.append(task)
        self._on_message(message)
        QgsApplication.taskManager().addTask(task)
        return task

    def _diagnosed(self, layer_id: str, task: Any, result: Any) -> None:
        if task in self.tasks:
            self.tasks.remove(task)
        layer = self._project.mapLayer(layer_id)
        if isinstance(result, BaseException) or layer is None:
            self._on_message(tr("Diagnosis not completed: ") + str(getattr(result, "message", result)))
            return
        layer.selectByIds(list(result.selected))
        self._on_message(
            tr("Diagnosis of «{}»: {} invalid, {} unreadable, {} without geometry, {} empty").format(
                result.layer_name, result.invalid, result.unreadable, result.null, result.empty
            )
        )
        dialog = self.dialog_factory(
            result, self.iface.mainWindow(), on_repair=lambda: self.repair(layer, result.invalid_fids)
        )
        dialog.exec()

    def repair(self, layer: Any, invalid_fids: tuple[int, ...]) -> Any:
        from geoduck.qgis_bridge.validity import RepairTask  # noqa: PLC0415

        task = RepairTask(layer, invalid_fids, lambda result: self._repaired(task, result))
        return self._start(task, tr("Repairing geometries of «{}» in a copy…").format(layer.name()))

    def _repaired(self, task: Any, result: Any) -> None:
        if task in self.tasks:
            self.tasks.remove(task)
        if isinstance(result, BaseException):
            self._on_message(tr("Repair not completed: ") + str(getattr(result, "message", result)))
            return
        self._on_message(result.message())

    def unload(self) -> None:
        import contextlib  # noqa: PLC0415

        with contextlib.suppress(TypeError, RuntimeError):
            self._project.layersAdded.disconnect(self._on_layers_added)
        if self._layer_api:
            self.iface.removeCustomActionForLayerType(self.action)
        self.action.deleteLater()


def selected_layer_ids(iface: Any) -> list[str]:
    """Layers chosen in the QGIS layers panel (several with Ctrl or Shift); if none, the active one."""
    view = iface.layerTreeView() if hasattr(iface, "layerTreeView") else None
    layers = list(view.selectedLayers()) if view is not None else []
    if not layers:
        active = iface.activeLayer() if hasattr(iface, "activeLayer") else None
        layers = [active] if active is not None else []
    return [layer.id() for layer in layers]


def brand_submenu(menu: Any) -> bool:
    """The GeoDuck logo in the «GeoDuck» submenu of `menu` (#142, item 24). Only ours: the rest of the QGIS
    menu is not touched (ADR-0011). Returns whether it found it."""
    name = tr("GeoDuck")
    for action in menu.actions():
        if action.menu() is not None and action.text().replace("&", "") == name:
            action.setIcon(QIcon(ICON))
            return True
    return False


class SendToDuckDB:
    """«Send to GeoDuck…» in the «GeoDuck» submenu of vector layers in the layers panel (qgis-import-spec
    §2): opens «QGIS layers → GeoDuck» with the selected layers, as when dragging them (F-131). QGIS creates
    that submenu each time the menu opens: the logo is set right before (#142)."""

    def __init__(self, iface: Any, send: Any) -> None:
        self.iface = iface
        self.action = QAction(QIcon(ICON), tr("Send to GeoDuck…"), iface.mainWindow())
        self.action.setObjectName("geoduckSendToDuckDB")
        self.action.setToolTip(tr("Sends the selected layers to GeoDuck as tables"))
        self.action.triggered.connect(lambda: send(selected_layer_ids(self.iface)))
        self._layer_api = hasattr(iface, "addCustomActionForLayerType")
        if self._layer_api:  # on all vector layers (allLayers=True)
            iface.addCustomActionForLayerType(self.action, tr("GeoDuck"), _vector_layer_type(), True)
        view = iface.layerTreeView() if hasattr(iface, "layerTreeView") else None
        self._view = view if hasattr(view, "contextMenuAboutToShow") else None  # QGIS ≥ 3.32
        if self._view is not None:
            self._view.contextMenuAboutToShow.connect(brand_submenu)

    def unload(self) -> None:
        if self._view is not None:
            with contextlib.suppress(TypeError, RuntimeError):  # already disconnected, or QGIS closing
                self._view.contextMenuAboutToShow.disconnect(brand_submenu)
            self._view = None
        if self._layer_api:
            self.iface.removeCustomActionForLayerType(self.action)
        self.action.deleteLater()


class GeoDuckPlugin:
    def __init__(self, iface: Any) -> None:
        self.iface = iface
        self.action: QAction | None = None
        self.about_action: QAction | None = None
        self.guide_action: QAction | None = None
        self.content: ProWorkspace | None = None
        self.workspace: ProController | None = None
        self.dispatcher: QtDispatcher | None = None
        self.coordinator: SessionCoordinator | None = None
        self.loader: Any = None
        self.validity: GeometryValidity | None = None
        self.send_action: SendToDuckDB | None = None
        self.drop_handler: PlacesDropHandler | None = None
        self.link: Any = None

    def initGui(self) -> None:  # noqa: N802 - name required by QGIS
        self.dispatcher = QtDispatcher()
        from geoduck.qgis_bridge import copies  # noqa: PLC0415 - imports qgis
        from geoduck.qgis_bridge.importer import LayerSender  # noqa: PLC0415 - imports qgis and pyarrow
        from geoduck.qgis_bridge.loader import BridgeLoader  # noqa: PLC0415 - imports qgis and pyarrow

        self.loader = BridgeLoader()
        self.coordinator = SessionCoordinator(make_memory_engine, self.dispatcher, self.loader, LayerSender())
        self.loader.on_data_changed = self.coordinator.mark_data_changed
        self.coordinator.subscribe(self._on_app_event)
        # Workspace Pro (G9 · E6): one content with two presentations, window or panel (ADR-0013, 0016)
        migrate_settings(QgsSettings())  # preferences and open notebooks of the previous interface (§12)
        self.content = ProWorkspace(self.coordinator, run_diagnostics, copies_bridge=copies)
        self.workspace = ProController(self.iface, self.content)
        self._map_view = MapView(self.iface)
        self.content.on_view_map = self._view_map  # «Show on map» in the notice of each load
        from geoduck.connected_link import ConnectedLink  # noqa: PLC0415 - imports qgis

        self.link = ConnectedLink(self.iface, self.coordinator, self.loader, self.content)

        self.action = QAction(QIcon(ICON), tr("GeoDuck"), self.iface.mainWindow())
        self.action.setObjectName("geoduckToggleDock")  # G0–G4 name: keeps the user's shortcuts
        self.action.setCheckable(True)
        self.action.setToolTip(tr("Show or hide GeoDuck"))
        # `triggered` (user click), not `toggled`: syncing the check mark shows or hides nothing
        self.action.triggered.connect(self._toggle)
        for shell in (self.workspace.window, self.workspace.dock):
            shell.shown_changed.connect(lambda _shown: self._sync_action())
        self.iface.addPluginToDatabaseMenu(tr("&GeoDuck"), self.action)
        self.iface.addDatabaseToolBarIcon(self.action)
        # #150: «User guide» (Database › GeoDuck), with the QGIS help icon
        self.guide_action = QAction(
            QgsApplication.getThemeIcon("mActionHelpContents.svg"), tr("User guide"), self.iface.mainWindow()
        )
        self.guide_action.setObjectName("geoduckGuide")
        self.guide_action.triggered.connect(self.content.open_contextual_guide)
        self.iface.addPluginToDatabaseMenu(tr("&GeoDuck"), self.guide_action)
        # QGIS convention: «About…» in the plugin menu (Database › GeoDuck).
        self.about_action = QAction(
            QgsApplication.getThemeIcon("mActionHelpAbout.svg"),
            tr("About GeoDuck…"),
            self.iface.mainWindow(),
        )
        self.about_action.setObjectName("geoduckAbout")
        self.about_action.triggered.connect(self.content.show_about)
        self.iface.addPluginToDatabaseMenu(tr("&GeoDuck"), self.about_action)
        if hasattr(self.iface, "databaseMenu"):  # Database › GeoDuck, with the logo (#142)
            brand_submenu(self.iface.databaseMenu())
        self.validity = GeometryValidity(self.iface, self.content.notify)
        # «Send to GeoDuck…»: the layer menu does the same as dropping; «+» and Ctrl+K open the dialog
        self.send_action = SendToDuckDB(self.iface, self._send_layers)
        self.content.send_layers_requested.connect(
            lambda: self.content.add_layers(selected_layer_ids(self.iface)) if self.content else None
        )
        # GeoDuck tables dropped on the map or the layers panel: the Copy / Connected mini menu
        self.drop_handler = PlacesDropHandler(lambda: self.content)
        if hasattr(self.iface, "registerCustomDropHandler"):
            self.iface.registerCustomDropHandler(self.drop_handler)

    def _toggle(self, visible: bool) -> None:
        if self.workspace is not None:
            self.workspace.set_visible(visible)
        self._sync_action()

    def _sync_action(self) -> None:
        if self.action is not None and self.workspace is not None:
            self.action.setChecked(self.workspace.is_visible())

    def _send_layers(self, layer_ids: list[str]) -> None:
        """Layer menu «Send to GeoDuck…»: GeoDuck visible and the «QGIS layers → GeoDuck» window."""
        if self.workspace is not None and self.content is not None:
            self.workspace.set_visible(True)
            self.content.send_layers(layer_ids)

    def _view_map(self, layer_ids: list[str]) -> str | None:
        """Selects and zooms; in its own window, GeoDuck minimizes to show the map."""
        from qgis.core import QgsProject  # noqa: PLC0415

        present = any(QgsProject.instance().mapLayer(i) is not None for i in layer_ids)
        message = self._map_view.show(layer_ids)
        if present and self.workspace is not None:  # no layer to show: GeoDuck stays put
            self.workspace.minimize_for_map()
        return message

    def _on_app_event(self, event: object) -> None:
        if isinstance(event, LoadFinished) and self.validity is not None:
            report = event.report
            self.validity.register([i for i, _ in report.layers] or [report.layer_id])
        if (
            isinstance(event, SessionStateChanged)
            and self.action is not None
            and self.coordinator is not None
        ):
            self.action.setIcon(logo_icon(session_parts(self.coordinator)[0]))  # the session dot
        if isinstance(event, PreviewsInvalidated) and self.loader is not None:
            self.loader.repaint_connected()  # user SQL or a save: Connected layers are repainted

    def _remove_actions(self) -> None:
        """Database › GeoDuck: the plugin, the guide and «About»; and its toolbar button."""
        if self.action is not None:
            self.iface.removeDatabaseToolBarIcon(self.action)
        for action in (self.action, self.guide_action, self.about_action):
            if action is not None:
                self.iface.removePluginDatabaseMenu(tr("&GeoDuck"), action)
                action.deleteLater()

    def unload(self) -> None:
        if self.link is not None:
            self.link.unload()
            self.link = None
        if self.drop_handler is not None:
            if hasattr(self.iface, "unregisterCustomDropHandler"):
                self.iface.unregisterCustomDropHandler(self.drop_handler)
            self.drop_handler = None
        if self.send_action is not None:
            self.send_action.unload()
            self.send_action = None
        if self.validity is not None:
            self.validity.unload()
            self.validity = None
        if self.workspace is not None:
            self.workspace.unload()  # stops listening to the coordinator; deletes the shells
        if self.coordinator is not None and not self.coordinator.shutdown(UNLOAD_TIMEOUT_S):
            _log.warning("GeoDuck was unloaded while the engine was still finishing")
        if self.dispatcher is not None:
            self.dispatcher.close()
        if self.loader is not None:
            self.loader.shutdown()
            self.loader = None
        self._remove_actions()
        if self.dispatcher is not None:
            self.dispatcher.deleteLater()
        from geoduck.ui.i18n import uninstall  # noqa: PLC0415
        from geoduck.ui.pro.icons import remove_files  # noqa: PLC0415

        uninstall()
        remove_files()
        self.action = self.about_action = self.guide_action = None
        self.content = self.workspace = None
        self.dispatcher = self.coordinator = None
