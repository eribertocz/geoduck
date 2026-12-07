# GEODUCK — CONSOLIDATED MASTER SPECIFICATION

**Generated from the individual files, which are normative** (`tools/spec_sync.py --write`). DuckDB minimum: 1.5.4.

## Chapter index
- [01. README.md](#chapter-1)
- [02. docs/vision.md](#chapter-2)
- [03. docs/product-spec.md](#chapter-3)
- [04. docs/architecture.md](#chapter-4)
- [05. docs/technology.md](#chapter-5)
- [06. specs/session-spec.md](#chapter-6)
- [07. specs/sql-editor-spec.md](#chapter-7)
- [08. specs/qgis-bridge-spec.md](#chapter-8)
- [09. specs/spatial-spec.md](#chapter-9)
- [10. specs/ui-ux-spec.md](#chapter-10)
- [11. specs/qgis-import-spec.md](#chapter-11)
- [12. specs/workspace-pro-spec.md](#chapter-12)
- [13. specs/performance-spec.md](#chapter-13)
- [14. docs/security.md](#chapter-14)
- [15. docs/compatibility-distribution.md](#chapter-15)
- [16. qa/test-strategy.md](#chapter-16)
- [17. qa/benchmarks.md](#chapter-17)
- [18. docs/roadmap.md](#chapter-18)
- [19. docs/implementation-handoff.md](#chapter-19)
- [20. docs/references.md](#chapter-20)


---

<a id="chapter-1"></a>

## CHAPTER 01 — `README.md`

# GeoDuck — Documentation & Specification Pack

> **Status:** architecture draft v0.1 · **Base date:** 2026-11-01 · **Classification:** specification, not executable software.
> **Roles:** product owner, architecture and specification, and implementation are separate roles. The implementation does not change product decisions unilaterally or declare a version stable.

## Purpose
GeoDuck is a **QGIS desktop plugin, in Python**, that offers a first-class DuckDB session, a professional SQL editor and a reliable path to deliver tables, views and SQL results as **native QGIS memory layers**. When the delivery ends, QGIS manages those layers without a live link to GeoDuck or DuckDB.

**Canonical flow:** open the plugin → start `:memory:` or select a `.duckdb` file (RO/RW) → optionally `ATTACH` other databases → choose a table/view or run SQL → select a result and, where applicable, geometry/CRS → **Load into QGIS** → deliver independent layer(s) → QGIS manages them.

## Non-negotiable principles
1. Do not invent another SQL: DuckDB interprets and runs its statements.
2. Prefer `DuckDBPyRelation` for queries and the batched Arrow reader; use `DuckDBPyConnection.execute()` for administration/DDL/DML/transactions.
3. Do **not** mix «Run SQL» with «Load into QGIS»; the user decides which result to deliver.
4. A single logical session, owned by a serialized executor; real `ATTACH`/`DETACH`, from SQL or the UI.
5. An incomplete transfer is **never** registered as a final layer in the QGIS project.
6. Do not promise *zero-copy* loading: Arrow is the transport, PyQGIS does the final conversion.
7. A modern and minimalist UX, compatible with the certified QGIS 3/4 branches.
8. A long Alpha. There is no planned date for v1.0.0.

## Navigation

| Document | Role |
|---|---|
| [Vision](docs/vision.md) | Problem, experience and boundaries |
| [Product contract](docs/product-spec.md) | Verifiable requirements, IDs and criteria |
| [Architecture](docs/architecture.md) | Components, threads, state and traceability |
| [Technologies](docs/technology.md) | Stack, versions and adoption criteria |
| [Sessions](specs/session-spec.md) | In-memory root, ATTACH/DETACH, permissions and failures |
| [SQL](specs/sql-editor-spec.md) | Scripts, results, editor, controlled re-run |
| [QGIS bridge](specs/qgis-bridge-spec.md) | Arrow, types, atomicity, delivery |
| [Spatial](specs/spatial-spec.md) | Multi-geometry, CRS, WKB, errors |
| [UI/UX](specs/ui-ux-spec.md) | Experience, components, states and accessibility |
| [Security](docs/security.md) | Risks and trust boundaries |
| [Compatibility](docs/compatibility-distribution.md) | QGIS/Python/Qt matrix and Windows delivery |
| [Quality](qa/test-strategy.md) | CI pyramid, criteria and acceptance tests |
| [Benchmarks](qa/benchmarks.md) | Methodology, scenarios and metrics |
| [Roadmap](docs/roadmap.md) | Alpha phases, gates and dependencies |
| [Implementation guide](docs/implementation-handoff.md) | Work order, DoD and change contract |
| [ADRs](docs/adr/README.md) | Architecture decision log |
| [Sources](docs/references.md) | Verifiable official references |

## v0.x scope
- Includes: DuckDB connection and exploration, full local SQL, multi-statement scripts, results, loading tables without geometry and geographic layers in memory, CRS resolution, explicit connection management, tests and UX.
- Excluded for now: layer synchronization, servers, URLs, dashboards, collaboration and web services. Including them needs an ADR and a product decision. (The Connected layer came with ADR-0012; the one-off QGIS → DuckDB copy, with ADR-0015.)

## How to use this pack
- Read `docs/vision.md`, `docs/product-spec.md`, `docs/architecture.md` first, then the four SPECs.
- Each implementation must reference the `GD-*` IDs and their `AT-*` tests.
- The files of this pack **are not implemented code** and do not prove compatibility in an installed QGIS environment.
- Do not pin new dependency versions automatically without running the matrix; the SQL examples are indicative, not runtime tests.



---

<a id="chapter-2"></a>

## CHAPTER 02 — `docs/vision.md`

# GeoDuck — Product vision and boundaries

**Status:** approved in principle · **Owner:** product owner · **Base date:** 2026-11-01

## 1. Problem and opportunity
A QGIS user who already uses DuckDB should be able to open a session, attach `.duckdb` files, write SQL and deliver results as native layers without manually exporting CSV or GeoPackage or depending on a server. GeoDuck's value is not reinventing QGIS: it is making DuckDB feel **integrated, complete and transparent** inside QGIS.

## 2. Value proposition
> **DuckDB processes; GeoDuck interprets the result and delivers it; QGIS manages it.**

GeoDuck favours semantic fidelity and ease of use over interfaces full of buttons and unproven performance promises.

## 3. Main users
- GIS specialist who writes SQL for spatial analysis.
- Data analyst with DuckDB tables, spatial and non-spatial.
- Professional who needs to combine attached persistent databases and explore their data inside QGIS.

Knowing how to program in Python is not needed; SQL knowledge is useful for the advanced experience. UI actions will cover selecting a table/view and ATTACH/DETACH.

## 4. UX principles
1. A dockable panel in QGIS with explorer, editor and results, and a sober visual design.
2. The obvious next step: open → query → deliver to QGIS.
3. Smart defaults only when there is no ambiguity; ask when there are several geometries or an uncertain CRS.
4. Explain the effects of sensitive actions, without artificially restricting full SQL.
5. Do not alter layers delivered to QGIS, even after `DETACH` or closing GeoDuck.
6. Show real limits: the preview is not the full result; QGIS memory uses RAM.
7. Clear progress and cancellation; never declare success early.

## 5. Ownership boundary
**GeoDuck is responsible** for installation, the DuckDB session, the SQL editor, exploration, preview, geometry selection, type conversion, transfer and validation before delivery.

**QGIS is responsible**, after a successful delivery, for rendering, symbolizing, editing, saving, exporting, deleting and keeping memory layers according to its own rules. Layers carry no live connection to DuckDB.

## 6. Non-goals of the initial Alpha
No dashboards, no URLs/web, no API server, no live DuckDB layers, no automatic synchronization, no changes to source data by editing the QGIS layer, no replacement of the layer manager, no QGIS 2 support.

## 7. Success metric
A reproducible end-to-end flow; DuckDB SQL without an invented dialect; `DETACH` without GeoDuck leftovers or loss of layers already delivered; correct handling of geometries/CRS; a responsive QGIS interface; verified installation and compatibility tests.



---

<a id="chapter-3"></a>

## CHAPTER 03 — `docs/product-spec.md`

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



---

<a id="chapter-4"></a>

## CHAPTER 04 — `docs/architecture.md`

# GeoDuck — Reference architecture

**Status:** ADR-001..ADR-004 proposed as the baseline. **Scope:** a local QGIS plugin with one process and one session executor.

## 1. Component view

```mermaid
flowchart TD
  UI[QGIS Dock UI / Explorer / SQL Editor] --> CMD[Application / Commands]
  CMD --> COORD[Session & Operation Coordinator]
  COORD --> W[DuckDB Session Worker - a single owner thread]
  W --> DB[(DuckDB in-memory root)]
  DB --> A[(ATTACH .duckdb files RO/RW)]
  W --> AR[Arrow RecordBatch stream]
  AR --> BQ[Bounded batch handoff / backpressure]
  BQ --> MAIN[Main-thread PyQGIS Converter / private memory layer]
  MAIN -->|commit after success| PROJECT[QgsProject / QGIS layers]
  COORD --> R[Result Registry: previews + metadata]
  UI --> R
```

## 2. Subsystems
**UI shell (PyQGIS/Qt):** `QDockWidget`, explorer, editor, result inspector, geometry and CRS selectors, accessible notifications. It never contains business SQL or direct DuckDB access.

**Application layer:** commands `StartSession`, `AttachDatabase`, `DetachDatabase`, `ExecuteScript`, `PreviewResult`, `LoadResultToQGIS`, `CancelOperation`, `CloseSession`; typed errors and flow state.

**Session Worker:** the only owner of `duckdb.DuckDBPyConnection`, created explicitly on its thread. A serial queue of operations that change state or consume readers. Do not use the global `duckdb.sql()` or `:default:`. Do not use the same `con` object from several threads at once.

**Result Registry:** keeps statement metadata, a bounded preview, re-runnable SQL when applicable, context and availability state; it does not hold a full result in memory or an indefinite Arrow reader.

**Arrow Bridge:** transfers `RecordBatch` with pressure control and a guaranteed reader close, after normalizing types in SQL (qgis-bridge-spec §7). Three targets (ADR-0012): memory layer (conversion on the main thread), GeoPackage in `/vsimem` (GDAL `WriteArrow` inside the worker operation) and Connected provider (pages on demand).

**QGIS Committer:** creates or feeds an unregistered temporary layer, only on the main thread. Publishes all the layers of the request after checking integrity, or discards all on failure.

**Connected (`qgis_bridge.provider`):** a PyQGIS provider that translates each QGIS request to SQL and sends it to the worker as priority pages. **Connected layer registry:** follows those layers to mark them unavailable or reconnect them on DETACH/ATTACH/close, and applies the atomic save with optimistic control (qgis-bridge-spec §5.4).

## 3. Session state machine
Session states (single source: `session-spec` §5): `DISCONNECTED → CONNECTING → READY ⇄ BUSY`, `READY → DETACHING → READY`, `* → CLOSING → DISCONNECTED`; `ERROR_RECOVERABLE` records failures that can be left by retrying, going back to `READY` (only if the connection and the transaction are still usable) or closing. The transition table of `session-spec` §5 is normative. Operation and delivery states (`cancelling`, `transferring`, `delivered`…) belong to the operation machine, not the session one.

- `READY`: accepts new operations.
- `BUSY`: serial operations hold the connection, including Arrow reads. `DETACH` is queued, waits or asks to cancel the previous operation.
- `CLOSING`: close readers, finish/cancel work, `DETACH` the databases that apply, close the instance and clean references.
- Avoid closing a reader early: in some DuckDB versions the contract can prevent concurrent queries while it is open.
- `ERROR_RECOVERABLE`: recoverable failure. If the cause is the invalidation of the connection (`SESSION_INVALIDATED`, `session-spec` §5), the only ways out are a new session or closing.

## 4. Load-layer sequence
1. The UI chooses a tabular result and its geometry/CRS.
2. The application checks that the query can be safely run again for that case; otherwise it explains why.
3. The worker prepares the relation `con.sql(read_query)` over the normalized query (qgis-bridge-spec §7) and opens `rel.to_arrow_reader(batch_size=config)` in `with`.
4. The worker delivers batches without access to Qt/QGIS objects of the main thread; a bounded queue and ACK keep memory predictable. In Snapshot, GDAL writes each batch to `/vsimem` inside the same operation.
5. The main thread validates fields, converts each batch and appends it to a **private** memory layer (Memory), or opens the private GeoPackage layer (Snapshot).

The **Connected** mode does not copy: it creates a layer with the `geoduck` provider and registers it; later reads are asked by QGIS and the provider as priority worker pages (qgis-bridge-spec §5).
6. If it is cancelled or fails, clean the reader and discard the private layer; nothing is published.
7. At the end, compare counts, schema and errors; register the layer(s) in `QgsProject` and report success.
8. From then on the ownership is QGIS's alone and the layer keeps no reference to DuckDB.

## 5. Concurrency and cancellation policy
- One serialized worker per session: keeps `TEMP`, `USE`, transactions and script context without surprises.
- Each operation has an `id`, a cooperative cancel token and an observable state.
- For long queries without batches, `interrupt()` is used only as a controlled exception and in the exact verified DuckDB versions (ADR-0007). In the others, cancellation is only cooperative. **Do not assume** immediate or safe cancellation without a test.
- Exclusive ownership of the connection, serial queue and Arrow readers with an explicit life cycle: ADR-0006.
- Closing GeoDuck or `DETACH` asks for cancellation and waits for an orderly release; a database is never detached in the middle of an active transfer.
- The project's PyQGIS/QObject functions are called on the main thread; `QgsVectorLayer`, `QgsProject`, widgets or data providers are forbidden inside the worker.
- Mandatory backpressure: at most n batches in transit; the size is decided with benchmarks.

## 6. Suggested structure of the code to implement

```text
geoduck/
  __init__.py
  metadata.txt
  plugin.py
  ui/
    dock.py, sql_editor.py, explorer.py, results.py, dialogs.py
  app/
    commands.py, coordinator.py, state.py, events.py
  duckdb/
    session.py, catalog.py, script_runner.py, relations.py
  bridge/
    transfer.py, arrow_adapter.py, qgis_types.py, geometry.py
  infra/
    compatibility.py, configuration.py, logging.py
  resources/
  tests/
    unit/, integration/, qgis/, perf/
```

It is an indicative structure: the implementation can simplify folders **without changing boundaries or requirements**, recording the change. Do not create abstract layers without real use or use distributed infrastructure.

## 7. Risks to test before freezing the implementation
1. QGIS 3/4 and the native SQL editor library: which PyQGIS bindings exist on Windows.
2. PyArrow/duckdb DLLs and dependencies inside QGIS's embedded Python.
3. Returning RecordBatches from the worker to the main thread without degrading latency/stability.
4. `USE`/`DETACH` in a script and revalidation of previous results.
5. Materializing several million rows in `QgsVectorLayer(memory)`: real RAM use.
6. QGIS 4 field typing and handling of geometries with CRS.

## 8. Source of truth
`docs/product-spec.md` and `specs/*.md` are the contracts. This architecture can be refined after a spike, but no optimization may violate the responsibility boundary with QGIS.



---

<a id="chapter-5"></a>

## CHAPTER 05 — `docs/technology.md`

# GeoDuck — Technology choices and constraints

**Base date:** 2026-11-01 · **Policy:** choose first-rate technologies without adding dependencies for fashion.

| Piece | Choice | Reason | Risk/test |
|---|---|---|---|
| GIS host | QGIS 3/4 Desktop | Native plugin and layers managed by QGIS | Qt5/Qt6 and bindings |
| Plugin language | QGIS Python | PyQGIS API and maintainability | QGIS controls the runtime |
| UI | PyQGIS + `qgis.PyQt`, Qt widgets | Integration and a minimalist native design | Qt5/Qt6 differences |
| SQL editor | Prefer `QgsCodeEditorSQL` if the binding exists; fallback QScintilla/Qt | avoid an unnecessary web editor | Windows QGIS3/4 spike |
| Engine | DuckDB Python `>=1.5.4` certified | SQL + relations + Spatial | storage versions and DLLs |
| Spatial | official DuckDB `spatial` extension | geometry and `ST_*` functions | installation/loading and permissions |
| Transport | PyArrow RecordBatch | batches, columnar types, bounded transfers | conversion to QVariant and RAM |
| Geometry | WKB → `QgsGeometry` | standard binary exchange | separate CRS and mixed geometry |
| Testing | pytest + real QGIS tests | early detection | Windows runners with QGIS installed |
| Quality | ruff, indicative mypy, CI | consistency | PyQGIS imports in static checks |
| Benchmarks | reproducible harness | evidence and regressions | fixed hardware, exact metrics |

## Version policy
- Windows x64 first.
- Initial reference certification: current QGIS 4.2.x and QGIS 3.44.x LTR, both installed, with real PyQGIS and real dependencies.
- QGIS 4.0.x, other 4.x and earlier QGIS 3: a gradual matrix; no generic guarantee of «every QGIS 3».
- QGIS 2: unsupported.
- DuckDB 1.5.4 is the minimum supported version (2026-11-15; before, 1.5.0). DuckDB 1.5.x and 2.x are certified through the CI matrix; new versions are added after validation. Use verified common APIs, without assuming that every 2.x API exists in 1.5.
- Python compatibility depends on the specific DuckDB 1.5.x/2.x wheel and on the QGIS runtime. Verify it with a real installation per combination; do not impose DuckDB 2.x's Python requirement on the 1.5 branch.
- Choose a PyArrow that publishes a wheel compatible with the target QGIS Python/ABI/architecture. Do not assume `pyarrow` works because a separate Python has it installed.
- Use a compatible range plus lock/constraints per certified combination; avoid depending on «latest» without tests.

## DuckDB compatibility contract (GD-COMP-DB-001)
- **Functional minimum: DuckDB Python 1.5.4** (inclusive; decision of 2026-11-15, #154: in 1.5.0–1.5.3, when reopening a large file database, a bounding-box filter skips rows that are inside and Connected layers came out empty or incomplete). **Target support: 1.5.x and verified 2.x and later versions**; «later» does not mean automatic certification of future versions.
- **Recommended in the 1.5 branch: DuckDB 1.5.6** (decision D5, 2026-11-01). Below 1.5.4 the diagnostics mark it as unsupported.
- Require identical functional tests in 1.5.x and 2.x for multi-statement SQL, `ATTACH/DETACH`, `spatial`, lazy relations, `to_arrow_reader()`, Arrow types and PyQGIS layer delivery.
- Real differences in APIs, connection semantics, Arrow readers, transactions, CRS and storage must be documented in a **capability matrix per version**. Do not add a special code branch without a reproducible test.
- The QGIS Python runtime, PyArrow and the native DuckDB wheels decide which combinations can be certified. The application will show clear messages if the combination is not supported.
- Reading/writing DuckDB files created with other versions will be tested separately: **Python API compatibility does not guarantee storage format compatibility**.
- The transfer to QGIS uses the same logical interface whatever the DuckDB version, with a minimal adapter only if needed.

## Preferred DuckDB APIs
- Explicit `duckdb.connect(database=":memory:")` and no global connections.
- `con.execute(sql)` for DDL, DML, transactions, ATTACH/DETACH and configuration.
- `con.sql(sql)`/`con.table(name)` for queries and relations.
- `relation.to_arrow_reader(batch_size=...)` + `with` as the read transport.
- `con.extract_statements()` to parse a script, with a layer that keeps the original SQL/position if the API supports it.
- `duckdb_databases()`, `information_schema` for introspection.
- Never use `con.execute(...).to_arrow_reader()` as a «streaming» path in DuckDB 2.0: that path copies rows and warns.

## PyArrow decision
**PyArrow minimum: 18.1.0.** The version is chosen according to the real matrix of QGIS, Python, NumPy and DuckDB; if QGIS bundles PyArrow, that one has priority and only `duckdb` is installed (ADR-0009). The installation method is ADR-0017.

PyArrow **is not the QGIS storage backend**; it is the transport between DuckDB and the PyQGIS converter. The final copy to the `memory` provider is expected. The priority is reducing memory peaks, not advertising zero-copy.

## Packaging
The plugin must register an environment checker that inspects Python, QGIS, Qt, architecture, `duckdb`, `pyarrow` and the `spatial` capability. Do not run a silent `pip install` inside QGIS; the Windows installation flow is decided through a spike with instructions and a reproducible package.

## Criteria for adding libraries
Every new dependency needs: a need not solved by QGIS/DuckDB, support for QGIS 3/4 on Windows, a viable wheel/installation, a compatible licence, reasonable maintenance, a test plan and a risk assessment.



---

<a id="chapter-6"></a>

## CHAPTER 06 — `specs/session-spec.md`

# SPEC GD-SES — DuckDB sessions and databases

**Status:** Alpha baseline · **IDs:** GD-SES-001..005

## 1. General semantics
GeoDuck keeps a **single logical session** with a physical root connection in `:memory:`. Selecting a persistent file on the start screen is equivalent to attaching it with an alias assigned to its visible main database. The file can be `DETACH`ed without closing all of GeoDuck. **Active database** (#168, 2026-11-13): only one per session, DuckDB's default (`USE`); the explorer and the editor show the same one. Any database can be `DETACH`ed, also the start `memory`, **except the active one and the last one**: one always remains. A new in-memory database can be attached with an alias (`ATTACH ':memory:' AS <alias>`; by default `memory`, or `memory_2`… if it exists): in the same «Open database…» dialog, by writing `:memory:` as the path; there is no separate entry (2026-11-28).

The session is owned exclusively by the Session Worker; there is no `con` object shared with the UI at the same time. Temporary objects persist during the session; when it ends they disappear.

## 2. Operation contracts
### `StartSession(mode, path?, access?)`
- `mode=memory`: uses `duckdb.connect(":memory:")`; no extra path needed.
- `mode=file`: creates the `:memory:` root, checks the file/path, asks for `READ_ONLY` or `READ_WRITE` mode, then `ATTACH '...duckdb' AS <alias> (<mode>)`.
- No files are invented by default unless the user asked to create them. There are two explicit actions: **«Open existing»** (the file must exist; otherwise `DB_NOT_FOUND`) and **«Create new»** (the file must not exist; it is never overwritten). No file is created implicitly (decision of 2026-11-01).
- If the initial attach fails, the session can stay in memory and the user gets explicit information about what happened.

### `AttachDatabase(path, alias?, access)`
- Validates a unique alias, a valid path and an explicit mode.
- Uses parameterized statements when possible or correct quoting of identifiers/paths; never naive interpolation of user text.
- Updates the explorer after success, not before.
- Allows `ATTACH` from SQL without interfering: the database register is reconciled with `duckdb_databases()` after the statement.
- The engine decides when the same file can or cannot be attached at the same time or in RW mode because of locks.

### `DetachDatabase(alias)`
- Checks that the database is attached and that it is **not the active one** (default) or **the last one** (#168). It never changes the active one silently in order to close it: another one has to be activated first. The start `memory` is closed like any other.
- Rejects or queues the operation when there are active transfers/queries or an open transaction; the interface greys out «Close database» with the reason.
- An in-memory database with tables asks for confirmation («Close and lose N tables»), and warns if Connected layers read it (they will be left without data).
- Runs a real `DETACH`; checks that it is gone from the catalog; frees its own related readers/results.
- **Does not change or delete QGIS layers delivered before** (Memory and Snapshot).
- **Connected** layers of that database (qgis-bridge-spec §5.5): if any has unsaved changes, the DETACH is rejected with the list of layers; otherwise they become «unavailable» and come back when the database is attached again with the same alias.
- If it fails, it reports the error and does not mark the database as disconnected.
- Even a successful `DETACH` does not guarantee that another process does not keep external locks. Test an RW open from an independent process.

### `ExecuteSQL("ATTACH ..." / "DETACH ...")`
- Runs through the same serialized worker.
- After operations that change the catalog, it queries the real state again before updating the UI.
- Do not turn `DETACH` into deleting a file or a fake close.

### `ListColumns(database, schema, object)` (G6 · GD-CAT-002)
- The explorer asks for it when expanding a table or view, and autocompletion when it needs the columns of an object. All columns of all databases are never listed.
- It runs on the same serialized worker, with `duckdb_columns()` filtered by database, schema and object; metadata only, never rows. It returns, in table order: name, exact type as DuckDB reports it and whether it accepts `NULL`.
- The answer carries the `catalog_epoch` of the request (sql-editor-spec §2). After `ATTACH`/`DETACH`, DDL from SQL or session invalidation (INV-1..INV-5) the stored columns are discarded, and an answer from an earlier epoch is not shown.
- If the object no longer exists, the error is shown on the node and the catalog is refreshed; it does not block the session.

### `CloseSession()`
Only «Close session» or unloading GeoDuck starts it. Hiding or closing the own window or the panel (ui-ux-spec §8) is **not** `CloseSession`: there is no `DETACH`, `ROLLBACK`, cancellation or invalidated layers.

- Ask for cooperative cancellation; close the readers; close the connection and keep no references.
- **Open transaction on close** (decision of 2026-11-01): the user is asked with three options, `COMMIT`, `ROLLBACK` or **Cancel close**. Cancelling does not change the transaction and the session stays open. If `COMMIT` is not valid (for example, an aborted transaction, `TRANSACTION_ABORTED`), the `COMMIT` option is disabled.
- Do not delete user files or QGIS layers.
- **Connected** layers with unsaved changes: the close is cancelled and the user is asked to save or discard them. After closing, all connected layers become «unavailable».

## 3. Read-only and writing
- `READ_ONLY` protects that database according to DuckDB's rules. It is **not** a process sandbox and does not prevent writing to memory or to other allowed files.
- The full SQL is kept. Potentially destructive actions can require UX confirmation, but security will not depend only on parsing heuristics.
- Do not try to raise permissions with a second write channel to an RO database.

## 4. Transactions
- `BEGIN`, `COMMIT`, `ROLLBACK` accepted as real SQL.
- In DuckDB: in the certified versions, a failed statement inside a transaction can leave it aborted until `ROLLBACK`; show a clear recovery, never a silent `COMMIT`.
- A script run without an explicit `BEGIN` is not rolled back as a whole if a later statement fails.
- The QGIS load operation that repeats a query must know whether it relies on temporary objects or open transactions; do not change cursors/contexts arbitrarily.
- After a cancellation or an error, the connection is only reused if it responds and its transaction state is known and usable; if it cannot be determined, or the transaction was aborted and not resolved, the session does not go back to `READY` (ADR-0007). `TRANSACTION_ABORTED` is implemented in G1/G2.

## 5. States and errors
`DISCONNECTED`, `CONNECTING`, `READY`, `BUSY`, `DETACHING`, `CLOSING`, `ERROR_RECOVERABLE`.

Normative transitions:

| From | Can go to |
|---|---|
| `DISCONNECTED` | `CONNECTING` |
| `CONNECTING` | `READY`, `ERROR_RECOVERABLE`, `CLOSING` |
| `READY` | `BUSY`, `DETACHING`, `CLOSING`, `ERROR_RECOVERABLE` (only through invalidation) |
| `BUSY` | `READY`, `CLOSING`, `ERROR_RECOVERABLE` |
| `DETACHING` | `READY`, `ERROR_RECOVERABLE`, `CLOSING` |
| `CLOSING` | `DISCONNECTED` |
| `ERROR_RECOVERABLE` | `CONNECTING`, `READY` (only if the connection responds and its transaction state is usable; never after an invalidation), `CLOSING`, `DISCONNECTED` |

Operation and delivery states are not part of this machine.

Distinguishable operational messages: `DB_NOT_FOUND`, `DB_LOCKED`, `DB_ALIAS_CONFLICT`, `DB_READ_ONLY`, `ACTIVE_RESULT`, `DEFAULT_CATALOG`, `TRANSACTION_ABORTED`, `DETACH_FAILED`, `SESSION_INVALIDATED`. The code is for the logic; when the error comes from DuckDB, the message shown is DuckDB's, as it is and complete (#189).

`SESSION_INVALIDATED`: the connection is no longer usable (it does not respond after an interruption, the owner thread ended or the engine reported a fatal error). The engine reports it once, after rejecting all new work and failing what is pending. The session moves to `ERROR_RECOVERABLE` and can only leave towards a new session (`CONNECTING`), `CLOSING` or `DISCONNECTED`; it never goes back to `READY` with the same connection. No later operation reaches DuckDB. A mandatory G1 requirement.

**Recovering after a crash (G11, 2026-11-29; `caida` mockup).** The interface does not show a technical notice in the
footer: the centre says «GeoDuck stopped because of an error», that the tabs and queries are still there, which
databases will open again and that what was only in memory was lost; below, DuckDB's message as it is (selectable).
Two buttons: «Restart GeoDuck» and «Copy the error». The header says «Stopped by an error» (red dot) and the
explorer, «On restart these open again: …». When it crashes, GeoDuck remembers the open file databases, with their
mode (read or write) and the active one. «Restart GeoDuck» starts a new session and opens them again one after the
other; it ends with `SessionRestored(reopened, failed)`, activates the previous active database again and the footer
says «GeoDuck restarted and these opened again: …»; if one does not open, the footer (as an error) says which and
DuckDB's message. Table tabs reload by themselves. A normal start («Start GeoDuck») forgets what had to be reopened.

## 6. Minimum test cases
- Memory: create/query a temporary table and close the session.
- Existing file in RO: reading OK; writing to the same catalog rejected.
- RW file: writing and persistence; locks recovered on `DETACH`.
- `ATTACH` in SQL is reflected in the UI; `DETACH` in the UI invalidates future reads of that alias.
- A layer already delivered keeps working after `DETACH` and after closing the plugin.
- `USE <alias>` followed by `DETACH <alias>`: rejected (it is the active one) without a hidden change; with another one active, the start `memory` is closed and the reference moves to the active one (#168).
- Open Arrow reader: `DETACH` does not get ahead of releasing the reader.
- Locked external database: a clear error, a consistent catalog, no ghost state.
- Session invalidation (G1): INV-1 a single `SESSION_INVALIDATED` notification; INV-2 pending work and the Arrow read in progress end with an error, never with a result or as a complete read; INV-3 every later operation is rejected without calling DuckDB; INV-4 `ERROR_RECOVERABLE` without going back to `READY`, and «New session» with a new thread and connection; INV-5 a close requested by the user does not emit the notification.



---

<a id="chapter-7"></a>

## CHAPTER 07 — `specs/sql-editor-spec.md`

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



---

<a id="chapter-8"></a>

## CHAPTER 08 — `specs/qgis-bridge-spec.md`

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



---

<a id="chapter-9"></a>

## CHAPTER 09 — `specs/spatial-spec.md`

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



---

<a id="chapter-10"></a>

## CHAPTER 10 — `specs/ui-ux-spec.md`

# SPEC GD-UX — A modern, minimalist and professional interface

**Status:** Alpha baseline · **ID:** GD-UX-001 · The interface of §2 and §8–§10 is replaced in G9 by that of workspace-pro-spec (ADR-0016); the principles of §1 and §5–§7 still apply.

## 1. Philosophy
A single coherent surface inside QGIS: **explore, write, query and deliver**. A native Qt UI, respecting QGIS's light/dark theme, system typography, generous spacing, discreet controls, consistent icons and visible states. No landing pages, dashboards or unnecessary animations.

## 2. Dock layout
```text
┌─ GeoDuck ───────────── [Session: memory | File RO/RW] [Status] ──┐
│ Catalog explorer       │ SQL editor [tab 1] [tab 2]               │
│   ▶ memory             │ [Run] [Current] [Selection] [All]        │
│   ▼ comercial (RO)     │ SELECT ...                               │
│     schemas            │                                          │
│       tables/views     ├──────────────────────────────────────────┤
│   + Attach / Detach    │ Results [#1] [#2] [Runs]                 │
│                        │ Paged preview / error / plan             │
│                        │ [Load active into QGIS] [Load chosen]    │
└────────────────────────┴──────────────────────────────────────────┘
```

The explorer can be collapsed; the editor and results area has adjustable splitters. The dock can be resized, with informative empty states.

## 3. Defined interactions
- **Start:** a discreet «In memory» / «File» card, a file selector, a «Read only / Read and write» toggle, a «Start session» button. The UI unlocks when the session is confirmed.
- **ATTACH:** a `+` icon next to the catalogs; a dialog with path, alias, RO/RW; feedback at the end.
- **DETACH:** a «Detach» context menu with confirmation if GeoDuck's own operations are active. Do not show a false warning that QGIS layers already delivered will be lost. If there are layers connected to that database, warn that they will be unavailable until it is attached again.
- **Table/View:** double click or right-click «Load into QGIS…» with the three modes and the spatial selector if applicable. Every table loaded as Connected is editable; views and queries are read-only (qgis-bridge-spec §5.1).
- **Load mode:** a single small dialog with three options and a help line each: «In-memory copy — compatible, for small results», «Fast copy — fast and with little memory», «Connected — no copy, always up to date». It remembers the last choice. Unavailable options are shown disabled with the reason. No technical terms (`/vsimem`, GeoArrow, provider).
- **SQL:** the main «Run» button works on the current statement if there is no selection, or on the selection according to an explicit preference; unambiguous «All» and «Selection» commands.
- **Results:** tabs per statement with a readable name and ID; switching tabs selects only that result. `Load into QGIS` always labels the target result.
- **Several geometries:** a small selector with a checkbox per column, name/type/CRS; allow one or several (one layer per column). No modal for every query when there is no ambiguity.
- **Spatial options of the load dialog (G4, spatial-spec):** «Use as geometry: WKB/WKT» for `BLOB`/`VARCHAR` columns (never marked by default); «Mixed types: one layer per type» (Memory and Snapshot, on) or «Split by type» (Connected, off); «Reproject to…» (only Memory and Snapshot, off, with a known CRS).
- **Layer loaded by GeoDuck:** a «Diagnose geometries…» context menu; the result offers «Repair in a copy…» (spatial-spec §9).
- **Session:** no action for `spatial`; `LOAD`/`INSTALL` are written by the user in the editor (spatial-spec §10).
- **Progress:** operation name, state, rows processed, time, cancel; no invented percentage when there is no total.
- **Errors:** an understandable title, an expandable detail, a recovery action; keep the SQL so it can be fixed.

## 4. Visual design
- A monochrome design by default with an accent taken from the QGIS theme; semantically accessible states (success/warning/error).
- Controls with consistent heights and spacing; avoid icons without text or a tooltip.
- Non-intrusive contextual autocompletion; SQL errors highlighted without covering code.
- Closable tabs, well-known shortcuts (Ctrl+Enter runs everything or the selection, Ctrl+Shift+Enter runs the current statement — 2026-11-28 —, Esc cancels where it is safe), configurable. **F5 is not used** (in QGIS it refreshes the map); shortcuts only act with the focus inside GeoDuck (decision of 2026-11-02).
- A responsive UI inside the dock; do not use fixed sizes that make a narrow panel unusable.

## 5. Accessibility and internationalization
- Full keyboard, visible focus, accessible labels, contrast, tooltips and screen readers where Qt allows.
- Spanish first; internationalization through translation catalogs with English ready to add. **From G6 (GD-I18N-001, issue #68):** the texts in the code are in English and Spanish comes through the `i18n/geoduck_es.ts` catalog (Qt Linguist format), according to the QGIS language. GeoDuck reads it and translates with a dictionary, without `QTranslator` or `.qm`: the engine thread also translates messages and calling Qt from it is not safe; there is no GeoDuck option of its own and the QGIS language is not changed. Without a translation, the English text is shown, never an empty text. SQL, object names, data and DuckDB messages are not translated. QGIS's terms in each language are kept (SRC/CRS, entidades/features).
- Local number formats in the UI without changing SQL syntax or internal precision.

## 6. Mandatory states
`no session`, `connecting`, `ready`, `running`, `preview available`, `spatial resolution`, `transferring`, `cancelling`, `delivered`, `recoverable failure`.

For «delivered», do not show «layer ready» until the QGIS project has registered complete layers. When a database is detached, the explorer is updated; delivered layers do not appear as «disconnected» because they are independent.

## 7. UX QA
A guided task test with a non-programmer: attach a database, open a table, load points, detach and check that the layer is still visible. An advanced SQL test: create a temporary table, several SELECTs, switch results, load only one. Test the UI on Qt5 and Qt6 with different DPI sizes.

## 8. Workspace UX (G5 · `v0.6.0a1`; ADR-0013; issue #49; decisions of 2026-11-02)
A single workspace (`WorkspaceController` + `WorkspaceContent`: explorer, editor, results, log and status) with **two presentations**: own window (`QMainWindow`, **default**) and docked panel (`QDockWidget`). The diagram of §2 describes the panel; the mockup approved in issue #49 is the visual reference of both.

**Own window.** Session bar (status, «Dock into QGIS»; the DuckDB version only in «About», #149); a resizable side explorer, with «Start session» / «Close session» at the bottom; editor and results with a splitter; a collapsible bottom log with All/OK/Error filters; a status bar (task, last load with mode and source, «Show on map», «Environment diagnostics…», «About…», version). It is a **child of the QGIS main window**: it stays above QGIS, minimizes with it and has no taskbar entry of its own. The **X hides it**; the GeoDuck toolbar button shows it again.

**Docked panel.** Its own title bar («GeoDuck», «Open in a window», an X that hides the panel) and session status; Explorer / SQL / Log tabs (with an error counter); in SQL, editor and results stacked with a splitter; «Load into QGIS ▾» visible; a compact message of the last load with the detail accessible. In a narrow panel labels are compacted; actions are never removed.

**Switching.** It is a presentation operation: the content changes container on the GUI thread keeping its identity and connections; SQL or a load is never repeated, nothing is cancelled and there is no `COMMIT`, `ROLLBACK` or `DETACH`. If the move fails, the source shell keeps working and it is reported.

**Where the existing actions are.**
- Explorer «+»: «Open existing…» and «Create new…»; a button to refresh the catalog.
- Context menu of a database: «Detach» (with the G3 protections).
- Bottom of «Databases»: «Start session» without an active session and «Close session» with one (decision of 2026-11-02). The help «Double click or right-click → Load into QGIS…» is on each table and view of the tree.
- Session bar: «Roll back transaction» only with the transaction aborted.
- There is no «Activate spatial…» action (decision of 2026-11-02): the user writes `INSTALL spatial; LOAD spatial;` in the editor, as in any DuckDB client (spatial-spec §10).
- Visual identity: corporate palette, shape and typography of, applied only to GeoDuck's widgets (ADR-0011).
- GeoDuck layers: «Diagnose geometries…» in the QGIS layer menu (no changes).

**«Load into QGIS ▾».** The menu shows the three modes with their description and the unavailable ones disabled with the reason. Choosing one opens **the G4 dialog with that mode checked** (geometries, CRS, «Reproject to…», mixed types); nothing changes in G3/G4.

**«Show on map».** Brings QGIS to the front and selects the layer in the layers panel. In the own window, GeoDuck minimizes to leave the map visible (decision of 2026-11-02); the GeoDuck toolbar button restores it. In the docked panel nothing is minimized. If the layer has a valid extent (not empty, finite, transformable to the project CRS with its transform context), it zooms to it. If not (table without geometry, without geometries, unknown or non-transformable extent), it does not zoom and says so: «The layer has no valid extent: it was selected without zooming». If the layer is no longer in the project, the action is disabled.

**Preferences** (`QgsSettings`, prefix `geoduck/workspace/`, with a schema version): mode, window geometry (corrected if its screen no longer exists), panel area, explorer width and splitters per mode, active tab, log filter and preview limit. Never rows, saved SQL of other processes or DuckDB state. Corrupt or old settings → safe values.

**Closing.** Hiding or closing the window or the panel is not «Close session» (session-spec §2); unloading GeoDuck follows the existing safe close.


## 9. SQL Professional (G6 · `v0.7.0a1`; decisions of 2026-11-02)

Everything lives in the same G5 `WorkspaceContent` and looks the same in the own window and in the panel; no new windows, panels or connections are created.

- **Columns in the explorer (GD-CAT-002).** Each table and view can be expanded and shows its columns as `name · TYPE`, with an icon of their own for `GEOMETRY` ones (by the type, never by the name). Help: exact type and «Accepts NULL: yes/no». They are read when expanding (session-spec `ListColumns`), with a «Loading…» node meanwhile. The search still filters by tables and views, not by columns. **Double click or dragging a column** into the editor inserts its name (quoted if needed) at the cursor position; double click on a table or view is still «Load into QGIS…» (§3).
- **Autocompletion.** A small list under the cursor, which does not cover the line being typed; the kind of each suggestion (column, table, view, schema or database, function) with its QGIS icon; keywords, without an icon. Order: columns of the statement's objects, tables, views, schemas, databases, functions and keywords. It replaces `QgsCodeEditorSQL`'s word autocompletion, so there are not two lists.
- **Editor tabs.** Above the editor («Query 1», «Query 2»…), with «+» for a new one and a close button on each tab (also with the keyboard); Ctrl+T new, Ctrl+W close, only with the focus in GeoDuck. In GeoDuck's editors, Ctrl+T no longer swaps lines (QScintilla command).
- **History.** «Open in the editor» in the context menu of each log row.
- **«Explain»** (removed in G7: `EXPLAIN` is written in the cell). A button in the «Run» row, with help that explains it does not run the statement; in a narrow row, only its icon (it does not increase GeoDuck's minimum width).
- **Language.** §5.

## 10. Notebook (G7 · `v0.8.0a1`; decisions of 2026-11-03)

Visual reference: the DuckDB UI (screenshots of 2026-11-03), **without embedding it** (roadmap, decision
2026-11-03). Everything in the same G5 `WorkspaceContent`, in window and panel.

- **Left column (window):** «Notebooks» (list, «+» new, rename, close; «⋯» with «Open notebook…» (Ctrl+O), «Save
  notebook» (Ctrl+S), «Save notebook as…» and «Recovery copy if QGIS closes unexpectedly», checked; also in the
  panel, next to the selector; ADR-0014) above «Databases» (the G5–G6 explorer, unchanged). It is a collapsible
  sidebar, like the DuckDB UI's: «◫» to the left of the notebook name, or Ctrl+B, hides and shows it; it is
  remembered (decision of 2026-11-03). It is never narrower than its titles and buttons. In the panel, notebooks go
  in the selector of the SQL tab.
- **Centre:** the notebook's cells, one under the other, with scrolling (DuckDB UI screenshots, 2026-11-03). Each
  cell:
  - **Left margin:** a «⠿» handle to **drag** the cell to another position (its text, database and result move
    with it; nothing runs) and three «˅» to **fold** separately the whole cell, the editor and the result. Above
    each cell, «+» on hover inserts a cell there.
  - **Header:** a ▶ button (runs the cell) with a ▾ menu («Run cell», «Run selection», «Run cell and advance», each
    with its shortcut, like the DuckDB UI) and, on the right, the database selector: a drop-down with the database
    icon, its name and «▾», with a border, so it does not look like a button (2026-11-03).
  - **Editor** (grows with its text, from one line; with line numbers) and, below, the **result** with its own
    background and a line above it: on top «N rows in X ms» (with several statements, «N rows · K statements in
    X ms», like the DuckDB UI) and its buttons; below, the table, with a soft grid and the height its rows need.
    With a single result its tab is not shown (the label already says it); with several statements, one tab each.
    A cell without a table (`CREATE`) shows only the label, without buttons (decision of 2026-11-03: option A). The
    buttons: «Load ▾» (layer icon and short text; the help and accessible name say «Load into QGIS») and «Export ▾»
    (CSV or Parquet, the whole query). No «Copy» button: Ctrl+C copies the selected cells of the table, separated by
    tabs (with the whole table selected, also the column names). The «N rows in X ms ⓘ» label has as its help the
    **summary** of the result (GD-NB-004): «N rows · M columns» and each column with its type, without new queries.
  - **Right margin:** «⛶ Sheet view» (Ctrl+E): the cell takes the whole centre, with the editor above and the result
    below separated by a splitter; ⛶ again (or Escape) goes back to the list of cells. Below, a «⋯» menu, like the
    DuckDB UI: «Move cell up» (Ctrl+↑), «Move cell down» (Ctrl+↓), separator, «Duplicate cell» and «Delete» (with
    confirmation if it has SQL). Folding stays in the left margin.
  - The active cell has the accent border. At the end, «+ Add cell».
  - Keyboard (besides the mouse): Ctrl+↑/↓ moves the active cell up or down.
- **Docked panel:** minimalist, only the essentials (decision of 2026-11-03): in one row, the notebook selector,
  «▶ Run all» and «Cancel»; cells with ▶, database, editor and result; «Export ▾» and «Load into QGIS ▾» at the
  bottom, for the active cell.
- **Cell as a card:** rounded border; the active one with the accent border; the left (⠿ ˅) and right (⛶ ⋯) margins
  stay outside the card; the database as a drop-down (in red if it was detached).
- **No right column** (decision of 2026-11-03): the summary repeated the table; it stays as the ⓘ help.
- **Log** (window): folded by default into one line, «▸ Log · All (N) · OK (N) · Error (N)»; «▸», or choosing a
  filter, opens it; it is remembered. In the panel it goes in its tab, always open.
- **Notebook top bar:** «◫», notebook name, «▶ Run all» (no shortcut) and «Cancel»; no row selector (fixed preview
  of 20, sql-editor-spec §4). No «Statement», «Selection» or «Explain» (decision of 2026-11-03): those live in the
  ▶ of each cell.
- **Shortcuts** (only with the focus in GeoDuck, like the DuckDB UI): Ctrl+Enter runs the active cell;
  Ctrl+Shift+Enter, only its selection; Shift+Enter runs the cell and moves to the next one (creating it if it is
  the last); Alt+↑/↓ changes cell; Ctrl+↑/↓ moves it; Ctrl+E sheet view.
- Performance: a result is created when its cell finishes and its height is bounded (its own scrolling). Measured in
  E3 (QGIS 3.34 · Qt 5 and 4.2 · Qt 6): 100 cells are created in under 1 s (12 ms the next one), run in 4–5 s with
  200 rows each and take ~0.5 MB per result; scrolling and switching notebooks are smooth. That is why all cells
  keep their table (those not visible are not freed).



---

<a id="chapter-11"></a>

## CHAPTER 11 — `specs/qgis-import-spec.md`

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



---

<a id="chapter-12"></a>

## CHAPTER 12 — `specs/workspace-pro-spec.md`

# SPEC GD-WSP — Workspace Pro (new interface)

**Status:** Proposed · G9 · `v0.10.0a1` (decisions of 2026-11-05 and 2026-11-06; ADR-0016) · **IDs:** GD-WSP-001..012

## 1. Goal and principles
A **new from scratch** database administration interface, modern and minimalist (TablePlus-like), that replaces the
G5–G8 one. The current one is not fixed or reused: it is built separately and replaces it when it covers everything
(§12). The engine, the session, the loads and the send to DuckDB (G1–G8) do not change: only what the user sees.

Principles (2026-11-05):
- **Tremendous ease without losing detail.** The common in one or two clicks, with correct defaults. Detail is not
  lost: it is one click away, visible when needed and hidden when not.
- **Less is more.** Every control earns its place; options appear only when they apply.
- **Short messages, in plain language**, without technical jargon in the common case.
- **Nothing that can break without undoing it**; what is irreversible is said beforehand.
- **Keyboard for those who want it** (Ctrl+K, shortcuts) and the mouse for everything.
- **Screenshots before building** each screen, approved before work starts (E0b onwards).
- **The balance between options and clarity, across the whole interface** (2026-11-06). More options complicate;
  removing them fails too. For each screen: the common in one click with the right default; the advanced one step
  back («More options…»), never removed; only what applies in that case is shown; each option says in one line what
  will happen, and before an action the user sees in one sentence what is going to happen. So the user always knows
  what they are doing.

## 2. Technology (GD-WSP-001; ADR-0016)
Qt Widgets from `qgis.PyQt`, in QGIS 3.34+ (Qt 5) and 4.x (Qt 6), with **its own design system** (§10). No web
engine (Qt WebEngine is not in every QGIS installation, ADR-0016) and no QML as the base. Hand-drawn components where
Qt looks dated (grid, tabs, sidebar, chips, notices, palette). The QGIS SQL editor (`QgsCodeEditorSQL`), the map
canvas and dragging from the layers panel are kept. New package `geoduck/ui/pro/` (the `ui` layer of ADR-0010); the
current interface is retired in E6.

## 3. Layout (GD-WSP-002)
- **Own window** (default) and **panel docked** in QGIS, with the same session and the same tabs (ADR-0013 still
  holds). «Dock into QGIS» / «Window» switches without losing anything.
- **DuckDB status** (2026-11-06: without one more bar): in the window, above the sidebar («GeoDuck» and «● Active»,
  with «⋯»: Refresh databases, **Close session**; without the database, which is shown in the explorer). **Each action
  in a single place** (2026-11-28; `orden` mockup): opening and creating databases, only in «+»; Diagnostics and
  About, at the bottom of the explorer and in «?», not in «⋯»; in the panel, in its header. The DuckDB version is not
  shown in the windows: only in «About» and in the diagnostics (2026-11-13, #149). States: «Active», «Busy», «With an
  error» and «Stopped» (no «Ready»: with «GeoDuck» in front it sounded wrong; 2026-11-13). The tab row has «Search ·
  Ctrl K» and «Dock into QGIS».
- **Button on the map** (G10, 2026-11-29; `flotante` mockup, «fixed logo» option): with the own window
  **minimized**, a white circle with the logo and the status dot (green active, amber busy, red with an error) appears
  at the bottom right of the QGIS map. On hover: «GeoDuck · status — click to go back». **One click** brings the window
  back as it was. **It can be dragged** inside the map and its distance to the bottom right corner is remembered
  (`geoduck/pro/map_button/offset`). It does not appear with the window open or hidden, or with GeoDuck docked. It is a
  GeoDuck widget inside the canvas: it changes nothing of QGIS (ADR-0011) and is deleted when the plugin unloads.
- **A single active database** (#168, 2026-11-13; `bases` mockup): DuckDB's default. In the explorer, a turquoise band
  and name with the «active» label; in the editor, «Active database ▾» shows the same one, and changing it there, with
  «Use as active database» (right-click) or with Ctrl+K changes it everywhere. All tabs run in it and new things go
  there («Send to GeoDuck», «Import files»); another database, with the full name in the SQL. A query saved with
  another database does not change it: «Activate «database»» is offered. **Close database**: any one, also the start
  `memory`, except the active one and the last one (greyed out, with the reason); an in-memory one with tables and
  without layers asks for confirmation. **«+» › New in-memory database…**, with an alias («memory» or the next free
  one). With Connected layers, see qgis-bridge-spec §5.5 (#183): a file database closes and its layers become
  unavailable; an in-memory one is saved as a file first; unsaved changes prevent it.
- **Delete table or view** (G10, 2026-11-28; `eliminar-tabla` mockup): right-click in the explorer › «Delete table…» /
  «Delete view…», at the end of the menu, separated and with the bin in red; in a read-only database, greyed out with
  the reason. A dialog with two buttons («Cancel», default, and «Delete table» in red): «Delete «t» from the database
  «b»?», rows (only of a table) and columns, «This cannot be undone». If QGIS Connected layers are loaded from that
  table or view, an amber notice says which will become «unavailable» (they come back if the table is created again).
  With unsaved changes in one of them, it is not deleted («save or discard them in QGIS first»). Underneath, `DROP
  TABLE` / `DROP VIEW` and the new catalog in a single operation; the open tab of that table closes and the footer
  says ««t» was deleted». If DuckDB cannot, its message as it is.
- **Start and close** (2026-11-06; name from #142): **«Start GeoDuck»** (a big button in the centre when it has not
  started) and **«Close session»** («⋯» menu). Before starting, **everything is greyed out** except «Start GeoDuck»,
  «Open database…», «Create database…», «Diagnostics» and «About».
- **Sidebar** (collapsible, Ctrl+B): search; **★ Favourites**; **Databases** (tree: databases, schemas, tables,
  views, temporary ones, with their access); «+» (open or create a database, import QGIS layers); at the bottom,
  «Diagnostics», «About» and the version.
- **Columns in the explorer** (#147, item 23; `explorador-columnas` mockup): each table and view expands and shows its
  columns, read when expanding from `duckdb_columns()` (the key, from `duckdb_constraints()`), without reading data
  and with «Loading…» meanwhile. A small grey icon by type (text, number, date, yes/no, other), a **key** for the
  primary key and the **geometry in turquoise**; the type on the right, grey and short. **Double click** writes the
  name at the query's cursor (or a new one's); **dragging** writes it where it is dropped; with several chosen, «zona,
  kwh»; quoted if needed (`"Nombre Cliente"`). Nothing is ever run. The search («Search tables and columns…») also
  finds columns (it opens the table and shows only the matching ones). After an `ALTER` or `CREATE OR REPLACE`, the
  columns of open tables are read again by themselves.
- **Tab area:** table and query tabs (§4, §5), with «+» (new query), close (×, Ctrl+W), reorder and remembering the
  open ones.
- **Footer:** the last notice (e.g. «Layer «consumidores» added to QGIS from GeoDuck · Connected · Show on map»). Only
  application notices (session, databases, loads, sends): information clears by itself after 6 s and an error stays
  until the next notice or until closed with ✕. What belongs to a query goes to its tab (result bar or «Messages»),
  never to the footer (#177, 2026-11-13).
- **Docked panel** (2026-11-07, after the Windows test; before, it did not go below 690 px; #147, item 28): **compact
  mode, minimum 320 px** with any tab (table, view, structure, query with a result or with an error card, history)
  and without anything overlapping; a test checks it with each one. The same options as the window, with an icon and
  tooltip where the text does not fit: ▶ without «Run», ■, the database without «Runs in», «Export» and «Load into
  QGIS» as icons, «View SQL» and the filter as icons, «Structure» as an ⓘ icon at the top; the row detail, closed. The
  **explorer** (#147, item 20; `explorador-lago` mockup) has «Explorer» and a 📌 at the top: **floating** (default) it
  opens **over** the content with the sidebar button (Ctrl+B), without repeating the session (it is in the panel
  header), and closes when something is chosen, with Esc or with a click outside; **pinned** it stays at the side
  (240 px; the editor gets narrower) and does not close by itself. It is remembered between sessions; in the window
  it is always at the side. **While layers or files are dragged it never closes**; dragging over ☰, the button lights
  up («Hold to open the explorer») and after ½ s the explorer opens, with the dotted guide «Drop on a database to take
  it to GeoDuck» (also when passing over the tree with something dragged). A window uses the same compact mode below
  640 px **or when the page does not fit with its texts**; it remembers how much it needed and goes back to the normal
  mode when it fits again (it never gets stuck: the window's minimum width is not set by the page).
- **Right-click on one or several tables** (Ctrl/Shift + click, as in Windows Explorer or QGIS) › «Load into QGIS ▸» /
  «Load N tables into QGIS ▸»: the same menu as when dropping them on the map (§9); with only one, also «More
  options…».
- **Spatial index (#154; `154` mockup, approved on 2026-11-14).** Nothing automatic. Right-click on a table with a
  geometry column and the spatial extension loaded › **«Create spatial index…»** (with two or more geometry columns, a
  «Spatial index ▸» submenu with each one). Before creating it, a two-button notice («Cancel» and «Create index») says
  what will happen: the map of its Connected layers draws faster when zooming in, and the index takes space in the
  database; if the table has no integer key, it says that its Connected layers will not use it (qgis-bridge-spec §5.2)
  and that editor queries will. While it is created, the footer says «Creating spatial index on «table»…» with
  «Cancel»; at the end, «Spatial index created on «table» (3.6 s)». A table with an index has the «index» mark in the
  explorer and the menu offers **«Remove spatial index»**, without asking (it can be created again). In a read-only
  database the option is greyed out with the reason. Errors, with DuckDB's text as it is. SQL: `CREATE INDEX
  "<table>_<column>_rtree" ON … USING RTREE (column)` / `DROP INDEX`; the catalog reads the indexes from
  `duckdb_indexes()`. Measured: with 10 million points, a close view goes from 233 ms to
  26 ms; with 1 million or with large views it does not change.

- **User guide (#150; `150` mockup, approved on 2026-11-15).** The guide (MkDocs Material, Spanish and English,
  `docs/guide/`) goes **inside the plugin** (`geoduck/guide/<language>/`, built by `tools/build_guide.py`) and opens
  in the browser, also without internet (search included); the language is QGIS's (Spanish or, for any other,
  English). Access: the **«?»** in the bar, next to the magnifier (User guide · F1, Start here, Keyboard shortcuts,
  What's new, Report a problem…, Environment diagnostics, About GeoDuck); **F1** opens the page of what is visible
  (the editor, a table or, without tabs, «Start here»); **«First time? Start here · 5 min»** when there are no tabs;
  **«More information»** on the error cards the guide explains; and **Database › GeoDuck › User guide**. «Report a
  problem…» copies the diagnostics (versions, never data) and opens the page that explains what to send. If an
  installation does not bring the guide, the footer says so. The CI checks that both guides have the same pages,
  anchors and images, and builds it with `--strict` (links and anchors). Screenshots are generated by
  `tools/guide_shots.py`. Publishing on the web, GIFs and the PDF shortcut sheet, in #200 (G11).

- **The brand** (2026-11-07): the **GeoDuck logo shows the session state** in the
  sidebar and the panel header: a dot in its corner (green ready, amber working, red with an error); without a
  session, the logo in grey and without a dot. A click on the logo opens the session menu, **only with what applies**:
  without a session «Start GeoDuck»; with a session «Close session» (never a greyed-out «Start»; one session at a
  time); also «Open database…», «Create database…», «Environment diagnostics» and «About GeoDuck». The GeoDuck button
  in the QGIS toolbar has the same dot. Without a session, the start screen shows the big logo in grey. Dialogs use
  the brand colours (main button and links in turquoise, warnings with an amber `#F2A33A` stripe; §10); «About» also
  has a turquoise band at the top and «Geo**Duck**». In the timeline (§9), the total is the lake with the duck at its
  tip. **«A duck to the lake»:** when dragging tables from the sidebar the duck is shown with how many it carries
  (amber bubble); the database where QGIS layers will be dropped is painted light turquoise with the duck (the image
  of the layers dragged from QGIS is drawn by QGIS). **The lake, more noticeable** (#147, item 21): on hover, the
  database row in soft turquoise with a border, «Drop here · main» and the duck with ripples expanding in a loop
  (1.2 s); on drop, a ring leaves the duck and crosses the row (0.4 s) and the duck gives a little jump; then the new
  table appears highlighted in turquoise with «new» and fades in 2 s, with the tree open down to it. With «fewer
  animations» in the system, the same states without movement.

## 4. Table tab (GD-WSP-003)
It opens with a **double click** on a table or view (sidebar, ★ or Ctrl+K). Read only in G9.
- **Data:** a fast paged grid (rows are asked from DuckDB on demand; never the whole table), with row numbers. It is
  **the same grid as a query result** (§5; #144, `resultado` and `filtros` mockups):
  - **Header: type icon and name** (`tipo-columna` mockup, 2026-11-13): before the name, a grey 16 px icon of the
    type family («123» integers, «1,2» decimals, «Aa» text, calendar date, clock date and time, «✓» boolean, «{}»
    lists, structs and JSON, «01» binary, «?» others). Geometries have the QGIS icons (points, lines, polygons; mixed
    if the rows of the page are mixed or there are none). The full type goes in the header help, in the row detail and
    in «Structure»: the column is as wide as its name and its data need.
  - **Sort:** the ⇅ icon that appears when hovering over the header (ascending, descending, no sort); the sorted
    column has its turquoise arrow. DuckDB runs it.
  - **Selection like a spreadsheet:** click on a cell (turquoise border), on a column name (the whole column) or on
    a row number (the whole row); Shift/Ctrl for several and Ctrl+A for all; **Ctrl+Space** chooses the whole columns
    of what is chosen and **Shift+Space** its rows (2026-11-28). Selecting whole columns is **logical**: it covers all
    filtered rows, not only the page, and does not bring the data to the screen.
  - **Ctrl+C** copies what is chosen separated by tabs, without headers; **Ctrl+Shift+C** and «Copy with headers» on
    the right-click, with them. With whole columns of a result longer than what is visible, DuckDB reads it. With
    nothing chosen, the whole result.
  - **«Export ▾» brings together copying and saving** (2026-11-28; `exportar` mockup): first «Copy to clipboard» —
    **TSV** (Excel, Google Sheets) or **CSV** with commas —, which copies **the whole result** with its filters and
    sort and **with headers**; then «Save to file». No separate copy button. When copying, the button turns into
    **✓** for about 2 s with «N rows copied». **No row cap** (2026-11-28): DuckDB writes the text (`COPY … TO` a
    temporary file, in the background), not Python; measured with 963 625 rows × 45 columns: 384 MB of text in about
    4 s.
  - **Summary of the chosen column** (in the footer): sum, average, minimum, maximum and nulls (in a non-numeric
    column, minimum, maximum and nulls), computed by DuckDB over all filtered rows.
  - **Filters** (joined with AND; DuckDB runs them page by page; DuckDB validates them before applying them: an
    error stays in red with its reason and the table **keeps the last valid filter**):
    - **A row of boxes under the headers**, **always visible** together with the `WHERE` bar (2026-11-29: without
      the funnel that showed or hid them, which was confused with «Clear filters»). It accepts text (contains),
      comparisons (`>50`, `10..50`, `=South`), `IS NULL` / `IS NOT NULL` (SQL as it is, never translated), regular expressions (`/…/`,
      `/…/i`, with `regexp_matches`) and SQL starting with an operator (`> 50 AND < 100`, `IN (1, 5)`, `LIKE 'a%'`,
      `BETWEEN`, `IS NULL`, `NOT IN`): each part joined with AND or OR starts with its operator and gets the column in
      front.
    - **One place per filter and removing without ambiguity** (2026-11-28; `filtros-ideal` mockup): each filter lives
      in a single place — a column's in its box, free SQL in `WHERE`, text in the search —; **no chips**. A column
      that filters paints its name in turquoise with ⏷ (also with the row of boxes hidden). **Remove one:** the **✕**
      inside its box, `WHERE` or the search (also Esc). **Remove several:** a single button next to the counter,
      **«Clear filters (N) ▾»** with the crossed-out funnel (in compact mode, only the funnel and the number), whose
      menu lists the active groups — «Column filters», «WHERE condition», «Search» — and «All filters». **Without
      rows**, the headers and their boxes stay and the body says «No row meets these filters. Fix or remove one above
      (✕), or use «Clear filters»». Sorting (⇅) is not a filter. Row numbers have their own background. Counter
      «1 234 of 1 000 000 rows».
    - **Right-click on one or several cells:** a **«Filter ▸»** submenu (2026-11-28; `copiar` mockup): equal to or
      different from those values; contains or does not contain (text only, case-insensitive; `ILIKE`, «does not
      contain» keeps the empty ones); greater, less, greater or equal, less or equal and «Between…» (only numbers and
      dates; «Between…» leaves the box with `BETWEEN v AND ` and the focus to write the other end); only empty or
      without empty. Those that do not fit the column, greyed out. Below, «Copy» and «Copy with headers». The same
      column is combined with «or» (`IN`), different columns with «and»; excluding is `IS DISTINCT FROM` / `NOT IN`
      (empty rows are not lost) and, with several columns, `NOT (… and …)`, which is written in the `WHERE` bar (where
      it is seen and deleted). The menu shows the exact condition before applying it; what concerns one column is
      written in its box.
    - **`WHERE` bar:** a free SQL condition (columns, functions, also spatial ones), with autocompletion
      (Ctrl+Space). A single condition: no `;`, no comments and with balanced parentheses and quotes (so it never
      changes the page, the sort or the total). **Collapsible, like Power BI's formula bar** (2026-11-28; `where` v3
      mockup): folded, one line; with ⌄, the whole text wrapped in lines, up to 5 and then with its own scrolling; ⌃
      folds it again, and **a click outside folds it by itself** (2026-11-29; the autocompletion list does not count
      as outside). Enter applies; Shift+Enter, a new line (if folded, it unfolds).
    - **«View SQL»** (`</>`, only in the tab of a table or view; `ver-sql` mockup, 2026-11-29) shows the full query
      (with filters and sort) and opens it in a query tab; it is at the top right, next to «Export» and «Load into
      QGIS», which use that same query. In a query it is not there: its SQL is already in the editor.
  - **Search** in the table (text in the text columns).
  - **Continuous scrolling** (#170, `scroll` mockup approved on 2026-11-13; performance-spec §9): no ‹ ›. The wheel,
    the keys (↑ ↓, PgUp/PgDn, Ctrl+Home/End) and a scrollbar of its own take you to any row (also with a billion: each
    step of the bar is several rows); while dragging it, «row 482 301». The grid has only the visible rows; missing
    blocks of 100 are asked for when it stops (by `rowid` if they are consecutive, otherwise with `OFFSET`) and look
    like light grey bars until they arrive; in memory, never more than a few thousand rows. The footer says what is
    visible, «Rows 482 301–482 308 of 1 000 000», on one line; with the total estimated from the metadata, «of ≈
    1 000 000» until it is counted.
  - **Row detail** (right panel): follows the chosen cell (click or ↑ ↓); each field with its type and its full value;
    the geometry summarized (type, CRS, number of vertices); copy value. No ✕: it is shown or hidden with its ◫ icon
    (turquoise = open). **It starts folded** (2026-11-28): it opens with ◫.
- **Structure:** columns (name, type, nulls, key), rows, approximate size and the `CREATE` statement.
- **Action buttons with an icon only** (2026-11-13), in the window and in the panel: «Export», «Load into QGIS»,
  «View SQL», «Search» (Ctrl+K), «Dock into QGIS» and «Copy error» of the error card, like the «Result» bar; the help
  and the accessible name say what they do.
- **Actions:** **at the top, to the right of the filter bar, in tables and in query results, in the same order**
  (2026-11-28): «Export ▾», «Load into QGIS ▾» and the row detail ◫ (in a table, «View SQL» `</>` goes before
  «Export»); the table footer keeps «Data | Structure» and the rows. Copying a value from the detail shows ✓. «Load
  into QGIS ▾» (§7), «Show on map» after loading, «Export ▾» (copy to clipboard and save to file), Ctrl+C on the
  selection.

## 5. Query tab (GD-WSP-004)
- The QGIS SQL editor with highlighting, line numbers and the G6 autocompletion (databases, tables, columns,
  functions).
- **Modern editor** (#146, items 17, 29 and 30). Everything in GeoDuck's editor, without touching the QGIS options
  (ADR-0011); none of this runs SQL (the parameter help only reads `duckdb_functions()`):
  - **Pairs and indentation:** `() [] {} '' ""` close by themselves (not before a word or inside a text or a
    comment); typing the closing one skips it; Backspace in an empty pair deletes both; with a selection, it wraps it.
    4-space indentation (never tabs): Enter keeps it and increases it after `(`, `CASE` and `WITH … AS (`; Enter
    between `(` and `)` leaves an indented line and moves the closing one down; `)` and `END` at the start of a line
    go down one level. Tab and Shift+Tab indent the selection; Backspace in the indentation removes 4 spaces.
  - **Scrolling:** the width of the horizontal bar is that of the longest line (measured after typing); Alt+Z wraps
    long lines to the window (remembered); Shift+wheel scrolls sideways.
  - **Find and replace** (Ctrl+F / Ctrl+H): a compact bar above the editor with the counter («3 of 12»), Enter/F3 and
    Shift+Enter/Shift+F3, case, whole word, regular expression and «in selection» (turned on by itself if the
    selection has several lines); all matches are marked; «Replace all» is a single undo step. Ctrl+G: «Go to line»,
    in the same bar.
  - **Editing:** Ctrl+/ comments or uncomments lines; Alt+↑/↓ moves lines; Shift+Alt+↓/↑ duplicates them;
    Ctrl+Shift+K deletes them; Ctrl+D selects the word and, again, its next occurrence (one more cursor); Alt+click
    adds a cursor; Shift+Alt+drag, rectangular selection; Ctrl+Shift+U, upper ↔ lower case; Shift+Alt+F formats the
    selection or everything (clauses on their own line, `SELECT` columns and `AND`/`OR` indented, keywords in upper
    case; it never changes texts, quoted names or comments; one undo step).
  - **Help while typing:** the usual autocompletion; when opening `(` after a function (or Ctrl+Shift+Space), its
    signatures from `duckdb_functions()`; on hover, what the name is (table or view with its location and columns,
    column with its type, function with its signatures); Ctrl+click on a table or view shows it in the explorer;
    named snippets + Tab (`sel`, `selw`, `cnt`, `cte`, `case`, `join`, `gb`, `ob`, `ins`, `ct`, `str`); keywords in
    upper case while typing, optional (off by default).
  - **View:** zoom (Ctrl++ / Ctrl+- / Ctrl+0), folding, the current line with a soft background, indentation guides,
    the matching bracket highlighted and the occurrences of the selected word marked.
  - **On save** (Ctrl+S or «Save as…», not the autosave, which runs while typing): no spaces at the end of lines and
    with a final line break.
  - Shortcuts are shown in the **editor's right-click** (with «Wrap long lines» and «Upper-case keywords while
    typing») and in the help of the search bar.
- **Files dropped on the editor** (#146, item 14): `FROM 'path';` per file (or `FROM ST_Read('path');` for GDAL ones,
  with `LOAD spatial;` visible in front if needed) on the line where they are dropped, not run, ready to add
  parameters (e.g. `FROM read_csv('path', delim = ';')`). «Write query» (qgis-import-spec §5.4) writes the same; never
  a `CREATE TABLE` (2026-11-13).
- **One idea per area** (#143; 2026-11-12, `consulta-maqueta` and `consulta-turquesa` mockups):
  - **The tab is the file.** Right-click on the tab: Save (Ctrl+S), Save as…, Open SQL file… (Ctrl+O) and Close
    (Ctrl+W). The ✕ on the tab and, with unsaved changes, the **amber ●** instead of its icon. **Double click on the
    name renames it** (Enter saves, Esc or leaving the field cancels): with a file, the `.sql` is renamed in the same
    folder; without a file, only the name changes (proposed when saving); if a file or a tab with that name already
    exists, it warns and changes nothing (it never overwrites). At the end of the tabs, a **«⋮»** (2026-11-28; `orden`
    mockup) with **«Open SQL file…»** (Ctrl+O; formerly «Open query…») and **«Close all tabs»**, which asks first
    about those with unsaved changes.
  - **The query bar only runs:** the ▶ (icon only; the help says what runs and the shortcuts) and **«Runs in
    [database ▾]»**. A ▶ in the margin, next to the first line of the marked statement, runs it with one click.
  - **The «Result» bar is about the rows:** only icons with their help: copy (the page, with the column names,
    separated by tabs), export the whole result ▾, load into QGIS ▾ and the detail.
  - **Query in progress:** after 300 ms (no flicker on fast ones), the «Result» bar shows **«the lake»** —a 3 px water
    line with the duck swimming from side to side—, «Running… N s» and **■ Cancel · Esc**; while it runs there is no
    copy, export or load. Esc cancels only while it runs (the rest of the time, Esc belongs to the editor). With
    «fewer animations» in the system, the duck stays still.
- **A single «▶ Run»** (Ctrl+Enter; 2026-11-06 and 2026-11-28): runs **everything** or, with a selection, **only the
  selection** («Run all (N statements)», «Run selection»). **Ctrl+Shift+Enter** runs **the marked statement**: an
  accent bar to the left of the text marks it and exactly that one runs (computed in GeoDuck, the same with DuckDB 1.5
  and 2.0; on a blank line between two, the previous one); also the ▶ in the margin and «Run statement · line 5» in the
  **editor's right-click** (at the top, above the usual menu); the button tooltip explains both shortcuts. No «All»
  button. The selection is shown with a turquoise clearly different from the background, in light and dark.
- **Running never fails silently** (#139): Ctrl+Enter and Ctrl+Shift+Enter are taken by the editor before any
  shortcut with the same key (from QGIS or another plugin) and they close the autocompletion list if it is open; if it
  cannot run (another query in progress —«Cancel» stops it—, another task, the session starting, the failed
  transaction or DuckDB not started) a notice says so. After «Load into QGIS» or «Export», the keyboard goes back to
  the editor. Shortcuts are written «Ctrl+Enter» and «Ctrl+Shift+Enter» also in Spanish.
- **Result** below (one tab per statement with a table; no tabs if there is one); **Messages** with the log: ✓ per
  statement and, in errors, «**Line N · near «word»** · message» and «Go» (no «column»; the word is named by DuckDB or
  is the one starting at its position). **On any error**, also a syntax one that let nothing run, «Messages» opens by
  itself (#139). The editor marks the run: ✓, ✕ or – (did not run) in a margin next to the text, the error line with a
  reddish background and the word with a wavy underline (on hover, the message); the bar says «✕ Error on line N, near
  «word»» and takes you to the error. What did not run is not repeated in a sentence: the mark and the summary say it
  («1 OK · 1 with an error · 1 not run»). When editing, the marks go away.
- **DuckDB errors as they are** (#189; `189-A` mockup): DuckDB's text is never lost or replaced by one that says
  something else. An error GeoDuck **does not recognize** shows DuckDB's whole message as the title (without the
  `LINE n` mark, which gives «where»), without folding. Outside the editor (open, close, export, send, start), GeoDuck
  says which action failed («The database was not opened.») followed by DuckDB's whole text. Only GeoDuck's own rules
  (which DuckDB does not know) carry GeoDuck text.
- **First-class errors** (#145, item 13; `errores-tipos` mockup). Each error is a **card** in «Messages», always in
  the same order: **what happened** (translated title) → **where** (line and word, or the file, or «the whole
  statement») → **why and the suggestion** → **button to fix it** (the first, the main one), «Go» and «Copy error» →
  DuckDB's **original message**, collapsible. Everything comes from DuckDB's native handling: the card is chosen by
  its error class (Parser, Binder, Catalog, Conversion, IO, Out of Memory, Constraint…); the place, from its `LINE n
  ^^^^` mark; the suggestions and buttons, only from what DuckDB proposes:
  - «Candidate bindings» / «Did you mean» → «Change to «x»»;
  - «exists in the spatial extension» → «Load «spatial»» (normally already loaded, #193; spatial-spec §10), which does
    not run the query again; another extension → «Write LOAD x» in the editor;
  - a value that does not convert → «Use TRY_CAST» (`CAST(` → `TRY_CAST(`, `x::T` → `TRY_CAST(x AS T)`);
  - a file that does not exist → «Choose file…» (changes the path) and «Open folder»;
  - out of memory → how much was used and «Raise memory_limit…» (writes `SET memory_limit` before the statement).
  Fixes **only change the editor text** (undone with Ctrl+Z) and never run anything; if the text changed since it
  ran, they say so and touch nothing. «More information» opens the section of the guide's «Common errors» that
  explains that error class (#150); for errors GeoDuck does not recognize, it does not appear.
- **Notice while typing** (#145): half a second after typing stops, DuckDB's parser (`json_serialize_sql`) checks
  **only the syntax** —it runs nothing and reads no data— and an error is underlined with its ✕ and its message on
  hover («DuckDB parser · not run yet»). Only with the session ready and nothing in progress; texts of more than
  200 000 characters are checked when run.
- **Collapsible result** (#144, item 10), like the sidebar: ⌄ to the left of «Result», Ctrl+J or a double click on its
  bar. Folded, only the bar stays (rows, time and icons at hand) and the editor uses the whole height; when opened, it
  goes back to the height it had. Dragging the splitter to the bottom folds it; running opens it by itself. Each tab
  remembers whether it is folded, and the height is remembered between sessions.
- **The result is the grid of the table tab** (§4, #144): selection, Ctrl+C, ⇅, column summary, detail and filters,
  which DuckDB applies over the query (`SELECT … FROM (query)`); the funnel of the «Result» bar shows the boxes and
  the `WHERE` bar; the counter row and «Clear filters (N) ▾» only appear with filters (no «View SQL»: the SQL is
  already in the editor). A write with rows (`… RETURNING`) is not repeated: no filters or sort.
- **The result is handled like the table tab** (2026-11-06, after the Windows test): the same footer at the bottom
  with «Rows 1–8 of 1 000 000 · 0.4 s» and the same continuous scrolling (#170; export and load, in the «Result»
  bar); and the same **row detail** on the right, collapsible. The first page arrives with the run; the others and the
  total repeat the read (`LIMIT`/`OFFSET`, `count(*)`) on the worker, without blocking. Without `ORDER BY`, the order
  between pages is not guaranteed. A write with rows (`… RETURNING`) is never repeated: it shows its first page,
  «Rows 1–8 of more than 100»: it can be scrolled, but brings no more. **Expensive query** (#170, E2b;
  performance-spec §8): if the run took more than 300 ms, the result is saved **once** in `temp.geoduck_result_<n>`,
  in the background, with «⟳ Preparing… 64 % · Cancel» in the footer (the percentage, with DuckDB 2.0; with 1.5, only
  «Preparing…»). From there it is read by position: scrolling, counting, sorting, filtering, exporting and «Copy» do
  not repeat the query («Connected» uses the original query, so the layer does not depend on a result that gets
  deleted). It is deleted when running again, closing the tab or the session. On cancel or failure, the query keeps
  being repeated with a window, and the tab says so.
- **Open and save** `.sql` (Ctrl+O, Ctrl+S) with autosave and a recovery copy on by default (ADR-0014, now per
  query; 2026-11-05). A G7 notebook opens as **one query** (its cells, in order; each cell's database, as a comment).

## 6. Ctrl+K (GD-WSP-005)
A single palette to go anywhere and do anything without the mouse: tables and views of all databases, open and
recent queries, and actions (new query, attach or create a database, send QGIS layers, load the current table,
diagnostics, dock). Tolerant search (letters in order, without accents or case), with the database and the kind of
each result. Enter opens; Esc closes.

## 7. Load into QGIS (GD-WSP-006; decision of 2026-11-05)
Two options, in plain language:
- **«Copy»:** «Copies the data to QGIS memory; it no longer depends on the database» (2026-11-07: without «fast»,
  which suggested speed; what defines it is that it is an in-memory copy). Inside, the Fast copy (GeoPackage in
  `/vsimem`, ADR-0012); the In-memory copy only as an **automatic fallback** if GDAL does not allow the fast one. The
  user never chooses between the two.
- **When saving the project** with some «Copy» (decision of 2026-11-05, after spike E0b: no copy survives reopening
  the project), GeoDuck warns and offers in one click **«Save the copies next to the project»**: a GeoPackage next to
  the `.qgz`, and each layer then reads that file and survives. With «No, thanks», when reopening, the layer is shown
  «unavailable» with its reason, never broken without an explanation.
- **«Connected»:** «Reads directly from the database, without copying; what you edit is saved in the database»
  (ADR-0012).
Reprojecting, splitting by type and CRS stay the same (spatial-spec), hidden until they apply.
- **The layer name at the top of the menu** (#148, item 15; `cargar-qgis` mockup): with a table or a result, «Layer
  name in QGIS», already filled with the tab's (or the table's); it can be edited and **Enter = Copy**, or the mode is
  chosen. With several geometries, the name is the prefix («Consumo por zona · geom»). With several tables, «Names:
  those of the tables · **Change names…**», which opens the single dialog (§9).
- **«More options…»** (#148, item 25): «Load into QGIS with options», with the **layer name**, Copy or Connected and
  «Which geometries · N columns» in a **fixed-height list (≈ 6 rows) with scrolling**; with more than 8 columns,
  «Search column…» and «All · None», and «1 of 10 chosen · scroll to see all». The dialog is never taller than the
  screen: name, options and buttons always visible.

## 8. Favourites (GD-WSP-007)
- **No «Recent» in the sidebar** (2026-11-06, after the Windows test): it got in the way and showed tables that could
  no longer be opened. What was opened recently only orders Ctrl+K, which never shows what no longer exists.
- **★ Favourites:** the user marks tables and queries; they appear at the top.
- They are remembered between QGIS restarts (2026-11-05). Only **names** are saved (database, schema, object; `.sql`
  path) in `QgsSettings`, never data. If an object no longer exists, it is shown dimmed with its reason.
- **Recent databases (G11, GD-CFG-001; `recientes` mockup, approved 2026-11-29):** GeoDuck remembers the last 5 file
  databases opened (only alias, path and mode; never data or SQL). They are offered on the start page («RECENT», under
  «Start GeoDuck»: one click starts GeoDuck with that database in its mode) and in «+ › Open recent ▸», which ends with
  «Clear the list». Only those that still exist on disk are shown.
- Opening a favourite or a table tab of a recent database that is not open opens it by itself, in its mode (and starts
  GeoDuck if needed).
- **Unsaved queries (G11):** on a clean close, queries without a file and with text are kept in the recovery copy;
  when GeoDuck opens again they reappear with ● and the notice «1 unsaved query was recovered.» (or «N … were
  recovered»). AT-CFG-001.

## 9. QGIS layers → GeoDuck (GD-WSP-008; qgis-import-spec)
**A single dialog for both directions** (#148, items 15, 16, 19 and 25; `dialogo-unico`, `progreso-traza`,
`cargar-qgis` and `flujo-completo` mockups; it replaces the three-step window of F-131). Both directions follow the
same steps: **choose → target and names → progress → done**. Ctrl+K and «+» → «Add QGIS layers to GeoDuck…»; in
QGIS, right-click on layers → GeoDuck › «Send to GeoDuck…» (#142); «Import files…» uses the same dialog («N files →
GeoDuck»). «Reproject to…» is still global.

| How it starts | Rows | Target |
|---|---|---|
| Dragging layers to GeoDuck | The dragged ones, checked | The database where they were dropped (or the current one) |
| Right-click › «Send to GeoDuck…» | Those selected in QGIS, checked | The current database |
| «Add QGIS layers to GeoDuck…» | All in the project; those selected in QGIS checked | The current database |

1. **At the top, from where to where:** «Send to GeoDuck» and «3 QGIS layers → GeoDuck» (or «3 GeoDuck tables →
   QGIS»). **«Target»** is the only thing that changes: towards GeoDuck, **database and schema** (always changeable;
   only writable databases, and «Temporary table (this session only)»); towards QGIS, **Copy or Connected**.
2. **Names:** each row has **a single name, the target's**, already filled; below, in grey, «from: predios · GPKG ·
   10 000». **Double click on the name (or F2)** changes it; Enter moves to the next; Esc leaves it as it was. **The
   source is never renamed.** If the name already exists in DuckDB: «Already exists in memory.main · **Use
   «lecturas_2»** (default) · Replace · Append rows» (and why not, if it cannot). Towards QGIS it only informs:
   «There is already a layer with this name in the project (it can be loaded anyway)». Those that cannot (raster…),
   in grey with their reason; without vector layers, the dialog says so. «Selected only», «More options» and the CRS,
   below, only when they apply. «Send N layers» / «Load N layers».
3. **Progress: the vertical timeline** (it replaces the horizontal traceability; the same design for importing
   layers, importing files, exporting and loading into QGIS). At the top the **total** (title, «memory · main · 2 of
   3», the time and **the lake**: the duck swims to the tip as it progresses, #143) and **a collapsible row per
   layer** («✓ 10 000 rows · 0.1 s», «Copying… 182 000 of 300 000», «Waiting»): the one in progress opens by itself
   and finished ones fold (unless the user opens them). Inside, the **steps**: **Source** (format, path, layer and
   filter) → **Read** (⚡ direct with DuckDB, «QGIS is skipped», or «Read with QGIS» and why) → **Copy to DuckDB**
   (rows, bar and «≈ 1 s left») → **Target** (memory.main.redes · rows · CRS), each with its time. Circles with an
   icon: green ✓ = done, spinning turquoise = now, dotted grey = waiting or skipped; **a step that fails turns red with
   the error card** (#145). «Cancel · Esc» while it runs (and «Keep in the background»); at the end, «Done: 3 layers in
   GeoDuck» with the pill «⚡ 1 directly by DuckDB · 2 by QGIS», **«Undo», «Open» and «Close»**. Export: Query →
   DuckDB writes the file → File, with «Open folder», «Load into QGIS» and «Close». Towards QGIS: Source → Copy to
   QGIS (or Connected layer) → Layer in QGIS, with «Show on map» and «Close».
4. **Shortcuts that skip step 2** with what is proposed: **drag and drop** onto a database (QGIS → GeoDuck, with the
   lake) and **Copy or Connected directly from the menu** (GeoDuck → QGIS: one click, with the «Show on map» notice).
   If that click is still loading after **2 s**, the timeline (step 3) opens with what has been done, without a
   separate notice; if it finishes earlier, the notice is enough (2026-11-13: the middle option).

- **Each layer is saved separately** (one transaction per layer; it replaces G8's «all or nothing», 2026-11-06):
  those that finished stay even if others are cancelled or fail; «Undo» deletes the new tables. Layers go one after
  the other (DuckDB writes one thing at a time).
- **In the background:** the footer shows «⟳ Adding 2 of 4 to GeoDuck · redes_bt 62 %»; a click (or Ctrl+K › «Show
  progress: QGIS layers → GeoDuck») goes back to the timeline. If more are added meanwhile, the progress in course is
  shown: «Finish or cancel these layers to add more». When it finishes with the window closed, a notice «N QGIS layers
  added to GeoDuck · prueba · Open · Undo · ×».
- **Where it is dropped, clearly:** the database under the cursor is highlighted with an accent border and the footer
  says «Drop to send N layers to «db»»; on an empty space or on the header, the current database.
- **Names** (#142, item 26, it replaces the G9 rule): in menus, buttons and titles it is always **«GeoDuck»** («Add …
  to GeoDuck», «Send to GeoDuck…»); «Load into QGIS» always ends in QGIS. **«DuckDB»** is not named in the interface
  (#184, 2026-11-14): only in «About» (version and trademark) and in the component check of «Diagnostics» (version,
  origin and installation). Elsewhere it says «GeoDuck», «the database» or «the engine» («Original message of the
  engine»); traceability says «⚡ read directly by GeoDuck», and the file filter, «Database (*.duckdb *.ddb *.db)». A
  test checks it.
- **Notices:** all have «×» to close them without doing anything else (F-132).

**Dragging, both ways** (2026-11-06; E5).
- **DuckDB → QGIS:** dropping one or several tables or views on the map or on the layers panel opens a **mini menu**
  «Copy» / «Connected»: one click loads everything dropped; Esc cancels. The CRS comes from the geometry column
  (`GEOMETRY('EPSG:4326')`); **only if one lacks it**, a single small window asks for one for all of them (a
  drop-down to choose per table).

## 10. Design system (GD-WSP-009)
- **Tokens** in a single place: colours, typography (the system's), sizes, spacing, radii, shadows, durations.
  **Light and dark** theme according to QGIS's. Styles are generated from the tokens and applied **only to GeoDuck**
  (ADR-0011: never to QGIS).
- **Components:** button (primary, secondary, danger, ghost), field, drop-down, chip, tab, tree, grid, notice, badge,
  palette, side panel.
- **Icons** from **Lucide** (2026-11-29; ISC licence, included), monochrome, following the text colour: **subtle**
  (#142) — 16 px, 1.75 stroke, in grey (turquoise if active); the text goes in the tooltip. Our own, with the same
  rules: the crossed-out funnel of «Clear filters», «Cancel» and the geometries (point, line, polygon). QGIS layer
  icons stay.
- **Visual identity** (#142; 2026-11-12, option 1 «lake turquoise»):
  - **Lake turquoise `#0E8A87`** (in dark `#3FC1BC`; the deep `#0A5E5C` for the brand text and the duck's eye); the
    beak stays amber `#F2A33A`. To read with AA contrast, the text and the main button use `#0B7C79` in light (and
    `#127C78` as background in dark).
  - **Logo** (`geoduck/resources/icon.svg`; refined in G10, 2026-11-29): a turquoise marker with a white duck and an
    amber beak. The turquoise goes in a subtle gradient (`#12A09C` → `#0E8A87` → `#0B7471`), the tail is a curve
    joined to the body, the beak is rounded and starts behind the head, and the eye has a highlight. It is
    recognizable at 16 px in light and in dark.
  - Turquoise marks only what is GeoDuck's: logo, ▶ and main button, active tab (stripe on top), focus and selection.
    The rest, in grey.
  - **Neutrals come from the QGIS theme:** background (`Base`), panels (`Window`) and text (`Text`) are read from its
    palette —it is never changed (ADR-0011)—; borders, separators and greys are mixed from those three. If the
    palette does not allow reading something with AA contrast (or it is light and dark at once), the theme's own
    tokens are used.
  - Fixed: the amber ● of «unsaved», the red of error and the green of success (at most, deeper to be readable on the
    QGIS background).
  - **Logo in the «GeoDuck» submenus:** Database › GeoDuck and the right-click on a layer (QGIS creates that submenu
    when the menu opens; GeoDuck only sets its logo, without touching anything else of the menu).
  - «About» says «DuckDB is a trademark of the DuckDB Foundation» and does not use the DuckDB logo.
- **Movement** short and measured (≤ 150 ms); nothing distracting.
- AA contrast in both themes.

## 11. Accessibility, language and states (GD-WSP-010)
- Everything with the keyboard (Tab, arrows, shortcuts); visible focus; accessible names and help on every action.
- English and Spanish according to the QGIS language (`.ts` catalog, as in G6). Numbers in the interface follow the
  language: «1 000 000 · 3,4» in Spanish and «1,000,000 · 3.4» in English, with singular and plural («1 row», «2
  rows»). Data cells of the table are shown as DuckDB gives them (#149).
- No visible text is written without `tr()`: `tools/i18n.py --check` checks it in CI, together with the plugin's card
  (`metadata.txt`) in English and Spanish (#149).
- Mandatory states in each view: DuckDB not started, loading, empty, error (with what to do), DuckDB busy.
- Few steps and the space for what matters (2026-11-06): a single thin bar per tab, notices in the footer, nothing
  that is not used.
- Narrow panel: it compacts without losing actions.

## 12. Switch and retirement (GD-WSP-011)
The new interface is built in parallel (E1–E5) and replaces the current one in E6, when it covers all its features.
Then the G5 workspace, the G6 editor and the G7 notebooks (the notebook list, the cells and their selector) are
retired. Saved notebooks that were open come back as queries. Presentation preferences (window or panel, panel area,
sidebar) are kept.

At the switch (E6, 2026-11-06), what the previous interface did and the new one did not yet:
- **Rolling back an aborted transaction:** a notice that does not go away by itself, «The transaction failed · Roll
  back», and Ctrl+K › «Roll back transaction». Without it the session cannot be used again except by closing it.
- **Show on map:** the notice of each load has «Show on map» (selects the layer and zooms; in the window, GeoDuck
  minimizes).
- **Run history:** Ctrl+K › «Run history» opens a tab with each statement (time, state, statement, duration,
  message), «All / OK / Error» and «Clear»; double click opens it in a new query without running it. Only in memory:
  not saved to disk or between restarts.
- The load notice keeps the source, the access and the notices (decision of 2026-11-02).
- **Incomplete environment** (without DuckDB or PyArrow): the start screen explains it, «Start» stays greyed out and
  offers «Diagnostics» (AT-BOOT-002).
- The «Send to GeoDuck…» layer menu does the same as dropping the layers (§9); «+» and Ctrl+K open the dialog to
  choose.

The advanced options of the G4 «Load into QGIS…» window are not lost (2026-11-06): they go in «Load into QGIS ▾» ›
**«More options…»** (E6b), the last, discreet line of the menu. It opens a short window: Copy / Connected; «Which
geometries» only if there are several or a WKB/WKT column («Use «x» as geometry»); «Reproject to…» only in a Copy and
«Split by geometry type» only in a Connected, each with a line that says what will happen; at the bottom, «N layers
will be loaded · Copy». A missing CRS is asked afterwards, once (also that of a WKB/WKT column). The columns in the
explorer tree are shown in «Structure» of the table tab (§4).

## 13. Performance (GD-WSP-012)
Targets on the reference machine (benchmarks.md), verified in E3–E6:
- opening a table of 1 million rows: first page visible in under 0.5 s;
- scrolling, sorting and filtering without freezing the interface (work goes to the worker);
- Ctrl+K with 1 000 objects: results while typing (< 50 ms per key);
- switching window and panel in under 0.2 s.

## 14. Out of G9's scope
Editing cells in the grid (after G9); charts; entity-relationship diagrams; several sessions at once; running several
queries at once in the background (the worker is still serial).

## 15. No regression
The session, SQL, the three loads (now with a unified «Copy»), the send to DuckDB, the diagnostics, coexistence
(ADR-0011) and session protections stay the same. The whole G0–G8 suite passes, with the interface tests rewritten for
the new interface in E6.



---

<a id="chapter-13"></a>

## CHAPTER 13 — `specs/performance-spec.md`

# GeoDuck — Performance (G10 · `v0.11.0a1`)

**Status:** Approved (2026-11-12: plan, proposed targets and «first-rate» optimization). **Requirements:** GD-PERF-001..010, which detail
GD-BRD-003 (progress and cancellation without touching QGIS from the worker) and GD-QA-001 (benchmarks without fabricated
metrics). **Measurement protocol:** `spec/qa/benchmarks.md`.

## 1. Goal and principles

GeoDuck exists for performance (decision of 2026-11-07). G10 turns it into measured guarantees:

1. **QGIS never freezes** because of GeoDuck: heavy work goes to the worker or to tasks; the interface thread only
   paints and responds.
2. **Everything long can be cancelled**, quickly, and leaves nothing half done (table, file or layer).
3. **Memory is bounded**: no operation grows without a limit; if it does not fit, it is said beforehand, with an alternative.
4. **Every published number was measured** (machine, versions, repetitions, median and p95). Without a measurement, there is no promise.

## 2. Measurement bench (GD-PERF-001)

- `tools/perf/`: generators T1–T7 of `benchmarks.md` (fixed seed, checksums) and a runner that measures each operation
  end to end with the real interface (without a screen) and writes JSON results.
- **Operations measured:** query and first page; opening a table; «Load into QGIS» Copy and Connected (drawing and
  panning the map); layers and files → DuckDB along each path (§5 of qgis-import-spec); «Export ▾» per format;
  cancelling each of them; `DETACH`.
- **Baseline** on the CI machine (Linux) for QGIS 3.44 and 4.2 × DuckDB 1.5 and 2.0, and on the project's Windows
  machine with the manual guide. Numbers from different machines or versions are not mixed.
- **Regression:** on the same machine, a median > 20 % worse must be justified or reverted (benchmarks §6). In the
  CI, an informative performance job (non-blocking) compares with the baseline.

## 3. Robust cancellation (GD-PERF-002; spike G10-A)

- **Every long operation has a visible «Cancel»**: query, export, files/layers → DuckDB, load into QGIS, reading file
  metadata and drawing a Connected layer.
- **Response time (proposed):** p95 ≤ 1 s from the click until the work stops, in the operations of §2 with T2/T3 of
  1 million rows. Measured per DuckDB version (`interrupt()` in 1.5 and 2.0, ADR-0007) and published.
- **No leftovers:** a half table is rolled back (transaction), a half file does not appear (temporary folder, #130), a
  half layer is not published (GD-BRD-004). After cancelling, the session goes back to `READY` or stays in an
  explicit state with its reason (session-spec §5); never in an unknown state.
- **Measured (#171):** with 1 million rows, each operation stops in p95 ≤ 66 ms with DuckDB
  1.5 and 2.0, without leftovers; also sending a layer or a file to DuckDB and saving the result of a query (#170).
  Reading file metadata is cancelled when the window closes. An interrupted `BEGIN` no longer leaves a transaction
  open (#157).
- **Cancellation that always ends (#175):** an interruption arriving right before DuckDB starts the statement was
  lost; now it is repeated while the cancelled statement is still running (editor queries and export). And cancelling
  a DuckDB 2.0 `COPY … TO` sometimes got stuck forever inside DuckDB (its asynchronous write); GeoDuck uses
  `async_threads = 0` only while a `COPY … TO` runs (export or the editor) and then leaves it as it was: it writes just
  as fast and reads stay asynchronous.
- **Spike G10-A:** measure `interrupt()` and cooperative cancellation per kind of operation (long SQL, `COPY`,
  `CREATE TABLE AS` with `ST_Read`, batched read towards QGIS, PyArrow) in DuckDB 1.5 and 2.0; cases that do not
  respond and their fix (checkpoints between batches, smaller batches, closing the reader).

## 4. Backpressure and memory (GD-PERF-003)

- **Bounded channels** in both directions (they already exist, qgis-bridge-spec §2): their occupancy and the peak RAM
  of QGIS and the worker are measured per operation and size (T1–T5, up to 10 million rows).
- **Copy budget (#172):** half the free memory at the start (Linux `/proc/meminfo`, Windows `GlobalMemoryStatusEx`,
  macOS `sysctl`; if unknown, no budget). With the total rows the grid already shows, after the first 10 000 rows the
  final size is estimated (bytes written ÷ rows × total); without a total, it is measured while copying. If it does not
  fit, the Copy stops right then: it publishes nothing and frees what was written.
- **If it does not fit:** a two-button window (interface principles): «Predios» does not fit as a Copy / «It would take
  about 9.2 GB and QGIS has 6 GB free. As Connected, QGIS reads the data directly from the database, without copying
  it.» [Cancel] [**Load as Connected**]. The second loads the same layer as Connected (the timeline switches to
  «Connected layer»). If «Connected» is not possible, it is not offered: the error with the reason stays.
- **DuckDB memory:** the GeoDuck session is its own (ADR-0011 only protects what belongs to others). The default
  `memory_limit` is kept and each session uses its own `temp_directory` folder (`<temp>/geoduck/duckdb-<pid>-<n>`,
  deleted on close), with `max_temp_directory_size` = the lower of 20 GB and half the free disk (at least 1 GB), so
  DuckDB uses disk instead of failing for memory, without filling the disk. «Diagnostics» shows the folder and the cap.

## 5. Interface response (GD-PERF-004)

- **Freezes of the interface thread (proposed):** p95 ≤ 50 ms and maximum ≤ 200 ms while any operation of §2 runs;
  measured with an event timer (benchmarks §4.6).
- **Opening a table the first time:** ≤ 100 ms (today 140–220 ms, a G9 finding).
- **Typing in the editor** and scrolling the grid are not affected by a transfer in progress.
- F-129 (two `test_pro_load` tests in QGIS 3.34 run alone): solved in E4 (#173), it came from the test environment.

## 6. Stress (GD-PERF-005)

- An automatic 1-hour cycle in QGIS 3.44 and 4.2 (proposed): start/close session, `ATTACH`/`DETACH`, queries, load and
  cancel, send and «Undo», export and cancel, with T1–T7 data. **0 QGIS crashes, 0 rows lost, 0 half layers**; QGIS RAM
  does not grow more than 10 % between minute 10 and the last round (in the first minutes QGIS and DuckDB warm up:
  caches and memory kept for reuse; a leak would keep growing).
- Invalid data files (T7) and a cut in the middle of a file: a clear error, no crash.

## 7. Publishing (GD-PERF-006)

`docs/performance.md`: a table per operation, size, QGIS and DuckDB version and machine, with the median, the maximum
and the longest interface pause. Only numbers measured with the bench of §2. «About» links to «Performance › Measured
numbers» of the guide (inside the plugin; #150), with the summary. **Regressions (#176):** in each PR, the new version
against the base, on the same runner and in alternating rounds; it fails with more than 20 % and more than 50 ms in an
operation (`tools/perf/compare.py`). Never against stored numbers: runners vary 30–180 % between runs. Windows: the
manual measurement guide.

## 8. Query results on demand (GD-PERF-007; 2026-11-12)

Today the interface gets only 100 rows, but each next page **runs the query again** (`LIMIT/OFFSET`) and the total is
another run. New contract:

- **Adaptive (spike G10-A):** always saving is not the best: on a cheap query it costs 3–4
  times the run, and repeating it already takes < 0.2 s with 10 million rows. Therefore:
  1. The **first page** arrives as a stream, as soon as DuckDB produces it (as today).
  2. If the query was **cheap** (proposed: the total is counted in ≤ 300 ms), the next pages repeat it with a window;
     the user notices no difference.
  3. If it was **expensive**, the result is saved **once** in a temporary table of the GeoDuck session
     (`temp.geoduck_result_<n>`; DuckDB moves it to disk if it does not fit in memory, §4), in the background and with
     «Cancel»; from there, any page is read by position in 1–4 ms and the total is immediate. While it is being saved,
     the footer says so («Preparing the full result… N rows»).
- **Continuous scrolling** in the grid: it asks for blocks of rows by row number as the user scrolls down (and releases
  them when moving away: the interface never holds more than a few thousand rows). No page buttons; the footer says
  «Rows 1–100 of 1 000 000» according to what is visible. Mockup approved before building.
- **Sorting by column** in the result, solved by DuckDB over the temporary table.
- **«Export ▾» and «Load into QGIS»** read that result, without running the query again.
- **Life:** the result is deleted when running again, closing the tab or the session. A configurable disk cap
  (proposed: 20 GB or 50 % of the free space, whichever is lower): beyond it, it is saved up to there and said clearly
  («Partial result: N rows; export it to have it complete»).
- **Statements that cannot be saved** (`RETURNING`, `EXPLAIN`, `PRAGMA`): as today, the first page.
- **Target:** next page and jumping to any row ≤ 200 ms on a cheap query and ≤ 50 ms on a saved one, with 10 million
  rows; an expensive query never runs more than once.

## 9. Tables, loads and catalog (GD-PERF-008..010)

- **Table (GD-PERF-008):** the same continuous scrolling; pages by position (`rowid`) when there is no sort or filter,
  instead of `OFFSET`; total estimated instantly (metadata) and exact afterwards. Target: going anywhere in a table of
  100 million rows ≤ 100 ms without a filter.
- **Load into QGIS (GD-PERF-009):** «Connected»: immediate cancellation of what is no longer visible and minimal per-row
  conversion (E4b: a cache per extent does not help, the cost is per row delivered). The
  «Copy» written directly by DuckDB was discarded (2026-11-14): the spatial index costs the same on both paths and no
  improvement was measured. Real progress (E4b, #174): the progress DuckDB reports (1.5 and 2.0, with
  `progress_bar_time = 0` from the start of the session) in export, in the layers and files DuckDB reads and in the
  saved result. The QGIS selection read by DuckDB was discarded: the QGIS path is already fast.
- **Catalog (GD-PERF-010):** columns and autocompletion loaded in parts; databases with 10 000 tables without pauses
  (sidebar ≤ 100 ms when expanding, Ctrl+K ≤ 50 ms per key). Done in E4b (#174): what is folded is created when
  expanded; Ctrl+K searches each letter among what already matched.

## 10. Out of G10's scope

New interface features; the redesigned traceability (after all phases, decision of 2026-11-12); parallelizing QGIS;
changing the transport format (ADR-0008).

## 11. Acceptance criteria

| AT | Scenario |
|---|---|
| AT-PERF-001 | The bench produces the reproducible baseline (JSON with machine, versions and repetitions) in QGIS 3.44 and 4.2 × DuckDB 1.5 and 2.0 |
| AT-PERF-002 | Cancelling each operation of §2 with 1 million rows: it stops in p95 ≤ 1 s, without leftovers, session in `READY` |
| AT-PERF-003 | A Copy that does not fit the budget stops without publishing anything and offers «Load as Connected»; with `temp_directory`, a query that exceeds memory ends up using disk |
| AT-PERF-004 | Interface: p95 ≤ 50 ms and maximum ≤ 200 ms during transfers; first table open ≤ 100 ms |
| AT-PERF-005 | 1 h stress without crashes, losses or half layers; QGIS RAM +10 % at most from minute 10 |
| AT-PERF-006 | `docs/performance.md` published with measured numbers; regressions > 20 % detected by the CI job |
| AT-PERF-007 | An expensive query of 10 million rows runs once; scrolling, sorting, counting, exporting and loading do not repeat it (page ≤ 50 ms); a cheap one answers ≤ 200 ms per page; the saved result is deleted on close |
| AT-PERF-008 | Table of 100 million rows: scrolling anywhere ≤ 100 ms without a filter; immediate estimated total |
| AT-PERF-009 | «Copy» directly through DuckDB with the same rows and CRS as the current path, and its measured improvement; «Connected» cancels what is no longer visible |
| AT-PERF-010 | Catalog of 10 000 tables without pauses > 100 ms |



---

<a id="chapter-14"></a>

## CHAPTER 14 — `docs/security.md`

# GeoDuck — Security model and SQL effects

**Status:** Alpha baseline. GeoDuck runs **local SQL chosen by the user**, not a remote SQL service.

## 1. Trust model
- The user can enter SQL with read/write, network or filesystem effects depending on DuckDB's permissions and the QGIS process.
- GeoDuck does not present itself as a *sandbox* for untrusted SQL. Do **not** automatically run external scripts, repositories or agent-generated SQL without review.
- The RO control of an `ATTACH` catalog is specific to that database and does not prevent a `COPY` to another file or changes in other databases.

## 2. DuckDB extensions
- The official `spatial` extension: part of GeoDuck (#193). It is installed from DuckDB's signed official repository and loaded when the session starts, with its state visible in «Diagnostics»; if it cannot be (no network), a notice with «Retry» is shown. No other extension is installed or loaded on GeoDuck's own initiative.
- Do not allow unsigned extensions by default.
- Prefer allowing official extensions and restricting community ones by configuration, without arbitrarily blocking the editor as if it were a different SQL.
- Installing/loading uncontrolled external extensions: show a warning/explicit permission and record the local decision.
- Never `INSTALL`/`LOAD` from a remote file silently.

## 3. Destructive operations
- Contextual warning for `DROP`, `TRUNCATE`, `DELETE` without a filter, overwrites, RW attach or operations clearly identified as a risk.
- Warnings are **UX** and not a blocking guarantee: UDFs, macros and complex subqueries can have unexpected effects.
- Keep confirmation actions readable and do not use regex rules as a supposed security policy.

## 4. Data protection
- By default, do not persist previews, layer content or full histories that may contain sensitive data.
- Save SQL/history only through an explicit preference or a configurable policy; sanitize logging of paths and sensitive literals. Notebooks (ADR-0014): SQL is written only to the `.sql` file the user chose and to the recovery copy in their QGIS profile (on by default, can be turned off, deleted on a clean close; G11: on a clean close only the unsaved queries that never had a file are kept, and they come back when GeoDuck opens with ● until saved; the copy stays in the user's profile and never in the QGIS options). The QGIS options keep only the paths of open saved notebooks, to reopen them. The log history is still not written to disk.
- Local configuration with catalog/alias, recent paths and preferences, with a «clear recents» option (G11: up to 5 recent databases, only alias, path and mode; «+ › Open recent › Clear the list»). Do not store passwords or tokens in plain text.
- Data can be in QGIS's RAM after delivery; this is part of the memory layer contract and depends on QGIS.
- A temporary buffer on disk needs an ADR and deletion/encryption controls; not included in the initial Alpha.

## 5. Concurrency and locking
- A single session, serial worker: avoids a `DETACH` concurrent with an active GeoDuck read.
- RW conflict with another process: a clear error; never force the release of third-party locks.
- Do not use a hidden second channel that keeps the database open after a `DETACH`.

## 6. Summary threat model
| Threat | Mitigation | Residual risk |
|---|---|---|
| Accidental destructive SQL | confirmation and feedback | a query can hide effects |
| Malicious extension | only allowed signatures/categories and confirmation | signatures do not replace an audit |
| Data in the log | redaction and opt-in | voluntary previews in the UI |
| SQL or path injected from a dialog | strict quoting/parameterization | SQL written by the user runs as such |
| File locks | real `DETACH`, cleanup and external test | third parties can lock |
| RAM exhaustion | batches, backpressure, warnings | QgsVectorLayer(memory) keeps a full copy |
| QGIS crash because of threads | PyQGIS main-thread only | external bindings/plugins |

## 7. QA and exit criteria
Do not publish an external Alpha if it loads unsigned extensions by default, ignores read-only, keeps DuckDB references after `DETACH`, logs sensitive SQL by default, or manipulates QGIS from the worker causing crashes.

## 8. State in G11 (2026-11-29, AT-SEC-001)
Checked with tests (`tests/qgis/test_security.py`, real PyQGIS and DuckDB):
- The GeoDuck session does not allow unsigned extensions (`allow_unsigned_extensions = false`).
- After creating tables, exporting to Parquet, CSV and GeoPackage and reading a Parquet, the only extension loaded
  by GeoDuck besides those DuckDB loads by itself is `spatial`.
- Nothing GeoDuck does changes a database opened read-only: «Delete table» fails with DuckDB's message, exporting
  writes another file and the database file stays identical (same SHA-256).
- The GeoDuck log does not keep the user's SQL or its values; nor DuckDB's message of a crash (only its code; the
  message is shown in GeoDuck).
- After `DETACH` no references to the database remain (tests in `tests/engine/test_detach.py`).

Notices before running editor SQL (§2 and §3; approved on 2026-11-29, `avisos-sql` mockup): a two-button dialog
(«Cancel» by default) with the statement as written and what it does.
- Deletes or changes data with no way back: `DROP` of a table, view or schema; `TRUNCATE`; `DELETE` or `UPDATE`
  without `WHERE`. «Do not ask again in this session» lasts until GeoDuck starts again.
- A non-official extension: `INSTALL … FROM <repository>` other than `core`, or `INSTALL`/`LOAD` of a file or an
  address. «Do not ask again about «x»» is saved in the QGIS options (`geoduck/sql/trusted_extensions`).
- The statement type comes from DuckDB's parser; within it, the text is checked without comments or literals. If
  any statement of the script calls for a notice, nothing runs until confirmed (the whole script or nothing). What
  GeoDuck does with its own buttons does not ask here: it already confirms in its dialog. It is UX, not a policy.



---

<a id="chapter-15"></a>

## CHAPTER 15 — `docs/compatibility-distribution.md`

# GeoDuck — Windows compatibility and distribution

**Status:** certification plan. Declared compatibility ≠ verified compatibility.

## 1. Horizon and policy
- Host: QGIS Desktop **3.x and 4.x**, without QGIS 2.
- **Minimum version: QGIS 3.34** (`qgisMinimumVersion`, D8). From it on, GeoDuck must work in **all** later
  3.x and 4.x versions (decision of 2026-11-02). Differences in the QGIS API between versions are solved in a
  single compatibility module (`geoduck/qgis_bridge/qgis_compat.py`), never with assumptions about the
  version.
- **CI matrix (Linux, headless PyQGIS):** the minimum (3.34), each LTR (3.40, 3.44) and the latest published
  (4.2), with DuckDB 1.5.4 and 2.0.0. When an LTR or a new major version is published, it is added.
  Intermediate versions share the API with their neighbours and are covered by them.
- **Initial test anchors as of 2026-11-01**: QGIS 3.44.15 LTR (Qt5) and QGIS 4.2.3 (Qt6).
- Windows 11 x64 first. Other OSes in later phases through recorded decisions.
- DuckDB >= 1.5.4: check the wheels and the Python versions supported by DuckDB 1.5.x and 2.x separately.
  Always use the Python of the installed QGIS.
- PyArrow needs matching ABI, architecture and real wheels; check it in QGIS's `sys.executable`.

## 2. Support matrix
| Combination | Alpha policy | Status when writing the docs |
|---|---|---|
| Windows x64 + QGIS 4.2.3 + DuckDB 1.5.x / 2.x | P0 certification | **Pending test in real QGIS** |
| Windows x64 + QGIS 3.44.15 + DuckDB 1.5.x / 2.x | P0 certification | **Pending test** |
| Windows x64 + QGIS 4.0.x | P1 | Pending |
| Windows x64 + QGIS 3.40 / 3.34 / 3.28 | P2 depending on the feasibility of QGIS's Python | Pending / might not be compatible |
| QGIS 2.x | excluded | not applicable |
| Linux / macOS with QGIS 3/4 | later | pending |

`qgisMaximumVersion=4.99` or equivalent metadata only make the plugin visible in the repository; they **do not prove** that it works. Package with imports through `qgis.PyQt` and Qt5/Qt6 tests.

## 3. Installation diagnostics
When the plugin is enabled: detect the exact QGIS and Qt, Python/ABI/architecture, the `duckdb` import, the `duckdb` version, the `pyarrow` import, its version, loading `spatial` and the rights to install/read extensions.

If a requirement fails: show a clear report, do not leave a cryptic exception or try a silent `pip install`. Propose instructions specific to the verified QGIS environment; never run an external installer without consent.

## 4. Distribution strategy
Phase 0: an installation spike on Windows, comparing a plugin ZIP with guided dependency resolution, packaging compatible wheels and the OSGeo4W alternative. Choose a single main method with evidence (ADR-0017).

Constraints:
1. Do not include wheel files without reviewing licences and compatibility.
2. Do not mix DLLs/Qt of an independent Python with QGIS, or change a global Python.
3. Do not download packages automatically every time the plugin opens.
4. Clean installation and clean uninstallation test on each anchor version. G11: when GeoDuck unloads nothing
   of its own is left in the temporary folder (DuckDB sessions and icons, one folder per process; those of a
   QGIS that closed suddenly are deleted when the next session starts). Only these remain, documented in the
   guide (FAQ): its options in QGIS's `geoduck` group, the unsaved queries and DuckDB's `spatial` extension
   (shared, ADR-0011). Test: `tests/qgis/test_install_clean.py`.
5. Keep reproducible versioned artifacts and release notes with concrete compatibility.
6. Before publishing, the ZIP passes `tools/check_plugin.py`: the same scanners as plugins.qgis.org (Bandit,
   detect-secrets, Flake8 and files), without critical findings; also in the CI.

## 5. Backward policy
Compatibility with QGIS 3 is a **realistic goal through the matrix**, not a promise to support any 3.x since its first release. Do not assume compatibility with any Python embedded in QGIS: determine the real DuckDB and PyArrow wheels in each matrix cell and report incompatibility when they are missing.

## 6. Condition to mark «supported»
Only when these pass: clean installation, panel load, start/attach/detach, multi-statement SQL, Arrow streaming, CRS geometry and QGIS layer delivery on the corresponding test machine. The QGIS Plugin Checker complements but does not replace tests.

## DuckDB minimum 1.5.4
Since 2026-11-15 (#154; before, 1.5.0): 1.5.0–1.5.3 skip rows when filtering a large reopened file database by a bounding box.
GeoDuck must not require DuckDB 2.0. The 1.5.x branch is a first-class support target along with 2.x. An independent matrix per QGIS, embedded Python, DuckDB, Spatial and PyArrow is needed. Installation must not force an upgrade of a compatible DuckDB 1.5.x installation.



---

<a id="chapter-16"></a>

## CHAPTER 16 — `qa/test-strategy.md`

# GeoDuck — Test strategy and CI

**Status:** QA baseline · **Policy:** a feature without an acceptance test is not considered complete.

## 1. Test pyramid
- **Unit** (fast, every PR): SQL parsing and planning, session states, quoting of paths/aliases, result classification, field mapping, CRS and retry/safe replay policies. Doubles for QGIS interfaces; they do not replace integration.
- **Real DuckDB** (every PR): `:memory:`, `ATTACH/DETACH`, scripts, `CREATE`, temporary objects, `SELECT`, DML and the Arrow reader in v1.5.x and v2.x; no engine mocks for acceptance.
- **Real PyQGIS** (PR/release on provisioned Windows runners): memory layer creation, fields, WKB, mixed geometry, multiple delivery and discarding on cancellation.
- **QGIS GUI E2E** (gates/release): open the dock, write SQL, load a layer and check that it persists after `DETACH`; QGIS3 and QGIS4 UI.
- **Security, resilience and compatibility**: extensions, locks, interruption, simulated OOM, type/CRS errors, clean installation.
- **Performance**: a deterministic harness with a hardware inventory and repeatable generated data.

## 2. CI by levels
**Required on PR:** format/lint, unit tests, DuckDB tests, plugin build, metadata/documentation validation, dependency and licence check, detection of obsolete APIs.

**QGIS integration:** Windows x64 matrix QGIS 3.44 LTR and 4.2 latest, each combination in a certified environment. If the standard GitHub runners do not have a real QGIS, use dedicated runners/provisioned VMs, and **report not run**, never declare a fake green.

**Alpha release:** the whole real P0 matrix + E2E + benchmarks against the baseline and a security audit.

## 3. Priority acceptance cases
| ID | Scenario | Expected result |
|---|---|---|
| AT-BOOT-001 | Open the dock in QGIS 3/4 | no import/UI errors |
| AT-BOOT-002 | `pyarrow` missing | actionable diagnostics, no crash |
| AT-SES-001 | :memory: session | temporary tables and working SQL |
| AT-SES-002 | RO/RW file | modes respected, file not corrupted |
| AT-SES-003 | ATTACH through SQL and DETACH through the UI (and the other way round) | catalog/UI equal |
| AT-SES-004 | load a layer → DETACH → inspect the layer | layer intact; file released by GeoDuck |
| AT-SES-005 | BEGIN → INSERT → failure → rollback | DuckDB 1.5.x/2.x semantics respected |
| AT-CAT-001 | several catalogs/schemas and views | complete and refreshed explorer |
| AT-CAT-002 | expand a table and a view in several databases and schemas, names with spaces and quotes; DDL, ATTACH/DETACH and invalidation while they load | exact columns and types, geometry by type, nulls; a single read when expanding, no rows; double click and drag insert the quoted name; nothing stale after invalidating |
| AT-SQL-001 | CREATE/INSERT/COPY/EXPLAIN/SELECT | run according to DuckDB |
| AT-SQL-002 | script with 2 SELECT + CREATE | ordered states, 2 results |
| AT-SQL-003 | tabs of different results | each preview matches the right SQL |
| AT-SQL-004 | run selection/current/all (G7: cell, selection or the whole notebook) | only what was chosen runs |
| AT-SQL-005 | SELECT of a million | bounded preview, no fetchall |
| AT-SQL-006 | DML RETURNING → load | DML not repeated; full load not available by replay |
| AT-SQL-007 | autocompletion in attached catalogs, after DDL and ATTACH/DETACH, inside comments and strings | correct context; quoted names; accepting never runs SQL; no stale suggestions; Escape/Enter/Tab as in sql-editor-spec §7 |
| AT-SQL-008 | several editor tabs, running in each, switching window ↔ panel, closing with text and with a run in progress | each tab keeps its state; only the active one runs; confirmation on close; no new sessions |
| AT-SQL-009 | «Open in the editor» from the log, with multi-statement SQL | the SQL comes back exactly into a new tab without running; nothing written to disk |
| AT-SQL-010 | `EXPLAIN` written in the cell on SELECT and DML (G7 removes «Explain» from the interface and the engine) | plan in a results tab; the table does not change |
| AT-BRD-001 | SELECT without geometry → QGIS | complete memory table |
| AT-BRD-002 | multi-batch Arrow reader | counts/values match |
| AT-BRD-003 | cancel a long load | the GUI responds, reader closed |
| AT-BRD-004 | failure at row 30 001 | no partial layer published |
| AT-BRD-005 | delivered layer (Memory/Snapshot) → DETACH, close GeoDuck | QGIS controls the layer and attributes |
| AT-BRD-006 | Snapshot of 1 M rows; remove the layer | complete row by row, CRS, editable; `/vsimem` freed when it is removed |
| AT-BRD-007 | one type of each row of §7 in the three modes | value kept, or text/rejection with a notice; never a silent loss |
| AT-BRD-008 | Connected over a table, a view and SQL; extent, expression, FID | correct rows and FIDs; SQL with pushed-down filters |
| AT-BRD-009 | drawing while a long SQL runs; SQL while drawing | neither the UI nor the session blocks for more than a page; cancellation frees the worker |
| AT-BRD-010 | editing 100/1 000/10 000 features; SQL conflict; error; cancellation; open transaction | success ⇔ COMMIT; failure ⇒ DuckDB intact and buffer kept |
| AT-BRD-011 | connected layer → DETACH → ATTACH; close; reopen the project | unavailable without errors; comes back with the same alias; unsaved changes block DETACH/close |
| AT-BRD-012 | load with each mode from the UI | clear choice, progress, cancellation, layer name |
| AT-SPA-001 | 0/1/2 GEOMETRY fields; `BLOB` (WKB) and `VARCHAR` (WKT) columns marked and unmarked | the right decision, no arbitrary geometry; unmarked they are never geometry; the source does not change |
| AT-SPA-002 | centroid + polygon → one and both layers, in the three modes; error and cancellation halfway | one layer per marked column, complete, with its CRS and type; Connected filters by its column; error/cancellation publishes none |
| AT-SPA-003 | GEOMETRY with a CRS and without; AX-1..AX-5 (spatial-spec §8); «Reproject to…» in copies | keep/ask, never an invented CRS; assigning does not move coordinates, reprojecting does (tolerances of §8); `geometry_always_xy` visible and never changed |
| AT-SPA-004 | corrupt (unreadable WKB/WKT) or mixed geometry; collections, Z, M, ZM, NULL, empty; invalid | an error or explicit splitting, no losses; Connected `Unknown` or split without duplicates, with the type read from the WKB headers in DuckDB; the diagnosis counts NULL/empty/unreadable/invalid, selects and does not modify; repair only in a copy, with the changes reported |
| AT-UX-001 | keyboard/theme/dock/Qt tests | visible and accessible actions |
| AT-UX-002 | clean installation; restart after choosing a mode | opens in its own window; the chosen mode is remembered |
| AT-UX-003 | switching back and forth | same session, same worker and same content (identity checked) |
| AT-UX-004 | switching with a modified editor and open results | text, cursor, selection, scroll, results and tabs intact |
| AT-UX-005 | switching during SQL, a load or a cancellation | the task goes on and delivers exactly one result |
| AT-UX-006 | explorer with several databases, views and temporary objects; search | filters and groups without reading rows; correct access per database |
| AT-UX-007 | results with types, `NULL`, empty string and limit | type per column, `NULL` ≠ "", correct «there is more» |
| AT-UX-008 | Memory, Fast copy and Connected from both modes; «Show on map» with and without a valid extent | one layer per load, no duplicates; the menu opens the G4 dialog with the mode checked |
| AT-UX-009 | log All/OK/Error | filters without deleting; full message accessible |
| AT-UX-010 | restore mode, window, dock and splitters; missing screen | restored; never off screen; corrupt settings → safe values |
| AT-UX-011 | closing or hiding the window or the panel | no session close, DETACH, ROLLBACK or invalidated layers |
| AT-UX-012 | 20 switches in a row | no duplicated signals, orphaned widgets or extra sessions |
| AT-UX-013 | keyboard, narrow panel, DPI and theme | all actions reachable; shortcuts only inside GeoDuck |
| AT-UX-014 | failure injected during the move | the previous shell keeps working; nothing is repeated |
| AT-UX-015 | G0–G4 regression | all pass; other QGIS tools unchanged |
| AT-I18N-001 | QGIS in English and in Spanish; ZIP package | texts in the QGIS language; complete translation of the interface; no empty text; QGIS language unchanged; SQL and data not translated; the ZIP includes the translation; numbers in the language's format; no visible text without `tr()`; plugin card in English and Spanish |
| AT-NB-001 | add (at the end and between cells), drag, move up/down with the keyboard, duplicate, delete; fold the cell, the editor and the result separately; sheet view (Ctrl+E) and back; several notebooks | order and content kept (text, database and result travel with the cell; nothing runs); deleting a cell with SQL asks for confirmation |
| AT-NB-002 | «Run all» with a cell that fails | cells in order; stops at the failing one; the following ones do not run |
| AT-NB-003 | two cells with different databases, run in any order | each reads its database; the database in use stays the last one run |
| AT-NB-004 | `SELECT * FROM otra.tabla` with another database in the cell (and the other way round: a cell in `db` reading `memory.t`); `LOAD spatial; SELECT …` in a cell (result of the last one, «2 statements»); `USE` written in the cell; cell database detached | qualified names work; the selector follows the `USE`; the cell without a database does not run and says so |
| AT-NB-005 | result and «Load into QGIS ▾» in each cell (three modes, geometry) | the layer comes from that cell's SQL; nothing is repeated (GD-SQL-006) |
| AT-NB-006 | summary of the selected result | correct rows, columns and types; no new query |
| AT-NB-007 | notebook list | switching notebooks keeps their state; without a file or a copy, nothing on disk |
| AT-NB-008 | autocompletion, shortcuts (Ctrl+Enter cell, Ctrl+Shift+Enter selection, Shift+Enter cell and advance) and history inside a cell | as in G6, in the active cell |
| AT-NB-009 | switching window ↔ panel with several cells, results and a run in progress | same state, a single result (AT-UX-004/005) |
| AT-NB-010 | keyboard, narrow panel, Qt 5 and Qt 6, English and Spanish | all actions accessible; texts translated |
| AT-NB-011 | exporting to CSV and Parquet a query of 1 million rows with geometry; existing file; cancel; a cell with DML or with `load spatial; select …` | the file has all rows, not those of the preview; nothing is overwritten without confirming; cancelling leaves no half file; DML is not exported (not repeated) and only the read query of the cell is exported |
| AT-NB-012 | save and open an `.sql` notebook; any `.sql`; change a saved notebook; restart QGIS with saved notebooks open; clean close; QGIS closing because of a failure; copy turned off | marks and databases back; one cell; the file updates itself; saved ones come back (only their paths in the options) with the active one and the path in their help; the copy is deleted; recovery is offered and works; turned off, nothing is written |
| AT-IMP-001 | layer menu with one and several layers; workspace «+»; raster layer; no session | sends the vector ones; raster disabled with the reason; without a session, explains what to do |
| AT-IMP-002 | a table that does not exist, one that exists and a name repeated between rows | «New table» / «Already exists» / notice; by default the existing one is not sent; replace, append and other name do what they say |
| AT-IMP-003 | selected only; layer with a filter; reproject; view over Parquet | what is selected and filtered is sent; transformed coordinates (tolerances of spatial-spec §8); the view copies no data |
| AT-IMP-004 | failure in the second layer; cancel halfway; forced different count | no table created, replaced or extended; the UI responds; the QGIS layer unchanged |
| AT-IMP-005 | Connected layer, Parquet, GeoPackage, Shapefile, memory and CSV | expected path in the summary; same rows and values as in QGIS |
| AT-IMP-006 | all the types of §6; `ID` and `id`; append with incompatible columns | table types; renamed with a notice; «Cannot» with the failing column |
| AT-IMP-007 | EPSG:4326, EPSG:32719, custom CRS, no CRS; Z/M, collection, `NULL`, invalid | `GEOMETRY('<CRS>')` that comes back to QGIS with the same CRS and coordinates; custom: notice and decision; without `spatial` loaded |
| AT-IMP-008 | G0–G7 regression | all pass |
| AT-WSP-001 | QGIS light and dark themes, Qt 5 and Qt 6; QGIS styles before and after | GeoDuck readable and with its design; QGIS does not change (ADR-0011); no web modules |
| AT-WSP-002 | window ↔ panel with open tabs and a query in progress; sidebar folded | nothing is lost; Ctrl+B is remembered |
| AT-WSP-003 | open a table of 1 million rows; sort; filter with two chips; search; page; «View SQL» | first page < 0.5 s; correct results against SQL; the UI responds |
| AT-WSP-004 | row detail with geometry and long text; «Structure» of a table and a view | complete values; columns, types, nulls, key and `CREATE` |
| AT-WSP-005 | run statement, selection and all; error with a line; cancel; open and save `.sql`; a G7 notebook | correct result and log; the notebook opens as one query |
| AT-WSP-006 | Ctrl+K with 1 000 objects; typing without accents; Enter and Esc | finds the table or action; < 50 ms per key |
| AT-WSP-007 | «Copy» and «Connected»; GDAL without `WriteArrow`; save and reopen a project with a «Copy» | fast copy or automatic fallback without asking; behaviour on reopening according to E0b |
| AT-WSP-008 | recent and ★ after restarting QGIS; deleted object | they come back; the deleted one appears dimmed with the reason; only names in the options |
| AT-WSP-009 | send from the new dialog; drag a layer onto a database; Ctrl+K | same behaviour as AT-IMP-001..007; the target is the database dropped on |
| AT-WSP-010 | keyboard only; English and Spanish; no session, loading, empty and error; narrow panel | everything reachable; texts translated; visible states; no action disappears |
| AT-WSP-011 | upgrading from 0.9.0a1 with saved notebooks open | they come back as queries; presentation preferences kept |
| AT-WSP-012 | measurements of §13 of workspace-pro-spec in QGIS 3.44 and 4.2 | within the targets |
| AT-SEC-001 | external extensions and RO | restrictions and warnings work |
| AT-CFG-001 | restart the plugin | configuration yes, data/layers not persisted by GeoDuck |
| AT-COMP-001 | QGIS/Python/Qt/PyArrow matrix | reproducible reports per cell |
| AT-QA-001 | CI and perf baseline | reports linked to a commit |

## 4. Mandatory adversarial tests
- Aliases with spaces/quotes and a Windows path with accents/Unicode.
- SQL with `;` inside strings, comments and macros.
- Open Arrow reader + a `DETACH` attempt: do not cause an unhandled `ResourceInUseException`.
- SQL that references a view created in `:memory:`; later queries use the same session state.
- An old SELECT after `DROP` or `DETACH`: fails clearly, **without** silently reconnecting.
- Volatile `SELECT`: do not promise that preview and full load match.
- Queries without `ORDER BY`: paging does not guarantee a stable order.
- `INSERT RETURNING`: do not duplicate writes when previewing/loading.
- Typed CRS vs unknown CRS; confusable EPSG and XY axes.
- High-precision `DECIMAL` and large integers: no silent corruption.
- Cancellation halfway through 2 simultaneous layers: none published.
- Reopen an RW file from an independent process after a successful `DETACH`.
- Run without the QGIS UI (headless) where it applies; a real GUI where the case requires it.

## 5. Compatibility tests
For each platform/version declare: `certified`, `known with limitations`, `not tested` or `incompatible`. No combination without a test appears as certified. Run test with QGIS's `sys.executable`, not an independent venv.

## 6. Merge/release policy
- Blocking: 100 % of the P0 integrity/session tests, no reproducible crash, no data/layer corruption, no RO bypass, no silent incompatibility.
- Green lint/basic tests are necessary but **insufficient** for integration gates.
- Each PR must attach a test ID, evidence and release target. Verified regressions block a release. Benchmarks do not justify reducing correctness.

## Mandatory DuckDB regression matrix
- Run tests with **1.5.x and 2.x** (starting with 1.5.4, the minimum, and 2.0.0 if its wheels are compatible with the runtime).
- Check for each DuckDB + Spatial + PyArrow version: lazy SELECT, batched reader, mixed SQL, ATTACH/DETACH, geometry and CRS, cancellation, persistent file and error cases.
- Keep result artefacts and the exact version; do not declare support for an untested combination.



---

<a id="chapter-17"></a>

## CHAPTER 17 — `qa/benchmarks.md`

# GeoDuck — Benchmark and profiling protocol

**Status:** experimental plan; **it contains no measured results**.

## 1. Purpose
Measure DuckDB SQL, Arrow, conversion to QGIS features, memory, responsiveness, cancelling and `DETACH`. Do not publish performance claims before running them under reproducible conditions.

## 2. Recorded machine and environment
Exact OS; CPU cores/frequency; RAM; SSD; QGIS version and Qt; Python `sys.version`/ABI; DuckDB; PyArrow; GeoDuck commit; batch sizes; `threads`, `memory_limit`, temperature/load; warm/cold cache state.

## 3. Reproducible generators
- T1: 100k simple tabular rows (INT/DOUBLE/VARCHAR/NULL).
- T2: 1M rows with 10 columns (dates, DECIMAL, strings, NULL).
- T3: 100k / 1M WKB points, declared CRS.
- T4: 100k polygons (several vertices); record the total size in bytes.
- T5: 2 geometries per row (POINT + POLYGON), 100k.
- T6: 1M+ rows aggregated by SQL to ~1k results (measure pushdown and bridge).
- T7: invalid data at a configurable position, for atomicity.

Deterministic scripts with a fixed seed, checksum/row checks and a dataset checksum in every run. Artificial test data: do not use sensitive data.

## 4. Metrics
1. **Preparation latency** of relation and schema.
2. **Time to first preview** (200 rows).
3. **Total QGIS load time**, split into DuckDB query, Arrow, conversion and `addFeatures`/commit.
4. Throughput in rows/s and MB/s in the measurable phases.
5. Peak QGIS RAM, worker memory and Arrow backlog.
6. Responsiveness: UI event latency while transferring (p95/p99 through a harness).
7. Time to cooperative cancellation and cleanup.
8. `DETACH` time and an external RW open test after releasing references.
9. Integrity of rows/fields/CRS and errors (always 0 silent losses).
10. Clean installation time and panel opening time.

## 5. Method
- Warm-up of 1 run per variant; >= 5 measured runs; median and p95; repeat under fixed conditions.
- Compare batch sizes 4k, 8k, 16k, 32k, 64k, 128k; choose by performance **and** responsiveness, not only throughput.
- A direct DuckDB `relation.to_arrow_reader` baseline separated from the GeoDuck→QGIS overhead.
- Do not use `fetchall()` of all rows in production tests.
- Inspect memory peak and event rate; invalidate runs with massive swapping or an external process saturating the disk.

## 6. Performance gates
Do not set universal targets of millions of rows/s without data. Initially:
- 0 crashes, 0 silently omitted rows, 0 incomplete layers published.
- Cancellation accepted at the next defined safe point; the observed latency is published.
- On a fixed machine/control, a median regression greater than 20 % in transfer time requires investigation/justification or a rollback of the change. Do not mix measurements between different hardware or QGIS versions.
- The RAM budget per dataset size must be documented; if the available RAM is exceeded, abort with a report, do not promise unlimited loading.
- Reference values are added to the repository with the evidence of the first E2E gate.

## 7. Results and artefacts
Keep `json`/`csv` metrics, commit, fixture files, environment, evolution charts and comparison by QGIS 3/4. A benchmark without the number of repetitions, version and hardware does not support a technical decision.



---

<a id="chapter-18"></a>

## CHAPTER 18 — `docs/roadmap.md`

# GeoDuck — Alpha roadmap by phases and tentative versions

**Base date:** 2026-11-01 · **Status:** a proposal approved by gates, **with no committed dates**.

## 1. Version policy
Use SemVer with a PEP 440 compatible pre-release suffix in Python for release documentation (`0.1.0a1`, `0.1.0a2`, ...); Git/GitHub can tag `v0.1.0a1`. This convention means **Alpha**, even when features are already useful.

Do not jump to beta/RC/1.0.0 for completing a list: stable needs long evidence of compatibility, installation, security, performance, edge cases and real experience. `0.10.0a1`, `0.11.0a1`, etc. are allowed if needed.

Each gate closes only when the relevant e2e tests pass and its acceptance document is approved. A release can have several alpha patches before moving on.

## 2. Milestones
| Phase / release | Verifiable result | P0 requirements | Exit gate |
|---|---|---|---|
| G0 · `v0.1.0a1` Foundation | the plugin opens the dock, diagnostics and an in-memory session | GD-BOOT-*, GD-SES-001 | anchor QGIS 3/4 load; duckdb/arrow/spatial validated |
| G1 · `v0.2.0a1` Connections | RO/RW file, catalog, ATTACH/DETACH through the UI | GD-SES-002..005 (of GD-SES-003, only the UI), GD-CAT-001 | real lock release and consistent temporary objects; session invalidation reported only once (INV-1..INV-5) |
| G2 · `v0.3.0a1` SQL Execution | mixed scripts, results and previews; ATTACH/DETACH from SQL reconciled with the UI | GD-SQL-001..006, GD-SES-003 (SQL part) | 2 SELECT and CREATE correct; no DML re-run |
| G3 · `v0.4.0a1` QGIS Bridge | flat table and one geometry in three modes: Memory, Snapshot (GeoPackage `/vsimem`) and editable Connected (ADR-0012) | GD-BRD-001..012 | first useful E2E Alpha; the three modes meet AT-BRD-001..012; Memory and Snapshot intact after DETACH |
| G4 · `v0.5.0a1` Spatial Confidence | multi-geometry, CRS, mixed/invalid geometries | GD-SPA-001..004 | explicit selection; correct CRS; no losses |
| G5 · `v0.6.0a1` Workspace UX | one workspace with two presentations: own window (default) and docked panel (ADR-0013, issue #49) | GD-UX-001..008 | AT-UX-001..015; the three G3/G4 loads in both modes; switching without losing state or repeating operations |
| G6 · `v0.7.0a1` SQL Professional | columns in the explorer, autocompletion, editor tabs, session history, «Explain»; interface in English (#68) | GD-CAT-002, GD-SQL-007, GD-I18N-001 | AT-CAT-002, AT-SQL-007..010, AT-I18N-001; G0–G5 regressions; keyboard, Qt 5 and Qt 6 |
| G7 · `v0.8.0a1` Notebook | notebooks of SQL cells in the same workspace: each cell with its database, its result and «Load into QGIS ▾» (decision of 2026-11-03); export and save `.sql` notebooks with a recovery copy | GD-NB-001..008 | AT-NB-001..012; G0–G6 regressions |
| G8 · `v0.9.0a1` QGIS → DuckDB | send QGIS layers (or their selection) to DuckDB tables with geometry and CRS; all or nothing (ADR-0015) | GD-IMP-001..007 | AT-IMP-001..008; speed measured and published; G0–G7 regressions |
| G9 · `v0.10.0a1` Workspace Pro | a new TablePlus-like database administration interface, with Qt Widgets and its own design system (ADR-0016): table and query tabs, Ctrl+K, recent and favourites, unified «Copy»; no notebooks | GD-WSP-001..012 | AT-WSP-001..012; approved screenshots; G0–G8 regressions |
| G10 · `v0.11.0a1` Performance | measurement bench, robust cancellation, bounded memory, an interface without freezes, stress, results and tables on demand with continuous scrolling (performance-spec) | GD-BRD-003, GD-QA-001, GD-PERF-001..010 | AT-PERF-001..010; baseline and stress without crashes; G0–G9 regressions |
| G11 · `v0.12.0a1` Reliability & Distribution | clean installation, recovery, hardening | GD-SEC-001, GD-COMP-001, GD-CFG-001 | certified Windows/QGIS matrix |
| G12 · `v0.13.0a1` Public Alpha | external feedback, documentation, reproducible issues | consolidated coverage | E2E tests, release checklist, known issues |
| G13+ · `v0.14.0a1` ... | evolving Alpha | by decision | no beta or stable date |

## 3. Critical dependencies/gates
- **Decision 2026-11-01:** ATTACH/DETACH written in SQL move from G1 to G2; G1 does not include a provisional SQL editor.
- **Spike G0-A**: validate QGIS 3.44/4.2 + DuckDB 1.5.x and 2.x + PyArrow + Spatial on Windows; without it, do not claim the MVP is feasible.
- **Spike G0-B**: check the SQL editor in PyQGIS3/4 bindings, choose a single main implementation with a fallback if needed.
- **Spike G2-A**: multi-statement in DuckDB 1.5.x/2.x and policy for `RETURNING`/re-runnable SELECT.
- **Spike G3-A**: real memory limits and the worker→main handoff with RecordBatch.
- **Spike G4-A** (reduced, decision 2026-11-02): only unproven compatibilities — Z/M and collections through GeoArrow in QGIS 3.34/4.x, WKB header and `ST_GeomFromWKB` without `spatial` in DuckDB 1.5/2.0, `makeValid` in QGIS 3.34/4.x, cost of the type sample. Typed CRS and axis order are already proven (C4, F-10/F-14, AX).
- **Decision 2026-11-02:** G5 · Workspace UX (issue #49) comes before SQL Professional; the following phases move by one (SQL Professional G6, Performance G7, Reliability & Distribution G8, Public Alpha G9). Issue #68 (English) moves to `v0.7.0a1` with the same scope. G6 starts from the G5 workspace: the advanced editor is integrated into `WorkspaceContent`, without creating shells again.
- **Decision 2026-11-02 (G6 scope):** G6 includes columns in the explorer (GD-CAT-002), autocompletion, several editor tabs, session history inside the log, «Explain» and the interface in English (#68). SQL formatting, history on disk, search and replace, snippets and `EXPLAIN ANALYZE` move to GD-SQL-008, with no phase assigned.
- **Decision 2026-11-03:** G7 · Notebook comes before Performance; Performance moves to G8, Reliability & Distribution to G9, Public Alpha to G10. Inspired by the DuckDB UI (cell notebooks), but native in Qt and on the single session: the DuckDB UI is not embedded (a non-free interface, downloaded from the internet, an unauthenticated HTTP server and outside the worker; ADR-0006, ADR-0011).
- **Decision 2026-11-05:** G8 · QGIS → DuckDB (ADR-0015) and G9 · Workspace Pro come before Performance; Performance moves to G10, Reliability & Distribution to G11, Public Alpha to G12. Order A: first QGIS → DuckDB, which does not depend on the new interface; dragging layers to the sidebar comes with G9.
- **Decision 2026-11-05 (G9 direction):** a modern and minimalist TablePlus-like database administration interface: sidebar with recent, favourites and databases; table tabs (data with filter chips, sort, paging, search, «Structure», row detail) and query tabs (editor and result); Ctrl+K to open tables and actions; notice with «Open»/«Undo». G7 notebooks are retired (saved `.sql` files open as a query). Double click on a table opens its data tab. Editing cells in the grid comes later.  (screens 1–3); its SPEC is written in G9's E0.
- **Decision 2026-11-05 (G9 technology and scope):** an interface **new from scratch**, not a fix of the current one; Qt Widgets with its own design system, without a web engine (ADR-0016, after evaluating Svelte + Qt WebEngine and QML). «Load into QGIS» with two options: «Copy» (Fast copy inside; In-memory copy only as an automatic fallback) and «Connected». A global «Reproject to…» in the send. Principle: tremendous ease without losing detail, with screenshots approved before building each screen. Nine deliveries (E0, E0b, E1–E7).
- **Spike G8-A:** speed of the general path (QGIS → Arrow → DuckDB) with 100 thousand and 1 million features in QGIS 3.34 and 4.2; `ST_SetCRS` with custom CRS (PROJJSON/WKT2) without `spatial`; GeoParquet with `read_parquet` without `spatial`; selection of a Connected layer as a list of identifiers; reading `QgsVectorLayerFeatureSource` in a `QgsTask` with the ogr, postgres, memory and delimitedtext providers.
- **Spike G10-A** (formerly G8-A, G7-A and G6-A): a compatible and safe DuckDB cancellation mechanism, real measurements.

## 4. Minimum capability of a useful Alpha
From **v0.4.0a1**: open the plugin → DuckDB session → ATTACH a file → SELECT → select a result → load a table or geometry into QGIS → DETACH → the layer stays. A load demo without integrity tests does not pass the gate.

## 5. Condition of each delivery
- Contract and specifications updated.
- Tests linked by ID pass (or a limitation clearly documented and accepted).
- Release notes with exact compatibility, risks and changes.
- No performance promises without a benchmark, and no compatibility promises without a real run.
- No feature outside its phase without an issue, a dependency analysis and a decision.

## 6. Later stable
This roadmap does not propose v1.0.0. Before starting an eventual beta, evaluate: API maturity, absence of data corruption, widely tested QGIS3/4 compatibility, a reliable installer, resilient cancellation and errors, experiences of external users, support/maintenance and reviewed security.

## Cross-cutting version rule
From the first spike, acceptance criteria require DuckDB **1.5.4+** (before 1.5.0+; #154), with representative tests of both 1.5.x and 2.x. No stage can be declared finished if it only works in 2.x and fails a certified 1.5.x combination.



---

<a id="chapter-19"></a>

## CHAPTER 19 — `docs/implementation-handoff.md`

# GeoDuck — Working contract for the implementer

**Architecture/specification, implementation and product/release approval are separate roles.** Releases, tags and merges belong to the project lead.

## 1. Starting instruction
> Implement GeoDuck only according to `README.md`, `docs/product-spec.md`, `docs/architecture.md`, `specs/*.md`, `qa/*.md` and `docs/roadmap.md`. Before writing features, run spikes G0-A/G0-B and produce a verifiable compatibility report on Windows/QGIS3/QGIS4. Do not rewrite the product as a web app or a server. Do not add an SQL dialect. Keep the GeoDuck→QGIS boundary.

## 2. Golden rule
**DuckDB processes; GeoDuck transfers; QGIS manages.** Delivered layers are native QGIS memory layers, with no live dependency or later management by GeoDuck.

## 3. Implementation order
1. Prepare the minimal QGIS structure, metadata, tests, dock UI and environment diagnostics.
2. Integrate the `:memory:` root session and the owner worker without a global connection.
3. Main connection through `ATTACH` RO/RW, synchronized explorer, real `DETACH` and a lock test.
4. Native script parser, ordered execution, bounded previews, a result per statement.
5. Batched Arrow bridge and PyQGIS conversion on the main thread with atomicity.
6. Spatial multi-geometry + CRS + errors.
7. Professional SQL editor and refined UX.
8. Cancellation/benchmark/packaging/hardening.

## 4. Implement without inventing
- Do not invent a `con.execute().to_arrow_reader()` streaming path (relations come first).
- Do not use Qt widgets or `QgsProject`/`QgsVectorLayer` inside the worker.
- Do not run DML/DDL or a whole script again when loading a result.
- No auto-reconnect after `DETACH`.
- Do not materialize all rows to pandas or `fetchall()`.
- Do not assume a default CRS.
- Do not publish partial layers or confuse a preview with a full result.
- Do not lower DuckDB below 1.5.4 (before 1.5.0; #154); every API used must have a tested path for DuckDB 1.5.x and 2.x.
- Do not declare «QGIS 3/4 compatible» without a test on both.

## 5. PR contract
Each PR reports: `version/phase`, summary, GD-* IDs, AT-* evidence, risks, UI screenshots when applicable, dependency changes and alternatives evaluated. A failing test or a real limitation is documented, not hidden.

ADRs are mandatory when changing: the root session, the Arrow API, who owns layers, memory→live provider, extension security, threading, a technology dependency or the multi-statement strategy.

## 6. Definition of Done
- Acceptance criteria met.
- Relevant unit/integration/E2E tests passed with evidence.
- No silent data loss, partial layers, active resources after DETACH or Qt manipulation on a secondary thread.
- Docs/README/roadmap updated.
- No unjustified dependencies; reproducible installation.
- Merge by the project lead according to the project rules; do not assume privileges.

## 7. Questions that must be raised
Product changes, accepting incompatible degradations, dropping QGIS3/4 or DuckDB2, new engines, persistent caches/sensitive SQL history, a server architecture, new scopes (dashboards/URL/live layers), beta/stable date.

## 8. First deliverable requested
A G0-A/G0-B report with a table of real environments, import commands/evidence, Arrow/Spatial working, PyQGIS memory, SQL editor and a Windows packaging recommendation, plus a minimal `metadata.txt` and a smoke test; **without** first building a giant untested architecture.

## Mandatory scope update
The implementation must support **DuckDB 1.5.4** as the minimum (before 1.5.0; #154) and keep tested compatibility with DuckDB 2.x. Coding an unconditional dependency on a 2.x-only API without an equivalent adaptation and test for 1.5.x is forbidden.



---

<a id="chapter-20"></a>

## CHAPTER 20 — `docs/references.md`

# GeoDuck — Official technical sources consulted

**Date consulted and specification cutoff:** 2026-11-01. The official documentation of QGIS, DuckDB and Apache Arrow comes first. The references are sources for implementing; the `GD-*` requirements are product decisions.

| Ref | Topic and use | URL |
|---|---|---|
| REF-01 | QGIS releases 4.2.3 / 3.44.15 | https://github.com/qgis/QGIS/releases |
| REF-02 | QGIS installation guide and versions | https://qgis.github.io/QGIS-Website/resources/installation-guide/ |
| REF-03 | Migrating plugins to QGIS 4 and qgis.PyQt | https://plugins.qgis.org/docs/migrate-qgis4 |
| REF-04 | PyQGIS cookbook, memory layer | https://github.com/qgis/QGIS-Documentation/blob/master/docs/pyqgis_developer_cookbook/vector.rst |
| REF-05 | PyQGIS cookbook, tasks/threads | https://documentation.qgis.org/testing/en/docs/pyqgis_developer_cookbook/tasks.html |
| REF-06 | DuckDB 2.0 Python API/migration | https://duckdb.org/docs/2.0/clients/python/migration |
| REF-07 | DuckDB 2.0 Relational API | https://duckdb.org/docs/2.0/clients/python/relational_api |
| REF-08 | DuckDB 2.0 Arrow export | https://www.duckdb.org/docs/2.0/guides/python/export_arrow |
| REF-09 | DuckDB ATTACH/DETACH | https://duckdb.org/docs/current/sql/statements/attach |
| REF-10 | DuckDB 2.0 Python DB-API and cursors | https://duckdb.org/docs/2.0/clients/python/dbapi |
| REF-11 | DuckDB GEOMETRY types, CRS | https://duckdb.org/docs/current/sql/data_types/geometry |
| REF-12 | DuckDB spatial functions ST_AsWKB | https://duckdb.org/docs/current/core_extensions/spatial/functions |
| REF-13 | DuckDB extension security | https://duckdb.org/docs/current/operations_manual/securing_duckdb/securing_extensions |
| REF-14 | Apache Arrow/PyArrow installation | https://arrow.apache.org/docs/python/install.html |
| REF-15 | PyPI official DuckDB packages | https://pypi.org/project/duckdb/2.0.0/ |
| REF-16 | PyPI official PyArrow packages | https://pypi.org/project/pyarrow/ |

## Notes on rigour
1. DuckDB 1.5.x and 2.x can differ in the behaviour of Arrow readers and sessions. Test locking, cancellation and concurrency for each version and isolate differences in a minimal adapter.
2. DuckDB 1.5+ has geometries with a typed CRS; do not repeat old documentation as if every GEOMETRY lacked a CRS.
3. Official pages change: record the commit, version or date when an API changes; the code must be tested against really pinned dependencies.
4. Apache Arrow can provide wheels for a Python version whose official compatibility text is not updated yet. The import + ABI test in QGIS's Python decides real compatibility.
5. The QGIS release list only proves that the binary exists; it does not prove GeoDuck working there.

| REF-16 | DuckDB 1.5 Relational API | https://duckdb.org/docs/1.5/clients/python/relational_api |
| REF-17 | DuckDB Geometry and v1.5 storage compatibility | https://duckdb.org/docs/stable/sql/data_types/geometry |

