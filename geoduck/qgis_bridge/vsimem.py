# SPDX-License-Identifier: GPL-2.0-or-later
"""Life cycle of the `/vsimem` files of Snapshot mode (qgis-bridge-spec §4).

Each load writes a GeoPackage to `/vsimem/geoduck/<id>.gpkg`. The file lives in GDAL's RAM until someone
frees it. Measured in G3/E3: freeing it while a layer uses it leaves the layer without features. That is
why it is freed only when QGIS has removed the **last** layer whose source is that file (duplicated layers
share the source). On error or cancellation, the load frees it at once.

Nothing is freed when GeoDuck unloads: the layers present belong to QGIS.
"""

from __future__ import annotations

import contextlib

from osgeo import gdal
from qgis.core import QgsProject

PREFIX = "/vsimem/geoduck/"


def unlink(path: str) -> None:
    if path.startswith(PREFIX) and gdal.VSIStatL(path) is not None:
        gdal.Unlink(path)


def exists(path: str) -> bool:
    return gdal.VSIStatL(path) is not None


class VsimemRegistry:
    """Follows GeoDuck's `/vsimem` files and frees them when no layer uses them."""

    def __init__(self, project: QgsProject | None = None) -> None:
        self._project = project or QgsProject.instance()
        self._paths: set[str] = set()
        self._project.layersRemoved.connect(self._on_layers_removed)

    def track(self, path: str) -> None:
        self._paths.add(path)

    def release(self, path: str) -> None:
        """Frees a file whose layers were never published (discarded multiple load)."""
        if path in self._paths and path not in self._in_use():
            unlink(path)
            self._paths.discard(path)

    @property
    def tracked(self) -> frozenset[str]:
        return frozenset(self._paths)

    def _in_use(self) -> set[str]:
        used = set()
        for layer in self._project.mapLayers().values():
            source = layer.source().split("|")[0]
            if source in self._paths:
                used.add(source)
        return used

    def _on_layers_removed(self, _ids: list[str]) -> None:
        for path in self._paths - self._in_use():
            unlink(path)
            self._paths.discard(path)

    def disconnect(self) -> None:
        """When unloading GeoDuck: stops following the files without freeing them (they belong to QGIS
        layers)."""
        with contextlib.suppress(TypeError):
            self._project.layersRemoved.disconnect(self._on_layers_removed)
        self._paths.clear()
