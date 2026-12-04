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
