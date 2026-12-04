# SPEC GD-BRD — Loading DuckDB results and tables into QGIS

**Status:** Alpha, three modes (ADR-0012, 2026-11-02) · **Requirements:** GD-BRD-001..012 ·
**Main contract:** GeoDuck produces; QGIS manages. The Connected mode keeps an explicit link with the session.

## 1. Goal

Take to QGIS the **whole** result of a read query, or a table or view of the catalog, with error control, progress
and cancellation, in one of three modes:

| Mode | Name in the interface | Result in QGIS | Link with DuckDB |
|---|---|---|---|
| Memory | «In-memory copy» | `QgsVectorLayer(provider="memory")` | None |
| Snapshot | «Fast copy» | GeoPackage in `/vsimem/geoduck/…` opened with the `ogr` provider | None; GeoDuck frees `/vsimem` when the layer is removed |
| Connected | «Connected» | PyQGIS `geoduck` provider | Yes, with the session and the attached database |

**Interface (G5, ui-ux-spec §8):** «Load into QGIS ▾» shows the three modes; choosing one opens the load dialog with that mode checked. The presentation (own window or panel) changes nothing in this document: a load in progress goes on and delivers only once even if the presentation is switched.

## 2. Common read source

```python
relation = con.sql(read_sql)  # only a repeatable read query, already normalized (§7)
with relation.to_arrow_reader(batch_size=batch_size) as reader:
    for batch in reader:
        ...  # deliver with backpressure; check cancellation between batches
```

- No previous `COUNT(*)`: progress counts rows received; the total is only shown if it is known at no extra cost.
- Initial `batch_size`: 8 192 rows (F-44: the batch size barely changes the total).
- The query runs when the relation is consumed; DuckDB 1.5/2.x does not offer efficient streaming from
  `con.execute().to_arrow_reader()`.
- For an editor result, sql-editor-spec §5 applies: only that read query is repeated, never DDL, DML, `RETURNING`
  or the rest of the script.

## 3. Memory mode

```mermaid
sequenceDiagram
  participant W as DuckDB worker
  participant M as QGIS main thread
  participant Q as QgsProject
  W->>M: normalized RecordBatch (queue of 2 batches)
  loop stretches of 1 024 rows
    M->>M: column lists → QgsFeature/QgsGeometry → addFeatures (private layer)
    M->>M: handle events
  end
  W-->>M: end / cancellation / error
  M->>M: validate counts and metadata
  M->>Q: register the complete layer
```

- Conversion on the main thread in stretches of 1 024 rows, handling events between stretches (F-44). The worker
  creates no QGIS objects (F-44: it does not speed up because of the GIL).
- Dates from integers (`QDateTime.fromMSecsSinceEpoch`), never `QDateTime(datetime)` (F-43).
- Always available: it does not depend on GDAL.

## 4. Snapshot mode

- Inside the worker operation, GDAL writes each batch with `OGRLayer.WriteArrow` to a new GeoPackage in
  `/vsimem/geoduck/<id>.gpkg`, in a GDAL transaction. The CRS comes from the GeoArrow PROJJSON.
- At the end, the main thread opens the layer with the `ogr` provider (private) and publishes it.
- Needs GDAL ≥ 3.8 with the GPKG driver. If it is missing, the option appears disabled with the reason.
- **`/vsimem` life cycle:** GeoDuck registers each file and frees it (`gdal.Unlink`) when QGIS removes the last
  layer that uses it. On error or cancellation it frees it at once. When GeoDuck unloads, the files of layers still
  present are kept, because they belong to QGIS.

## 5. Connected mode

### 5.1 Source and URI

URI: `session=<id>|source=<catalog.schema.object>|sql=<query>|geom=<column>|geomformat=<geometry|wkb|wkt>|family=<point|line|polygon|collection>|fid=<key|map|rowid|content>|key=<pk>|keys=<json>|type=<WkbType>`,
plus the metadata that allows opening the layer without querying the session (columns and types, CRS, extent,
count). Values are encoded as in a URL.

- **Table or view** from the explorer: `source`.
- **Editor result:** `sql`, read only.
- **Feature identifier (FID)**, like QGIS's `postgres` provider (decision of 2026-11-02). It is chosen
  automatically; the user does not have to say anything.

  | Source | FID | Editing (§5.4) |
  |---|---|---|
  | Table with a single-column integer primary key, or `UNIQUE` key whose columns are all `NOT NULL` | `fid=key`: the key value | Yes |
  | Table with any other such key (text, UUID, date, several columns) | `fid=map`: a number assigned in memory to each key value, like QGIS's `PktFidMap` | Yes |
  | Table without a key | `fid=rowid`, like `ctid` in PostgreSQL | Yes |
  | View or query | `fid=content`: fingerprint of the row content | No: DuckDB does not write to them |

  If there are several candidate keys, the primary one rules; otherwise, the `UNIQUE` with the fewest columns, and
  among equals the integer one.

  - **`rowid`:** while GeoDuck has the database attached in write mode, no other process can modify it (DuckDB
    accepts a single writing process). The `rowid` only changes if DuckDB compacts the table after deletes in this
    same session (the user's SQL, a save, an automatic `CHECKPOINT` or the close). That is why Connected layers are
    redrawn after each write. When saving, each row is checked by its fingerprint before writing it: it never writes
    to another row (§5.4).
  - **`content`:** `(hash(all columns) >> 1)::BIGINT`. It does not depend on the read order, filters, `CHECKPOINT`
    or changes in other rows (`row_number()` was discarded: it depends on an order DuckDB does not guarantee).
    Limits: identical rows share a FID (QGIS does not tell them apart, but all are read); changing a row changes its
    FID; the FID can change with another DuckDB version; two different rows with the same 63-bit fingerprint are
    possible but unlikely (≈ 10⁻⁶ with 5 M rows), and then they are ordered with a second fingerprint and both are
    read.
  - **Memory and Snapshot** use none of this: they are copies, and QGIS (`memory`) or GDAL (the GeoPackage `fid`
    column) assign their own identifier.
- **Geometry type** (`type`): declared or deduced from the data, because DuckDB does not store the subtype (F-71).
  With several families the layer is `Unknown`, or one layer per family with `family=` (spatial-spec §6).
- **Geometry format** (`geomformat`): `geometry` (`GEOMETRY` type, default), or `wkb`/`wkt` for a `BLOB`/`VARCHAR`
  column the user marked as geometry (spatial-spec §2.2). The read converts it in DuckDB (`TRY(ST_GeomFromWKB(…))`,
  `TRY(…::GEOMETRY)`, core, without `spatial`), so extent and spatial filter are pushed down the same way; on save
  it is written back with `ST_AsWKB`/`ST_AsText`.
- **Several geometries:** one Connected layer per marked column, each with its `geom` (spatial-spec §7).

### 5.2 QGIS requests → SQL

| Request | SQL |
|---|---|
| Extent | `st_intersects_extent(geom, <rectangle>)` (DuckDB ≥ 1.5 core), which uses the R-tree index if the table has one and `spatial` is loaded. In a table without a key (`fid=rowid`) it goes as `(… IS TRUE)`, which gives the same and does not use the index: DuckDB 2.0 gives an internal error with R-tree and a filter by `rowid`, and the layer came out incomplete (#154). DuckDB 1.5.0–1.5.3 skipped rows of the rectangle when reopening a large file database: that is why the minimum is 1.5.4 |
| FID | `FID IN (…)` on the key, the `rowid` or the fingerprint; in `fid=map`, the key values of those FIDs (`(k1, k2) IN (…)`) |
| Requested attributes / no geometry | only those columns; without the geometry column |
| Layer filter (Layer → Filter…, `subsetString`) | A DuckDB condition on the layer fields, applied to the base query (`WHERE (filter)`). It is checked in DuckDB before applying it; if it is not valid, it is rejected with the reason and the layer does not change. It is saved in the URI (`subset=`) and survives reopening the project. With a filter, the layer extent («Zoom to layer») is that of what is filtered: `ST_Extent_Agg` if `spatial` is loaded; otherwise, the filtered geometry is gone over. If it takes longer than the main thread's wait, it is cancelled, reported and the whole layer's is kept; without a filter, the one from the load comes back |
| Expression | Compiled to DuckDB SQL when possible (comparisons, `AND`/`OR`/`NOT`, `IN`, `IS NULL`, `LIKE`/`ILIKE`, arithmetic); otherwise evaluated in Python over what SQL already filtered |
| `LIMIT`, order | `LIMIT`; `ORDER BY` when the request asks for it |

Requests go in **pages** of at most 50 000 rows, always by the identifier: each page starts after the last one read
(`> ? ORDER BY identifier LIMIT n`; in `fid=map`, comparing the whole key: `(k1, k2) > (…)`). In `fid=content`,
identical rows share a FID: the page starts at the last one (`FID >= ? ORDER BY FID, second fingerprint LIMIT n + k`)
and skips the `k` already delivered. So no row is lost or repeated. `OFFSET` is not used. Between pages the worker is
free.

### 5.3 Contention with the user's SQL

- Map pages are worker operations with **priority** over queued work. They do not interrupt the operation in
  progress.
- If QGIS cancels the drawing (`QgsFeedback`) or closes the iterator, the pending page is discarded and the
  operation in progress is cancelled.
- While a long user query runs, drawing waits without blocking the QGIS interface. The user can cancel the query
  from the panel.

### 5.4 Editing

**What is editable** (decision of 2026-11-02, like QGIS with PostGIS): every base table of a database that is not
`READ_ONLY`, including `TEMP` ones, with or without a key (§5.1). Views and queries are read only, because DuckDB
does not write to them; the reason is shown. The columns that identify the feature (the key) and those §7 converts
with loss cannot be changed.

**Atomic save:** GeoDuck listens to `QgsVectorLayer.beforeCommitChanges`, reads the edit buffer and, in a single
worker operation, runs:

1. `BEGIN`. If the session already has an open transaction, the save is rejected with a notice and QGIS keeps all
   pending changes to save them later (decision of 2026-11-02).
2. **Locate and check:** each changed or deleted row is looked up by its identifier (key, key values in `fid=map`,
   or `rowid`) and its `rowid` and its `hash(whole row)` are taken. If it is missing, or its fingerprint differs from
   the one recorded when QGIS read it, ROLLBACK and the list of conflicting features is reported. So, if DuckDB
   compacted the table and a `rowid` moved to another row, it is detected: **it never writes to another row**.
3. **Prior validation** (before touching DuckDB): geometry type compatible with the layer (and with its format: in
   `geomformat=wkb|wkt` it is written back in that format), key columns unchanged, columns converted by §7 unchanged,
   and a value for the key of each insert if DuckDB does not set it.
4. **Batched writes by `rowid`** (stable within the transaction) with Arrow tables registered in the operation:
   `UPDATE … FROM`, `DELETE … WHERE rowid IN (SELECT …)` and `INSERT … SELECT`. Inserts: with an integer key, the
   ids are asked for beforehand with `nextval` (or given by the user); with another key, the given values are
   written, and a column without a value in any insert takes its default in DuckDB. If there are inserts without an
   integer key or deletes, the layer is read again after the `COMMIT` (new or moved identifiers are read from
   DuckDB).
5. `COMMIT`. Any error or cancellation causes ROLLBACK.

Afterwards, the provider methods only report the verdict. **QGIS reports success only if DuckDB committed**, and
otherwise keeps the whole buffer to fix or retry. After a save the data epoch moves forward: previews are marked as
possibly stale.

**Conflict resolution:** the user can read the conflicting features again and retry, which overwrites knowingly, or
discard their changes.

### 5.5 Life cycle (#183)

**Rule:** a Connected layer **is never orphaned**. Either it can read its database, or QGIS marks it **unavailable**
(invalid layer: QGIS's ⚠, without features, with its name, style, CRS and place in the tree), with a one-click way
back. The layer is never removed when its database closes. The URI keeps the alias and the file of the database
(`file`; `:memory:` if it is in memory): another file with the same alias does not feed it.

| Situation | Behaviour |
|---|---|
| Closing a file database | No window. Layers become unavailable. QGIS bar: «Database «catastro» closed. 2 layers became unavailable: Predios, Redes.» [Open again] (same path, alias and access) |
| Closing an in-memory database with layers | Two-button window: «Save the database «memory» before closing it» / «It only exists in memory and the layer Pozos uses it. It will be saved as a file, with its 3 tables, and the layer will keep working.» [Cancel] [Save as file and close…]. `COPY FROM DATABASE` to a new file (never overwrites) and it is reopened with the same alias; the URI of its layers moves to that file. To discard it, its layers are removed first |
| Unsaved changes or open transaction | «The database «catastro» cannot be closed» / which layer and what to do. [OK]. The same for «Close session» |
| «Close session», disabling GeoDuck or closing QGIS | All or nothing: first, the previous window for each in-memory database with layers (cancelling closes nothing). Bar: «GeoDuck session closed. N layers became unavailable; they come back when GeoDuck starts and opens their databases.» |
| ATTACH again with the same alias and the same file | The layers become available again (also with «Open the database «…»» on their right-click) |
| Same alias, another file | They stay unavailable |
| Opening a project | While QGIS reads it, GeoDuck starts (only if there are Connected layers) and opens the databases of their files, so they arrive available; bar «GeoDuck opened 2 databases for this project: …». If a file is missing, QGIS shows its unavailable-layers window |
| Saving the project with layers over an in-memory database | QGIS does not allow stopping the save: right after, bar «The layer «Pozos» uses the in-memory database «memory»: the project will not be able to reopen it.» [Save the database as a file] (saves it and saves the project again) |
| Temporary tables | «Connected» is not offered: «Temporary tables disappear when the session closes: they only load as a Copy.» A query that reads them fails with that reason |
| `DETACH` written in the editor | Recognized by the **statement type from DuckDB's parser** and its database, never by the text. It is rejected (running nothing of the script) with unsaved changes or on an in-memory database with layers; otherwise it runs and the footer says which layers became unavailable |
| The user's uncommitted changes | Visible on the map, because it is the same connection. The notice comes when saving the layer (step 1 of §5.4) |

**QGIS limits (spike, 3.34–4.2):** the help and the click of the ⚠ are QGIS's («Layer unavailable… click to set a new
source»); GeoDuck's text goes in the bar and in the right-click.

## 6. Threads and stability

- **Worker:** Arrow reader, normalization and GDAL writing (Snapshot). Never `QgsVectorLayer`, `QgsProject`, widgets
  or main-thread `QObject`s.
- **Main thread:** layers, `QgsFeature` (Memory), opening and publishing layers, interface.
- **`geoduck` provider:** QGIS calls it from its drawing threads. It only sends operations to the worker and waits for
  their result; it never touches the connection or project objects.
- Backpressure: at most 2 batches in flight. Cooperative cancellation and cleanup in `finally`.
- A consumer that fails stops the producer, which is never left blocked (F-60).

## 7. DuckDB → QGIS conversion table (common normalization)

GeoDuck wraps the query in `SELECT <expressions> FROM (<query>)` according to the types of its result. The
expressions are applied in DuckDB, before Arrow:

| Input | Output | Note |
|---|---|---|
| `BOOLEAN`, `TINYINT`..`BIGINT`, `UTINYINT`..`UINTEGER` | the same | `UINTEGER` → `BIGINT` |
| `UBIGINT`, `HUGEINT`, `UHUGEINT` | canonical `VARCHAR` | no loss (F-47) |
| `FLOAT`, `DOUBLE` | the same | `NaN`/`Inf` are kept |
| `DECIMAL(p,s)` with p ≤ 15 | `DOUBLE` | exact in double precision |
| `DECIMAL(p,s)` with p > 15 | `VARCHAR` | no loss |
| `VARCHAR`, `UUID`, `ENUM` | `VARCHAR` | the ENUM keeps its label (F-47) |
| `DATE` | `DATE` | |
| `TIMESTAMP`, `TIMESTAMP_S/MS/NS` | `TIMESTAMP` (µs) | `TIMESTAMP_NS` loses sub-µs: reported |
| `TIMESTAMPTZ` | `TIMESTAMPTZ` in UTC | the zone is documented |
| `TIME` | `TIME` (time of day, ms in QGIS) | round trip without losing the type and editable in Connected (#141); in Snapshot, ISO text (GeoPackage has no time) |
| `TIMETZ`, `INTERVAL` | ISO `VARCHAR` | no date is invented (F-47) |
| `BLOB`, `BIT` | the same / `VARCHAR` | a BLOB is not geometry unless the user marks it (spatial-spec §2.2) |
| `LIST`, `STRUCT`, `MAP`, `UNION`, `ARRAY` | JSON `VARCHAR` | the loss of structure is reported |
| Primary geometry | `geoarrow.wkb` + CRS | ADR-0008 |
| Geometries not chosen | left out of the attributes | reported; the user can mark them to create their layers (spatial-spec §7) |
| `NULL` | a real QGIS `NULL` | never `"None"` |

Connected applies the same table when reading. When writing, it converts back only the types it can write without
loss; fields converted to text are read only. Every type warning is shown before publishing the layer.

## 8. Atomicity and integrity

- A Memory or Snapshot load **is not registered** if any row fails. While it is transferred, the layer is private: it
  is not in `QgsProject`. If a selection creates several layers, all or none are registered.
- On cancellation, error or OOM: close the reader, discard the private layers, free `/vsimem` and log the error
  without sensitive data.
- Count check:
  - Memory and Snapshot: `rows_read == rows_written == layer.featureCount()`;
  - Connected: what the provider returns comes from DuckDB, and each page reports its number of rows.
- Atomicity is about **publishing** (Memory, Snapshot) and about **saving** (Connected).

## 9. IDs, order and attributes

- **Memory and Snapshot:** the layer's native FID; the user's id column stays as an attribute.
- **Connected:** FID according to §5.1 (`key`, `map`, `rowid` or `content`).
- An SQL without `ORDER BY` does not guarantee the order; it is not used for identity.
- The user decides the name. By default it is the result title or the object name, with the geometry suffix if there
  are several.

## 10. Responsibility boundary

- **Memory and Snapshot:** after `addMapLayer` and the notification, GeoDuck does not refresh the layer or delete it
  on DETACH; QGIS takes over. The only exception is freeing the `/vsimem` file when QGIS removes the layer. Both are
  lost if the user does not save them according to QGIS's rules.
- **Connected:** GeoDuck keeps the link described in §5.5 while the layer exists.
