# SPDX-License-Identifier: GPL-2.0-or-later
"""Differences in the QGIS API between 3.34 (minimum supported, D8) and 3.40+ / 4.x.

QGIS 3.36–3.40 moved several enumerations to `Qgis` (`Qgis.FeatureRequestFlag`,
`Qgis.FeatureRequestFilterType`, `Qgis.VectorProviderCapability`, `Qgis.DataProviderReadFlags`) and added
`QgsFeatureRequest.calculateTransform`. In QGIS 4 only the new forms exist; in 3.34, only the old ones.
This module gives a single name for each (found on Windows with QGIS 3.34.15, 2026-11-02).
"""

from __future__ import annotations

from typing import Any

from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsDataProvider,
    QgsFeatureRequest,
    QgsVectorDataProvider,
)


def _enum(new: str, old_owner: Any, names: tuple[str, ...], old_names: tuple[str, ...]) -> Any:
    holder = getattr(Qgis, new, None)
    if holder is not None:
        return type("_", (), {n: getattr(holder, n) for n in names})
    return type("_", (), {n: getattr(old_owner, o) for n, o in zip(names, old_names, strict=True)})


#: Flags of a request: `SubsetOfAttributes`, `NoGeometry`, `ExactIntersect`.
RequestFlag = _enum(
    "FeatureRequestFlag",
    QgsFeatureRequest,
    ("SubsetOfAttributes", "NoGeometry", "ExactIntersect"),
    ("SubsetOfAttributes", "NoGeometry", "ExactIntersect"),
)

#: Filter type of a request: `Fid`, `Fids`, `Expression`.
FilterType = _enum(
    "FeatureRequestFilterType",
    QgsFeatureRequest,
    ("Fid", "Fids", "Expression"),
    ("FilterFid", "FilterFids", "FilterExpression"),
)

#: Capabilities of a vector provider.
ProviderCapability = _enum(
    "VectorProviderCapability",
    QgsVectorDataProvider,
    ("SelectAtId", "AddFeatures", "DeleteFeatures", "ChangeAttributeValues", "ChangeGeometries"),
    ("SelectAtId", "AddFeatures", "DeleteFeatures", "ChangeAttributeValues", "ChangeGeometries"),
)


def read_flags() -> Any:
    """Empty read flags of a provider."""
    if hasattr(Qgis, "DataProviderReadFlags"):
        return Qgis.DataProviderReadFlags()
    return QgsDataProvider.ReadFlags()


def calculate_transform(request: QgsFeatureRequest, source_crs: Any) -> QgsCoordinateTransform:
    """Transform from the layer CRS to the request's (empty if the request asks for no other CRS)."""
    if hasattr(request, "calculateTransform"):
        return request.calculateTransform(source_crs)
    destination = request.destinationCrs()
    if not destination.isValid() or not source_crs.isValid() or destination == source_crs:
        return QgsCoordinateTransform()
    return QgsCoordinateTransform(source_crs, destination, request.transformContext())
