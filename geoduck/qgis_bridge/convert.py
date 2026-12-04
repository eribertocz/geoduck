# SPDX-License-Identifier: GPL-2.0-or-later
"""Arrow → QGIS: fields, values and geometry, on the main thread (qgis-bridge-spec §3, §7).

Types arrive already normalized (`domain.bridge_types`); here only the QGIS objects are created in the
cheapest way measured in the spike: dates from integers (F-43), WKB straight to `QgsGeometry`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QByteArray, QDate, QDateTime, QMetaType, Qt, QTime

from geoduck.domain.bridge_types import FieldKind, LoadPlan, unreadable_error
from geoduck.domain.errors import ErrorCode, GeoDuckError
from geoduck.domain.i18n import tr

_JULIAN_EPOCH = 2440588  # Julian day of 1970-01-01
_UTC = Qt.TimeSpec.UTC

_QMETA = {
    FieldKind.BOOL: QMetaType.Type.Bool,
    FieldKind.INT: QMetaType.Type.Int,
    FieldKind.INT64: QMetaType.Type.LongLong,
    FieldKind.DOUBLE: QMetaType.Type.Double,
    FieldKind.TEXT: QMetaType.Type.QString,
    FieldKind.DATE: QMetaType.Type.QDate,
    FieldKind.DATETIME: QMetaType.Type.QDateTime,
    FieldKind.DATETIME_TZ: QMetaType.Type.QDateTime,
    FieldKind.TIME: QMetaType.Type.QTime,
    FieldKind.BINARY: QMetaType.Type.QByteArray,
}


def make_field(name: str, kind: FieldKind) -> QgsField:
    """`QgsField` with a `QMetaType` type (QGIS ≥ 3.38) or `QVariant` (QGIS 3.34/3.36)."""
    try:
        return QgsField(name, _QMETA[kind])
    except TypeError:  # QGIS < 3.38: the constructor only accepts QVariant.Type
        from qgis.PyQt.QtCore import QVariant  # noqa: PLC0415 - only in old QGIS

        legacy = {
            FieldKind.BOOL: QVariant.Bool,
            FieldKind.INT: QVariant.Int,
            FieldKind.INT64: QVariant.LongLong,
            FieldKind.DOUBLE: QVariant.Double,
            FieldKind.TEXT: QVariant.String,
            FieldKind.DATE: QVariant.Date,
            FieldKind.DATETIME: QVariant.DateTime,
            FieldKind.DATETIME_TZ: QVariant.DateTime,
            FieldKind.TIME: QVariant.Time,
            FieldKind.BINARY: QVariant.ByteArray,
        }
        return QgsField(name, legacy[kind])


def fields_for(plan: LoadPlan) -> QgsFields:
    fields = QgsFields()
    for f in plan.fields:
        fields.append(make_field(f.name, f.kind))
    return fields


def _dates(arr: pa.Array) -> list[Any]:
    days = arr.cast(pa.int32()).to_pylist()
    return [None if d is None else QDate.fromJulianDay(d + _JULIAN_EPOCH) for d in days]


def _datetimes(arr: pa.Array) -> list[Any]:
    """Instant in UTC with the same clock digits for a TIMESTAMP without time zone (not shifted).

    The unit is converted to milliseconds in C++ (QDateTime keeps no more precision).
    """
    ms = arr.cast(pa.timestamp("ms", tz=arr.type.tz), safe=False).cast(pa.int64()).to_pylist()
    return [None if v is None else QDateTime.fromMSecsSinceEpoch(v, _UTC) for v in ms]


def _times(arr: pa.Array) -> list[Any]:
    """Time of day: microseconds since midnight → QTime (milliseconds, as QGIS stores it)."""
    micros = arr.cast(pa.time64("us")).cast(pa.int64()).to_pylist()
    return [None if v is None else QTime.fromMSecsSinceStartOfDay(v // 1000) for v in micros]


def _binary(arr: pa.Array) -> list[Any]:
    return [None if v is None else QByteArray(v) for v in arr.to_pylist()]


def column_converter(kind: FieldKind) -> Callable[[pa.Array], list[Any]]:
    if kind is FieldKind.DATE:
        return _dates
    if kind in (FieldKind.DATETIME, FieldKind.DATETIME_TZ):
        return _datetimes
    if kind is FieldKind.TIME:
        return _times
    if kind is FieldKind.BINARY:
        return _binary
    return lambda arr: arr.to_pylist()


# -- geometry -------------------------------------------------------------------------------------


def crs_from_field(field: pa.Field, override: str | None = None) -> QgsCoordinateReferenceSystem:
    """CRS from the GeoArrow PROJJSON (C4: without reordering axes). Invalid if the data bring none.

    `override`: the user's choice when the CRS is unknown ("" = go on without CRS).
    """
    if override is not None:
        return QgsCoordinateReferenceSystem(override) if override else QgsCoordinateReferenceSystem()
    meta = field.metadata or {}
    raw = meta.get(b"ARROW:extension:metadata") or b"{}"
    try:
        crs_info = json.loads(raw).get("crs")
    except ValueError:
        crs_info = None
    crs = QgsCoordinateReferenceSystem()
    if crs_info:
        crs.createFromUserInput(json.dumps(crs_info) if isinstance(crs_info, dict) else str(crs_info))
    return crs


def geometry_from_wkb(wkb: bytes | None) -> QgsGeometry | None:
    if wkb is None:
        return None
    g = QgsGeometry()
    g.fromWkb(wkb)
    return g


def layer_type_for(geometries: list[QgsGeometry | None]) -> Qgis.WkbType | None:
    """Layer type for a sample: X or MultiX (if any is multi). None if there are no geometries.

    Types of different families do not fit a memory layer: an explicit error (Fast copy does accept
    them).
    """
    flat = {QgsWkbTypes.flatType(g.wkbType()) for g in geometries if g is not None and not g.isNull()}
    if not flat:
        return None
    singles = {QgsWkbTypes.singleType(t) for t in flat}
    if len(singles) > 1:
        names = ", ".join(sorted(QgsWkbTypes.displayString(t) for t in flat))
        raise GeoDuckError(
            tr(
                "Geometries of different types ({0}): a memory layer accepts a "
                "single type; use «Fast copy» or filter by type"
            ).format(names),
            code=ErrorCode.INVALID_ARGUMENT,
        )
    single = next(iter(singles))
    base = QgsWkbTypes.multiType(single) if any(QgsWkbTypes.isMultiType(t) for t in flat) else single
    sample = next(g for g in geometries if g is not None and not g.isNull())
    if QgsWkbTypes.hasZ(sample.wkbType()):
        base = QgsWkbTypes.addZ(base)
    if QgsWkbTypes.hasM(sample.wkbType()):
        base = QgsWkbTypes.addM(base)
    return base


def fit_geometry(g: QgsGeometry, layer_type: Qgis.WkbType) -> QgsGeometry:
    """Fits a geometry to the layer type (X → MultiX). Error if it is not compatible."""
    t = g.wkbType()
    if QgsWkbTypes.flatType(t) == QgsWkbTypes.flatType(layer_type):
        return g
    if QgsWkbTypes.isMultiType(layer_type) and QgsWkbTypes.singleType(
        QgsWkbTypes.flatType(layer_type)
    ) == QgsWkbTypes.flatType(t):
        g = QgsGeometry(g)
        g.convertToMultiType()
        return g
    raise GeoDuckError(
        tr("{0} geometry in a {1} layer: use «Fast copy» or filter by type").format(
            QgsWkbTypes.displayString(t), QgsWkbTypes.displayString(layer_type)
        ),
        code=ErrorCode.INVALID_ARGUMENT,
    )


def strip_unreadable(batch: pa.RecordBatch, plan: LoadPlan, offset: int) -> pa.RecordBatch:
    """Removes the auxiliary unreadable-geometry column; if any row has it, an error with its number (1 =
    first row of the result). Copies publish nothing (spatial-spec §3)."""
    flag = plan.unreadable_flag
    if flag is None or plan.geometry is None:
        return batch
    index = batch.schema.get_field_index(flag)
    if index < 0:
        return batch
    column = batch.column(index)
    if pc.any(column).as_py():
        first = column.to_pylist().index(True)
        raise unreadable_error(plan.geometry, offset + first + 1)
    keep = [i for i in range(batch.num_columns) if i != index]
    return pa.RecordBatch.from_arrays(
        [batch.column(i) for i in keep], schema=pa.schema([batch.schema.field(i) for i in keep])
    )
