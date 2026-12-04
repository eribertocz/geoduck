# SPEC GD-IMP — Send QGIS layers to DuckDB

**Status:** Alpha · G8 · `v0.9.0a1` (decision of 2026-11-05; ADR-0015) · **IDs:** GD-IMP-001..007

## 1. Goal
Close the QGIS ↔ DuckDB loop: copy one or several QGIS vector layers (or only their selection) to tables of a DuckDB
database of the session, with their geometry and CRS, to analyse them with SQL. It is a **one-off copy**: there is no
synchronization or live link (synchronization stays out of scope, product-spec §6). The QGIS layer never changes.

## 2. Entry points (GD-IMP-001)
- Menu of a vector layer in the QGIS layers panel: GeoDuck › «Send to GeoDuck…» (#142; with several layers selected,
  it sends all of them).
- GeoDuck workspace: sidebar «+» → «Import QGIS layers…».
- With the G9 interface (Workspace Pro): drag layers from the layers panel onto a database of the sidebar and Ctrl+K →
  «Send QGIS layer to GeoDuck…».

Raster, mesh or point cloud layers appear disabled with the reason. Without a ready session, the action explains
that one has to be started.

## 3. Dialog (GD-IMP-002)
- **Target:** a **writable** database of the session and a schema (by default, the database in use and `main`), or
  **«Temporary table (this session only)»** (`CREATE TEMP TABLE`; decision of 2026-11-05). Read-only databases are not
  offered.
- **One row per layer:** checkbox, name, source (provider), number of features, geometry type and CRS; editable
  target table name. The proposed name comes from the layer name in lowercase, without accents or spaces (`_`),
  without clashing with another row.
- **What will happen**, per row and live: «New table», «Already exists», «Cannot» (with the reason).
- **If the table already exists** (default: **do not send**): «Do not send», «Replace», «Append rows» or «Other
  name», chosen for each table that clashes. Nothing is overwritten without choosing it.
- **Options:** «Selected only» (visible if any layer has a selection; says how many); «Reproject to…» (QGIS/PROJ,
  as spatial-spec §4); «View instead of a copy» (only §5.2). Each layer's filter (Layer → Filter…) is **always**
  respected and shown: what the layer shows is sent.
- **Columns:** a drop-down per layer with the conversion of each field (§6) and its notices.
- **Summary** before sending: tables that are created, replaced or extended, rows and path (§5).
- **Large layer**: if the general path (§5.3) is estimated at more than a minute —features to send / 100 000 per
  second, a cautious figure from spike G8-A (F-114)—, the summary warns with the estimate. It never blocks.
- «Open the table when done» (remembered). Ctrl+Enter sends; Esc cancels.

## 4. Guarantees (GD-IMP-003)
- **Each layer separately** (since G9, 2026-11-06; before «all or nothing»): each layer in **its own** DuckDB
  transaction in the target database; if one fails or is cancelled, `ROLLBACK` of that layer and none of its new,
  replaced or extended table is left; those already finished stay («Undo» deletes the new ones). `import_batches` is
  still «all or nothing» for what it receives; the interface passes it one layer at a time (workspace-pro-spec §9).
- **Progress and cancellation** per layer and in total; the QGIS interface keeps responding.
- **Count:** at the end of each layer, rows in DuckDB = features read; otherwise, `ROLLBACK` of that layer and an
  error.
- **No silent losses:** a field that cannot be converted, an unreadable geometry or a CRS that cannot be expressed
  stop the send with its reason, or are reported before sending if the dialog already knows.
- The QGIS layer, its selection and its filter do not change.
- At the end: a notice with «Open» (opens the table) and, only if a new table was created, «Undo» (`DROP` of that
  table). Replacing or appending cannot be undone from GeoDuck and the dialog says so beforehand.
- A database that is the source of Connected layers with unsaved changes follows the G3 protections.

## 5. Paths (GD-IMP-004), chosen automatically and shown in the summary
1. **GeoDuck Connected layer** of the same session: `CREATE TABLE … AS SELECT` inside DuckDB from the layer's query
   (with its filter and, if asked, the selection as an Arrow table of identifiers joined with `JOIN`: F-119),
   without passing the features through QGIS.
2. **A file DuckDB reads directly** (Parquet/GeoParquet in G8): `read_parquet` in the target database. Without
   `spatial`, the GeoParquet CRS is not read (F-118): it is set with `ST_SetCRS` and the QGIS layer's CRS. Only here
   does «View instead of a copy» exist: `CREATE VIEW … AS SELECT * FROM read_parquet('…')`, which copies no data and
   depends on the file staying where it is (warned). With a selection or a filter, it is copied.
3. **Any other vector layer** (GeoPackage, Shapefile, PostGIS, memory, CSV…): a `QgsTask` reads the features from
   `QgsVectorLayerFeatureSource`, builds Arrow batches (attributes + WKB geometry) and the worker inserts them inside
   the transaction: the first batch creates the table with `CREATE TABLE … AS SELECT` and the others use
   `INSERT … SELECT` (without `spatial`, `GEOMETRY('EPSG:…')` cannot be declared: F-115). Measured: 1 million points
   in 5–7 s (F-114). Backpressure with the same bounded channel as the loads (qgis-bridge-spec §2).
4. **A layer that comes from a file DuckDB's GDAL reads** (G9, decision of 2026-11-07): GeoPackage, Shapefile,
   FlatGeobuf, GeoJSON, KML, Geodatabase, Excel… (the list of §10), without a filter or selection, without
   «Reproject to…» and without «Append rows»: `CREATE TABLE … AS SELECT * FROM ST_Read('path', layer = '…')` inside
   DuckDB, with the layer's CRS (`ST_SetCRS`). Measured (2 cores, GeoPackage with EPSG:32719): 1 million points in
   0.3 s against 6.9 s through path 3 (**23×**); 200 000 polygons in 0.3 s against 2.4 s (**8×**). It uses
   `spatial`, loaded at start (#193); if it were missing, step 1 shows the notice of spatial-spec §10 («… Without it,
   QGIS copies these layers as always.») with «Retry». **It never blocks:** without it, path 3. The summary says
   «read directly by GeoDuck». **The layer filter** goes as `WHERE` and is checked against the rows QGIS shows: if
   they do not match or DuckDB does not understand it, nothing is written and that layer is copied through path 3,
   without an error. **Traceability** (#148: the vertical timeline of workspace-pro-spec §9, also in «Export ▾»):
   source and filter → read («⚡ Direct read with DuckDB · QGIS is skipped», or «Read with QGIS» and why) → copy →
   target, each step with its time. **Also without `spatial` (#140):** a layer that comes from a
   **Parquet/GeoParquet, Arrow, CSV or JSON** is read by DuckDB with its own reader (`read_parquet`, `read_csv`,
   `read_json`, PyArrow for Arrow), without `spatial` and with the filter as `WHERE`. The geometry and the CRS come
   from the QGIS layer (without `pyarrow.parquet`, which does not load in some QGIS for Windows: F-130). CSV and JSON
   only without geometry (QGIS builds it from text columns DuckDB does not see as geometry) and always with the row
   check. If the direct read fails or gives other rows, that layer is copied through path 3 («GeoDuck reads the file
   differently from QGIS»). A mounted drive (Google Drive, OneDrive) is just another path.

## 6. Columns and types (GD-IMP-005)
| QGIS (`QMetaType`) | DuckDB |
|---|---|
| Int / UInt | `INTEGER` / `UINTEGER` |
| LongLong / ULongLong | `BIGINT` / `UBIGINT` |
| Double | `DOUBLE` |
| Bool | `BOOLEAN` |
| String | `VARCHAR` |
| Date / Time / DateTime | `DATE` / `TIME` / `TIMESTAMP` (with time zone: `TIMESTAMPTZ`) |
| ByteArray | `BLOB` |
| StringList / List of numbers | `VARCHAR[]` / `DOUBLE[]` or `BIGINT[]` |
| Map or other | `JSON` as text, with a notice |

- Field names as they are, quoted. DuckDB is case-insensitive: two fields that differ only in case (`ID` and `id`)
  are renamed (`id_2`) with a notice.
- QGIS's internal identifier (FID) is not copied unless it is a field of the layer.
- **«Append rows»:** each field must exist in the table with a type DuckDB converts to without loss, and the geometry
  with the same CRS (or «Reproject to…» that CRS). Otherwise, the dialog marks it «Cannot» and explains which column
  fails.

## 7. Geometry and CRS (GD-IMP-006; spike G8-A)
- The geometry column takes the name the layer brings (e.g. `geom` or `geometry` in a GeoPackage, `shape` in a
  geodatabase); if it brings none, `geom` (decision of 2026-11-05). Type `GEOMETRY('<CRS>')`. If it clashes with a
  field, it is renamed with a notice (§6).
- The WKB goes through Arrow and is converted with `ST_GeomFromWKB`; the CRS is set with `ST_SetCRS(geom,
  '<authid>')`, which works **without `spatial`** in DuckDB 1.5.0 and 2.0.0 and comes back to QGIS when the table is
  loaded (verified 2026-11-05). DuckDB ignores the CRS of the GeoArrow metadata when importing: that is why it is set
  explicitly.
- A CRS without an authority code (custom): it is sent as **PROJJSON** (QGIS 4.x `toJsonString()`; 3.x GDAL `osr`
  from its WKT2). WKT2 does not work: DuckDB 1.5.0 loses it when reading (F-116). If it cannot be expressed, the
  dialog offers «Reproject to…» or going on **without a CRS** explicitly. It is never invented (C4).
- A layer without a CRS: the table is left without a CRS, with a notice.
- **A database that does not store the CRS** (F-120): a file in `v1.0.0+` format —the one DuckDB 1.5.x creates by
  default— does not accept `GEOMETRY` with a CRS. The dialog detects it (`duckdb_databases().tags['storage_version']`)
  and says so; the user chooses to send **without a CRS** or another database. Nothing is written until they choose.
- Z/M and collections are kept (WKB). Invalid geometries are copied as they are (it is not a repair; for that,
  «Diagnose geometries…»). `NULL`s stay `NULL`.
- Several families in the same layer: all are copied into the same `GEOMETRY` column.
- `spatial` is not needed or loaded (ADR-0011).

## 8. Out of G8's scope
Synchronization or linked layers; sending styles, joins or virtual fields computed as an expression (their value is
sent); raster layers; GeoPackage/Shapefile read directly by DuckDB (they need extensions: ADR-0011; in G9 yes, with
consent: §10); editing the table from the dialog.

## 9. No regression (GD-IMP-007)
Loads DuckDB → QGIS (G3–G4), the workspace, SQL, notebooks and session protections stay the same; a send in progress blocks `DETACH` and closing the target database like any of GeoDuck's own operations.


## 10. Files → DuckDB (GD-IMP-008; G9, decision of 2026-11-07)
Import data files into DuckDB tables **always with DuckDB's engine** (never with QGIS; performance is GeoDuck's
idea).

- **Entry points:** sidebar «+» › «Import files…»; right-click on a database or a schema › «Import files here…»;
  Ctrl+K › «Import files…»; **dragging** one or several files from the desktop, the File Explorer or the QGIS Browser
  onto GeoDuck (with the «duck to the lake», §3 of workspace-pro-spec). Dropping one or several files **onto the SQL
  editor** writes the SQL that reads them, without running it (#146, item 14; before, a `CREATE TABLE` per file):
  `FROM 'path';` if DuckDB reads it by its extension (Parquet, CSV, JSON), with its function otherwise, or
  `FROM ST_Read('path');` for GDAL ones, one per file, **on the line where they are dropped** and separated by a blank
  line. If `spatial` is needed and not loaded, the first line is `LOAD spatial;` (or `INSTALL spatial; LOAD
  spatial;`), visible: the user decides when running. Arrow and unsupported files go to «Import files». **QGIS
  layers dropped onto the editor always open the dialog** (decision of 2026-11-07).
- **File picker:** a filter «All supported» and one per format, with ⚡ on the fastest.
- **Formats and reader** (verified with DuckDB 2.0.0):

  | Format | Extensions | Reader |
  |---|---|---|
  | ⚡ Parquet / GeoParquet | `.parquet` | `read_parquet` (included) |
  | ⚡ Arrow / Feather | `.arrow` `.feather` `.ipc` | PyArrow (`pyarrow.dataset`, as a stream) |
  | ⚡ CSV / TSV | `.csv` `.tsv` | `read_csv` (included) |
  | JSON / NDJSON | `.json` `.ndjson` `.jsonl` | `read_json` (included) |
  | ⚡ FlatGeobuf, GeoPackage, Shapefile (`.shp` or `.zip`), GeoJSON (`.geojson` `.geojsonl`), KML/KMZ, ArcGIS Geodatabase (`.gdb`), OpenStreetMap (`.osm.pbf`, import only), Excel (`.xlsx`) | | `ST_Read` from `spatial` (DuckDB's GDAL) |

- **`spatial` (#193):** loaded at start. If it were missing (no internet), step 1 shows the notice of spatial-spec §10
  («… GeoPackage are read with it.») with «Retry»; files that do not need it can still be imported. There is no
  alternative reader.
- **Step 1 (Files):** one row per layer or sheet (a GeoPackage or a Geodatabase show their layers; an Excel, its
  sheets), grouped into points, lines, polygons and tables without geometry, with the format, the CRS and the rows
  (from the metadata; CSV and JSON show the file size, because counting them needs reading them). Those that cannot be
  read, in grey with the reason.
- **Steps 2 and 3:** those of §3 and §4 (target, «if it already exists», progress, «Undo»), with the title «Files →
  GeoDuck». Each layer is copied with `CREATE TABLE … AS SELECT` in the engine, in its own transaction, with the
  count of §4.
- **Only modern, fast or widely used formats** (decision of 2026-11-07): any other file (e.g. SpatiaLite) does not
  enter the dialog: a clear notice says which ones, what to do and whether the rest go on. If DuckDB's GDAL reads it
  (SpatiaLite, DXF, GML, GPX, MapInfo, ODS…): «Write query» (a tab with its `FROM ST_Read('path');`, not run and ready
  to add parameters; 2026-11-13) and «Open in QGIS» (then the layer is added); if they are not data: «GeoDuck cannot
  read: …», without actions. **No SpatiaLite or SQLite** in the list (decision of 2026-11-07): GeoPackage is the
  modern format on SQLite; DuckDB's GDAL does not write SpatiaLite.
- **Geometry and CRS:** the one the reader gives (`GEOMETRY('EPSG:…')`); a GeoParquet without `spatial` takes the CRS
  from its `geo` metadata (F-118). A database that does not store the CRS (F-120) follows the rule of §7.
