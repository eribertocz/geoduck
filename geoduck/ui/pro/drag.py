# SPDX-License-Identifier: GPL-2.0-or-later
"""Dragging between QGIS and GeoDuck, in both directions (G9 · E5; workspace-pro-spec §9).

- **QGIS → DuckDB:** layers from the layers panel dropped on a sidebar database (or anywhere in GeoDuck: to
  the current database). `layer_ids` reads them from the QGIS layers panel format.
- **Files → DuckDB:** files dropped from the desktop, the file explorer or the QGIS Browser (`file_paths`),
  with the same «duck into the lake» (qgis-import-spec §10).
- **DuckDB → QGIS:** tables or views dragged from the sidebar (`places_mime`) and dropped on the map or the
  layers panel. `PlacesDropHandler` (a `QgsCustomDropHandler` the plugin registers) shows the mini menu
  «N tables · how to load them?» (Copy / Connected) where they were dropped; Esc cancels. The CRS comes from
  each column; a single small window only if one of them lacks it.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Callable
from typing import Any

from qgis.gui import QgsCustomDropHandler
from qgis.PyQt.QtCore import QByteArray, QMimeData, QPoint, Qt
from qgis.PyQt.QtGui import QColor, QCursor, QIcon, QPainter, QPixmap

from geoduck.domain.sql_text import quote_identifier
from geoduck.ui.i18n import tr
from geoduck.ui.pro.load import is_temporary, layer_name, load_menu
from geoduck.ui.pro.places import QUERY, VIEW, Place
from geoduck.ui.pro.widgets import LOGO

#: The QGIS layers panel format when dragging layers (`QgsLayerTreeModel::mimeData`).
LAYERS_MIME = "application/qgis.layertreemodeldata"
#: GeoDuck tables and views dragged from the sidebar (JSON).
PLACES_MIME = "application/x-geoduck-places"


def layer_ids(data: QMimeData) -> list[str]:
    """Ids of the layers dragged from the layers panel, in order (also those inside a group)."""
    if not data.hasFormat(LAYERS_MIME):
        return []
    raw = bytes(data.data(LAYERS_MIME)).decode("utf-8", "replace")
    try:
        root = ET.fromstring(raw)  # nosec B314
    except ET.ParseError:
        return []
    found: list[str] = []
    for node in root.iter("layer-tree-layer"):
        layer_id = node.get("id")
        if layer_id and layer_id not in found:
            found.append(layer_id)
    return found


def file_paths(data: QMimeData) -> list[str]:
    """Dragged files: local paths (desktop, file explorer) or from the QGIS Browser. Layers from the layers
    panel do not count (they are layers, not files)."""
    if data.hasFormat(LAYERS_MIME):
        return []
    found: list[str] = []
    if data.hasUrls():
        for url in data.urls():
            if url.isLocalFile():
                # Qt gives «C:/…» on Windows; the user sees and writes «C:\…».
                found.append(os.path.normpath(url.toLocalFile()))
    if not found:
        try:
            from qgis.core import QgsMimeDataUtils  # noqa: PLC0415

            if QgsMimeDataUtils.isUriList(data):
                for uri in QgsMimeDataUtils.decodeUriList(data):
                    path = uri.uri.split("|")[0]
                    if path and os.path.exists(path):
                        found.append(path)
        except (ImportError, AttributeError):
            pass
    return list(dict.fromkeys(p.rstrip("/\\") or p for p in found))


def accepts(data: QMimeData) -> bool:
    """QGIS layers or files: what GeoDuck adds to DuckDB when dropped."""
    return data.hasFormat(LAYERS_MIME) or bool(file_paths(data))


def drop_hint(data: QMimeData, where: str) -> str:
    files = file_paths(data)
    if files:
        return tr("Drop to import {0} file(s) into «{1}»").format(len(files), where)
    return tr("Drop to send {0} layer(s) to «{1}»").format(len(layer_ids(data)), where)


def places_mime(places: list[Place]) -> QMimeData:
    data = QMimeData()
    payload = [[p.kind, p.name, p.database, p.schema] for p in places if p.kind != QUERY]
    data.setData(PLACES_MIME, QByteArray(json.dumps(payload).encode("utf-8")))
    data.setText("\n".join(p.name for p in places))
    return data


def places_from(data: QMimeData) -> list[Place]:
    if not data.hasFormat(PLACES_MIME):
        return []
    try:
        payload = json.loads(bytes(data.data(PLACES_MIME)).decode("utf-8"))
        return [Place(kind, name, database, schema) for kind, name, database, schema in payload]
    except (ValueError, TypeError):
        return []


def place_job(place: Place) -> dict[str, Any]:
    """Loading a whole table or view (like «Load into QGIS» unfiltered: a «Connected» one is editable)."""
    parts = (place.database, place.schema, place.name)
    return {
        "sql": "SELECT * FROM " + ".".join(quote_identifier(part) for part in parts),  # nosec B608
        "name": place.name,
        "source": parts,
        "source_kind": "view" if place.kind == VIEW else "table",
    }


def menu_title(count: int) -> str:
    return (
        tr("1 table · how to load it?") if count == 1 else tr("{} tables · how to load them?").format(count)
    )


class PlacesDropHandler(QgsCustomDropHandler):
    """GeoDuck tables dropped on the map or the QGIS layers panel. `workspace()` gives the open workspace (or
    None): its `loader` loads and its colours paint the mini menu."""

    def __init__(self, workspace: Callable[[], Any]) -> None:
        super().__init__()
        self._workspace = workspace
        #: The last menu shown (for the tests) and where.
        self.menu: Any = None

    def canHandleMimeData(self, data: QMimeData) -> bool:  # noqa: N802 - QGIS API
        return data.hasFormat(PLACES_MIME)

    def handleMimeDataV2(self, data: QMimeData) -> bool:  # noqa: N802 - QGIS API
        places = places_from(data)
        workspace = self._workspace()
        if not places or workspace is None:
            return False
        self.show_menu(workspace, places, QCursor.pos())
        return True

    def show_menu(self, workspace: Any, places: list[Place], at: QPoint) -> None:
        jobs = [place_job(place) for place in places]
        single = len(places) == 1
        menu = load_menu(
            workspace,
            workspace.colors,
            lambda kind: workspace.to_qgis.quick(
                [dict(jobs[0], name=layer_name(menu, jobs[0]["name"]))] if single else jobs, kind
            ),
            title=menu_title(len(places)),
            name=(lambda: jobs[0]["name"]) if single else None,
            rename=None if single else lambda: workspace.to_qgis.open(jobs),
            temporary=is_temporary([place.database for place in places]),
        )
        self.menu = menu
        self.menu.popup(at)  # Esc or a click outside closes the menu without loading anything


def drag_pixmap(count: int) -> QPixmap:
    """What shows when dragging tables to the map: GeoDuck's duck, and how many it carries if several."""
    size = 40
    image = QPixmap(size + 22, size)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.drawPixmap(0, 0, QIcon(LOGO).pixmap(size, size))
    if count > 1:
        painter.setBrush(QColor("#F2A33A"))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawEllipse(size - 10, 0, 22, 18)
        font = painter.font()
        font.setBold(True)
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#1F2430"))
        painter.drawText(size - 10, 0, 22, 18, int(Qt.AlignmentFlag.AlignCenter), str(count))
    painter.end()
    return image
