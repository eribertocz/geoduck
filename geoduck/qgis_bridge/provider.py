# SPDX-License-Identifier: GPL-2.0-or-later
# ruff: noqa: N802, N803 - method names imposed by the QGIS API
"""`geoduck` provider: Connected layer read on demand (qgis-bridge-spec §5, ADR-0012).

Each QGIS request (drawing, identify, attribute table) is translated to SQL over the normalized query of §7
and asked of the session worker in **pages** of at most `PAGE` rows, with priority over the queued work
(§5.3). The provider never touches the connection: it only sends operations to the worker and waits for
their result (from QGIS drawing threads, or briefly from the main one).

The URI carries everything needed to build the provider without talking to the session (columns and types,
identifier, CRS, extent, count). If the session does not exist or the read fails (e.g. after a DETACH), the
layer stays valid but becomes «unavailable»: empty and without errors (§5.5).

Feature identifier (FID), like QGIS's `postgres` provider (§5.1):
- `fid=key`: primary key or a single-column integer `UNIQUE NOT NULL`: its value is the FID;
- `fid=map`: any other key of the table (text, UUID, date, several columns): the FID is assigned in memory
  to each value (`PktFidMap`);
- `fid=rowid`: table without a key, like `ctid` in PostgreSQL. It can change if DuckDB compacts the table
  after deleting rows; the save detects it by each row's fingerprint and never writes to another one (§5.4);
- `fid=content`: view or query, automatic: fingerprint of the row content (read only). Identical rows
  share a FID; pages skip the ties already delivered.
Pages advance by the identifier (`> last ORDER BY identifier LIMIT n`); never `OFFSET`.
"""

from __future__ import annotations

import ctypes
import json
import os
import threading
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any
from urllib.parse import parse_qsl, urlencode

from qgis.core import (
    Qgis,
    QgsAbstractFeatureIterator,
    QgsAbstractFeatureSource,
    QgsCoordinateReferenceSystem,
    QgsCsException,
    QgsDataProvider,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeature,
    QgsFeatureIterator,
    QgsFeatureRequest,
    QgsFields,
    QgsGeometry,
    QgsMessageLog,
    QgsProviderMetadata,
    QgsProviderRegistry,
    QgsRectangle,
    QgsVectorDataProvider,
)

from geoduck.domain.bridge_types import (
    UNREADABLE,
    GeometryFormat,
    LoadPlan,
    build_load_plan,
    family_filter_sql,
    geometry_read_sql,
    strip_terminator,
)
from geoduck.domain.i18n import tr
from geoduck.domain.sql_text import quote_identifier, quote_string_literal
from geoduck.qgis_bridge import sessions
from geoduck.qgis_bridge.convert import column_converter, fields_for
from geoduck.qgis_bridge.extent import filtered_extent
from geoduck.qgis_bridge.families import fit_to
from geoduck.qgis_bridge.qgis_compat import (
    FilterType,
    ProviderCapability,
    RequestFlag,
    calculate_transform,
    read_flags,
)
from geoduck.qgis_bridge.sql_compile import compile_expression

KEY = "geoduck"
DESCRIPTION = tr("GeoDuck (Connected)")
#: Rows per page (qgis-bridge-spec §5.2): the worker is free between pages.
PAGE = 50_000
#: Internal column with the FID in the base query.
FID = "__geoduck_fid"
#: Internal column with the row fingerprint (`hash` of all its columns): conflict detection (§5.4).
HASH = "__geoduck_h"
#: Deterministic tie-break between different rows with the same content FID (second fingerprint).
ORD = "__geoduck_ord"
#: Maximum wait for a page from the main thread: the interface freezes no longer than this if the
#: session is busy (e.g. with a Memory load that, in turn, waits for the main thread).
MAIN_WAIT = 5.0
#: Maximum wait from a drawing thread (cut short if QGIS cancels the drawing).
RENDER_WAIT = 600.0
_POLL = 0.05

_pinned: set[int] = set()
_pinned_lock = threading.Lock()


def keep_thread_state() -> None:
    """Keeps the Python state of the QGIS thread that calls the provider.

    QGIS draws on threads Python did not create. On each call to `fetchFeature`, Python creates the thread
    state and destroys it on return (`PyGILState_Ensure`/`Release` with the counter at zero): ~13 µs per
    feature, more than twice what building it costs (19 s against 5.7 s when drawing 1 M points). An extra
    call to `PyGILState_Ensure`, without its `Release`, keeps that state alive while the thread lives
    (QGIS's come from a reusable pool). It only affects threads foreign to Python that already run provider
    code; if `ctypes` does not allow it, everything still works, more slowly.
    """
    if threading.current_thread() is threading.main_thread():
        return
    ident = threading.get_ident()
    with _pinned_lock:
        if ident in _pinned:
            return
        _pinned.add(ident)
    try:
        ctypes.pythonapi.PyGILState_Ensure.restype = ctypes.c_int
        ctypes.pythonapi.PyGILState_Ensure()
    except (AttributeError, OSError):  # pragma: no cover - Python without exported symbols
        pass


#: `file` of a layer whose database is in memory: no file with the same alias replaces it.
IN_MEMORY = ":memory:"


def same_file(a: str, b: str) -> bool:
    """Both paths are the same file (case-insensitive where the system is)."""
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def encode_uri(params: dict[str, Any]) -> str:
    """Layer URI: `key=value` pairs encoded as in a URL; the columns, in JSON."""
    out = dict(params)
    out["columns"] = json.dumps([list(c) for c in params["columns"]])
    return urlencode({k: v for k, v in out.items() if v is not None})


def decode_uri(uri: str) -> dict[str, Any]:
    params: dict[str, Any] = dict(parse_qsl(uri, keep_blank_values=True))
    params["columns"] = [tuple(c) for c in json.loads(params.get("columns", "[]"))]
    return params


def row_hash_sql(columns: list[str]) -> str:
    """Fingerprint of a row in DuckDB: the same when reading (layer) and when saving (conflict check)."""
    return "hash(" + ", ".join(quote_identifier(c) for c in columns) + ")"


def content_fid_sql(columns: list[str]) -> tuple[str, str]:
    """(FID, tie-break) of a row without a key: two fingerprints of its content, as non-negative BIGINT."""
    cols = ", ".join(quote_identifier(c) for c in columns)
    return f"(hash({cols}) >> 1)::BIGINT", f"hash({cols}, 1)"


def key_alias(i: int) -> str:
    """Internal column with the i-th key column (`map` mode), without clashing with the fields."""
    return f"__geoduck_k{i}"


def id_columns(fid: str, keys: list[str] | None) -> list[str]:
    """Internal columns that identify the row and order the pages, according to the FID mode."""
    if fid == "map":
        return [key_alias(i) for i in range(len(keys or []))]
    if fid == "content":
        return [FID, ORD]
    return [FID]


def base_sql(  # noqa: PLR0917 - the URI pieces that define the query
    plan: LoadPlan,
    inner: str,
    fid: str,
    key: str | None,
    columns: list[str],
    keys: list[str] | None = None,
    source: str | None = None,
    editable: bool = False,
) -> str:
    """Base query of the layer: identifier, normalized columns (§7), primary geometry and, in editable
    layers, the fingerprint of each row (`hash` of all its columns: conflicts, §5.4).

    `fid`: `key` (integer key: its value is the FID), `map` (another key: `keys` in internal columns; the
    FID is assigned in memory), `rowid` (table without a key, like `ctid` in PostgreSQL) or `content` (view
    or query without an identifier: content fingerprint). `columns`: all the columns of `inner`.
    """
    body = strip_terminator(inner)
    fid_col = quote_identifier(FID)
    hashed = editable and fid in ("key", "map", "rowid")
    extra = f"{row_hash_sql(columns)} AS {quote_identifier(HASH)}, " if hashed else ""
    if fid == "key" and key:
        numbered = f"SELECT {quote_identifier(key)} AS {fid_col}, {extra}* FROM (\n{body}\n) AS __geoduck_s"  # nosec B608
    elif fid == "map" and keys:
        ident = ", ".join(
            f"{quote_identifier(k)} AS {quote_identifier(key_alias(i))}" for i, k in enumerate(keys)
        )
        numbered = f"SELECT {ident}, {extra}* FROM (\n{body}\n) AS __geoduck_s"  # nosec B608
    elif fid == "rowid" and source:
        numbered = f"SELECT rowid AS {fid_col}, {extra}* FROM {source}"  # nosec B608
    else:
        content, order = content_fid_sql(columns)
        ident = f"{content} AS {fid_col}, {order} AS {quote_identifier(ORD)}"
        numbered = f"SELECT {ident}, * FROM (\n{body}\n) AS __geoduck_s"  # nosec B608
        fid = "content"
    ids = [quote_identifier(c) for c in id_columns(fid, keys)]
    cols = ids + [f"{f.expression} AS {quote_identifier(f.name)}" for f in plan.fields]
    if plan.geometry is not None:
        g = plan.geometry
        cols.append(f"{geometry_read_sql(g.name, g.format)} AS {quote_identifier(g.name)}")
        if g.format is not GeometryFormat.GEOMETRY:  # unreadable: for the diagnosis (spatial-spec §9)
            raw = quote_identifier(g.name)
            flag = f"({raw} IS NOT NULL AND {geometry_read_sql(g.name, g.format)} IS NULL)"
            cols.append(f"{flag} AS {quote_identifier(UNREADABLE)}")
    if hashed:
        cols.append(quote_identifier(HASH))
    return f"SELECT {', '.join(cols)} FROM ({numbered}) AS __geoduck_q"  # nosec B608


def filtered_sql(base: str, subset: str) -> str:
    """The base query with the layer filter: a DuckDB condition on the layer fields."""
    return f"SELECT * FROM ({base}) AS __geoduck_f WHERE ({subset}\n)"  # nosec B608


def sql_literal(value: Any, duck_type: str) -> str:
    """Value of a key read from DuckDB → SQL literal of the same type (pages and FID filters)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return f"CAST({value} AS {duck_type})"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"CAST(unhex('{bytes(value).hex()}') AS {duck_type})"
    if isinstance(value, float):
        return f"CAST({value!r} AS {duck_type})"
    return f"CAST({quote_string_literal(str(value))} AS {duck_type})"


def _extent_polygon(rect: QgsRectangle) -> str:
    x0, y0, x1, y1 = rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()
    ring = f"{x0!r} {y0!r}, {x1!r} {y0!r}, {x1!r} {y1!r}, {x0!r} {y1!r}, {x0!r} {y0!r}"
    return f"'POLYGON(({ring}))'::GEOMETRY"


class _Source(QgsAbstractFeatureSource):  # type: ignore[misc]
    def __init__(self, provider: GeoDuckProvider) -> None:
        super().__init__()
        self.p = provider

    def getFeatures(self, request: QgsFeatureRequest = QgsFeatureRequest()) -> QgsFeatureIterator:  # noqa: B008
        return QgsFeatureIterator(_Iterator(self.p, request))


class _Iterator(QgsAbstractFeatureIterator):  # type: ignore[misc]
    def __init__(self, provider: GeoDuckProvider, request: QgsFeatureRequest) -> None:
        keep_thread_state()
        super().__init__(request)
        self.p = provider
        self.r = QgsFeatureRequest(request)
        self.closed = False
        self.local: QgsExpression | None = None
        self.limit: int | None = int(self.r.limit()) if self.r.limit() >= 0 else None
        self._reset()
        self.transform = calculate_transform(self.r, provider.crs())
        try:
            self.rect = self.filterRectToSourceCrs(self.transform)
        except QgsCsException:
            self.closed = True
            return
        if not provider.isValid():
            self.closed = True
            return
        self._prepare()

    def _reset(self) -> None:
        self.batches: list[Any] = []
        self.batch_index = 0
        self.n = 0
        self.pos = 0
        self.after: int | None = None
        #: Rows already consumed with FID == `after` (ties of identical rows).
        self.ties = 0
        #: Rows with FID == `page_after` that the current page repeats at the start and are skipped.
        self.skip = 0
        self.page_after: int | None = None
        #: `map` mode: the last key read (keys are unique: no ties).
        self.after_key: tuple[Any, ...] | None = None
        self.exhausted = False
        self.returned = 0

    # -- SQL of the request ------------------------------------------------------------------------

    def _prepare(self) -> None:
        p, r = self.p, self.r
        plan = p.plan
        geometry = plan.geometry
        flags = r.flags()
        names = [f.name for f in plan.fields]
        if flags & RequestFlag.SubsetOfAttributes:
            self.wanted = [names[i] for i in r.subsetOfAttributes() if 0 <= i < len(names)]
        else:
            self.wanted = names
        has_rect = not self.rect.isNull() and geometry is not None
        self.exact = has_rect and bool(flags & RequestFlag.ExactIntersect)
        self.return_geom = geometry is not None and not flags & RequestFlag.NoGeometry
        self.mapped = p.fid_mode == "map"
        self.ids = id_columns(p.fid_mode, p.keys)
        cols = [quote_identifier(c) for c in self.ids] + [quote_identifier(n) for n in self.wanted]
        #: Fingerprints only while the layer is being edited (§5.4): kept when reading each row.
        self.capture = p.editable and p.capture
        if self.capture:
            cols.append(quote_identifier(HASH))
        self.geom: str | None = None
        if geometry is not None and (self.return_geom or self.exact):
            self.geom = geometry.name
            cols.append(quote_identifier(geometry.name))
        where: list[str] = []
        if has_rect:
            where.append(self._extent_filter(geometry.name))  # type: ignore[union-attr]
        ft = r.filterType()
        if ft in (FilterType.Fid, FilterType.Fids):
            fids = [int(r.filterFid())] if ft == FilterType.Fid else sorted(int(x) for x in r.filterFids())
            where.append(self._fid_filter(fids))
        elif ft == FilterType.Expression and r.filterExpression() is not None:
            expr = r.filterExpression()
            compiled = compile_expression(expr.rootNode(), p.comparable)
            if compiled:
                where.append(compiled)
            else:  # same semantics as QGIS: evaluated in Python over what SQL already filtered
                self.local = QgsExpression(expr.expression())
                self.ctx = QgsExpressionContext()
                self.ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
                self.local.prepare(self.ctx)
        self.select = ", ".join(cols)
        self.where = where
        # #174: what each row needs, resolved once (every call to the layer or to Qt per row costs)
        self.fields = p.fields_
        self.layer_wkb = p.wkbType()
        self.fit_types = p.fit
        #: The WKB header (little endian, ISO) of the layer type: if the row carries it, there is no need
        #: to ask the geometry its type.
        self.layer_header = b"\x01" + int(self.layer_wkb).to_bytes(4, "little")
        self.reproject = self.transform.isValid() and not self.transform.isShortCircuited()

    def _extent_filter(self, column: str) -> str:
        p = self.p
        extent = f"st_intersects_extent({quote_identifier(column)}, {_extent_polygon(self.rect)})"
        # #154: with an R-tree index and a filter by `rowid` (the pages of a table without a key), DuckDB 2.0
        # gives an internal error. `IS TRUE` gives the same and does not use the index.
        return f"({extent} IS TRUE)" if p.fid_mode == "rowid" else extent

    def _key_tuple_sql(self, values: tuple[Any, ...]) -> str:
        return self.p.key_tuple_sql(values)

    def _key_columns_sql(self) -> str:
        return self.p.key_columns_sql()

    def _fid_filter(self, fids: list[int]) -> str:
        return self.p.fid_filter_sql(fids)

    def page_size(self) -> int:
        if self.limit is not None and self.local is None and not self.exact:
            return max(0, min(PAGE, self.limit - self.returned))
        return PAGE

    def page_sql(self, size: int) -> str:
        where = list(self.where)
        if self.mapped:
            if self.after_key is not None:
                where.append(f"{self._key_columns_sql()} > {self._key_tuple_sql(self.after_key)}")
            clause = (" WHERE " + " AND ".join(where)) if where else ""
            order = ", ".join(quote_identifier(c) for c in self.ids)
            base = f"SELECT {self.select} FROM ({self.p.base}) AS __geoduck_c{clause}"  # nosec B608
            return f"{base} ORDER BY {order} LIMIT {size}"
        if self.after is not None:
            where.append(f"{quote_identifier(FID)} >= {self.after}")
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        order = (
            quote_identifier(FID)
            if self.p.fid_mode != "content"
            else f"{quote_identifier(FID)}, {quote_identifier(ORD)}"
        )
        return (
            f"SELECT {self.select} FROM ({self.p.base}) AS __geoduck_c{clause} "  # nosec B608
            f"ORDER BY {order} LIMIT {size + self.ties}"
        )

    # -- pages -------------------------------------------------------------------------------

    def _wait(self, engine: Any, handle: Any) -> list[Any] | None:
        main = threading.current_thread() is threading.main_thread()
        budget = MAIN_WAIT if main else RENDER_WAIT
        feedback = self.r.feedback() if hasattr(self.r, "feedback") else None
        waited = 0.0
        while True:
            try:
                return handle.future.result(_POLL)  # type: ignore[no-any-return]
            except FutureTimeout:
                waited += _POLL
            if self.closed or (feedback is not None and feedback.isCanceled()) or waited >= budget:
                engine.cancel(handle.op_id)  # discards the pending page (§5.3)
                if waited >= budget:
                    self.p.note_error(tr("The session is busy; the layer will be completed when repainting"))
                return None

    def _next_page(self) -> bool:
        if self.exhausted or self.closed:
            return False
        size = self.page_size()
        if size == 0:
            return False
        engine = self.p.engine()
        if engine is None:
            self.p.note_error(tr("Session not available"))
            return False
        requested = size + self.ties
        try:
            handle = engine.read_table(self.page_sql(size), priority=True, database=self.p.use_database)
            batches = self._wait(engine, handle)
        except Exception as exc:
            self.p.note_error(str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
            return False
        if batches is None:
            return False
        self.p.note_ok()
        rows = int(sum(b.num_rows for b in batches))
        if rows < requested:
            self.exhausted = True
        self.batches, self.batch_index = batches, 0
        self.skip, self.page_after = self.ties, self.after
        return rows > self.ties

    def _load_batch(self) -> bool:
        while self.batch_index < len(self.batches):
            batch = self.batches[self.batch_index]
            self.batch_index += 1
            if batch.num_rows == 0:
                continue
            names = batch.schema.names
            kinds = self.p.kinds
            self.cols = [
                (self.p.field_index[name], column_converter(kinds[name])(batch.column(names.index(name))))
                for name in self.wanted
            ]
            if self.mapped:
                columns = [batch.column(names.index(c)).to_pylist() for c in self.ids]
                self.keyrows = list(zip(*columns, strict=True))
                self.fids = [self.p.fid_for(k) for k in self.keyrows]
            else:
                self.fids = batch.column(names.index(FID)).to_pylist()
            if self.capture:
                seen = self.p.seen
                for fid, h in zip(self.fids, batch.column(names.index(HASH)).to_pylist(), strict=True):
                    seen.setdefault(int(fid), int(h))  # the first read in the edit rules
            self.wkbs = batch.column(names.index(self.geom)).to_pylist() if self.geom else None
            self.n, self.pos = batch.num_rows, 0
            return True
        self.n, self.pos = 0, 0
        return False

    def fetchFeature(self, f: QgsFeature) -> bool:  # noqa: PLR0912 - one loop per row, with its filters
        if self.closed:
            return False
        while True:
            if self.limit is not None and self.returned >= self.limit:
                self.close()
                return False
            if self.pos >= self.n:
                if self._load_batch():
                    continue
                if not self._next_page():
                    self.close()
                    return False
                continue
            i = self.pos
            self.pos += 1
            fid = int(self.fids[i])
            if self.mapped:
                self.after_key = self.keyrows[i]
            else:
                if self.skip and fid == self.page_after:  # already delivered in the previous page
                    self.skip -= 1
                    continue
                self.skip = 0
                if fid == self.after:
                    self.ties += 1
                else:
                    self.after, self.ties = fid, 1
            g: QgsGeometry | None = None
            if self.wkbs is not None:
                wkb = self.wkbs[i]
                if wkb is not None:
                    g = QgsGeometry()
                    g.fromWkb(wkb)
            if self.exact and (g is None or g.isNull() or not g.intersects(self.rect)):
                continue
            f.setFields(self.fields, True)
            for index, col in self.cols:
                f.setAttribute(index, col[i])
            f.setId(fid)
            if self.return_geom and g is not None and not g.isNull():
                if self.fit_types and wkb[:5] != self.layer_header and g.wkbType() != self.layer_wkb:
                    g = fit_to(g, self.layer_wkb)[0]  # Multi and layer dimensions (NaN if missing)
                f.setGeometry(g)
                if self.reproject:
                    self.geometryToDestinationCrs(f, self.transform)
            else:
                f.clearGeometry()
            f.setValid(True)
            if self.local is not None:
                self.ctx.setFeature(f)
                if not bool(self.local.evaluate(self.ctx)):
                    continue
            self.returned += 1
            return True

    def rewind(self) -> bool:
        if self.closed:
            return False
        self._reset()
        return True

    def close(self) -> bool:
        self.closed = True
        self.batches = []
        self.n = self.pos = 0
        return True


class GeoDuckProvider(QgsVectorDataProvider):  # type: ignore[misc]
    @classmethod
    def providerKey(cls) -> str:
        return KEY

    @classmethod
    def description(cls) -> str:
        return DESCRIPTION

    @classmethod
    def createProvider(cls, uri: str, options: Any, flags: Any = None) -> GeoDuckProvider:
        return GeoDuckProvider(uri, options, flags)

    def __init__(self, uri: str = "", options: Any = None, flags: Any = None) -> None:  # noqa: PLR0915
        super().__init__(
            uri,
            options if options is not None else QgsDataProvider.ProviderOptions(),
            flags if flags is not None else read_flags(),
        )
        self._uri = uri
        self.editable = False
        #: Editing (§5.4): fingerprints read, whether they are being recorded and the pre-save verdict.
        self.seen: dict[int, int] = {}
        self.capture = False
        self.verdict: Any = None
        self.session, self.scope, self.database, self.source = "", "session", None, None
        #: G7: database where a cell result ran; each read happens there.
        self.use_database: str | None = None
        self._fid_lock = threading.Lock()
        self._fid_of: dict[tuple[Any, ...], int] = {}
        self._key_of: list[tuple[Any, ...]] = []
        self.unavailable = False
        self.last_error = ""
        self._valid = False
        self.fields_ = QgsFields()
        self._crs = QgsCoordinateReferenceSystem()
        self._extent = QgsRectangle()
        self._count = -1
        self._wkb = Qgis.WkbType.Unknown
        self.fit = False
        try:
            params = decode_uri(uri)
            self.session = params.get("session", "")
            self.scope = params.get("scope", "session")
            self.database = params.get("database") or None
            self.use_database = params.get("usedb") or None
            self.source = params.get("source") or None
            #: File path of the database the layer reads: another file with the same alias does not do.
            self.file: str | None = params.get("file") or None
            self.inner: str = params["sql"]
            self.key: str | None = params.get("key") or None
            self.fid_mode: str = params.get("fid", "content")
            geom = params.get("geom") or None
            fmt = params.get("geomformat") or GeometryFormat.GEOMETRY.value
            self.plan: LoadPlan = build_load_plan(
                self.inner,
                list(params["columns"]),
                geometry=geom,
                formats={geom: GeometryFormat(fmt)}
                if geom and fmt != GeometryFormat.GEOMETRY.value
                else None,
            )
            self.keys: list[str] = json.loads(params.get("keys") or "[]")
            types = {c[0]: c[1] for c in params["columns"]}
            self.key_types = [types[k] for k in self.keys]
            valid = {
                "key": bool(self.key),
                "map": bool(self.keys),
                "rowid": bool(self.source),
                "content": True,
            }
            if not valid.get(self.fid_mode, False):
                self.fid_mode = "content"
            self.editable = (
                params.get("edit") == "1" and self.fid_mode in ("key", "map", "rowid") and bool(self.source)
            )
            self.key_default: str | None = params.get("default") or None
            self.defaults: set[str] = set(json.loads(params.get("defaults") or "[]"))
            self.columns: list[str] = [c[0] for c in params["columns"]]
            self.plan_types: dict[str, str] = {c[0]: c[1] for c in params["columns"]}
            self.base = base_sql(
                self.plan,
                self.inner,
                self.fid_mode,
                self.key,
                self.columns,
                self.keys,
                self.source,
                self.editable,
            )
            self.family: str | None = params.get("family") or None
            if self.family and self.plan.geometry is not None:  # «Split by type» (spatial-spec §6)
                g = quote_identifier(self.plan.geometry.name)
                self.base = filtered_sql(self.base, family_filter_sql(g, self.family))
            #: Without the layer filter: `subset` is applied on top (Layer → Filter…, §5.2).
            self.full_base = self.base
            self._params = params
            self._subset = params.get("subset", "")
            if self._subset:
                self.base = filtered_sql(self.full_base, self._subset)
            ext = [float(v) for v in params.get("extent", "").split(",") if v]
            count = int(params.get("count", "-1")) if not self._subset else -1
            wkb = params.get("type") or ""
        except Exception as exc:
            self.last_error = tr("Invalid URI: {0}").format(exc)
            return
        self.fields_ = fields_for(self.plan)
        self.kinds = {f.name: f.kind for f in self.plan.fields}
        self.field_index = {f.name: i for i, f in enumerate(self.plan.fields)}
        #: Columns DuckDB compares the same as QGIS: those that arrive unconverted (§7).
        self.comparable = {f.name for f in self.plan.fields if f.expression == quote_identifier(f.name)}
        if params.get("crs"):
            self._crs = QgsCoordinateReferenceSystem(params["crs"])
        if len(ext) == 4:
            self._extent = QgsRectangle(*ext)
        self._count = count
        if self.plan.geometry is None:
            self._wkb = Qgis.WkbType.NoGeometry
        elif wkb:
            self._wkb = getattr(Qgis.WkbType, wkb, Qgis.WkbType.Unknown)
        #: Fit each geometry to the declared type (spatial-spec §6); never in `Unknown`.
        self.fit = self._wkb not in (Qgis.WkbType.Unknown, Qgis.WkbType.NoGeometry)
        self._open_base()
        problem = self.unavailable_reason()
        if problem is not None:
            self.unavailable = True
            self.last_error = problem
            return
        self._valid = True

    # -- session state -------------------------------------------------------------------

    def engine(self) -> Any | None:
        """The session worker: the active one for databases attached from a file; otherwise the source one."""
        if self.scope == "attached":
            return sessions.current()
        return sessions.get(self.session)

    def _open_base(self) -> None:
        """When opening a project (#183): if the database of the layer's file is not open, GeoDuck opens it
        before QGIS finishes reading the project."""
        if self.scope != "attached" or not self.file or self.file == IN_MEMORY or not self.database:
            return
        current = sessions.current()
        known = sessions.databases(current) if current is not None else None
        if known is None or self.database.lower() not in known:
            sessions.resolve(self.database, self.file)

    def bases(self) -> list[str]:
        """The databases the layer reads: that of its table or the one where its query runs."""
        return [b for b in (self.database, self.use_database) if b]

    def unavailable_reason(self) -> str | None:
        """Why the layer cannot read now (#183), or None. Without a session, with its database closed or with
        another file under the same alias, the layer becomes unavailable in QGIS."""
        engine = self.engine()
        if engine is None:
            return tr("GeoDuck is not started")
        if self.source and self.source.lower() in sessions.dropped(engine):
            return tr("«{0}» was deleted").format(self.source)
        known = sessions.databases(engine)
        return None if known is None else self._base_problem(known)

    def _base_problem(self, known: dict[str, str | None]) -> str | None:
        for base in self.bases():
            if base.lower() not in known:
                return tr("The database «{0}» is closed").format(base)
            path = known[base.lower()]
            if self.file == IN_MEMORY:
                if path is not None:
                    return tr("«{0}» is now another file ({1})").format(base, path)
            elif self.file and (path is None or not same_file(path, self.file)):
                return tr("«{0}» is now another file ({1})").format(base, path or tr("in memory"))
        return None

    def unreadable_fids(self, timeout: float = 600.0) -> list[int]:
        """FIDs of the features whose WKB/WKT geometry could not be read (spatial-spec §9). Blocking: used
        from the diagnosis task, never from the main thread."""
        g = self.plan.geometry
        engine = self.engine()
        if g is None or g.format is GeometryFormat.GEOMETRY or engine is None:
            return []
        ids = id_columns(self.fid_mode, self.keys)
        cols = ", ".join(quote_identifier(c) for c in ids)
        sql = f"SELECT {cols} FROM ({self.base}) AS __geoduck_u WHERE {quote_identifier(UNREADABLE)}"  # nosec B608
        out: list[int] = []
        reading = engine.read_table(sql, priority=False, database=self.use_database)
        for batch in reading.future.result(timeout):
            names = batch.schema.names
            if self.fid_mode == "map":
                columns = [batch.column(names.index(c)).to_pylist() for c in ids]
                out.extend(self.fid_for(k) for k in zip(*columns, strict=True))
            else:
                out.extend(int(v) for v in batch.column(names.index(FID)).to_pylist())
        return out

    def fid_for(self, key: tuple[Any, ...]) -> int:
        """`map` mode (QGIS PktFidMap): FID stable in this QGIS session for a key value."""
        with self._fid_lock:
            fid = self._fid_of.get(key)
            if fid is None:
                self._key_of.append(key)
                fid = self._fid_of[key] = len(self._key_of)
            return fid

    def keys_for(self, fids: list[int]) -> list[tuple[Any, ...]]:
        return list(self.key_map(fids).values())

    def key_map(self, fids: list[int]) -> dict[int, tuple[Any, ...]]:
        """FID → key values (`map` mode); unknown or provisional FIDs do not appear."""
        with self._fid_lock:
            out = {}
            for f in fids:
                if 1 <= f <= len(self._key_of) and self._key_of[f - 1] is not None:
                    out[f] = self._key_of[f - 1]
            return out

    def reserve_fid(self) -> int:
        """Provisional FID for an insert whose key DuckDB sets (default): valid until the layer is reread."""
        with self._fid_lock:
            self._key_of.append(None)  # type: ignore[arg-type]
            return len(self._key_of)

    def key_columns_sql(self) -> str:
        cols = [quote_identifier(c) for c in id_columns(self.fid_mode, self.keys)]
        return cols[0] if len(cols) == 1 else "(" + ", ".join(cols) + ")"

    def key_tuple_sql(self, values: tuple[Any, ...]) -> str:
        lits = [sql_literal(v, self.key_types[i]) for i, v in enumerate(values)]
        return lits[0] if len(lits) == 1 else "(" + ", ".join(lits) + ")"

    def fid_filter_sql(self, fids: list[int]) -> str:
        """SQL condition on the base query that selects those FIDs."""
        if self.fid_mode != "map":
            return f"{quote_identifier(FID)} IN ({', '.join(map(str, fids)) or 'NULL'})"
        keys = self.keys_for(fids)  # FIDs assigned in this QGIS session; an unknown one does not exist
        if not keys:
            return "FALSE"
        return f"{self.key_columns_sql()} IN ({', '.join(self.key_tuple_sql(k) for k in keys)})"

    def note_error(self, message: str) -> None:
        """The layer becomes unavailable (empty). It is reported once in the QGIS log, without errors."""
        if not self.unavailable:
            QgsMessageLog.logMessage(
                tr("Connected layer not available ({0}): {1}").format(self.source or tr("query"), message),
                "GeoDuck",
                Qgis.MessageLevel.Warning,
            )
        self.unavailable = True
        self.last_error = message

    def note_ok(self) -> None:
        self.unavailable = False

    # -- QgsVectorDataProvider -----------------------------------------------------------------

    def featureSource(self) -> _Source:
        return _Source(self)

    def getFeatures(self, request: QgsFeatureRequest = QgsFeatureRequest()) -> QgsFeatureIterator:  # noqa: B008
        return QgsFeatureIterator(_Iterator(self, request))

    def fields(self) -> QgsFields:
        return self.fields_

    def wkbType(self) -> Any:
        return self._wkb

    def featureCount(self) -> int:
        return self._count

    def extent(self) -> QgsRectangle:
        return QgsRectangle(self._extent)

    def crs(self) -> QgsCoordinateReferenceSystem:
        return self._crs

    def isValid(self) -> bool:
        return self._valid

    def capabilities(self) -> Any:
        cap = ProviderCapability
        if not self.editable:
            return cap.SelectAtId
        if self.plan.geometry is None:  # combined left to right: that is how it works in 3.44 and 4.2
            return cap.SelectAtId | cap.AddFeatures | cap.DeleteFeatures | cap.ChangeAttributeValues
        return (
            cap.SelectAtId
            | cap.AddFeatures
            | cap.DeleteFeatures
            | cap.ChangeAttributeValues
            | cap.ChangeGeometries
        )

    # -- editing: they only report what the pre-save already did (or not) in DuckDB (§5.4) ------------

    def _accepted(self) -> bool:
        verdict = self.verdict
        if verdict is None:
            self.pushError(
                tr("Saving without going through GeoDuck: rejected so as not to write outside a transaction")
            )
            return False
        if not verdict.ok:
            self.pushError(verdict.error)
            return False
        return True

    def addFeatures(self, flist: Any, flags: Any = None) -> Any:
        if not self._accepted():
            return False, flist
        fid_map = self.verdict.fid_map
        key_index = self.field_index.get(self.key or "", -1) if self.fid_mode == "key" else -1
        for f in flist:
            new = fid_map.get(int(f.id()))
            if new is None:  # saved in DuckDB: provisional FID until reread (never a failure)
                new = self.reserve_fid() if self.fid_mode == "map" else _provisional_fid()
            f.setId(new)
            if key_index >= 0:
                f.setAttribute(key_index, new)
        self._count += len(flist)
        return True, flist

    def deleteFeatures(self, ids: Any) -> bool:
        ok = self._accepted()
        if ok:
            self._count -= len(ids)
        return ok

    def changeAttributeValues(self, attr_map: Any) -> bool:
        return self._accepted()

    def changeGeometryValues(self, geometry_map: Any) -> bool:
        return self._accepted()

    def dataSourceUri(self, expandAuthConfig: bool = True) -> str:
        return self._uri

    # -- layer filter (Layer → Filter…), in DuckDB SQL over the layer fields (§5.2) -----

    def supportsSubsetString(self) -> bool:
        return self._valid

    def subsetString(self) -> str:
        return str(self._subset)

    def subsetStringDialect(self) -> str:
        return tr("SQL (WHERE clause)")

    def _full_extent(self) -> QgsRectangle:
        ext = [float(v) for v in self._params.get("extent", "").split(",") if v]
        return QgsRectangle(*ext) if len(ext) == 4 else QgsRectangle()

    def _filtered_extent(self, engine: Any, base: str, count: int) -> QgsRectangle:
        """Extent of what is filtered, so «Zoom to layer» fits the filter and not the whole table. If it takes
        long, that of the whole layer, with a notice."""
        if self.plan.geometry is None or engine is None:
            return self._full_extent()
        if count == 0:
            return QgsRectangle()
        column = quote_identifier(self.plan.geometry.name)
        handle = engine.submit(
            lambda h, t: filtered_extent(h, t, base, column), priority=True, database=self.use_database
        )
        try:
            box = handle.future.result(MAIN_WAIT)
        except FutureTimeout:
            engine.cancel(handle.op_id)
            self.pushError(tr("The extent of the filter takes too long: the whole layer's extent is kept"))
            return self._full_extent()
        except Exception:
            return self._full_extent()
        return QgsRectangle(*box) if box is not None else QgsRectangle()

    def subsetStringHelpUrl(self) -> str:
        return "https://duckdb.org/docs/stable/sql/query_syntax/where"

    def setSubsetString(self, subset: str, updateFeatureCount: bool = True) -> bool:
        """Applies the filter after checking it in DuckDB; an invalid one is rejected and the layer does not
        change."""
        subset = (subset or "").strip()
        base = filtered_sql(self.full_base, subset) if subset else self.full_base
        count = -1
        engine = self.engine()
        if engine is not None:
            sql = f"SELECT count(*) FROM ({base}) AS __geoduck_n"  # nosec B608
            handle = engine.query(sql, max_rows=1, database=self.use_database)
            try:
                count = int(handle.future.result(MAIN_WAIT).rows[0][0])
            except FutureTimeout:
                engine.cancel(handle.op_id)
                self.pushError(
                    tr("The session is busy: apply the filter when the running operation finishes")
                )
                return False
            except Exception as exc:
                self.pushError(
                    tr("Invalid filter: {0}").format(str(exc).splitlines()[0] if str(exc) else exc)
                )
                return False
        self._subset = subset
        self.base = base
        if not subset:
            count = int(self._params.get("count", "-1")) if count < 0 else count
        self._count = count
        self._extent = self._filtered_extent(engine, base, count) if subset else self._full_extent()
        params = dict(self._params)
        params["subset"] = subset or None
        self._uri = encode_uri(params)
        self.clearMinMaxCache()
        self.dataChanged.emit()
        return True

    def name(self) -> str:
        return KEY

    def storageType(self) -> str:
        return DESCRIPTION


_provisional = iter(range(1 << 62, 1 << 63))


def _provisional_fid() -> int:
    """FID that matches no real rowid; the layer is read again after the save."""
    return next(_provisional)


def register_provider() -> None:
    """Registers the provider once per process (QGIS does not allow removing a registered provider)."""
    registry = QgsProviderRegistry.instance()
    if KEY not in registry.providerList():
        registry.registerProvider(QgsProviderMetadata(KEY, DESCRIPTION, GeoDuckProvider.createProvider))
