# GeoDuck — ADR log

| ADR | Status | Decision |
|---|---|---|
| [ADR-0001](0001-session-root-memory.md) | Accepted for Alpha | DuckDB root in memory, files through ATTACH |
| [ADR-0002](0002-ownership-boundary.md) | Accepted for Alpha; amended by ADR-0012 | Native QGIS layers delivered without a live link (Memory and Snapshot) |
| [ADR-0003](0003-arrow-qgis-bridge.md) | Accepted; amended by ADR-0012 | Relations + batched Arrow as the common read source |
| [ADR-0004](0004-sql-execution.md) | Accepted for Alpha | Full SQL and results per statement, safe replay |
| [ADR-0005](0005-compatibility-alpha.md) | Accepted subject to tests | Tested support for QGIS 3 and 4, Windows first and a long Alpha |
| [ADR-0006](0006-connection-ownership.md) | Accepted (2026-11-01) | Exclusive ownership of the connection, serial queue and life cycle of Arrow readers |
| [ADR-0007](0007-cancellation-interrupt.md) | Accepted (2026-11-01) | `interrupt()` only in verified versions; an unrecoverable connection is invalidated; transaction check before reusing it |
| [ADR-0008](0008-geoarrow-geometry-transport.md) | Accepted (2026-11-01) | Geometry and CRS with the native GeoArrow export (`geoarrow.wkb` + PROJJSON); no imposed `ST_AsWKB` or extra extensions |
| [ADR-0009](0009-pyarrow-selection-by-matrix.md) | Accepted (2026-11-01) | PyArrow ≥ 18.1.0; the one bundled with QGIS first; real matrix |
| [ADR-0010](0010-package-boundaries.md) | Accepted (2026-11-01) | Packages and import boundaries checked by tests |
| [ADR-0011](0011-coexistence-with-other-duckdb-plugins.md) | Accepted (2026-11-01) | Coexistence with other DuckDB plugins; no silent changes |
| [ADR-0012](0012-three-load-modes.md) | Accepted (2026-11-02) | Three load modes: Memory, Snapshot (GeoPackage in `/vsimem`) and Connected (editable PyQGIS provider) |
| [ADR-0015](0015-qgis-to-duckdb.md) | Accepted (2026-11-05) | Send QGIS layers to DuckDB as a one-off copy, all or nothing, without `spatial` |
| [ADR-0013](0013-single-workspace-dual-presentation.md) | Accepted (2026-11-02) | A single workspace with two presentations: own window (default) and docked panel |
| [ADR-0016](0016-workspace-pro-qt-widgets.md) | Proposed (2026-11-05) | Workspace Pro: new interface with Qt Widgets and its own design system, no web engine |
| [ADR-0014](0014-notebooks-on-disk.md) | Accepted (2026-11-03) | Notebooks on disk: a `.sql` file chosen by the user (with autosave) and a recovery copy in the profile, on by default |
| [ADR-0017](0017-duckdb-install-method.md) | Accepted (2026-11-30) | DuckDB in the *user site* (`pip --user --no-deps`), only `duckdb`; Diagnostics shows the command, GeoDuck does not run it |

ADRs record decisions and trade-offs. Changes that affect compatibility, layer ownership or security need a new one, not a silent edit of the history.
