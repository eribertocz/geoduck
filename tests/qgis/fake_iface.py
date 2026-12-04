# SPDX-License-Identifier: GPL-2.0-or-later
"""`FakeIface`: the subset of QgisInterface that GeoDuck uses, for the tests and for the benchmark and the
stress test (`tools/perf`). Without pytest: the benchmark runs with QGIS's own Python, also on Windows."""

from __future__ import annotations

from qgis.PyQt.QtWidgets import QMainWindow


class FakeIface:
    """Subset of QgisInterface used by GeoDuck."""

    def __init__(self):
        self.window = QMainWindow()
        self.docks = []
        self.menu = []
        self.toolbar = []

    def mainWindow(self):
        return self.window

    def addDockWidget(self, area, dock):
        self.window.addDockWidget(area, dock)
        self.docks.append(dock)

    def removeDockWidget(self, dock):
        self.window.removeDockWidget(dock)
        self.docks.remove(dock)

    def addPluginToDatabaseMenu(self, name, action):
        self.menu.append((name, action))

    def removePluginDatabaseMenu(self, name, action):
        self.menu.remove((name, action))

    def addDatabaseToolBarIcon(self, action):
        self.toolbar.append(action)

    def removeDatabaseToolBarIcon(self, action):
        self.toolbar.remove(action)

    # Layer menu actions (G4: «Diagnose geometries…»)
    layer_actions: dict
    active_layer = None

    def addCustomActionForLayerType(self, action, menu, layer_type, all_layers):
        self.layer_actions = getattr(self, "layer_actions", {})
        self.layer_actions[action] = []

    def addCustomActionForLayer(self, action, layer):
        self.layer_actions[action].append(layer.id())

    def removeCustomActionForLayerType(self, action):
        return self.layer_actions.pop(action, None) is not None

    def activeLayer(self):
        return self.active_layer

    def messageBar(self):
        """QGIS's real message bar (G8: progress and notice of «Send to DuckDB»)."""
        if not hasattr(self, "bar"):
            from qgis.gui import QgsMessageBar

            self.bar = QgsMessageBar(self.window)
        return self.bar

    #: Layers selected in the layers panel (what `layerTreeView().selectedLayers()` would return).
    selected_layers: tuple = ()

    def layerTreeView(self):
        iface = self

        class _View:
            def selectedLayers(self):
                return list(iface.selected_layers)

        return _View()

    def setActiveLayer(self, layer):
        self.active_layer = layer
        return True

    def mapCanvas(self):
        if not hasattr(self, "canvas"):
            from qgis.gui import QgsMapCanvas

            self.canvas = QgsMapCanvas(self.window)
            self.canvas.resize(400, 300)  # like the QGIS canvas: with a size, the zoom has an extent
        return self.canvas

    def registerCustomDropHandler(self, handler):
        self.drop_handlers = [*getattr(self, "drop_handlers", []), handler]

    def unregisterCustomDropHandler(self, handler):
        self.drop_handlers = [h for h in getattr(self, "drop_handlers", []) if h is not handler]
