# SPDX-License-Identifier: GPL-2.0-or-later
"""Send QGIS layers to DuckDB: the QGIS side (G8 · E2; qgis-import-spec §5, §6, §7; ADR-0015).

- `plan_layer` decides, for a layer, the columns (DuckDB names and types), the geometry with its CRS and the
  path: Connected of this session or GeoParquet → SQL inside DuckDB; the rest → Arrow batches.
- `LayerReader` (a `QgsTask`) reads the general-path layers from `QgsVectorLayerFeatureSource` —with its
  filter and, if asked, only the selection— and hands Arrow batches to the engine channel, with
  backpressure.
- `LayerImport` (main thread) starts the engine and the reader, reports progress and delivers the result
  once. Cancelling stops both: `ROLLBACK` and nothing changes.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeatureRequest,
    QgsProject,
    QgsProviderRegistry,
    QgsTask,
    QgsVectorLayer,
    QgsVectorLayerFeatureSource,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QMetaType, QTimer, QVariant

from geoduck.domain.channel import BatchChannel, ConsumerGoneError
from geoduck.domain.errors import InvalidArgumentError, OperationCancelledError
from geoduck.domain.files import OTHER, FileLayer, Reader, file_job, format_for, select_sql, vsi_path
from geoduck.domain.i18n import tr
from geoduck.domain.importing import (
    PATH_CONNECTED,
    PATH_FILE,
    PATH_GDAL,
    PATH_PARQUET,
    PATH_QGIS,
    SELECTION_VIEW,
    WKB_COLUMN,
    ImportColumn,
    ImportGeometry,
    ImportJob,
    ImportMode,
    ImportReport,
    SendCandidate,
    SendItem,
    SendRequest,
    column_names,
    duck_type_for,
    table_name_for,
    unique_name,
)
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.qgis_bridge import sessions
from geoduck.qgis_bridge.copies import is_copy
from geoduck.qgis_bridge.provider import FID, KEY, id_columns, key_alias
from geoduck.qgis_bridge.reproject import Reprojector

#: Features per Arrow batch (spike G8-A, F-114).
BATCH = 50_000
#: Authority codes DuckDB stores as they are without `spatial`; the rest go as PROJJSON (F-116).
_AUTHORITIES = ("EPSG", "ESRI", "OGC")

#: DuckDB type → Arrow type of the batch (those of `duck_type_for`).
_ARROW: dict[str, pa.DataType] = {
    "INTEGER": pa.int32(),
    "UINTEGER": pa.uint32(),
    "BIGINT": pa.int64(),
    "UBIGINT": pa.uint64(),
    "DOUBLE": pa.float64(),
    "BOOLEAN": pa.bool_(),
    "VARCHAR": pa.string(),
    "DATE": pa.date32(),
    "TIME": pa.time64("us"),
    "TIMESTAMP": pa.timestamp("us"),
    "TIMESTAMPTZ": pa.timestamp("us", tz="UTC"),
    "BLOB": pa.binary(),
    "VARCHAR[]": pa.list_(pa.string()),
    "BIGINT[]": pa.list_(pa.int64()),
    "DOUBLE[]": pa.list_(pa.float64()),
    "JSON": pa.string(),
}

# -- plan of a layer ---------------------------------------------------------------------------------


@dataclass
class LayerPlan:
    """What will be sent from a layer. `job` goes to the engine; the reader and the dialog use the rest."""

    #: None for a file (Files → DuckDB, §10).
    layer: QgsVectorLayer | None
    job: ImportJob
    path: str
    #: Only these features (the selection); None = all the layer shows (with its filter).
    fids: list[int] | None = None
    #: Features that will be sent (progress and large-layer notice); -1 if QGIS does not know.
    features: int = 0
    warnings: list[str] = field(default_factory=list)
    #: Columns with their DuckDB type, also on the SQL path: for the dialog and «Append rows».
    columns: tuple[ImportColumn, ...] = ()
    #: «Reproject to…»: transforms each geometry when reading it (general path).
    reprojector: Reprojector | None = None


def type_name(type_id: Any) -> str:
    """Name of a field's `QMetaType` (`int`, `QString`, `QDate`…): `QByteArray` in Qt 5, `bytes` in Qt 6.
    Empty if there is no type (the subtype of a field that is not a list: `b''` in Qt 5, None in Qt 6)."""
    if type_id is None:
        return ""
    name = QMetaType(int(type_id)).name()
    if name is None:
        return ""
    if not isinstance(name, (bytes, bytearray)):
        name = name.data()  # QByteArray
    return bytes(name).decode()


def crs_text(crs: QgsCoordinateReferenceSystem) -> str | None:
    """CRS for `ST_SetCRS`: `EPSG:…`, `ESRI:…` or `OGC:…` or, if custom, PROJJSON (F-116: DuckDB 1.5.0
    loses a WKT2). None if the layer has no CRS or it cannot be expressed."""
    if not crs.isValid():
        return None
    authid = str(crs.authid())
    if authid.split(":", maxsplit=1)[0].upper() in _AUTHORITIES:
        return authid
    if hasattr(crs, "toJsonString"):  # QGIS 4.x
        text = crs.toJsonString()
        if text:
            return str(text)
    from osgeo import osr  # noqa: PLC0415 - GDAL comes with QGIS

    srs = osr.SpatialReference()
    if srs.ImportFromWkt(crs.toWkt(QgsCoordinateReferenceSystem.WktVariant.WKT2_2019)) != 0:
        return None
    return str(srs.ExportToPROJJSON()) or None


def copy_fid_fields(layer: Any) -> set[int]:
    """The identifier the GeoPackage of a GeoDuck «Copy» added (`fid`, `geoduck_fid`…): it is not table
    data and does not go back to DuckDB (if it did, each round trip would add a column and the third load
    would fail). The table columns are all sent."""
    if not is_copy(layer) or layer.providerType() != "ogr":
        return set()
    fields = layer.fields()
    return {
        i
        for i in layer.primaryKeyAttributes()
        if fields.at(i).name() == "fid" or fields.at(i).name().startswith("geoduck_fid")
    }


def geometry_column_name(layer: QgsVectorLayer) -> str:
    """The name the layer gives its geometry (`geom`, `geometry`, `shape`…); `geom` if it brings none."""
    provider = layer.providerType()
    name = ""
    if provider == KEY:
        geometry = layer.dataProvider().plan.geometry
        name = geometry.name if geometry is not None else ""
    elif provider == "postgres":
        name = QgsProviderRegistry.instance().decodeUri(provider, layer.source()).get("geometryColumn", "")
    elif provider == "ogr":
        # the path the provider uses (absolute); `source()` can be relative to the project
        name = _ogr_geometry_column(layer.dataProvider().dataSourceUri() or layer.source())
    return name or "geom"


def _ogr_geometry_column(source: str) -> str:
    """Geometry name according to GDAL (`GetGeometryColumn`); empty if the format has none (Shapefile)."""
    from osgeo import ogr  # noqa: PLC0415 - GDAL comes with QGIS

    parts = QgsProviderRegistry.instance().decodeUri("ogr", source)
    try:  # with `UseExceptions` (QGIS 4 on Windows) GDAL raises instead of returning None
        ds = ogr.Open(parts.get("path", ""))
    except (RuntimeError, OSError):
        return ""
    if ds is None:
        return ""
    name = parts.get("layerName")
    lyr = ds.GetLayerByName(name) if name else ds.GetLayer(0)
    return str(lyr.GetGeometryColumn() or "") if lyr is not None else ""


def _parquet_metadata(path: str) -> dict[bytes, bytes] | None:
    """Metadata of a Parquet, or None if this PyArrow has no Parquet (F-130).

    `pyarrow.parquet` is imported here and not when GeoDuck loads: in some QGIS for Windows (OSGeo4W) its
    DLL does not load («not built with support for the Parquet file format») and GeoDuck must not fail to
    open because of that. Without it, a GeoParquet layer is sent by the general path (QGIS reads it), just
    as correct."""
    try:
        import pyarrow.parquet as pq  # noqa: PLC0415 - optional; see above
    except ImportError:
        return None
    try:
        return pq.read_schema(path).metadata or {}
    except (OSError, ValueError):
        return None


def geoparquet_path(layer: QgsVectorLayer) -> str | None:
    """File path if the layer is a GeoParquet DuckDB reads directly (§5.2)."""
    if layer.providerType() != "ogr":
        return None
    path = QgsProviderRegistry.instance().decodeUri("ogr", layer.source()).get("path", "")
    if not path.lower().endswith(".parquet") or not Path(path).is_file():
        return None
    metadata = _parquet_metadata(path)
    return path if metadata is not None and b"geo" in metadata else None


def gdal_source(layer: Any) -> tuple[str, str | None] | None:
    """The layer comes from a file of GeoDuck's list that DuckDB's GDAL reads (GeoPackage, Shapefile,
    FlatGeobuf, GeoJSON, KML, Geodatabase, Excel…): its path for `ST_Read` and the layer inside (§5.4)."""
    found = direct_source(layer)
    if found is None or found[2] is not Reader.GDAL:
        return None
    return found[0], found[1]


def direct_source(layer: Any) -> tuple[str, str | None, Reader] | None:
    """The layer comes from a file of GeoDuck's list that DuckDB reads without QGIS (§5.4, #140): with GDAL
    (`ST_Read`, needs `spatial`) or with its own reader (Parquet, Arrow; CSV and JSON only without geometry,
    because QGIS builds it from text columns DuckDB does not see as geometry). Path, inner layer and reader.
    A mounted drive (Google Drive, OneDrive) is just another path."""
    if layer.providerType() != "ogr":
        return None
    uri = layer.dataProvider().dataSourceUri() or layer.source()  # absolute: the «Copy» is a .gpkg
    parts = QgsProviderRegistry.instance().decodeUri("ogr", uri)
    path = str(parts.get("path") or "")
    if not path or not (os.path.isfile(path) or path.lower().endswith(".gdb")):
        return None
    fmt = format_for(path)
    if fmt is OTHER:
        return None
    if fmt.reader is Reader.GDAL:
        return vsi_path(path), (str(parts.get("layerName") or "") or None), Reader.GDAL
    if fmt.reader in (Reader.CSV, Reader.JSON) and layer.isSpatial():
        return None
    return path, None, fmt.reader


def plan_layer(  # noqa: PLR0912, PLR0915 - one path per branch (§5)
    layer: QgsVectorLayer,
    *,
    table: str,
    mode: ImportMode = ImportMode.CREATE,
    database: str = "memory",
    schema: str = "main",
    temporary: bool = False,
    only_selected: bool = False,
    as_view: bool = False,
    without_crs: bool = False,
    reproject_to: str | None = None,
    duckdb_reads: bool = False,
    direct: bool = True,
) -> LayerPlan:
    """The send of a layer to `table`. `duckdb_reads`: `spatial` loaded (DuckDB reads with GDAL); `direct`:
    DuckDB can read the layer's file (False after an attempt that failed: then QGIS reads, #140).
    `without_crs`: the user chose to send without CRS (F-120, §7). `reproject_to`: «Reproject to…» (§3),
    with QGIS/PROJ when reading; it forces the general path (§5.3)."""
    fids = sorted(layer.selectedFeatureIds()) if only_selected else None
    features = len(fids) if fids is not None else layer.featureCount()
    warnings: list[str] = []
    geometry = None
    reprojector = None
    if layer.isSpatial() and reproject_to:
        # Without a source CRS, Reprojector explains that one is needed (never invented: C4)
        reprojector = Reprojector(layer.crs(), reproject_to, sending=True)
    if layer.isSpatial():
        source_crs = reprojector.target if reprojector is not None else layer.crs()
        crs = None if without_crs else crs_text(source_crs)
        if crs is None and not without_crs and source_crs.isValid():
            raise InvalidArgumentError(
                tr("The CRS of «{0}» cannot be expressed: reproject the layer or send it without CRS").format(
                    layer.name()
                )
            )
        geometry = ImportGeometry(geometry_column_name(layer), crs)
    skipped = copy_fid_fields(layer)
    fields = [(i, f) for i, f in enumerate(layer.fields()) if i not in skipped]
    if geometry is not None and QgsWkbTypes.isCurvedType(layer.wkbType()):
        warnings.append(tr("Curves are converted to straight segments: the database has no curves"))
    taken = [geometry.name] if geometry is not None else []
    names, renamed = column_names([*taken, *(f.name() for _i, f in fields)])
    warnings += renamed
    columns: list[ImportColumn] = []
    for k, (i, f) in enumerate(fields):
        duck, note = duck_type_for(type_name(f.type()), type_name(f.subType()) or None)
        if note:
            warnings.append(f"«{f.name()}»: {note}")
        columns.append(ImportColumn(names[len(taken) + k], f"c{i}", duck))
    common: dict[str, Any] = {"database": database, "schema": schema, "temporary": temporary}

    provider = layer.dataProvider()
    same_session = layer.providerType() == KEY and provider.engine() is not None
    connected = same_session and provider.engine() is sessions.current()
    if reprojector is not None and connected:
        # Reading it with QGIS would ask for pages from the worker writing the send: it would deadlock
        raise InvalidArgumentError(
            tr("A Connected layer of this session is sent with its CRS: it cannot be reprojected")
        )
    if reprojector is not None:  # DuckDB does not transform without `spatial`: QGIS reads (§5.3)
        if as_view:
            raise InvalidArgumentError(tr("A view cannot be reprojected: it is sent as a copy"))
        job = ImportJob(layer.name(), table, mode, tuple(columns), geometry, **common)
        warnings.append(reprojector.note)
        return LayerPlan(layer, job, PATH_QGIS, fids, features, warnings, tuple(columns), reprojector)

    # Path 1: Connected layer of this session → SQL inside DuckDB (§5.1)
    if connected:
        sql, selection = _connected_sql(provider, columns, geometry, fids)
        job = ImportJob(
            layer.name(),
            table,
            mode,
            (),
            geometry,
            source_sql=sql,
            source_database=provider.use_database,
            selection=selection,
            **common,
        )
        # The Connected layer's columns keep their DuckDB type (they do not go through QGIS)
        kept = tuple(
            ImportColumn(c.name, c.source, f.source_type)
            for f, c in zip(provider.plan.fields, columns, strict=True)
        )
        return LayerPlan(layer, job, PATH_CONNECTED, fids, features, warnings, kept)

    # Path 2: GeoParquet without selection or filter → read_parquet (§5.2)
    parquet = geoparquet_path(layer)
    if parquet is not None and fids is None and not layer.subsetString():
        sql = _parquet_sql(parquet, geometry)
        job = ImportJob(layer.name(), table, mode, (), geometry, source_sql=sql, as_view=as_view, **common)
        return LayerPlan(layer, job, PATH_PARQUET, None, features, warnings, tuple(columns))
    if as_view:
        raise InvalidArgumentError(
            tr("A view is only possible for a GeoParquet layer without selection or filter")
        )

    # Path 4: file DuckDB reads → `ST_Read` (GDAL, with `spatial`) or its own reader (Parquet, Arrow,
    # CSV, JSON; #140), without going through QGIS (§5.4; up to 23× faster, measured 2026-11-07). The layer
    # filter goes as `WHERE` and is checked against the rows QGIS shows. No selection or «Append rows» (the
    # reader's columns may not be QGIS's).
    if direct and mode is not ImportMode.APPEND and fids is None:
        job_direct = _direct_job(layer, table, mode, geometry, without_crs, common, spatial=duckdb_reads)
        if job_direct is not None:
            return LayerPlan(layer, job_direct, PATH_GDAL, None, features, warnings, tuple(columns))

    # Path 3: QGIS read in Arrow batches (§5.3)
    job = ImportJob(layer.name(), table, mode, tuple(columns), geometry, **common)
    return LayerPlan(layer, job, PATH_QGIS, fids, features, warnings, tuple(columns))


def _direct_job(  # noqa: PLR0917 - what `plan_layer` already decided
    layer: QgsVectorLayer,
    table: str,
    mode: ImportMode,
    geometry: ImportGeometry | None,
    without_crs: bool,
    common: dict[str, Any],
    *,
    spatial: bool,
) -> ImportJob | None:
    source = direct_source(layer)
    if source is None:
        return None
    path, inner, reader = source
    if reader is Reader.GDAL and not spatial:
        return None  # no `spatial` loaded: DuckDB cannot use GDAL, QGIS reads (or the user loads it)
    item = FileLayer(
        path,
        format_for(path).key,
        layer.name(),
        layer=inner,
        gdal_source=path if reader is Reader.GDAL else "",
        geometry_column=geometry.name if geometry is not None else None,
        crs=geometry.crs if geometry is not None else None,
    )
    sql = select_sql(item, without_crs=without_crs)
    subset = layer.subsetString().strip()
    expected = None
    if subset:  # the QGIS filter, as the user wrote it; if DuckDB gives other rows, it fails (§5.4)
        sql = f"SELECT * FROM ({sql}) AS __geoduck_layer WHERE {subset}"  # nosec B608
    count = int(layer.featureCount())
    if (subset or reader in (Reader.CSV, Reader.JSON)) and count >= 0:
        # CSV and JSON: QGIS and DuckDB can read the file differently; if they give other rows, QGIS reads
        expected = count
    return ImportJob(
        layer.name(),
        table,
        mode,
        (),
        geometry,
        source_sql=sql,
        expected_rows=expected,
        source_arrow=item.path if reader is Reader.ARROW else None,
        **common,
    )


def _connected_sql(
    provider: Any, columns: list[ImportColumn], geometry: ImportGeometry | None, fids: list[int] | None
) -> tuple[str, pa.Table | None]:
    """`SELECT` over the Connected layer's query (with its filter). The selection goes as an Arrow table of
    ids joined with `SEMI JOIN` (F-119: an `IN` with 100 000 values takes up to 1.2 s)."""
    parts = [
        f"{quote_identifier(f.name)} AS {quote_identifier(c.name)}"
        for f, c in zip(provider.plan.fields, columns, strict=True)
    ]
    if geometry is not None:
        geom = quote_identifier(provider.plan.geometry.name)
        if geometry.crs:
            geom = f"ST_SetCRS({geom}, {quote_string_literal(geometry.crs)})"
        parts.append(f"{geom} AS {quote_identifier(geometry.name)}")
    select = f"SELECT {', '.join(parts)} FROM ({provider.base}) AS __geoduck_layer"  # nosec B608
    if fids is None:
        return select, None
    # Like `fid_filter_sql`: in `map` mode, the key values; in the others, the FID
    if provider.fid_mode == "map":
        ids = id_columns("map", provider.keys)
        keys = provider.keys_for(fids)
        selection = pa.table({key_alias(i): [k[i] for k in keys] for i in range(len(ids))})
    else:
        ids = [FID]
        selection = pa.table({FID: pa.array(fids, type=pa.int64())})
    using = ", ".join(quote_identifier(c) for c in ids)
    return f"{select} SEMI JOIN {quote_identifier(SELECTION_VIEW)} USING ({using})", selection


def _parquet_sql(path: str, geometry: ImportGeometry | None) -> str:
    """`read_parquet` with the layer's geometry and CRS (without `spatial`, DuckDB does not read the CRS:
    F-118)."""
    source = f"read_parquet({quote_string_literal(path)})"
    if geometry is None:
        return f"SELECT * FROM {source}"  # nosec B608
    geo = json.loads((_parquet_metadata(path) or {})[b"geo"])
    column = quote_identifier(str(geo.get("primary_column") or "geometry"))
    value = f"ST_SetCRS({column}, {quote_string_literal(geometry.crs)})" if geometry.crs else column
    return f"SELECT * EXCLUDE ({column}), {value} AS {quote_identifier(geometry.name)} FROM {source}"  # nosec B608


# -- background read ------------------------------------------------------------------------


def _value(v: Any) -> Any:
    """Value of a QGIS attribute for Arrow: NULL → None (QVariant in Qt 5, None in Qt 6); Qt dates, times and
    bytes → Python."""
    if v is None or (isinstance(v, QVariant) and v.isNull()):
        return None
    if hasattr(v, "toPyDateTime"):
        return v.toPyDateTime() if v.isValid() else None
    if hasattr(v, "toPyDate"):
        return v.toPyDate() if v.isValid() else None
    if hasattr(v, "toPyTime"):
        return v.toPyTime() if v.isValid() else None
    if type(v).__name__ == "QByteArray":
        return None if v.isNull() else bytes(v.data())
    return v


def _array(values: list[Any], duck: str) -> pa.Array:
    if duck == "JSON":
        values = [None if v is None else json.dumps(v, default=str) for v in values]
    elif duck == "TIMESTAMPTZ":
        values = [v.astimezone(dt.timezone.utc) if isinstance(v, dt.datetime) else v for v in values]
    elif duck.endswith("[]"):
        values = [None if v is None else [_value(x) for x in v] for v in values]
    return pa.array(values, type=_ARROW[duck])


def _batch(job: ImportJob, rows: list[list[Any]], wkbs: list[bytes | None]) -> pa.RecordBatch:
    arrays = {c.source: _array([r[k] for r in rows], c.duck_type) for k, c in enumerate(job.columns)}
    if job.geometry is not None:
        arrays[WKB_COLUMN] = pa.array(wkbs, type=pa.binary())
    if not arrays:  # layer without fields or geometry: it only counts rows
        return pa.record_batch({"__geoduck_row": pa.nulls(len(rows))})
    return pa.record_batch(arrays)


class LayerReader(QgsTask):  # type: ignore[misc]
    """Reads the general-path layers and hands `(index, batch)` to the engine channel.

    QGIS deletes the task when it ends: its creator does not touch it again. It reports what was read with
    `on_read` (from the task thread) and stops by itself when the engine leaves the channel (error or
    cancellation). Cancelling it from the QGIS task bar cancels the whole send: the engine rolls back."""

    def __init__(
        self, plans: list[tuple[int, LayerPlan]], channel: BatchChannel[Any], on_read: Callable[[int], None]
    ) -> None:
        super().__init__(tr("GeoDuck: send QGIS layers"), QgsTask.Flag.CanCancel)
        # Sources are created here, on the main thread; they are read on the task thread (F-117)
        self._sources = [
            (i, p.job, p.fids, p.reprojector, QgsVectorLayerFeatureSource(p.layer)) for i, p in plans
        ]
        self._linear = {i: p.layer is not None and may_have_curves(p.layer.wkbType()) for i, p in plans}
        self._channel = channel
        self._on_read = on_read
        self._total = max(sum(max(p.features, 0) for _, p in plans), 1)
        self._read_rows = 0

    def run(self) -> bool:
        try:
            for index, job, fids, reprojector, source in self._sources:
                self._read(index, job, fids, reprojector, source)
            self._channel.finish()
        except ConsumerGoneError:
            return False  # the engine already ended (error or cancellation) and reports it
        except Exception as exc:  # the engine rolls back and reports it
            self._channel.fail(exc)
            return False
        return True

    def _read(
        self, index: int, job: ImportJob, fids: list[int] | None, reprojector: Reprojector | None, source: Any
    ) -> None:
        request = QgsFeatureRequest()
        if fids is not None:
            request.setFilterFids(fids)
        if job.geometry is None:
            request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        indexes = [int(c.source[1:]) for c in job.columns]  # `c{i}`: field i of the layer
        linearize = self._linear.get(index, False)
        rows: list[list[Any]] = []
        wkbs: list[bytes | None] = []
        sent = False
        for f in source.getFeatures(request):
            if self._channel.abandoned:
                raise ConsumerGoneError
            if self.isCanceled():
                raise OperationCancelledError(tr("Sending cancelled"))
            attrs = f.attributes()
            rows.append([_value(attrs[k]) for k in indexes])
            if job.geometry is not None:
                g = f.geometry()
                if linearize and not g.isNull() and QgsWkbTypes.isCurvedType(g.wkbType()):
                    g.convertToStraightSegment()  # DuckDB has no curves: straight segments (#141)
                if reprojector is not None and not g.isNull() and not g.isEmpty():
                    g = reprojector.geometry(g, f.id())  # the FID: the failing feature, to find it in QGIS
                wkbs.append(None if g.isNull() else bytes(g.asWkb()))
            if len(rows) == BATCH:
                self._put(index, job, rows, wkbs)
                rows, wkbs, sent = [], [], True
        if rows or not sent:  # a layer without features sends an empty batch: its table is created anyway
            self._put(index, job, rows, wkbs)

    def _put(self, index: int, job: ImportJob, rows: list[list[Any]], wkbs: list[bytes | None]) -> None:
        self._channel.put((index, _batch(job, rows, wkbs)))
        self._read_rows += len(rows)
        self._on_read(self._read_rows)
        self.setProgress(min(99.0, 100.0 * self._read_rows / self._total))


def may_have_curves(wkb_type: Any) -> bool:
    """The layer is of curves, or of a type that can bring them (collections, «unknown»)."""
    flat = QgsWkbTypes.flatType(wkb_type)
    return bool(QgsWkbTypes.isCurvedType(wkb_type)) or flat in (
        Qgis.WkbType.Unknown,
        Qgis.WkbType.GeometryCollection,
    )


# -- orchestration ------------------------------------------------------------------------------------

Done = Callable[[ImportReport | BaseException], None]


class LayerImport:
    """A send in progress: the engine writes and, if there are general-path layers, `LayerReader` reads them.
    Created and used only on the main thread; `on_done` is called once."""

    def __init__(
        self,
        engine: Any,
        plans: list[LayerPlan],
        *,
        on_progress: Callable[[int], None],
        on_done: Done,
    ) -> None:
        self._engine = engine
        self._plans = plans
        self._on_progress = on_progress
        self._on_done = on_done
        self._channel: BatchChannel[Any] = BatchChannel(capacity=2)
        self._handle: Any = None
        #: Features read from QGIS (the reader task writes them; an `int` is assigned at once).
        self.read = 0
        #: Only kept: without a Python reference, PyQGIS loses the task's `run`. Never used,
        #: because QGIS deletes it when it ends.
        self._reader: LayerReader | None = None
        self._finished = False
        self._timer = QTimer()
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        self._handle = self._engine.import_batches([p.job for p in self._plans], self._channel)
        general = [(i, p) for i, p in enumerate(self._plans) if not p.job.by_sql]
        if general:
            self._reader = LayerReader(general, self._channel, self._set_read)
            QgsApplication.taskManager().addTask(self._reader)
        else:
            self._channel.finish()
        self._timer.start()

    def _set_read(self, rows: int) -> None:
        self.read = rows

    @property
    def finished(self) -> bool:
        return self._finished

    def cancel(self) -> None:
        """`ROLLBACK` in the engine; the reader, on seeing the channel left, stops reading."""
        if self._finished or self._handle is None:
            return
        self._engine.cancel(self._handle.op_id)
        self._channel.abandon()  # also if the engine has not started yet: nobody will read the channel

    def _poll(self) -> None:
        if self._finished:
            return
        self._on_progress(self.read)
        if not self._handle.future.done():
            return
        self._finished = True
        self._timer.stop()
        self._channel.abandon()  # nobody else reads the channel: the reader, if still going, stops
        exc = self._handle.future.exception()
        if exc is not None:
            self._on_done(exc)
            return
        report: ImportReport = self._handle.future.result()
        warnings = tuple(w for p in self._plans for w in p.warnings)
        self._on_done(ImportReport(report.tables, warnings + report.warnings))


# -- the dialog and the send (G8 · E3) -------------------------------------------------------------------


def _source_label(layer: Any) -> str:
    provider = str(layer.providerType())
    if provider == KEY:
        return tr("Connected (GeoDuck)")
    if provider == "memory":
        return tr("Memory")
    if provider == "delimitedtext":
        return "CSV"
    if provider == "postgres":
        return "PostGIS"
    if provider == "ogr":
        storage = str(layer.dataProvider().storageType() or "OGR")
        return "GeoPackage" if storage == "GPKG" else storage
    return provider


#: QGIS providers that read from a database or a web service (step 3 traceability).
_DATABASES = {
    "postgres": "POSTGIS",
    "mssql": "SQL SERVER",
    "oracle": "ORACLE",
    "hana": "HANA",
    "spatialite": "SPATIALITE",
}
_WEB = {"wfs": "WFS", "oapif": "OGC API", "arcgisfeatureserver": "ARCGIS"}


def source_trace(layer: Any) -> tuple[str, str]:
    """Where the layer comes from (type and short format) for traceability (workspace-pro-spec §9)."""
    provider = str(layer.providerType())
    if provider == KEY:
        return "duckdb", "DUCKDB"
    if provider == "memory":
        return "memory", tr("MEMORY")
    if provider in _DATABASES:
        return "database", _DATABASES[provider]
    if provider in _WEB:
        return "web", _WEB[provider]
    if provider in ("ogr", "delimitedtext"):
        path = str(QgsProviderRegistry.instance().decodeUri(provider, layer.source()).get("path") or "")
        if path:
            name = os.path.basename(path.rstrip("/\\")).lower()
            short = "OSM" if name.endswith(".osm.pbf") else (os.path.splitext(name)[1].lstrip(".") or "OGR")
            return "file", short.upper()
    return "other", provider.upper()


def _crs_label(layer: QgsVectorLayer) -> str | None:
    crs = layer.crs()
    if not layer.isSpatial() or not crs.isValid():
        return None
    return crs.authid() or tr("custom")


def _vector_layer(layer: Any) -> bool:
    return isinstance(layer, QgsVectorLayer)


def describe_layer(layer: Any, table: str) -> SendCandidate:
    """The layer for the dialog: without reading features. A layer that cannot be sent carries its reason."""
    name = layer.name()
    if not _vector_layer(layer):
        return SendCandidate(
            layer.id(),
            name,
            "",
            -1,
            0,
            None,
            None,
            False,
            PATH_QGIS,
            (),
            None,
            (),
            table,
            problem=tr("only vector layers can be sent"),
        )
    if not layer.isValid():
        return SendCandidate(
            layer.id(),
            name,
            _source_label(layer),
            -1,
            0,
            None,
            None,
            False,
            PATH_QGIS,
            (),
            None,
            (),
            table,
            problem=tr("the layer is not valid"),
        )
    crs_problem = False
    try:
        plan = plan_layer(layer, table=table)
    except InvalidArgumentError:  # CRS that cannot be expressed (§7): only «without CRS»
        plan = plan_layer(layer, table=table, without_crs=True)
        crs_problem = True
    path = plan.path
    direct = direct_source(layer)
    if path == PATH_QGIS and direct is not None:
        path = PATH_GDAL  # DuckDB copies it (with GDAL, if `spatial` is loaded or the user activates it)
    geometry_type = QgsWkbTypes.displayString(layer.wkbType()) if layer.isSpatial() else None
    kind, short = source_trace(layer)
    warnings = list(plan.warnings)
    crs = layer.crs()
    if (
        layer.isSpatial()
        and crs.isValid()
        and not crs_problem
        and crs.authid().split(":", 1)[0] not in _AUTHORITIES
    ):
        warnings.append(tr("Custom CRS: it is stored with its full definition (PROJJSON)"))
    return SendCandidate(
        layer.id(),
        name,
        _source_label(layer),
        layer.featureCount(),
        layer.selectedFeatureCount(),
        geometry_type,
        _crs_label(layer),
        bool(layer.subsetString()),
        path,
        plan.columns,
        plan.job.geometry,
        tuple(warnings),
        table,
        crs_problem=crs_problem,
        source_kind=kind,
        source_format=short,
        needs_spatial=direct is None or direct[2] is Reader.GDAL,
    )


class LayerSender:
    """`LayerSender` port (app): describes the layers for the dialog and sends what the user confirmed."""

    def __init__(self, project: QgsProject | None = None) -> None:
        self._project = project or QgsProject.instance()

    def describe(self, layer_ids: list[str] | None) -> list[SendCandidate]:
        if layer_ids is None:
            layers = [n.layer() for n in self._project.layerTreeRoot().findLayers()]
        else:
            layers = [self._project.mapLayer(i) for i in layer_ids]
        out: list[SendCandidate] = []
        taken: list[str] = []
        for layer in layers:
            if layer is None:
                continue
            table = unique_name(table_name_for(layer.name()), taken)
            taken.append(table)
            out.append(describe_layer(layer, table))
        return out

    def start(
        self,
        engine: Any,
        request: SendRequest,
        *,
        on_progress: Callable[[int], None],
        on_done: Callable[[ImportReport | BaseException], None],
    ) -> LayerImport:
        plans = []
        for item in request.items:
            if item.file is not None:  # Files → DuckDB (§10): DuckDB reads and copies it
                plans.append(self._file_plan(item, request))
                continue
            layer = self._project.mapLayer(item.layer_id)
            if not _vector_layer(layer):
                raise InvalidArgumentError(tr("The layer is no longer in the project"))
            parquet = geoparquet_path(layer) is not None
            plans.append(
                plan_layer(
                    layer,
                    table=item.table,
                    mode=item.mode,
                    database=request.database,
                    schema=request.schema,
                    temporary=request.temporary,
                    only_selected=request.only_selected and layer.selectedFeatureCount() > 0,
                    as_view=request.as_view
                    and not request.reproject_to
                    and parquet
                    and not layer.subsetString()
                    and not (request.only_selected and layer.selectedFeatureCount() > 0),
                    without_crs=request.without_crs,
                    reproject_to=request.reproject_to,
                    duckdb_reads=request.duckdb_reads,
                    direct=request.direct,
                )
            )
        job = LayerImport(engine, plans, on_progress=on_progress, on_done=on_done)
        job.start()
        return job

    @staticmethod
    def _file_plan(item: SendItem, request: SendRequest) -> LayerPlan:
        source = item.file
        job = file_job(
            source,
            table=item.table,
            mode=item.mode,
            database=request.database,
            schema=request.schema,
            temporary=request.temporary,
            without_crs=request.without_crs,
        )
        return LayerPlan(None, job, PATH_FILE, None, max(source.rows, 0), [], ())
