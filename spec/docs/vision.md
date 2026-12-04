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
