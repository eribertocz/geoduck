# GeoDuck — Master functional specification (Product SPEC)

**Status:** Draft approved for implementation through gates · **Document version:** 0.1 · **Reference:** `docs/roadmap.md`

## 1. Contract and terms
- **Session:** GeoDuck's DuckDB execution context, whose root is `:memory:` and which can have attached catalogs.
- **Visible main database:** the file selected at start; internally it is attached to the root. Not to be confused with the main physical connection.
- **Result:** the traceable output of a statement (status or tabular set).
- **Preview:** a bounded set of rows; by definition it is never the whole.
- **Delivery:** a full transfer to one or more QGIS layers and registration in the project *after* success is checked. Modes (ADR-0012): **Memory** (`memory` layer), **Snapshot** (GeoPackage in `/vsimem`) and **Connected** (`geoduck` provider, read on demand without a copy).
- **Primary geometry:** the spatial column used to build a given QGIS layer.
- **Alpha status:** a product in development, even though some versions are already useful.

## 2. Functional requirements and acceptance

| ID | Priority | Requirement | Essential acceptance |
|---|---|---|---|
| GD-BOOT-001 | P0 | The Python plugin appears in QGIS and opens the panel | AT-BOOT-001 |
| GD-BOOT-002 | P0 | Dependency diagnostics with actionable messages | AT-BOOT-002 |
| GD-SES-001 | P0 | Start a `:memory:` root session | AT-SES-001 |
| GD-SES-002 | P0 | Attach the start file RO/RW | AT-SES-002 |
| GD-SES-003 | P0 | `ATTACH`/`DETACH` through the UI and SQL, kept in sync | AT-SES-003 |
| GD-SES-004 | P0 | A real `DETACH` releases GeoDuck's own use and does not affect QGIS layers already delivered | AT-SES-004 |
| GD-SES-005 | P0 | Consistent `USE`, temporary objects, session parameters and transactions | AT-SES-005 |
| GD-CAT-001 | P0 | Explore catalogs, schemas, views and tables | AT-CAT-001 |
| GD-CAT-002 | P1 | Columns of each table and view in the explorer (name, type, geometry, nulls), read when expanding; insert their name in the editor | AT-CAT-002 |
| GD-SQL-001 | P0 | Full native DuckDB SQL, subject to real privileges | AT-SQL-001 |
| GD-SQL-002 | P0 | Multi-statement script, in order, with a state per statement | AT-SQL-002 |
| GD-SQL-003 | P0 | Independent tabular results linked to their statement | AT-SQL-003 |
| GD-SQL-004 | P0 | Run the current statement, the selection or everything (G7: cell, selection of the cell or the whole notebook) | AT-SQL-004 |
| GD-SQL-005 | P0 | Bounded preview without `fetchall()` of large datasets | AT-SQL-005 |
| GD-SQL-006 | P0 | Do not run DDL/DML again when loading layers; explicit SELECT policy | AT-SQL-006 |
| GD-SQL-007 | P1 | Autocompletion, several editor tabs, session history and «Explain» (G6; in G7 the plan is asked by writing `EXPLAIN`) | AT-SQL-007..010 |
| GD-SQL-008 | P1 | SQL formatting, history saved to disk, search and replace, snippets, `EXPLAIN ANALYZE` (no phase assigned) | — |
| GD-BRD-001 | P0 | Load a tabular result as a QGIS memory layer (Memory mode) | AT-BRD-001 |
| GD-BRD-002 | P0 | Batched Arrow transport with explicit conversion | AT-BRD-002 |
| GD-BRD-003 | P0 | Progress and cancellation without touching QGIS from the worker | AT-BRD-003 |
| GD-BRD-004 | P0 | No partially published layers on error/cancellation | AT-BRD-004 |
| GD-BRD-005 | P0 | Memory and Snapshot: do not manage or link layers after delivery (except freeing `/vsimem` when QGIS removes the layer) | AT-BRD-005 |
| GD-BRD-006 | P0 | Snapshot: copy through GDAL to a GeoPackage in `/vsimem`, editable, with CRS and integrity; disabled with a reason if GDAL < 3.8 | AT-BRD-006 |
| GD-BRD-007 | P0 | Type normalization according to qgis-bridge-spec §7, common to the three modes; no silent conversion | AT-BRD-007 |
| GD-BRD-008 | P0 | Connected: a layer of a table, view or SQL result read on demand, with pushdown of extent, attributes, FID and columns | AT-BRD-008 |
| GD-BRD-009 | P0 | Connected: contention control between the user's SQL and drawing (priority, bounded pages, cancellation) | AT-BRD-009 |
| GD-BRD-010 | P0 | Connected: atomic editing with conflict detection and batched writes; QGIS never reports success if DuckDB did not commit | AT-BRD-010 |
| GD-BRD-011 | P0 | Connected: ATTACH/DETACH, close and reopen without errors or blocking; unavailable and reconnectable layers | AT-BRD-011 |
| GD-BRD-012 | P0 | A simple interface to choose the mode, with progress and cancellation | AT-BRD-012 |
| GD-SPA-001 | P0 | Detect no, one or several spatial columns | AT-SPA-001 |
| GD-SPA-002 | P0 | Ask for the columns when there are several; option of separate layers | AT-SPA-002 |
| GD-SPA-003 | P0 | Keep/ask for the CRS; assigning an invented CRS is forbidden | AT-SPA-003 |
| GD-SPA-004 | P0 | Handle nulls, geometry incompatibility and WKB errors | AT-SPA-004 |
| GD-UX-001 | P0 | Minimalist QGIS 3/4 UI with accessibility | AT-UX-001, AT-UX-013 |
| GD-UX-002 | P0 | A single workspace with two presentations: own window (default) and panel docked in QGIS (ADR-0013) | AT-UX-002, AT-UX-003 |
| GD-UX-003 | P0 | Switch window ↔ panel without losing state, without repeating SQL or loads and without duplicated signals | AT-UX-004, AT-UX-005, AT-UX-012, AT-UX-014 |
| GD-UX-004 | P1 | Versioned presentation preferences (mode, geometry, splitters, tabs, filters); never data or DuckDB state | AT-UX-010 |
| GD-UX-005 | P0 | Explorer with local search, Tables/Views/Temporary tables groups and access per database | AT-UX-006 |
| GD-UX-006 | P0 | Results with a type per column, a distinguishable `NULL` and «more rows»; log filterable All/OK/Error | AT-UX-007, AT-UX-009 |
| GD-UX-007 | P0 | «Load into QGIS ▾», status bar and «Show on map» in both modes, without changing G3/G4 | AT-UX-008 |
| GD-UX-008 | P0 | Closing or hiding the surface does not close the session or invalidate layers | AT-UX-011 |
| GD-NB-001 | P1 | Notebooks of SQL cells in the workspace (they replace the editor tabs): add, move, delete and fold cells; run one or all in order | AT-NB-001, AT-NB-002 |
| GD-NB-002 | P1 | Database per cell: `USE` of the cell's database before running it, in the same operation; qualified names of other databases always valid | AT-NB-003, AT-NB-004 |
| GD-NB-003 | P1 | Result under each cell (types, `NULL`, «more rows», rows and time) with the «Load into QGIS ▾» of G3–G5 | AT-NB-005 |
| GD-NB-004 | P1 | Summary of the selected result: rows, columns and type of each column, without new queries (ⓘ help of the result label) | AT-NB-006 |
| GD-NB-005 | P1 | List of the session's notebooks | AT-NB-007 |
| GD-NB-008 | P1 | Save and open notebooks as `.sql` with cell marks, autosave to their file, reopen them when QGIS starts and a recovery copy after an unexpected close (ADR-0014) | AT-NB-012 |
| GD-NB-007 | P1 | «Export ▾» of a cell result to CSV or Parquet with the **whole** query (`COPY (<query>) TO … (FORMAT …)`), never the preview; read queries only | AT-NB-011 |
| GD-IMP-001 | P0 | «Send to DuckDB…» from the QGIS layer menu and from the workspace; one or several vector layers | AT-IMP-001 |
| GD-IMP-002 | P0 | Dialog: writable target, a table per layer, live «what will happen», if it exists (default: do not send), selected only, reproject, view over Parquet | AT-IMP-002, AT-IMP-003 |
| GD-IMP-003 | P0 | All or nothing in one transaction, progress, cancellation, final count; the QGIS layer does not change | AT-IMP-004 |
| GD-IMP-004 | P0 | Three paths: Connected inside DuckDB, Parquet with `read_parquet`, the rest through Arrow batches | AT-IMP-005 |
| GD-IMP-005 | P0 | Explicit type conversion; names that clash case-insensitively are renamed with a notice; «Append rows» only with compatible columns | AT-IMP-006 |
| GD-IMP-006 | P0 | Geometry with its CRS (`ST_SetCRS`, without `spatial`), Z/M, collections and `NULL`; never an invented CRS | AT-IMP-007 |
| GD-IMP-007 | P0 | No regression of G0–G7 | AT-IMP-008 |
| GD-WSP-001 | P0 | A new interface with Qt Widgets and its own design system, without a web engine (ADR-0016) | AT-WSP-001 |
| GD-WSP-002 | P0 | Window and panel with the same session; sidebar with Recent, ★ and Databases; table and query tabs | AT-WSP-002 |
| GD-WSP-003 | P0 | Table tab: paged grid, sort, filters as chips, search, row detail, «Structure»; double click opens it | AT-WSP-003, AT-WSP-004 |
| GD-WSP-004 | P0 | Query tab: editor, run statement or everything, result, messages, open and save `.sql` | AT-WSP-005 |
| GD-WSP-005 | P0 | Ctrl+K: tables, queries and actions | AT-WSP-006 |
| GD-WSP-006 | P0 | «Load into QGIS»: «Copy» (fast inside, memory as an automatic fallback) and «Connected» | AT-WSP-007 |
| GD-WSP-007 | P1 | Recent and favourites (only names in the options) | AT-WSP-008 |
| GD-WSP-008 | P0 | «Send to DuckDB» in the new style; drag layers onto a database | AT-WSP-009 |
| GD-WSP-009 | P0 | Design system: tokens, light and dark themes, components, only inside GeoDuck | AT-WSP-001 |
| GD-WSP-010 | P0 | Keyboard, accessibility, English and Spanish, mandatory states, narrow panel | AT-WSP-010 |
| GD-WSP-011 | P0 | Retirement of the previous interface and of notebooks; saved ones come back as queries | AT-WSP-011 |
| GD-WSP-012 | P1 | Interface performance targets | AT-WSP-012 |
| GD-NB-006 | P0 | No regression: autocompletion, history, shortcuts, window ↔ panel and language (G5–G6) in each cell | AT-NB-008..010 |
| GD-I18N-001 | P1 | Interface with texts in English and a Spanish translation (Qt Linguist `.ts` catalog) according to the QGIS language (issue #68) | AT-I18N-001 |
| GD-SEC-001 | P0 | Safe extension configuration and explicit access | AT-SEC-001 |
| GD-CFG-001 | P1 | Persist preferences, saved SQL and recent connections; no layers/data | AT-CFG-001 |
| GD-COMP-001 | P0 | Test QGIS/Python/Qt/DuckDB/PyArrow combinations | AT-COMP-001 |
| GD-QA-001 | P0 | CI, QGIS integration and benchmarks without fabricated metrics | AT-QA-001 |
| GD-PERF-001 | P0 | A reproducible measurement bench with the real interface and a published baseline (performance-spec §2) | AT-PERF-001 |
| GD-PERF-002 | P0 | Cancel any long operation in p95 ≤ 1 s, with no leftovers (performance-spec §3) | AT-PERF-002 |
| GD-PERF-003 | P0 | Bounded memory: a budget per transfer and the session's `temp_directory` (performance-spec §4) | AT-PERF-003 |
| GD-PERF-004 | P0 | An interface without freezes: p95 ≤ 50 ms during transfers (performance-spec §5) | AT-PERF-004 |
| GD-PERF-005 | P0 | A 1 h stress test without crashes, losses or half layers (performance-spec §6) | AT-PERF-005 |
| GD-PERF-006 | P1 | Performance numbers published and regressions detected (performance-spec §7) | AT-PERF-006 |
| GD-PERF-007 | P0 | Query results on demand: one run, continuous scrolling, without repeating the query (performance-spec §8) | AT-PERF-007 |
| GD-PERF-008 | P0 | Tables with continuous scrolling and pages by position (performance-spec §9) | AT-PERF-008 |
| GD-PERF-009 | P1 | «Copy» directly through DuckDB, «Connected» with cache and cancellation, real progress (performance-spec §9) | AT-PERF-009 |
| GD-PERF-010 | P1 | Catalog and autocompletion in parts for large databases (performance-spec §9) | AT-PERF-010 |

## 3. Process rules
### 3.1 Start
1. When GeoDuck opens, a compact session form is shown.
2. Memory mode: an editable session starts in `:memory:`.
3. File mode: the physical session is still in memory and the file is `ATTACH`ed as the visible main catalog, with explicit RO/RW.
4. Once the session has started, enable the explorer and the editor.
5. If opening the file or loading dependencies fails, explain the error and allow fixing it without losing the useful previous state.

### 3.2 Queries, scripts and results
- One or several statements; DuckDB's parser defines the boundaries; no naive `split(';')`.
- Ordered execution, with a record per statement: ID, sanitized SQL, type, start/end, state, error and, where applicable, a preview.
- When a statement fails: stop the script, explain the effects already applied; no implicit rollback.
- `CREATE`, `ATTACH`, `DETACH` and DML do not produce layers automatically.
- A statement with rows (`SELECT`, `RETURNING`, etc.) can show a preview; a `RETURNING` is not run again when loading.
- «Load active result» and «Load selected» are explicit actions; each result, where applicable, can create 0/1/N layers per geometry.
- Support for loading a SELECT by running it again is aware of the mutable state; see `specs/sql-editor-spec.md`.

### 3.3 QGIS layers
- Without geometry, create a table without geometry.
- With one geometry, choose it automatically when the type and CRS are unambiguous.
- With several, ask and allow one or several layers; do not infer that the first field is the right one.
- CRS transformation/correction only with consent, never hidden and automatic.
- Only add complete layers to the project; private temporary layers are discarded on error.

## 4. Non-functional rules
- **NF-01 Integrity:** 0 rows silently lost, duplicated or truncated by the transfer.
- **NF-02 Memory:** process Arrow results in batches, without an unbounded `fetchall`; QGIS memory uses real RAM.
- **NF-03 Responsiveness:** do not run heavy SQL or access storage for a long time from the main thread.
- **NF-04 Compatibility:** support certified matrices; do not claim compatibility from the plugin metadata alone.
- **NF-05 Security:** extensions run native code and file operations have real effects.
- **NF-06 Observability:** opt-in technical log, without sensitive data or full SQL by default.
- **NF-07 Simplicity:** no external service or mandatory server dependency.
- **NF-08 Recoverability:** conversion/cancellation failures do not publish invalid layers.

## 5. Traceability structure
The `AT-*` criteria are in `qa/test-strategy.md`. Design details are normative in `specs/*` and the ADRs. In case of contradiction, a later explicit decision resolves the conflict; the implementation asks for clarification through an issue/ADR and does not improvise the contract.

## 6. Non-goals of v0.x and entry to the backlog
Dashboards, map by URL, a GeoDuck server, dynamic layers, live refresh, QGIS ↔ DuckDB synchronization (the one-off QGIS → DuckDB copy is in G8, ADR-0015), several query engines, a visual drag-and-drop editor and own non-DuckDB connectors. Record ideas; do not implement them on the implementer's own initiative.
