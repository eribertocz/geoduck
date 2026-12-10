# What's new

## 1.1.0

- **♥ Support GeoDuck** in **? › About**: GeoDuck is free; if it helps your work, you can support it on GitHub
  Sponsors. It is only a link, never a popup.

## 1.0.0

- **First stable release.** Thank you to everyone who tried the previous versions.
- The «active» badge reads well in the dark theme.

## 1.0.0rc2

- GeoDuck follows the QGIS dark theme on Windows too.

## 1.0.0rc1

- **Release candidate for 1.0.0**: no new features. If something does not work,
  [report it](report-a-problem.md).
- [How to install DuckDB](faq.md#install-duckdb), step by step.

## 0.13.0a2

- Fixes for the plugins.qgis.org review; no changes in what you see.

## 0.13.0a1

- **GeoDuck is open source**: the code and this guide are public on GitHub.
- **Filters are SQL as they are**: write `IS NULL` or `IS NOT NULL` in a column's filter box; nothing is
  translated.
- **Diagnostics follows the QGIS language** in every line.

## 0.12.0a1

- **If DuckDB crashes**, GeoDuck explains it and "Restart GeoDuck" opens your databases again.
- **Asks before deleting data** written in the editor (`DROP`, `TRUNCATE`, `DELETE` or `UPDATE` without
  `WHERE`) and before installing an extension that is not official DuckDB.
- **Recent databases** on the start page and in **+ › Open recent**: one click and you are back at work.
- **Unsaved queries are not lost** when QGIS closes: they come back with ● next time.
- **Nothing of GeoDuck stays in the temporary folder**, not even if QGIS closed suddenly.
- **If DuckDB is missing**, Diagnostics shows the exact command to install it.
- **Tested on Windows 11** with QGIS 4.2.3.

## 0.11.0a1

- **Spatial index** from a table's right-click menu.
- **The spatial extension is loaded** at start.
- **Connected layers that are never orphaned**: when a project opens, GeoDuck starts and opens its databases.
- **Engine errors as they are**, with their fix when there is one.
- **Export with progress** and cancel without half-written files.
- Faster: catalog in parts, Connected layers and an interface without pauses.
- **Ctrl+Enter runs everything** (or the selection); **Ctrl+Shift+Enter**, the marked statement.
- **Copy the whole result** from Export ▾ (TSV or CSV) and **Filter ▸** with more conditions on right-click.
- **DuckDB 1.5.4 or later.**
- **A button on the map** while the window is minimized: one click and GeoDuck is back.
- **Refined logo** and new icons.
- **Delete a table or view** from the explorer's right-click menu.
- This guide, inside the plugin.
