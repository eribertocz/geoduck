# SPDX-License-Identifier: GPL-2.0-or-later
"""Geometry families and dimensions in the In-memory copy (spatial-spec §6; F-96, F-97).

A **family** is point, line or polygon (`X` and `MultiX` are the same); `GeometryCollection` is one of its
own. The `memory` provider does not accept `Unknown` (F-96) and silently accepts a Z geometry in a 2D layer
without changing the layer type (F-97), which would be lost on export. That is why:

- each family goes to its own private layer while reading;
- at the end, the type of each layer is set with **all** the dimensions and multiplicity present (it is
  rebuilt if needed: geometries without Z/M get NaN, with a notice);
- with a single family, rows without geometry stay in that layer (like G3); with several, they go to a
  «no geometry» layer, like the Fast copy.

With «Mixed types: one layer per type» turned off, a second family is an error and nothing is published.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFields,
    QgsGeometry,
    QgsVectorLayer,
    QgsWkbTypes,
)

from geoduck.domain.errors import ErrorCode, GeoDuckError
from geoduck.domain.i18n import tr

_BY_GEOMETRY_TYPE = {
    QgsWkbTypes.geometryType(Qgis.WkbType.Point): "Point",
    QgsWkbTypes.geometryType(Qgis.WkbType.LineString): "LineString",
    QgsWkbTypes.geometryType(Qgis.WkbType.Polygon): "Polygon",
}
COLLECTION = "GeometryCollection"
NO_GEOMETRY = tr("no geometry")


def family(t: Qgis.WkbType) -> str:
    """Family of a WKB type: «Point», «LineString», «Polygon» or «GeometryCollection»."""
    if QgsWkbTypes.flatType(t) == Qgis.WkbType.GeometryCollection:
        return COLLECTION
    return _BY_GEOMETRY_TYPE.get(QgsWkbTypes.geometryType(t), COLLECTION)


def target_type(types: Iterable[Qgis.WkbType]) -> Qgis.WkbType:
    """Layer type that accepts all geometries of a family: Multi if any is multi (or if curved and linear
    types are mixed) and with Z/M if any has it."""
    types = list(types)
    flats = {QgsWkbTypes.flatType(t) for t in types}
    if len(flats) == 1:
        base = next(iter(flats))
    elif len({QgsWkbTypes.singleType(f) for f in flats}) == 1:
        base = QgsWkbTypes.multiType(next(iter(flats)))
    elif family(types[0]) == "LineString":
        base = Qgis.WkbType.MultiCurve
    elif family(types[0]) == "Polygon":
        base = Qgis.WkbType.MultiSurface
    else:
        base = QgsWkbTypes.multiType(QgsWkbTypes.singleType(next(iter(flats))))
    if any(QgsWkbTypes.hasZ(t) for t in types):
        base = QgsWkbTypes.addZ(base)
    if any(QgsWkbTypes.hasM(t) for t in types):
        base = QgsWkbTypes.addM(base)
    return base


def fit_to(g: QgsGeometry, target: Qgis.WkbType) -> tuple[QgsGeometry, bool, bool]:
    """The geometry adapted to the layer type: Multi and missing dimensions (NaN). Also returns whether Z or
    M was added."""
    out = QgsGeometry(g)
    if QgsWkbTypes.isMultiType(target) and not QgsWkbTypes.isMultiType(out.wkbType()):
        out.convertToMultiType()
    added_z = QgsWkbTypes.hasZ(target) and not QgsWkbTypes.hasZ(out.wkbType())
    added_m = QgsWkbTypes.hasM(target) and not QgsWkbTypes.hasM(out.wkbType())
    if added_z:
        out.get().addZValue(math.nan)
    if added_m:
        out.get().addMValue(math.nan)
    return out, added_z, added_m


class FamilyLayers:
    """Private layers of an In-memory copy, one per family. Main thread only."""

    def __init__(
        self,
        name: str,
        fields: QgsFields,
        crs: QgsCoordinateReferenceSystem,
        *,
        split: bool,
    ) -> None:
        self._name = name
        self._fields = fields
        self._crs = crs
        self._split = split
        self.layers: dict[str | None, QgsVectorLayer] = {}  # None: rows without geometry
        self.types: dict[str, set[Qgis.WkbType]] = defaultdict(set)

    @property
    def fields(self) -> QgsFields:
        """Fields as QGIS left them in the first layer (to create the features)."""
        first = next(iter(self.layers.values()), None)
        return first.fields() if first is not None else self._fields

    def add(self, features: list[QgsFeature]) -> None:
        groups: dict[str | None, list[QgsFeature]] = defaultdict(list)
        for f in features:
            g = f.geometry()
            key = None if g is None or g.isNull() else family(g.wkbType())
            if key is not None:
                self.types[key].add(g.wkbType())
            groups[key].append(f)
        if not self._split and len(self.types) > 1:
            names = ", ".join(sorted(QgsWkbTypes.displayString(t) for s in self.types.values() for t in s))
            raise GeoDuckError(
                tr(
                    "Geometries of different types ({0}) and the option «Mixed types: "
                    "one layer per type» is off: nothing was loaded"
                ).format(names),
                code=ErrorCode.INVALID_ARGUMENT,
            )
        for key, feats in groups.items():
            layer = self.layers.get(key) or self._create(key, feats[0])
            self._insert(layer, feats)

    def _create(self, key: str | None, sample: QgsFeature) -> QgsVectorLayer:
        uri = "None" if key is None else QgsWkbTypes.displayString(sample.geometry().wkbType())
        layer = self._new_layer(uri, self._name)
        self.layers[key] = layer
        return layer

    def _new_layer(self, uri: str, name: str) -> QgsVectorLayer:
        layer = QgsVectorLayer(uri, name, "memory")
        if uri != "None":
            layer.setCrs(self._crs)  # always explicit: without CRS, QGIS would assign one silently (C4)
        if not layer.isValid():
            raise GeoDuckError(tr("QGIS could not create the memory layer"))
        provider = layer.dataProvider()
        if self._fields.count() and not provider.addAttributes(list(self._fields)):
            raise GeoDuckError(tr("QGIS rejected the fields: {0}").format(provider.lastError()))
        layer.updateFields()
        return layer

    @staticmethod
    def _insert(layer: QgsVectorLayer, features: list[QgsFeature]) -> None:
        provider = layer.dataProvider()
        ok, _ = provider.addFeatures(features)
        if not ok:
            raise GeoDuckError(
                tr("QGIS rejected features: {0}").format(provider.lastError() or tr("no detail"))
            )

    def finish(self) -> tuple[list[QgsVectorLayer], list[str]]:
        """Final (private) layers and notices. Sets the type of each layer with its dimensions."""
        warnings: list[str] = []
        families = [k for k in self.layers if k is not None]
        nogeom = self.layers.get(None)
        if not families:
            return [nogeom or self._new_layer("None", self._name)], warnings
        final: dict[str, QgsVectorLayer] = {}
        added_z = added_m = 0
        for key in families:
            layer, z, m = self._normalized(self.layers[key], self.types[key])
            final[key] = layer
            added_z, added_m = added_z + z, added_m + m
        if added_z:
            warnings.append(tr("Z added with NaN value to {0} geometries without Z").format(added_z))
        if added_m:
            warnings.append(tr("M added with NaN value to {0} geometries without M").format(added_m))
        if len(final) == 1:
            layer = next(iter(final.values()))
            if nogeom is not None and nogeom.featureCount():  # one family: the null ones stay with it
                self._insert(layer, list(nogeom.getFeatures()))
            return [layer], warnings
        for key, layer in final.items():
            layer.setName(f"{self._name} — {key}")
        layers = list(final.values())
        if nogeom is not None and nogeom.featureCount():
            nogeom.setName(f"{self._name} — {NO_GEOMETRY}")
            layers.append(nogeom)
        warnings.append(tr("Mixed geometry types: {0} layers, one per type").format(len(final)))
        return layers, warnings

    def _normalized(self, layer: QgsVectorLayer, types: set[Qgis.WkbType]) -> tuple[QgsVectorLayer, int, int]:
        """The layer with the type that accepts all its geometries (rebuilt if needed)."""
        target = target_type(types)
        if layer.wkbType() == target and types == {target}:
            return layer, 0, 0
        rebuilt = self._new_layer(QgsWkbTypes.displayString(target), layer.name())
        features: list[QgsFeature] = []
        added_z = added_m = 0
        for f in layer.getFeatures():
            g, z, m = fit_to(f.geometry(), target)
            added_z += z
            added_m += m
            f.setGeometry(g)
            features.append(f)
        self._insert(rebuilt, features)
        return rebuilt, added_z, added_m
