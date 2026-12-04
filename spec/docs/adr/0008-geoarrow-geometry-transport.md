# ADR-0008: geometry and CRS transport with the native GeoArrow schema

**Status:** Accepted (architect's ruling, 2026-11-01)
**Implementation phase:** G3 (one geometry) and G4 (several)

## Context

`spatial-spec` §5 asks to build an SQL projection with `ST_AsWKB(...)` to transport the geometry. The G0
audit (F-10) showed that:

- When reading a relation with `to_arrow_reader()`, DuckDB 1.5.0+ exports `GEOMETRY` columns as `binary`
  fields with the `geoarrow.wkb` extension and the CRS in PROJJSON inside `ARROW:extension:metadata`.
- `ST_AsWKB(geom)` produces `binary` **without** that metadata: it drops the CRS.
- `QgsCoordinateReferenceSystem.createFromUserInput(<PROJJSON>)` rebuilt `OGC:CRS84` in QGIS 3.44 and 4.2
  (`createFromString` failed).

## Decision

1. For `GEOMETRY` columns, GeoDuck reads the relation as it is and uses the GeoArrow metadata of the Arrow
   schema as the primary source of type and CRS. It does not add SQL conversions that drop metadata.
2. CRS resolution follows the order of `spatial-spec` §4, where «CRS attached to the type» comes from the
   GeoArrow PROJJSON. A column without CRS (`metadata = {}`) is still «unknown CRS»; EPSG:4326 is never
   assumed.
3. `ST_AsWKB` stays only as an explicit alternative for spatial types DuckDB does not export as GeoArrow,
   and it is documented that it loses the CRS.
4. The read uses `to_arrow_reader()`, not `to_arrow_table()` (F-04 in 1.5.0–1.5.3).
5. `ST_AsWKB` is not imposed and no extra extension or package is added (e.g. `duck_geoarrow`): the
   GeoArrow export DuckDB already does is enough (ruling of 2026-11-01).

## Consequences

- Pro: the CRS is kept end to end and rewriting the user's SQL is avoided.
- Con: we depend on the GeoArrow metadata format; covered with tests per DuckDB version.

## Verification

G3/G4 tests: column with CRS (`OGC:CRS84`, EPSG with spatial), without CRS, two columns, nulls; comparison
of the resulting CRS in QGIS 3 and 4.
