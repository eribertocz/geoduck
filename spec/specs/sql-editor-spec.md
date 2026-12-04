# SPEC GD-SQL — Professional SQL editor and results

**Status:** Alpha baseline · **IDs:** GD-SQL-001..007

## 1. UX model
An editor integrated in the dock with SQL text tabs, the actions **Run statement**, **Run selection**, **Run all**, **Cancel**, **Explain**, results and history (from G7, in cells: **Run cell**, **Run selection**, **Run cell and advance** and **Run all**; see «G7 · Notebook»). It never runs SQL when «Load into QGIS» is pressed without the user knowing which query will run.

The editor accepts the SQL available in DuckDB >=1.5 (DDL, DML, views, macros, transactions, configuration, the Spatial extension, `ATTACH`, `DETACH`, queries, `EXPLAIN`, `COPY`, `INSTALL`, `LOAD`) subject to real permissions and functions. Do not force a «SELECT only» DSL.

## 2. Parser and scripts
- Use DuckDB's official parser (`con.extract_statements`) to identify statements. **Do not** split with `str.split(';')`, because there are literals, comments and blocks.
- Keep the editor's text, order and positions; if the parser does not expose offsets, implement a mapping verified by tests, not a naive heuristic.
- By default, run sequentially. If a statement fails: stop the rest, show the state and the appropriate transaction recovery.
- Record per statement: `statement_id`, `run_id`, `type`, `status`, `duration_ms`, `message`, `preview_handle?`, `error_range?`, `catalog_epoch`.
- «Run selection» of several statements respects order and errors.

## 3. Output types
1. **Status:** DDL/administration or a statement without useful rows; show OK/error, duration and a safe detail.
2. **Tabular read result:** `SELECT`, `WITH ... SELECT`, `VALUES`, reads that return rows; each statement has its own tab.
3. **Mutation with returned rows:** `INSERT/UPDATE/DELETE ... RETURNING` or other write outputs; run **only once** and allow inspecting the preview; do not repeat it when load is pressed.
4. **Plan/diagnostics:** `EXPLAIN`, notices, technical result tables; viewable, not automatic layers.

A statement is not classified by its first word alone: `WITH` can come before DML; the parser and the engine behaviour are the source of truth.

## 4. Preview and paging
- Preview: **a fixed 20 rows, no selector** (in Workspace Pro, pages of 100: workspace-pro-spec §5) (decision of 2026-11-03; before, 200 by default with 50/200/500/1000); always visibly labelled «Preview». «Load» and «Export» use the whole query.
- Never materialize `fetchall()` on results without a known limit.
- For re-runnable reads, use a bounded query, respecting SQL semantics and its order; without `ORDER BY`, do not guarantee that paging is stable.
- Do not compute a full `COUNT(*)` automatically for every SELECT. **Exception (Workspace Pro, 2026-11-06):** the
  query tab shows pages of 100 rows and counts the total separately, only for a re-runnable read with more rows than
  the page (workspace-pro-spec §5).
- Switching result tabs must not keep a DuckDB reader open.
- The log keeps only the fragment shown and the necessary metadata; no universal cache of the full result.
- Do not run hidden re-runs on potentially volatile/sensitive queries; show when the data state changes.

## 5. «Load result into QGIS» policy
- Only active for convertible tabular results selected by the user.
- Offers the three modes of qgis-bridge-spec §1: «In-memory copy», «Fast copy» (disabled with a reason if GDAL < 3.8) and «Connected». A connected SQL result is read-only; editing requires loading the table from the explorer.
- For a re-runnable `SELECT`, run **only that read query** again to get the full set through Arrow; tell the user it is based on the current state and can differ from the preview.
- If the query depends on dropped temporary tables, a detached database or a transaction already closed, report a failure instead of loading another result.
- For non-deterministic queries or queries with side-effect functions, show a warning/ask for explicit confirmation; the «SELECT» classification is no absolute proof of the absence of side effects.
- **Never re-run** DDL/DML, the rest of the script, a `RETURNING` or the previous `ATTACH/DETACH` to get a layer.
- Write results with `RETURNING` cannot load the full set by replay in V1; the user can later write an appropriate read query. Avoid a false promise of repeatability.
- Each query produces 0/1/N layers according to the spatial selection. «Load all» explicitly processes several results and shows the state per result, without implying a global QGIS transaction across results unless it is implemented and tested.

## 6. SQL state with respect to the session
- The active catalog (`USE`), temporary tables, configuration, extensions and transactions belong to the session worker.
- After `ATTACH`/`DETACH`, `CREATE/DROP`, refresh the explorer and mark the affected previews as possibly stale; do not delete them silently.
- When the source SQL of a tab changes, earlier results must keep their `run_id` and show clearly that they no longer match the current text.

## 7. Professional editor in stages
**P0:** highlighting, line numbers, run current/selection/all, stop, errors with a location when DuckDB gives one, result tabs and a run log.

**P1:** autocompletion of catalogs/tables/columns/`ST_*` functions, history, several editor tabs, search and replace, basic snippets, explicit saving of SQL, `EXPLAIN ANALYZE`, keyboard shortcuts, SQL formatting.

**P1 in G6 (`v0.7.0a1`, decision of 2026-11-02; GD-SQL-007):**
- **Autocompletion.** Suggests databases, schemas, tables, views, columns and functions from the catalog the worker gives (functions with `duckdb_functions()`, verified in E2 with DuckDB 1.5.0 and 2.0.0). It opens when typing after a prefix or a `.`, and with Ctrl+Space; it does not open inside comments or strings. Escape closes it; Enter or Tab accept only with the list open. Accepting **only inserts text**: it never runs SQL. Names that need it go in double quotes, with inner quotes doubled. Without a catalog, the editor keeps working without suggestions.
- **Editor tabs.** Several tabs in the same session; each keeps its text, cursor, selection and scroll, also when switching window ↔ panel (AT-UX-004). Runs act on the active tab. Closing a tab with text asks for confirmation; with a run in progress, it does not close until it ends or is cancelled. Tabs are not saved between QGIS restarts (GD-SQL-008).
- **Session history.** Each log row (G5) keeps in memory the SQL it ran; «Open in the editor» copies it to a new tab, **without running it**. It is not written to disk (security.md §4); it is lost when the session closes.
- **«Explain»** (removed in G7 from the interface and the engine, decision of 2026-11-03: the plan is asked by writing `EXPLAIN …` in the cell; the text that follows describes G6). Runs `EXPLAIN` of the current statement (or of the selection, if it is a single statement) and shows the plan in a result tab. Never `EXPLAIN ANALYZE`. With several statements, it is rejected with a message and nothing runs. That `EXPLAIN` of a DML or DDL statement does not run it is verified in E3 with DuckDB 1.5.0 and 2.0.0; if it is not confirmed, «Explain» is limited to read queries.

**P1 without a phase (GD-SQL-008):** SQL formatting, history saved to disk, search and replace, snippets, explicit saving of SQL and `EXPLAIN ANALYZE`.

**P2 (to evaluate):** live diagnostics, sophisticated suggestions and profiling traces; they are no excuse to add an unjustified web editor.

**G7 · Notebook (`v0.8.0a1`, decisions of 2026-11-03; GD-NB-001..008):** the editor tabs of G6 become
**notebooks**; each notebook is a list of **cells**. Everything uses the single session and worker.
- **Cell** = SQL editor (with the G6 autocompletion; the plan, by writing `EXPLAIN`) + the cell's database + its result.
  It can have several statements: they run in order, as a script (§2); the result shown is that of the last one
  returning rows, and all go to the log.
- **The cell's database.** When a cell runs, GeoDuck runs `USE <cell database>` and then the cell's SQL in **the same
  worker operation** (nothing gets in between). Qualified names (`other_db.schema.table`) are always valid, and
  temporary tables are visible from any database. Verified with DuckDB 1.5.0 and 2.0.0: `USE` is accepted inside a
  transaction and `ROLLBACK` does not undo it; a transaction can only write to **one** database (DuckDB error,
  shown as it is). The session's database in use stays that of the last cell run. A new cell (also the first one of
  a new notebook) starts in `memory`, the session root, and shows it in its selector from the start; the user
  changes it if they want another one (decision of 2026-11-03). «Duplicate cell» copies the cell's database. If the
  cell's SQL contains its own `USE`, the SQL's wins and the cell's selector reflects it. If the cell's database is
  detached, the cell says so and does not run until another one is chosen. Each result remembers the database
  where it ran: «Load into QGIS» (the three modes, also each read of a Connected layer) and «Export» repeat the
  query in that database and then leave the database in use as it was, in the same worker operation.
- **Run all** goes through the cells in order (each with its `USE`) and stops at the first one that fails; the
  following ones are left unrun. It is cancelled like a script.
- **Export (GD-NB-007).** «Export ▾» → CSV or Parquet exports the **whole query**, not the preview: GeoDuck runs
  `COPY (<query>) TO '<file>' (FORMAT csv, HEADER)` or `(FORMAT parquet)` on the worker, with the cell's database,
  cancellable and with the session busy. Only for a read query (the same rule as «Load into QGIS», GD-SQL-006: a
  DML is never repeated); from a cell with several statements, the one of its result is exported. The file is
  chosen with the system dialog, which asks for confirmation if it exists (DuckDB overwrites it without notice;
  verified in 1.5.0 and 2.0.0). If it is cancelled or fails, no half-written file is left. Verified in 1.5.0 and
  2.0.0: Parquet is included (without installing anything, ADR-0011); in CSV the geometry comes out as WKT.
  Geometry in Parquet (decision of 2026-11-03; spatial-spec §4): **without a CRS**, every reader assumes
  `OGC:CRS84` (GeoParquet says so), so GeoDuck exports with the default option (GeoParquet 1.0, the one most
  programs read) and **warns** that it is better to set it with `ST_SetCRS` in the query; **with a CRS**
  (`GEOMETRY('EPSG:32719')`), the default option fails, so it exports with `GEOPARQUET_VERSION 'V2'` and the CRS
  stays in the file (GDAL 3.13 reads it as EPSG:32719). A CRS is never invented. The file is first written as a
  hidden temporary file in the same folder and renamed at the end.
  **G9 (decision of 2026-11-07):** «Export ▾» (result, table and
  right-click) shows ⚡ Parquet/GeoParquet, GeoPackage, CSV and ⚡ FlatGeobuf; «More formats ▸» brings ⚡
  Arrow/Feather (PyArrow), line-delimited JSON, Shapefile, GeoJSON, KML, ArcGIS Geodatabase and Excel (geometry
  as WKT). Each option says in its help what will happen. **Always with DuckDB's engine, never with QGIS**; no
  SpatiaLite or SQLite (GeoPackage replaces them; DuckDB's GDAL does not write SpatiaLite). GDAL formats use
  `COPY … (FORMAT gdal, DRIVER …)` from `spatial`, loaded at start (#193); if it were missing, it is installed and
  loaded when exporting (spatial-spec §10). With a CRS in the geometry, DuckDB 2.0 requires setting
  `geometry_always_xy`: if the user did not set it, GeoDuck sets it to `true` (east-north order) **only during the
  export** and then leaves it unset; if the user set it, it is not touched. **G10 (2026-11-12):** if the query has
  no `ORDER BY`, `preserve_insertion_order` is turned off only during the export (cancelling drops from up to
  3.3 s to < 0.1 s; rows can come out in another order, which SQL does not guarantee without `ORDER BY`) and left
  as it was; with `ORDER BY`, the order is respected; if the user turned it off, it is not touched. Everything is
  written to a temporary folder next to the target and moved at the end (a Shapefile is several files; a
  Geodatabase, a folder). **Shapefile (#141):** it is written with its `.cpg` in UTF-8 (accents and ñ read the
  same in any program) and, if a field name is longer than 10 bytes, a notice lists them: GDAL shortens them
  (two long ones can become «nombre_m_1»); to choose them, `AS` in the query or GeoPackage.
- **Notebooks on disk (GD-NB-008, ADR-0014; decision of 2026-11-03).** «Save notebook…» and «Open notebook…»
  (Ctrl+S, Ctrl+O) use an `.sql` file: each cell starts with `-- %% cell · database: <database>` (`celda` and `base`
  are also read); an `.sql` without marks opens as one cell. A notebook with a file saves itself after each change.
  The **recovery copy** (on by default, can be turned off) saves the SQL and the database of each cell of all
  notebooks in the QGIS profile and is deleted on a clean close; if QGIS closed because of a failure, recovering it
  is offered when GeoDuck opens. Results and history are never saved. Saved notebooks that were open when QGIS
  closed are reopened at start, with the same active one (the QGIS options keep only their paths; one that no
  longer exists is reported and skipped). The help of each notebook (list, selector and its name at the top) says
  where it is saved; without a file, only its name (2026-11-03).
- Outside G7: per-column statistics of a table (histograms, distinct values), function signatures in
  autocompletion.

## 8. Examples of expected behaviour

```sql
CREATE TABLE productos AS SELECT 1 AS id, 'Medidor' AS nombre;
SELECT * FROM productos;
SELECT COUNT(*) AS n FROM productos;
```

Output: three run records, two data tabs; they can be loaded as independent QGIS tables. `CREATE` is not run again when loading.

```sql
ATTACH 'comercial.duckdb' AS comercial (READ_ONLY);
SELECT * FROM comercial.main.ventas;
DETACH comercial;
```

After the `DETACH`, the existing preview stays visible as a bounded preview, but the full load of the earlier `SELECT` **is no longer valid** until the database is attached again explicitly; no automatic reconnection.
