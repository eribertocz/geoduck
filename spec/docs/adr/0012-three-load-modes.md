# ADR-0012: Three load modes into QGIS (Memory, Snapshot and Connected)

**Status:** Accepted (2026-11-02) · **Amends:** ADR-0002 and ADR-0003 ·
**Evidence:** spikes G3-A..D (findings F-42..F-80)

## Context

ADR-0002 set a single output: a copy in a `memory` layer with no link to DuckDB. The G3 spikes measured
that:

- the per-row conversion in Python is the bottleneck of that copy (F-42..F-45);
- GDAL converts GeoArrow batches in C++, 5 to 30 times faster (F-46);
- a PyQGIS provider that reuses the session worker allows reading on demand and editing safely if GeoDuck
  applies the save atomically (F-61..F-80).

G3 delivers the three modes.

## Decision

| Mode | What for | Technology | Link with DuckDB after delivery |
|---|---|---|---|
| **Memory** | Native QGIS copy, maximum compatibility | DuckDB → PyArrow → PyQGIS → `QgsVectorLayer("memory")` | None (ADR-0002 unchanged) |
| **Snapshot** | Fast copy with little RAM | DuckDB → GeoArrow → GDAL `OGRLayer.WriteArrow` → GeoPackage in `/vsimem` → `ogr` provider | None with DuckDB; GeoDuck frees the `/vsimem` file when QGIS removes the layer |
| **Connected** | Large tables and views without copying; editing in DuckDB | PyQGIS `geoduck` provider that runs each request as an operation of the session worker | Yes: the layer depends on the session and on the attached database |

Common rules:

1. **A single read source:** the repeatable relation + the engine's batched `to_arrow_reader` (ADR-0003),
   with cancellation and without a previous `COUNT(*)`. The three modes reuse it.
2. **Types according to qgis-bridge-spec §7, decided in one place.** GeoDuck wraps the query in a
   normalization `SELECT`: DuckDB converts in C++ what QGIS or GDAL cannot represent without loss. Nothing is
   converted silently; what cannot be represented is rejected or converted to text with a notice.
3. **Geometry and CRS** from `geoarrow.wkb` + PROJJSON (ADR-0008, C4), without reordering axes.
4. **The worker is still the only owner of the connection** (ADR-0006). GDAL writes inside the worker
   operation; no QGIS object is touched outside the main thread, except data providers, which QGIS calls
   from its drawing threads and which never use the connection directly.

Rules of the Connected mode:

5. **Containment:**
   - the worker handles map reads with priority over queued work, without interrupting the one already
     running;
   - each map request is split into bounded pages, so it never holds the worker for a whole drawing and the
     memory per request stays bounded;
   - a request QGIS abandons is cancelled.
6. **Editing:**
   - only base tables with a single-column integer primary key (the FID);
   - GeoDuck applies the save from `beforeCommitChanges`, in **one** transaction;
   - optimistic control by row fingerprint: if a row changed since QGIS read it, nothing is written;
   - QGIS's checks are validated beforehand and writes are batched;
   - the provider methods only report that verdict, so QGIS reports success only if DuckDB committed;
   - with a user transaction open, the save is rejected.
7. **Life cycle:**
   - after DETACH or closing the session, the connected layers of that database become «unavailable»,
     without errors or blocking, and come back when the database is attached again with the same alias;
   - DETACH and closing are blocked while a connected layer of that database has unsaved changes.

## Consequences

- Pro: the user chooses between compatibility (Memory), speed and little RAM (Snapshot) or live work without
  a copy and editing in DuckDB (Connected).
- Pro: the three share reading, type normalization and geometry; there are not three different conversions.
- Con: the Connected mode breaks ADR-0002's boundary for its layers. GeoDuck must follow them, mark them
  unavailable and reconnect them.
- Con: Snapshot needs GDAL ≥ 3.8 (`WriteArrow`). Without it, the option is disabled with a reason and Memory
  stays available.
- Con: drawing everything in Connected costs about 3 times more than in Snapshot (F-65), and the user's
  uncommitted changes are visible in their layers (F-62).
- `qgis_bridge` may import `osgeo` (GDAL), which QGIS ships: ADR-0010 updated.

## Verification

AT-BRD-001..012 (`qa/test-strategy.md`), in QGIS 3.44 and 4.2 and with DuckDB 1.5.0, 1.5.6 and 2.0.0.
