# GeoDuck — Official technical sources consulted

**Date consulted and specification cutoff:** 2026-11-01. The official documentation of QGIS, DuckDB and Apache Arrow comes first. The references are sources for implementing; the `GD-*` requirements are product decisions.

| Ref | Topic and use | URL |
|---|---|---|
| REF-01 | QGIS releases 4.2.3 / 3.44.15 | https://github.com/qgis/QGIS/releases |
| REF-02 | QGIS installation guide and versions | https://qgis.github.io/QGIS-Website/resources/installation-guide/ |
| REF-03 | Migrating plugins to QGIS 4 and qgis.PyQt | https://plugins.qgis.org/docs/migrate-qgis4 |
| REF-04 | PyQGIS cookbook, memory layer | https://github.com/qgis/QGIS-Documentation/blob/master/docs/pyqgis_developer_cookbook/vector.rst |
| REF-05 | PyQGIS cookbook, tasks/threads | https://documentation.qgis.org/testing/en/docs/pyqgis_developer_cookbook/tasks.html |
| REF-06 | DuckDB 2.0 Python API/migration | https://duckdb.org/docs/2.0/clients/python/migration |
| REF-07 | DuckDB 2.0 Relational API | https://duckdb.org/docs/2.0/clients/python/relational_api |
| REF-08 | DuckDB 2.0 Arrow export | https://www.duckdb.org/docs/2.0/guides/python/export_arrow |
| REF-09 | DuckDB ATTACH/DETACH | https://duckdb.org/docs/current/sql/statements/attach |
| REF-10 | DuckDB 2.0 Python DB-API and cursors | https://duckdb.org/docs/2.0/clients/python/dbapi |
| REF-11 | DuckDB GEOMETRY types, CRS | https://duckdb.org/docs/current/sql/data_types/geometry |
| REF-12 | DuckDB spatial functions ST_AsWKB | https://duckdb.org/docs/current/core_extensions/spatial/functions |
| REF-13 | DuckDB extension security | https://duckdb.org/docs/current/operations_manual/securing_duckdb/securing_extensions |
| REF-14 | Apache Arrow/PyArrow installation | https://arrow.apache.org/docs/python/install.html |
| REF-15 | PyPI official DuckDB packages | https://pypi.org/project/duckdb/2.0.0/ |
| REF-16 | PyPI official PyArrow packages | https://pypi.org/project/pyarrow/ |

## Notes on rigour
1. DuckDB 1.5.x and 2.x can differ in the behaviour of Arrow readers and sessions. Test locking, cancellation and concurrency for each version and isolate differences in a minimal adapter.
2. DuckDB 1.5+ has geometries with a typed CRS; do not repeat old documentation as if every GEOMETRY lacked a CRS.
3. Official pages change: record the commit, version or date when an API changes; the code must be tested against really pinned dependencies.
4. Apache Arrow can provide wheels for a Python version whose official compatibility text is not updated yet. The import + ABI test in QGIS's Python decides real compatibility.
5. The QGIS release list only proves that the binary exists; it does not prove GeoDuck working there.

| REF-16 | DuckDB 1.5 Relational API | https://duckdb.org/docs/1.5/clients/python/relational_api |
| REF-17 | DuckDB Geometry and v1.5 storage compatibility | https://duckdb.org/docs/stable/sql/data_types/geometry |
