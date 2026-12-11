# GeoDuck

**DuckDB in QGIS: spatial SQL and layers in both directions.**


> **Status: stable (`1.1.1`).** Install it from **Plugins › Manage and Install Plugins** in QGIS. Found a
> problem? [Report it](https://github.com/eribertocz/geoduck/issues/new/choose).

GeoDuck is a desktop plugin for **QGIS 3 and QGIS 4**, written in Python, that brings **DuckDB** to QGIS.

- **SQL queries** in a modern editor, with results you can scroll through even with millions of rows.
- **From DuckDB to QGIS:** load any table or result as a **Copy** (the data moves into QGIS and no longer
  depends on DuckDB) or as **Connected** (QGIS reads straight from DuckDB without copying, and edits are saved
  in DuckDB).
- **From QGIS to DuckDB:** project layers and files (GeoPackage, Shapefile, Parquet, CSV…) with one click or by
  dragging them.
- **Export** to the usual formats, always through DuckDB.
- **Safe by design:** GeoDuck never installs, loads or changes other people's packages, extensions or settings
  without asking ([ADR-0011](spec/docs/adr/0011-coexistence-with-other-duckdb-plugins.md)); it only installs
  DuckDB's official `spatial` extension.

## Versions

| Version | Scope | Status |
|---|---|---|
| `0.11.0a1` — Performance | On-demand results, cancel anything, bounded memory, no UI freezes, spatial index, built-in user guide ([measured numbers](docs/performance.md)) | Published (pre-release) |
| `0.12.0a1` — Reliability & distribution | Crash recovery, safety prompts, recent databases, clean uninstall, tested on Windows | Published (pre-release) |
| `0.13.0a2` — Public Alpha | Public repository, guide online, filters as plain SQL, plugins.qgis.org | Published (pre-release) |
| `1.0.0rc2` — Release candidate | Issue templates, security policy, install guide, dark theme on Windows | Published (pre-release) |
| `1.0.0` — Stable | First stable release; `1.0.x` for fixes, `1.x` for new features | Published |
| `1.1.0` | «♥ Support GeoDuck» link in About | Published |
| `1.1.1` | Passes the plugins.qgis.org Qt6 check | Ready, pending release |

The full roadmap is in [`spec/docs/roadmap.md`](spec/docs/roadmap.md); published versions are in
[Releases](https://github.com/eribertocz/geoduck/releases). What changed in each version:
[`CHANGELOG.md`](CHANGELOG.md).

## Requirements

GeoDuck uses **the Python interpreter that comes with QGIS**; it never requires or imposes an external Python.

| Package | Requirement | License |
|---|---|---|
| QGIS | **3.34 or later** (3.x and 4.x) | GPL |
| `duckdb` | `>= 1.5.4` (1.5.x and 2.x supported) | MIT |
| `pyarrow` | On Windows, the one that ships with QGIS; otherwise see [`compat/matrix.toml`](compat/matrix.toml) | Apache-2.0 |

The Python packages are **not** bundled in the plugin ZIP: the official QGIS plugin repository does not allow
binaries. If something is missing, **GeoDuck › Diagnostics** says exactly what and how to fix it; GeoDuck never
installs anything on its own. On Windows, from the QGIS Python console (ADR-0017):
`!pip install --user --no-deps duckdb==2.0.0`, then restart QGIS.

## Compatibility

Declared compatibility ≠ tested compatibility. The CI runs every change on QGIS 3.34, 3.40, 3.44 and 4.2 with
DuckDB 1.5.x and 2.x (Linux). Windows certification results are recorded in
[`compat/matrix.toml`](compat/matrix.toml).

## User guide

The guide ships inside the plugin: press **F1** or **?** in GeoDuck. It works offline. It is also online at
[eribertocz.github.io/geoduck](https://eribertocz.github.io/geoduck/). Sources: [`docs/guide/`](docs/guide/).

## Contributing

Bug reports and ideas are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) first.

## Repository layout

| Path | Contents |
|---|---|
| `geoduck/` | The QGIS plugin package (what goes into the ZIP) |
| `tests/` | `unit/`, `engine/` (real DuckDB), `qgis/` (real PyQGIS), `architecture/` |
| `spec/` | The approved, **normative** specification |
| `docs/` | User guide, licensing, performance |
| `compat/` | Versioned compatibility matrix |
| `tools/` | ZIP build, environment checker, plugins.qgis.org checks, benchmarks |

## License

GeoDuck is released under the **GNU General Public License v2.0 or later** (`GPL-2.0-or-later`). See
[`LICENSE`](LICENSE) and the dependency analysis in [`docs/licensing.md`](docs/licensing.md).

DuckDB is a trademark of the DuckDB Foundation. GeoDuck is an independent community project.

## Support

GeoDuck is free and stays the same for everyone. If it helps your work, you can
[support it on GitHub Sponsors](https://github.com/sponsors/eribertocz) ♥
