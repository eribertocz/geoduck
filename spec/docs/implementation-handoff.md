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
