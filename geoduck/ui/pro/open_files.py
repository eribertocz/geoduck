# SPDX-License-Identifier: GPL-2.0-or-later
"""«Open in QGIS»: a file GeoDuck does not import (not in the format list, qgis-import-spec §10) is opened
by QGIS with all its layers; then it is added to DuckDB like any QGIS layer."""

from __future__ import annotations

import os

from qgis.core import QgsProject, QgsProviderRegistry, QgsVectorLayer


def open_in_qgis(paths: list[str]) -> tuple[int, list[str]]:
    """Opens each file in the project (all its vector layers). Returns how many layers opened and the files
    QGIS could not open."""
    opened = 0
    failed: list[str] = []
    project = QgsProject.instance()
    for path in paths:
        layers = []
        for sub in QgsProviderRegistry.instance().querySublayers(path):
            if sub.providerKey() != "ogr":
                continue
            layer = QgsVectorLayer(sub.uri(), sub.name() or os.path.basename(path), "ogr")
            if layer.isValid():
                layers.append(layer)
        if not layers:
            failed.append(path)
            continue
        for layer in layers:
            project.addMapLayer(layer)
        opened += len(layers)
    return opened, failed
