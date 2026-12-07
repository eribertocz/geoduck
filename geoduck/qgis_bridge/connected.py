# SPDX-License-Identifier: GPL-2.0-or-later
"""Connected mode: create the `geoduck` layer (qgis-bridge-spec §5.1, ADR-0012).

A single worker operation gathers the metadata without reading the data in Python: columns (`DESCRIBE`),
identifier (integer primary key or a fingerprint of the row content), count, geometry types (WKB header),
extent (`ST_Extent_Agg` if `spatial` is already loaded; otherwise column statistics) and the GeoArrow field
for the CRS (C4). Then, on the main thread, the layer is created with the URI and published. No extensions
are loaded and the session configuration is not changed (ADR-0011).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QTimer

from geoduck.domain.bridge_types import (
    FAMILY_CODES,
    INTEGER_KEY_TYPES,
    GeometryFormat,
    LoadPlan,
    build_load_plan,
    family_code_sql,
    geometry_read_sql,
    missing_crs_warning,
    strip_terminator,
    unreadable_warning,
    wkb_family,
)
from geoduck.domain.errors import GeoDuckError, InvalidArgumentError
from geoduck.domain.i18n import tr
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest, describe_origin
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.qgis_bridge import sessions
from geoduck.qgis_bridge.convert import crs_from_field
from geoduck.qgis_bridge.extent import extent_from_stats, scan_extent
from geoduck.qgis_bridge.families import family, target_type
from geoduck.qgis_bridge.memory import LoadCancelledError
from geoduck.qgis_bridge.provider import IN_MEMORY, KEY, encode_uri

Done = Callable[[LoadReport | BaseException], None]

_INTEGER_KEYS = INTEGER_KEY_TYPES


def _rows(handle: Any, sql: str, max_rows: int = 100) -> list[tuple[Any, ...]]:
    return list(handle.execute(sql, max_rows=max_rows).rows)


def _source_info(handle: Any, source: tuple[str, str, str]) -> tuple[bool, list[str] | None]:
    """(is a base table, columns of its key or None) — like QGIS with PostGIS: the primary key and, if there
    is none, the `UNIQUE` constraint with all its columns `NOT NULL` (the one with fewest columns, integer
    first)."""
    db, schema, name = (quote_string_literal(p) for p in source)
    where = f"database_name = {db} AND schema_name = {schema} AND table_name = {name}"
    if not _rows(handle, f"SELECT 1 FROM duckdb_tables() WHERE {where}", 1):  # nosec B608
        return False, None
    constraints = _rows(
        handle,
        "SELECT constraint_type, constraint_column_names FROM duckdb_constraints() "  # nosec B608
        f"WHERE {where} AND constraint_type IN ('PRIMARY KEY', 'UNIQUE')",
        1000,
    )
    sql = f"SELECT column_name, is_nullable, data_type FROM duckdb_columns() WHERE {where}"  # nosec B608
    columns = _rows(handle, sql, 10_000)
    not_null = {str(c) for c, nullable, _ in columns if not nullable}
    types = {str(c): str(t) for c, _, t in columns}
    primary = [list(map(str, cols)) for kind, cols in constraints if kind == "PRIMARY KEY"]
    if primary:
        return True, primary[0]
    unique = [
        list(map(str, cols))
        for kind, cols in constraints
        if kind == "UNIQUE" and set(map(str, cols)) <= not_null
    ]
    if not unique:
        return True, None
    unique.sort(key=lambda cols: (len(cols), not (len(cols) == 1 and types.get(cols[0]) in _INTEGER_KEYS)))
    return True, unique[0]


def _edit_info(
    handle: Any, source: tuple[str, str, str], key: str | None
) -> tuple[str | None, str | None, list[str]]:
    """(reason why it is not editable or None, `nextval(...)` of the integer key, columns with a default
    value: in an insert without a value, DuckDB sets it)."""
    db, schema, name = (quote_string_literal(p) for p in source)
    readonly = _rows(handle, f"SELECT readonly FROM duckdb_databases() WHERE database_name = {db}", 1)  # nosec B608
    if readonly and readonly[0][0]:
        return tr("read only (database in read-only mode)"), None, []
    rows = _rows(
        handle,
        f"SELECT column_name, column_default FROM duckdb_columns() WHERE database_name = {db} "  # nosec B608
        f"AND schema_name = {schema} AND table_name = {name} AND column_default IS NOT NULL",
        10_000,
    )
    defaults = {str(c): str(d) for c, d in rows}
    expr = defaults.get(key) if key else None
    return None, expr if expr and expr.lower().startswith("nextval(") else None, sorted(defaults)


def header_codes(headers: list[str]) -> set[int]:
    """ISO WKB type codes from hex headers (`hex(ST_AsWKB(g))[1:10]`)."""
    codes = set()
    for h in headers:
        if not h or len(h) < 10:
            continue
        raw = bytes.fromhex(h[2:10])
        codes.add(int.from_bytes(raw, "little" if h[:2] == "01" else "big"))
    return codes


def wkb_type_name(headers: list[str]) -> tuple[str, str | None]:
    """Layer type (`Qgis.WkbType` by name) from ISO WKB hex headers, and a notice if needed.

    One family: the type that accepts all its geometries (Multi if any is; Z/M if any has it,
    spatial-spec §6). Several families: `Unknown`."""
    types = {Qgis.WkbType(c) for c in header_codes(headers)}
    if not types:
        return "Unknown", tr("No geometries: unknown geometry type")
    if len({family(t) for t in types}) > 1:
        return "Unknown", tr("Mixed geometry types: per-type symbology not available")
    note = None
    if len({(QgsWkbTypes.hasZ(t), QgsWkbTypes.hasM(t)) for t in types}) > 1:
        note = tr("Mixed Z/M dimensions: geometries without them are shown with NaN")
    return Qgis.WkbType(target_type(types)).name, note


def _reads_temporary(handle: Any, sql: str, source: tuple[str, str, str] | None) -> bool:
    """The query reads a temporary table or view: it disappears with the session (#183)."""
    if source is not None and source[0].lower() == "temp":
        return True
    temporary = {
        str(r[0]).lower()
        for r in _rows(
            handle,
            "SELECT table_name FROM duckdb_tables() WHERE temporary "
            "UNION SELECT view_name FROM duckdb_views() WHERE temporary",
            10_000,
        )
    }
    if not temporary:
        return False
    try:
        tree = json.loads(
            str(_rows(handle, f"SELECT json_serialize_sql({quote_string_literal(sql)})", 1)[0][0])
        )
    except Exception:
        return False
    stack: list[Any] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("type") == "BASE_TABLE":
                catalog = str(node.get("catalog_name") or "").lower()
                name = str(node.get("table_name") or "").lower()
                if catalog == "temp" or (not catalog and name in temporary):
                    return True
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return False


def _metadata(handle: Any, token: Any, request: LoadRequest) -> dict[str, Any]:  # noqa: PLR0912, PLR0915
    """Worker operation: everything the URI needs, without reading the data in Python."""
    inner = strip_terminator(request.sql)
    if _reads_temporary(handle, inner, request.source):
        raise InvalidArgumentError(
            tr("Temporary tables disappear when the session closes: they only load as a Copy.")
        )
    described = _rows(handle, f"DESCRIBE SELECT * FROM (\n{inner}\n) AS __geoduck_q", 10_000)  # nosec B608
    columns = [(str(r[0]), str(r[1])) for r in described]
    formats = {k: GeometryFormat(v) for k, v in request.formats}
    plan = build_load_plan(inner, columns, geometry=request.geometry, formats=formats or None)
    token.raise_if_cancelled()
    source_sql = ".".join(quote_identifier(p) for p in request.source) if request.source else None
    is_table, keys = _source_info(handle, request.source) if request.source else (False, None)
    scope, file = "session", None
    base = request.source[0] if request.source is not None else request.database
    if base:
        path = _rows(
            handle,
            "SELECT path FROM duckdb_databases() WHERE NOT internal AND path IS NOT NULL "  # nosec B608
            f"AND database_name = {quote_string_literal(base)}",
            1,
        )
        if path:  # database attached from a file: the layer outlives the session (§5.5)
            file = str(path[0][0])
            if request.source is not None:
                scope = "attached"
        else:
            file = IN_MEMORY
    if keys and len(keys) == 1 and dict(columns).get(keys[0]) in _INTEGER_KEYS:
        fid, key = "key", keys[0]  # the value is the FID
    elif keys:
        fid, key = "map", None  # any other key: FID assigned in memory (QGIS PktFidMap)
    elif is_table:
        fid, key = "rowid", None  # like `ctid` in PostgreSQL
    else:
        fid, key = "content", None
    readonly: str | None = None
    if request.source is not None and not is_table:
        readonly = tr("read only")
    elif not is_table:
        readonly = tr(
            "read only. To edit, open the table and use «Load into QGIS» → Connected, without filters"
        )
    key_default: str | None = None
    defaults: list[str] = []
    if is_table and request.source is not None:
        readonly, key_default, defaults = _edit_info(handle, request.source, key)
    count = int(_rows(handle, f"SELECT count(*) FROM (\n{inner}\n) AS __geoduck_q", 1)[0][0])  # nosec B608
    token.raise_if_cancelled()
    out: dict[str, Any] = {
        "plan": plan,
        "columns": columns,
        "fid": fid,
        "key": key,
        "readonly": readonly,
        "kind": "table" if is_table else ("view" if request.source is not None else None),
        "default": key_default,
        "defaults": defaults,
        "keys": keys,
        "table": is_table,
        "source": source_sql,
        "scope": scope,
        "file": file,
        "count": count,
        "headers": [],
        "extent": None,
        "field": None,
    }
    if plan.geometry is None:
        return out
    # GEOMETRY column, or a marked BLOB/VARCHAR converted in DuckDB (spatial-spec §5)
    g = geometry_read_sql(plan.geometry.name, plan.geometry.format)
    if plan.geometry.format is not GeometryFormat.GEOMETRY:
        raw = quote_identifier(plan.geometry.name)
        bad = int(
            _rows(
                handle,
                f"SELECT count(*) FROM (\n{inner}\n) AS __geoduck_q WHERE {raw} IS NOT NULL AND {g} IS NULL",  # nosec B608
                1,
            )[0][0]
        )
        out["unreadable"] = bad
        token.raise_if_cancelled()
    out["headers"] = [
        str(r[0])
        for r in _rows(
            handle,
            f"SELECT DISTINCT hex(st_aswkb({g}))[1:10] FROM (\n{inner}\n) AS __geoduck_q "  # nosec B608
            f"WHERE {g} IS NOT NULL",
            64,
        )
    ]
    token.raise_if_cancelled()
    if request.separate_types:  # «Split by type»: rows per family, for the count of each layer (§6)
        counts: dict[str, int] = {}
        for code, n in _rows(
            handle,
            f"SELECT {family_code_sql(g)}, count(*) FROM (\n{inner}\n) AS __geoduck_q "  # nosec B608
            f"WHERE {g} IS NOT NULL GROUP BY 1",
            100,
        ):
            name = wkb_family(int(code))
            counts[name] = counts.get(name, 0) + int(n)
        out["family_counts"] = counts
        out["nulls"] = count - sum(counts.values())
        token.raise_if_cancelled()
    spatial = _rows(handle, "SELECT loaded FROM duckdb_extensions() WHERE extension_name = 'spatial'", 1)
    if spatial and spatial[0][0]:
        box = _rows(
            handle,
            f"SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM "  # nosec B608
            f"(SELECT ST_Extent_Agg({g}) AS e FROM (\n{inner}\n) AS __geoduck_q)",
            1,
        )[0]
        out["extent"] = tuple(float(v) for v in box) if None not in box else None
    else:
        stats = _rows(handle, f"SELECT stats({g}) FROM (\n{inner}\n) AS __geoduck_q LIMIT 1", 1)  # nosec B608
        out["extent"] = extent_from_stats(stats[0][0]) if stats else None
    if out["extent"] is None and count:
        # Useless statistics (e.g. empty geometries give -inf…inf): a pass over the geometry.
        out["extent"] = scan_extent(handle, token, f"SELECT {g} FROM (\n{inner}\n) AS __geoduck_q")  # nosec B608
    batches: list[Any] = []  # the GeoArrow field (with its CRS) of one row
    handle.read_arrow(
        f"SELECT {quote_identifier(plan.geometry.name)} FROM ({plan.sql}) AS __geoduck_c "  # nosec B608
        f"WHERE {quote_identifier(plan.geometry.name)} IS NOT NULL LIMIT 1",
        batch_size=1,
        on_batch=batches.append,
        token=token,
    )
    if batches:
        out["field"] = batches[0].schema.field(plan.geometry.name)
    return out


class ConnectedLoad:
    """Creates and publishes a Connected layer. Created and used on the main thread."""

    mode = LoadMode.CONNECTED

    def __init__(
        self,
        engine: Any,
        request: LoadRequest,
        *,
        on_progress: Callable[[int], None],
        on_done: Done,
        on_layer: Callable[[QgsVectorLayer], None] | None = None,
        project: QgsProject | None = None,
    ) -> None:
        self._engine = engine
        self._request = request
        self._on_progress = on_progress
        self._on_done = on_done
        self._on_layer = on_layer
        self._project = project or QgsProject.instance()
        self._handle: Any = None
        self._finished = False
        self._timer = QTimer()
        self._timer.setInterval(20)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        request = self._request
        self._handle = self._engine.submit(lambda h, t: _metadata(h, t, request), database=request.database)
        self._timer.start()

    def cancel(self) -> None:
        if self._finished:
            return
        if self._handle is not None and not self._handle.future.done():
            self._engine.cancel(self._handle.op_id)
        self._end(LoadCancelledError(tr("Loading cancelled")))

    def _poll(self) -> None:
        if self._finished or not self._handle.future.done():
            return
        exc = self._handle.future.exception()
        if exc is not None:
            self._end(exc)
            return
        try:
            report = self._publish(self._handle.future.result())
        except BaseException as err:
            self._end(err)
            return
        self._end(report)

    def _crs(self, meta: dict[str, Any], plan: LoadPlan) -> QgsCoordinateReferenceSystem:
        override = self._request.crs_override
        if meta["field"] is not None:
            return crs_from_field(meta["field"], override)
        if override:
            return QgsCoordinateReferenceSystem(override)
        declared = plan.geometry.declared_crs if plan.geometry is not None else None
        return QgsCoordinateReferenceSystem(declared) if declared else QgsCoordinateReferenceSystem()

    def _publish(self, meta: dict[str, Any]) -> LoadReport:
        plan: LoadPlan = meta["plan"]
        warnings = list(plan.warnings)
        params: dict[str, Any] = {
            "session": sessions.register(self._engine),
            "source": meta["source"],
            "scope": meta["scope"],
            "file": meta["file"],
            "database": self._request.source[0] if self._request.source else None,
            # G7: database where a cell result ran; each read happens there
            "usedb": self._request.database if not self._request.source else None,
            "sql": strip_terminator(self._request.sql),
            "geom": plan.geometry.name if plan.geometry is not None else None,
            "geomformat": (
                plan.geometry.format.value
                if plan.geometry is not None and plan.geometry.format is not GeometryFormat.GEOMETRY
                else None
            ),
            "fid": meta["fid"],
            "key": meta["key"],
            "edit": "1" if meta["readonly"] is None else None,
            "default": meta["default"],
            "defaults": json.dumps(meta["defaults"]) if meta["defaults"] else None,
            "keys": json.dumps(meta["keys"]) if meta["fid"] == "map" else None,
            "count": meta["count"],
            "columns": meta["columns"],
        }
        #: CRS of the data (invalid if they bring none): also set on the layer (F-122)
        params_crs = QgsCoordinateReferenceSystem()
        if plan.geometry is not None:
            type_name, note = wkb_type_name(meta["headers"])
            params["type"] = type_name
            if note:
                warnings.append(note)
            if meta.get("unreadable"):
                warnings.append(unreadable_warning(plan.geometry, meta["unreadable"]))
            crs = self._crs(meta, plan)
            params_crs = crs
            if crs.isValid():
                params["crs"] = crs.authid() or crs.toWkt()
            else:
                warnings.append(missing_crs_warning(plan.geometry, self._request.crs_override))
            if meta["extent"] is not None:
                params["extent"] = ",".join(repr(v) for v in meta["extent"])
            elif meta["count"]:
                warnings.append(tr("Extent not available"))
        specs = self._specs(meta, params, warnings)
        layers = []
        for name, layer_params in specs:
            layer = QgsVectorLayer(encode_uri(layer_params), name, KEY)
            if not layer.isValid():
                raise GeoDuckError(
                    tr("QGIS could not create the connected layer: {0}").format(
                        layer.dataProvider().last_error
                    )
                )
            if plan.geometry is not None and not layer.crs().isValid():
                # F-122: with mixed types or collections («unknown» type), QGIS does not take the CRS from the
                # provider; the data's is set. Without a CRS in the data, none (C4: never invented)
                layer.setCrs(params_crs)
            layers.append(layer)
        self._finished = True  # before publishing: a drawing error is not a load failure
        self._project.addMapLayers(layers)  # all or none
        layer = layers[0]
        if self._on_layer is not None:
            for each in layers:
                self._on_layer(each)
        self._on_progress(meta["count"])
        return LoadReport(
            layer.id(),
            layer.name(),
            LoadMode.CONNECTED,
            meta["count"],
            tuple(warnings),
            origin=describe_origin(self._request, meta["kind"]),
            access=meta["readonly"] or tr("read-write"),
            layers=tuple((lyr.id(), lyr.name()) for lyr in layers) if len(layers) > 1 else (),
        )

    def _specs(
        self, meta: dict[str, Any], params: dict[str, Any], warnings: list[str]
    ) -> list[tuple[str, dict[str, Any]]]:
        """One layer; or, with «Split by type» and several families, one per family with its filter pushed
        down to DuckDB (spatial-spec §6). Rows without geometry go into none: their number is reported."""
        name = self._request.layer_name
        counts: dict[str, int] = meta.get("family_counts") or {}
        if not self._request.separate_types or len(counts) <= 1:
            return [(name, params)]
        by_family: dict[str, list[str]] = {}
        for h in meta["headers"]:
            codes = header_codes([h])
            if codes:
                by_family.setdefault(wkb_family(next(iter(codes))), []).append(h)
        warnings[:] = [w for w in warnings if not w.startswith(tr("Mixed geometry types"))]
        specs = []
        for fam in FAMILY_CODES:
            if fam not in counts:
                continue
            type_name, note = wkb_type_name(by_family.get(fam, []))
            if note and note not in warnings:
                warnings.append(note)
            specs.append(
                (f"{name} — {fam}", {**params, "family": fam, "type": type_name, "count": counts[fam]})
            )
        warnings.append(tr("Mixed geometry types: {0} Connected layers, one per type").format(len(specs)))
        if meta.get("nulls"):
            warnings.append(
                tr("{0} rows without geometry do not appear in the per-type layers").format(meta["nulls"])
            )
        return specs

    def _end(self, result: LoadReport | BaseException) -> None:
        self._timer.stop()
        if isinstance(result, BaseException) and self._finished:
            return
        self._finished = True
        self._on_done(result)
