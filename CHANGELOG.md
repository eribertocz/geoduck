# Changelog

All notable changes to GeoDuck. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow PEP 440 (`1.0.0rc1`, `1.0.0`), Git tags `v1.0.0rc1`. From 1.0.0 on, versions follow Semantic
Versioning: `1.0.x` for fixes, `1.x.0` for new features.

## [1.1.1] — 2026-12-10

### Fixed
- Passes the plugins.qgis.org Qt6 check: geometry validation uses `Qgis.GeometryValidationEngine.Geos`
  (QGIS 3.22+) instead of the old `QgsGeometry.ValidatorGeos` fallback.

## [1.1.0] — 2026-12-10

### Added
- «♥ Support GeoDuck» at the end of the links in About: an optional link to GitHub Sponsors. GeoDuck never
  shows it anywhere else and stays the same for everyone.

### Changed
- The 1.0.0 notes say «query tabs» (the notebook was replaced in 0.10) and that the guide is in English.

## [1.0.0] — 2026-12-09 · Stable

First stable release. GeoDuck brings DuckDB to QGIS: SQL editor with query tabs, tables of any size, load into QGIS
as a copy or a connected layer, send QGIS layers and files to DuckDB, export, spatial index, a built-in user guide,
and an interface in English and Spanish. It is no longer marked experimental in the QGIS plugin repository.

### Fixed
- The «active» badge in the sidebar reads well in the dark theme.

## [1.0.0rc2] — 2026-12-09 · Release candidate

### Fixed
- On Windows, GeoDuck's window stayed light with the QGIS «Night Mapping» theme (Qt's native style gives
  widgets the system's light palette): GeoDuck now reads the active QGIS theme's own palette.

## [1.0.0rc1] — 2026-12-07 · Release candidate

### Added
- Issue templates for bug reports and feature requests, and `SECURITY.md` with private reporting.
- The guide explains how to install DuckDB step by step (FAQ).

## [0.13.0a2] — 2026-12-07 · Public Alpha

### Fixed
- Passes the plugins.qgis.org security scan, which now blocks on Bandit B101 and B608: no `assert` in the
  plugin, and the SQL builders (identifiers always quoted) are marked as reviewed. `tools/check_plugin.py`
  treats every Bandit finding as critical.

### Changed
- `metadata.txt` no longer has the deprecated `supportsQt6`; QGIS 4 support comes from
  `qgisMaximumVersion=4.99` (plugins.qgis.org).

## [0.13.0a1] — 2026-12-06 · Public Alpha

### Added
- First public release: open source repository and the user guide online on GitHub Pages.

### Changed
- Column filters are SQL as they are and are never translated: empty values are `IS NULL` / `IS NOT NULL`
  (text columns also `= ''`), conditions are joined with `AND` and excluded with `NOT (…)`. The words
  `empty` / `vacío` are no longer accepted.
- The user guide is in English only.

### Fixed
- Diagnostics showed «Executable», «Platform», «Result» and «unknown» untranslated, and a repaired copy was
  always named «(reparada)»; they now follow the QGIS language.

 — 2026-11-30 · Reliability & distribution

### Added
- If DuckDB crashes, GeoDuck explains what happened and **Restart GeoDuck** opens your databases again (same
  mode, same active database); **Copy the error** for bug reports.
- GeoDuck asks before running SQL that deletes data (`DROP`, `TRUNCATE`, `DELETE` or `UPDATE` without `WHERE`)
  and before installing an extension that is not official DuckDB.
- **Recent databases** (up to 5; only name, path and mode are stored) on the start page and in
  **+ › Open recent**. A favorite or a tab of a closed recent database opens it by itself.
- Unsaved queries that never had a file are kept when QGIS closes and come back with ● next time.
- If DuckDB is missing or too old, **Diagnostics** shows the exact command to install it (ADR-0017); GeoDuck
  never runs it.
- `tools/check_plugin.py`: the same security checks as plugins.qgis.org (Bandit, detect-secrets, Flake8, file
  analysis), also in the CI.

### Fixed
- Nothing of GeoDuck stays in the temporary folder after closing QGIS; folders left by a QGIS that closed
  suddenly are removed the next time a session starts.
- Windows: a database open in another program is recognized as locked whatever the Windows language; the
  editor no longer inserts `\r\n` when moving or duplicating lines; dropped files show `C:\…` paths.

### Compatibility
- Tested on Windows 11 with OSGeo4W QGIS 4.2.3, Python 3.12, DuckDB 2.0.0: environment check passed and
  1689 of 1697 tests. Full certification (visual review, DuckDB 1.5.x) comes later.

### Known issues
- Sending a large QGIS layer to DuckDB is slower on Windows than on Linux (measured on a Surface Pro 8);
  under study.

## 0.11.0a1 — 2026-11-29 · Performance

### Added
- Spatial index from a table's right-click menu; the spatial extension is loaded at start.
- Tables and results of any size with continuous scrolling; an expensive query is saved once, and scrolling,
  sorting, filtering or exporting never re-run it.
- Export with progress and **Cancel** without half-written files.
- Copy the whole result from **Export ▾** (TSV or CSV) and **Filter ▸** with 11 conditions on right-click.
- Delete a table or view from the explorer's right-click menu, with a warning about Connected layers.
- A GeoDuck button on the map while the window is minimized; refined logo and new icons.
- User guide in English and Spanish inside the plugin (F1, **?**), also offline.
- Benchmark and 1-hour stress test; the CI compares the performance of every change.

### Changed
- Connected layers are faster and are never orphaned: when a project opens, GeoDuck starts and opens their
  databases.
- Engine errors are shown as they are, with their fix when there is one.
- **Ctrl+Enter** runs everything (or the selection); **Ctrl+Shift+Enter**, the statement at the cursor.
- Requires DuckDB 1.5.4 or later.

## 0.10.0a1 — 2026-11-12 · Workspace Pro

### Added
- New interface, in its own window or as a panel: sidebar, table and query tabs, **Ctrl+K** to find any table or
  action, light and dark themes following QGIS.
- Table tab for tables with millions of rows: sorting, filters, search, row detail, **Structure** and **View
  SQL**.
- **Load into QGIS ▾**: Copy or Connected in one click, with more options for geometry, reprojection and
  geometry types.
- Drag in both directions: QGIS layers onto a database, and GeoDuck tables onto the map.
- Execution history, a notice to roll back a failed transaction, and clear explanations when DuckDB or PyArrow
  is missing.

### Removed
- The previous interface (explorer, tabbed editor and cell notebooks).

## 0.9.0a1 — 2026-11-06 · QGIS → DuckDB

### Added
- **Send to DuckDB…** for vector layers and **Import QGIS layers…**: one or more layers (or their selection)
  become DuckDB tables with geometry and CRS, in a single transaction.
- A per-layer preview of what will happen; progress with **Cancel**; a final notice with **Open** and
  **Undo**.

## 0.8.0a1 — 2026-11-04 · Notebook (includes SQL Professional)

### Added
- SQL cell notebooks, export to CSV or (Geo)Parquet, saving and opening `.sql` files with autosave and recovery.
- Columns in the explorer, autocompletion and English/Spanish interface following the QGIS language.

## 0.6.0a1 — 2026-11-03 · Workspace UX (includes Spatial Confidence)

### Added
- GeoDuck opens in its own window and can be docked into QGIS without losing the session.
- Several geometry columns, WKB/WKT columns, correct CRS, mixed geometries split by type, geometry diagnosis and
  repair in a copy.

## 0.4.0a2 — 2026-11-02

### Fixed
- The Connected layer did not open in QGIS 3.34–3.38; the quick copy received a wrong CRS in QGIS 3.34.

## 0.4.0a1 — 2026-11-02 · QGIS Bridge

### Added
- **Load into QGIS** as a memory copy, a quick copy (GeoPackage in `/vsimem`) or a layer connected to DuckDB,
  with on-demand paging and atomic editing.

## Earlier milestones (not published)

- `0.3.0a1` SQL execution · `0.2.0a1` connections · `0.1.0a1` foundation (dockable panel, diagnostics, in-memory
  DuckDB session).

[1.1.1]: https://github.com/eribertocz/geoduck/releases/tag/v1.1.1
[1.1.0]: https://github.com/eribertocz/geoduck/releases/tag/v1.1.0
[1.0.0]: https://github.com/eribertocz/geoduck/releases/tag/v1.0.0
[1.0.0rc2]: https://github.com/eribertocz/geoduck/releases/tag/v1.0.0rc2
[1.0.0rc1]: https://github.com/eribertocz/geoduck/releases/tag/v1.0.0rc1
[0.13.0a2]: https://github.com/eribertocz/geoduck/releases/tag/v0.13.0a2
[0.13.0a1]: https://github.com/eribertocz/geoduck/releases/tag/v0.13.0a1
