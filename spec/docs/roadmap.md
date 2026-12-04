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
