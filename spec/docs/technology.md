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
