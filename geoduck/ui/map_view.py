# SPDX-License-Identifier: GPL-2.0-or-later
"""«Show on map» (ui-ux-spec §8, AT-UX-008).

Brings QGIS to the front and selects in the layers panel the (first) layer of the last load. If the layers
have a valid extent (not null, finite and transformable to the project CRS with its transform context), it
zooms to it; if not, it does not zoom and says so. It changes neither the layers nor the session.
"""

from __future__ import annotations

import math
from typing import Any

from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject, QgsRectangle

from geoduck.ui.i18n import N_, tr

NO_EXTENT = N_("The layer has no valid extent: it was selected without zooming")


def _finite(rect: QgsRectangle) -> bool:
    values = (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
    return all(math.isfinite(v) for v in values) and rect.xMaximum() >= rect.xMinimum()


def valid_extent(layer: Any, project: QgsProject) -> QgsRectangle | None:
    """The layer's extent in the project CRS, or None if it is no use for zooming."""
    if not hasattr(layer, "isSpatial") or not layer.isSpatial():
        return None  # table without geometry
    extent = layer.extent()
    if extent.isNull() or not _finite(extent):
        return None  # no geometries or unknown extent
    # Points on a line (one side 0): QGIS cannot transform or zoom to such a rectangle; enlarged first
    if (extent.width() == 0) != (extent.height() == 0):
        extent = QgsRectangle(extent)
        extent.grow(0.05 * max(extent.width(), extent.height()))
    source, target = layer.crs(), project.crs()
    if source.isValid() and target.isValid() and source != target:
        transform = QgsCoordinateTransform(source, target, project.transformContext())
        try:
            if extent.width() == 0 and extent.height() == 0:  # a single point: the point is transformed
                point = transform.transform(extent.center())
                extent = QgsRectangle(point.x(), point.y(), point.x(), point.y())
            else:
                extent = transform.transformBoundingBox(extent)
        except QgsCsException:
            return None  # not transformable
        if not _finite(extent):
            return None
    return QgsRectangle(extent)


class MapView:
    """Takes the layers of GeoDuck's last load to the map."""

    def __init__(self, iface: Any) -> None:
        self.iface = iface

    def show(self, layer_ids: list[str]) -> str | None:
        """Selects and, if possible, zooms. Returns the notice for the user, or None if it zoomed."""
        project = QgsProject.instance()
        layers = [layer for layer in (project.mapLayer(i) for i in layer_ids) if layer is not None]
        if not layers:
            return tr("The layer is no longer in the project")
        main = self.iface.mainWindow()
        main.raise_()
        main.activateWindow()
        self.iface.setActiveLayer(layers[0])  # stays selected in the layers panel
        extent: QgsRectangle | None = None
        for layer in layers:
            rect = valid_extent(layer, project)
            if rect is None:
                continue
            if extent is None:
                extent = rect
            else:
                extent.combineExtentWith(rect)
        if extent is None:
            return tr(NO_EXTENT)
        canvas = self.iface.mapCanvas()
        if extent.width() == 0 and extent.height() == 0:  # a single point: centred without changing the scale
            canvas.setCenter(extent.center())
        else:
            canvas.setExtent(extent)
        canvas.refresh()
        return None
