# ADR-0015 — Send QGIS layers to DuckDB (one-off copy)

**Status:** Accepted (2026-11-05) · **Phase:** G8 · `v0.9.0a1` · **Contract:** qgis-import-spec
**Related:** ADR-0002 and ADR-0012 (DuckDB → QGIS), ADR-0006 (worker), ADR-0008 (GeoArrow), ADR-0011.

## Context
GeoDuck takes data from DuckDB to QGIS (G3–G4), but not the other way. The SPEC excluded it («bidirectional
QGIS→DuckDB import … needs an ADR and a decision»). It is the most important piece for GeoDuck to be an
analysis workstation: take project layers to DuckDB, join them with its tables and bring the result back to
the map.

## Decision
- **One-off copy**, never synchronization: create, replace or extend tables (or a view over a Parquet) in a
  writable database of the session. The QGIS layer does not change and no link is kept.
- **One transaction** per send in the target database: all or nothing, with a final count.
- **Three paths**, chosen by the source: Connected layer → SQL inside DuckDB; Parquet → `read_parquet`; the
  rest → a `QgsTask` that reads features and Arrow batches the worker inserts (the only owner of the
  connection, ADR-0006).
- **CRS with `ST_SetCRS`** from DuckDB's core, without `spatial`; without an expressible CRS, an explicit
  user decision (C4).
- By default, **never overwrite**: if the table exists, «Do not send» until the user chooses something else.

## Rejected alternatives
- **Reading the layer's file with DuckDB extensions** (`spatial`/`ST_Read`, `sqlite`): would require loading
  or installing them (ADR-0011) and does not work for PostGIS or in-memory layers.
- **Exporting to a temporary file and reading it** (GeoPackage or Parquet on disk): double write, files to
  clean up and the same extension problem to read them.
- **QGIS ↔ DuckDB synchronization:** another boundary of responsibilities; still out of scope.

## Consequences
- The general path converts each feature in Python: its speed is measured in spike G8-A and published; no
  figure is promised before.
- Field names: DuckDB is case-insensitive; clashes are renamed with a notice.
- Replacing or appending cannot be undone from GeoDuck: the dialog warns beforehand.
