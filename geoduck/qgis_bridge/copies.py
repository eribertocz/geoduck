# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck «Copy» layers and «Save the copies next to the project» (workspace-pro-spec §7; GD-WSP-006).

A «Copy» lives in memory (Fast copy: GeoPackage in `/vsimem`; In-memory copy: `memory` provider) and does
**not** survive reopening the project (spike E0b). GeoDuck marks its copies with the `geoduck/copy`
property (it never touches the user's other in-memory layers, ADR-0011). `save_copies` writes them to a
GeoPackage next to the project and each layer then reads that file: it keeps its name, its style and its
place in the panel.
"""

from __future__ import annotations

import re
from pathlib import Path

from qgis.core import (
    QgsCoordinateTransformContext,
    QgsMapLayer,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from geoduck.qgis_bridge.vsimem import PREFIX, unlink

COPY_PROPERTY = "geoduck/copy"


def mark_copy(layer: QgsMapLayer) -> None:
    layer.setCustomProperty(COPY_PROPERTY, "1")


def is_copy(layer: QgsMapLayer) -> bool:
    return str(layer.customProperty(COPY_PROPERTY, "")) == "1"


def copies(project: QgsProject) -> list[QgsVectorLayer]:
    """The project's GeoDuck «Copy» layers that still live in memory."""
    return [
        layer
        for layer in project.mapLayers().values()
        if isinstance(layer, QgsVectorLayer) and is_copy(layer) and _in_memory(layer)
    ]


def _in_memory(layer: QgsVectorLayer) -> bool:
    return bool(layer.providerType() == "memory" or str(layer.source()).startswith(PREFIX))


def target_for(project: QgsProject) -> Path | None:
    """The GeoPackage next to the project: `<project>_geoduck.gpkg`; `None` if the project has no file."""
    path = project.fileName()
    if not path:
        return None
    file = Path(path)
    return file.with_name(f"{file.stem}_geoduck.gpkg")


def _table_name(name: str, used: set[str]) -> str:
    base = re.sub(r"[^\w]+", "_", name, flags=re.UNICODE).strip("_").lower() or "layer"
    candidate, number = base, 2
    while candidate in used:
        candidate, number = f"{base}_{number}", number + 1
    used.add(candidate)
    return candidate


def save_copies(project: QgsProject, layers: list[QgsVectorLayer] | None = None) -> tuple[Path, list[str]]:
    """Writes the copies to the GeoPackage next to the project and each layer then reads it. Returns the file
    and the errors (`layer: reason`). It does not save the project: the caller does."""
    target = target_for(project)
    if target is None:
        raise ValueError("the project has no file")
    pending = copies(project) if layers is None else layers
    used: set[str] = set()
    errors: list[str] = []
    context = project.transformContext() if project is not None else QgsCoordinateTransformContext()
    for layer in pending:
        table = _table_name(layer.name(), used)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        options.layerName = table
        options.fileEncoding = "UTF-8"
        options.actionOnExistingFile = (
            QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            if target.exists()
            else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
        )
        result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, str(target), context, options)
        code, message = result[0], result[1]
        if code != QgsVectorFileWriter.WriterError.NoError:
            errors.append(f"{layer.name()}: {message}")
            continue
        old = layer.source()
        layer.setDataSource(f"{target}|layername={table}", layer.name(), "ogr")
        layer.removeCustomProperty(COPY_PROPERTY)
        if old.startswith(PREFIX) and not any(
            other.source() == old for other in project.mapLayers().values() if other is not layer
        ):
            unlink(old.split("|", 1)[0])  # nobody uses the file in RAM any more
    return target, errors
