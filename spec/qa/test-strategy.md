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
