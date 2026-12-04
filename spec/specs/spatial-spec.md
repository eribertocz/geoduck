# SPEC GD-SPA — Geometry, CRS and multi-geometry selection

**Status:** Alpha · G4 Spatial Confidence (decisions of 2026-11-02) · **IDs:** GD-SPA-001..004

## 1. Goal
A table, view or query can contain zero, one or several geospatial columns. GeoDuck must decide with the user the geometry (or geometries) of each layer, keep the values, assign a CRS only when it is grounded and deliver complete native QGIS layers, in the three modes of qgis-bridge-spec (Memory, Snapshot and Connected).

**G4 principle:** no silent loss. What cannot be represented is blocked or reported with the column name, the reason and the number of rows affected.

## 2. Detection (GD-SPA-001)
1. Inspect the typed schema of the relation/query and the catalogs, looking for `GEOMETRY` and compatible DuckDB 1.5+/2.x spatial types, including specialized types when supported.
2. **`BLOB` (WKB) and `VARCHAR` (WKT) columns** are geometry only if the user says so in the load dialog («Use as geometry: WKB» or «WKT»). GeoDuck **does not infer** it from the name (`geom`, `wkt`…), from the first bytes or from the content, and **does not change the source**: the conversion happens when reading. Their CRS is unknown (§4): the user chooses one or goes on without a CRS. A value that cannot be read as WKB/WKT is an unreadable geometry (§9).
3. In a generic `GEOMETRY`, the layer type is deduced from the values read (DuckDB does not store the subtype, F-71); in the Connected mode, without going over the whole source when opening (§6).
4. Distinguish `NULL`, `EMPTY`, `POINT`/`MULTIPOINT`, `LINESTRING`/`MULTILINESTRING`, `POLYGON`/`MULTIPOLYGON`, `GEOMETRYCOLLECTION`, and the Z, M and ZM dimensions.

## 3. Selection
| Situation | Action |
|---|---|
| 0 geometries | deliver a QGIS table without geometry; the dialog offers to mark `BLOB`/`VARCHAR` columns as geometry (§2.2) |
| 1 geometry with an unambiguous type + CRS | select it automatically |
| 2+ geometries | multiple selector: the user marks one or several columns; **one layer per marked column** (§7) |
| Missing/ambiguous CRS | ask for an explicit choice or mark it as unknown, without inventing an EPSG (§4) |
| Mix of families | according to the mode (§6); never truncate or discard geometries silently |
| Unreadable geometry (WKB/WKT of a marked column) | Memory and Snapshot: the load fails without publishing anything and gives the column and row; Connected: the feature is shown without geometry and counted in the layer's notice (§9) |
| `NULL` geometry | feature with an empty geometry, according to the field contract |

Spatial columns not chosen for a layer are not lost in DuckDB and **are left out of its attributes**, with a notice that names them; the user can mark them to create their own layers.

## 4. CRS in DuckDB 1.5+ (GD-SPA-003)
DuckDB 1.5+ allows geometry types parameterized with CRS identifiers, e.g. `GEOMETRY('OGC:CRS84')`, and the functions `ST_CRS`, `ST_SetCRS`; the `spatial` module brings transformations and CRS catalogs. That is why GeoDuck **must inspect CRS metadata when available**. A `GEOMETRY` column without a declared CRS does not allow deducing EPSG:4326.

Order of preference:
1. CRS explicitly attached to the geometry/resultset type (documented and compatible).
2. Reliable and traceable source metadata, if any, that does not contradict the SQL result.
3. Explicit choice by the user.
4. Keep the CRS unknown with a clear warning if the user decides to go on.

In G4 the only source of item 1 is the column type, which arrives as PROJJSON in GeoArrow (§5); there is no second declaration it could conflict with. `BLOB`/`VARCHAR` columns marked as geometry bring no CRS: items 3 and 4.

`ST_SetCRS` labels a CRS; it **does not transform** coordinates. A real reprojection needs `ST_Transform` or an equivalent operation and an explicit user decision. Never perform a hidden transformation.

**Axis order.** GeoDuck delivers to QGIS the WKB coordinates as DuckDB produces them, without reordering them; QGIS reads x as east/longitude also in geographic CRS such as EPSG:4326. With `spatial` loaded, GeoDuck sets `geometry_always_xy = true` when the session starts (#193; in DuckDB 2.0 it has no default and `ST_Transform` requires declaring it; in 2.1 it will become `true`). If the user changes it with their SQL, that is respected. When `spatial` is loaded, GeoDuck shows its effective value in the diagnostics and in spatial results when relevant. Every transformation GeoDuck starts declares the axis order in the call itself. Geometries produced in the authority's order (for example, latitude-longitude) are delivered as they are and are the responsibility of the user's SQL. GeoDuck does not try to guess swapped axes from coordinate ranges.

**Missing or unknown CRS.** If DuckDB declares no CRS, or declares one QGIS does not recognize, GeoDuck does not replace it with another (neither EPSG:4326 nor the project CRS), does not publish the layer without a user decision (items 3 and 4 above), keeps the declared text in the message and the log, and never changes the coordinates. Choosing a CRS labels it; it does not transform.

**Reprojection (decision of 2026-11-02).** Reprojection is done by QGIS/PROJ:
- **Memory and Snapshot:** a «Reproject to…» option in the load dialog, off by default and only available when the layer has a CRS (declared or chosen). GeoDuck transforms each geometry with `QgsCoordinateTransform` (the project's transform context) when copying it; the resulting layer carries the target CRS and the load message says «reprojected from A to B». If a geometry cannot be transformed, the load fails without publishing anything and gives the row. It does not use `ST_Transform` or need `spatial`.
- **Connected:** does not transform; QGIS reprojects on the fly on the map, as with any provider.
- The user's SQL can use `ST_Transform` (with `spatial` loaded by them): its result is delivered as it is (AX-1c, AX-3).

## 5. WKB transport
Once a column is selected, read the read relation with `to_arrow_reader()`: DuckDB exports each `GEOMETRY` column as `geoarrow.wkb`, with the CRS as PROJJSON in the field metadata (ADR-0008). That metadata is the source of the type and CRS (§4); `ST_AsWKB` is not imposed (it drops the CRS) and no extra extensions or packages are added. `ST_AsWKB` stays only as an explicit alternative for types DuckDB does not export as GeoArrow. Convert with `QgsGeometry.fromWkb` on the main thread. Avoid serializing whole geometries as WKT as the main path, because of cost and precision.

Columns marked as geometry (§2.2): the read query converts them in DuckDB with core functions, without `spatial` (spike G4-A, DuckDB 1.5.0–2.0.0): `TRY(ST_GeomFromWKB(col))` for `BLOB` and `TRY(col::GEOMETRY)` for `VARCHAR`. From there they follow the same path as a `GEOMETRY` column in the three modes. A non-null value whose conversion gives `NULL` is **unreadable** (§3, §9) and is detected in the query itself.

Building the SQL projection must quote fields correctly and keep the semantics of the original query; do not change the user's SQL in the editor. Tests of specialized types and specific functions in DuckDB 2.0 are needed.

## 6. Mixed geometries and dimensions (GD-SPA-004)
A **family** is point, line or polygon; `X` and `MultiX` are the same family. `GEOMETRYCOLLECTION` is a family of its own.

| Mode | A single family | Several families |
|---|---|---|
| Memory | an `X` or `MultiX` layer (if any is multi) | the dialog option «Mixed types: one layer per type», on by default: one layer per family (an empty one, e.g. `POINT EMPTY`, stays in its own), plus a «no geometry» one if there are `NULL`s; with a single family, the `NULL`s stay in its layer. Off: the load fails without publishing anything and names the types found |
| Snapshot | the same as Memory | the same as Memory (GDAL already splits by type, G3) |
| Connected | a layer of the deduced type | by default one `Unknown` layer with all rows (symbology by type not available, reported). «Split by type» option: one Connected layer per family, each with its family filter pushed down to DuckDB; `NULL` rows go into none and their number is reported |

- **Type detection (Connected):** when opening, DuckDB reads only the WKB header of each geometry (`DISTINCT` of the type code, without passing data to Python: 0.1–0.2 s per million rows, F-93), as G3 already did. No sample is used: a type that did not appear in it would end up in a layer of another type and QGIS would not draw it (silent loss). A split by type never loses rows: each family present has its layer and the `NULL`s are reported with their number.
- **Family filter without `spatial`:** the ISO type code is read from the header of `ST_AsWKB` (DuckDB 1.5+ core, always little-endian; spike G4-A: 100–180 ms per million rows).
- **Z/M dimensions:** kept. The layer type includes every dimension present in its geometries; geometries without it get `NaN`, with a notice. The `memory` provider silently accepts a Z geometry in a 2D layer and would lose it on export (spike G4-A, QGIS 3.34 and 4.2): that is why GeoDuck decides the type explicitly and never leaves a layer with dimensions different from those of its geometries.
- **Editing:** in a layer of a fixed type, QGIS does not accept geometries of another family; in the `Unknown` layer any family is valid. Features do not move between layers when editing.

## 7. Several geometries (GD-SPA-002)
Example query:
```sql
SELECT id, ST_Centroid(geom) AS centro, geom AS poligono
FROM zonas;
```
The panel detects `centro` and `poligono` and allows marking one or both. For each marked column GeoDuck creates an independent layer, with its own CRS and type and the same non-geometric attributes, in the chosen mode (Memory, Snapshot or Connected; decision of 2026-11-02, which replaces «the two layers keep no connection with the database»).

- **Names:** `<name> · <column>` when more than one is marked; unique in the project.
- **Atomic delivery:** the layers are published together at the end; an error or a cancellation publishes none.
- **Connected:** each layer is a `geoduck` provider with its `geom=<column>`; the extent, the spatial filter and editing use only its column.

## 8. Mandatory geospatial tests
- Point, Line, Polygon, Multi*, nulls/empties, Z, M, ZM, `GEOMETRYCOLLECTION`, invalid geometry.
- Two geometry columns with different families and CRS and selection of one and both, in the three modes.
- `BLOB` (WKB) and `VARCHAR` (WKT) columns marked as geometry, with unreadable values; unmarked, they are not geometry.
- DuckDB 1.5+/2.x typed CRS and unknown CRS; a CRS with another axis order and explicit reprojection in Memory and Snapshot.
- Rows with mixed types in a column: not discarded silently.
- WKB with corrupt data, `GEOMETRYCOLLECTION` and a non-geometric BLOB.
- Queries that build geometry (`ST_Centroid`, `ST_Buffer`) without an original spatial column.
- Axis order and CRS. Reference point `POINT(-68.15 -16.5)`; tolerance 1e-9 in degrees and 0.01 m in metres; each test checks coordinates **and** CRS:

| ID | Case | Expected CRS in QGIS | Expected coordinates | Also |
|---|---|---|---|---|
| AX-1a | `GEOMETRY('OGC:CRS84')` | valid, `OGC:CRS84` | x = −68.15, y = −16.5 | QGIS → EPSG:32719 = `590716.04, 8175564.99` |
| AX-1b | `EPSG:4326` with `spatial` | valid, `EPSG:4326` | x = −68.15, y = −16.5 even if `hasAxisInverted()` is true | QGIS → EPSG:32719 = `590716.04, 8175564.99` |
| AX-1c | `ST_Transform(GEOMETRY('EPSG:4326'), 'EPSG:32719', true)` | valid, `EPSG:32719` | `590716.04, 8175564.99` | equal to AX-1a/b transformed by QGIS. With the four-argument form `ST_Transform(g, 'EPSG:4326', 'EPSG:32719', true)` DuckDB 2.0 declares no CRS in the result (F-99): the layer is left without an assigned CRS, with the same coordinates |
| AX-2 | `geometry_always_xy` set to `true`, `false` and unset | — | — | value shown in the diagnostics and in a result with geometry = `duckdb_settings()`; GeoDuck does not change it |
| AX-3 | `ST_Transform` without a declared order, DuckDB 2.0, setting unset | no layer | — | the user's SQL error; no automatic retries or adjustments |
| AX-4a | no declared CRS | not valid; none is assigned | x = −68.15, y = −16.5 | not published without a user decision; visible warning |
| AX-4b | CRS unknown to QGIS (`FOO:123`) | not valid; not replaced | x = −68.15, y = −16.5 | the message shows `FOO:123` |
| AX-4c | unknown CRS and the user chooses `EPSG:4326` | valid, `EPSG:4326` | x = −68.15, y = −16.5 | choosing labels; it does not transform |
| AX-5 | «Reproject to EPSG:32719» from `OGC:CRS84`, Memory and Snapshot | valid, `EPSG:32719` | `590716.04, 8175564.99` | the source in DuckDB does not change; the message reports the reprojection |

### 8.1 Round trip QGIS → GeoDuck → QGIS (#141)
`tests/qgis/test_roundtrip.py` sends each case through the general path and loads it back in the three modes,
across the whole CI matrix. It must come back **identical**: the same CRS (UTM 19S, 20S and 21S, PSAD56
EPSG:24879, a custom PROJ CRS without a code and an ESRI one: never «the closest one»), the same geometry type with
Z and M, each geometry (WKB; empty and null ones as such; an invalid one as it is, not repaired), the lon/lat order
and each value (64-bit integer larger than 2^53, date, date and time to the millisecond, time, boolean, text with
accents, real). Documented exceptions: **curves** (CircularString, CompoundCurve…) come back as **straight
segments**, because DuckDB has no curves, and the send warns about it («Curves are converted to straight
segments»); **lists** come back as read-only JSON; in **Snapshot** time comes back as ISO text. With 100 000 points,
the same rows and the same sum of coordinates.

## 9. Validity and repair (GD-SPA-004; decision of 2026-11-02)
**Distinct states**, counted separately: `NULL`, empty, **unreadable** (WKB/WKT that cannot be read, only possible in marked columns §2.2: DuckDB does not accept a corrupt `GEOMETRY`), **invalid** (readable but topologically invalid according to GEOS) and valid.

- **Diagnosis on demand:** context menu of a layer loaded by GeoDuck → «Diagnose geometries…». It goes over the layer with QGIS/GEOS (`QgsGeometry.isGeosValid`, without `spatial`) in a cancellable task, without changing the layer or the source. It reports the total examined, valid, invalid (with GEOS's reason for the first ones), empty, `NULL` and unreadable, and **selects in the layer** the invalid and unreadable features.
- **Explicit repair:** from the diagnosis result, «Repair in a copy…» with confirmation. It creates a new in-memory layer `<layer> (repaired)` with `QgsGeometry.makeValid()`; the original layer and the source in DuckDB do not change. The message reports how many geometries changed type, dimension or number of parts, and how many could not be repaired (they are left without geometry in the copy and are named). Exact geometric preservation is not promised.
- **Cancellation or error:** does not publish the copy or leave resources open.

## 10. The `spatial` extension (ADR-0011, security.md §2)
No G4 feature needs `spatial`: CRS (GeoArrow/PROJJSON), spatial filter (`ST_Intersects_Extent`), WKB header (`ST_AsWKB`), reprojection (QGIS/PROJ), validity and repair (QGIS/GEOS) and WKB/WKT reading (QGIS) work without it. With `spatial` already loaded, the extent of a Connected layer is computed with `ST_Extent_Agg` (G3).

**`spatial` is part of GeoDuck (#193, decision of 2026-11-14).** GeoDuck is for spatial analysis and without `spatial` DuckDB does not have it (without it, it only brings `ST_GeomFromWKB`, `ST_AsText`, `ST_AsWKB`, `ST_CRS`, `ST_SetCRS`, `ST_Intersects_Extent` and, in 2.0, GeoJSON). When each session starts, GeoDuck runs `LOAD spatial`; if it is not installed, first `INSTALL spatial` (DuckDB's signed official repository), without asking. With it loaded it sets `geometry_always_xy = true` (longitude, latitude; recommended by DuckDB and the default in 2.1). **Without internet or if it fails**, GeoDuck works as without it and warns in the QGIS bar: «The spatial extension is required for spatial analysis. It could not be installed.» + DuckDB's message, with «Retry» and «Install from a file…» (a network without internet access: `INSTALL '<file>'` + `LOAD spatial`; if the file is not the one for this DuckDB version and this system, DuckDB's message as it is); at the next start it tries again. «Diagnostics» gives the exact link of the file (`https://extensions.duckdb.org/v<version>/<system>/spatial.duckdb_extension.gz`) to download it on another machine. «Files → GeoDuck», «Export ▾» to a GDAL format and the «Load «spatial»» card no longer ask for permission: if it were missing, they install and load it when used (or show the same notice). No other extension is installed or loaded on GeoDuck's own initiative: `LOAD`/`INSTALL` of others are still the user's SQL.
