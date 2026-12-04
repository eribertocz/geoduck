# ADR-0017 — How DuckDB is installed in QGIS for Windows

**Status:** Accepted (2026-11-30) · **Phase:** G11 · `v0.12.0a1` · **Contract:** compatibility-distribution
**Related:** ADR-0005 (compatibility), ADR-0009 (QGIS's PyArrow), ADR-0011 (no silent changes),
the Windows certification procedure.

## Context
GeoDuck needs the `duckdb` package in the QGIS Python, and QGIS for Windows does not ship it. The
certification compared three methods (M1 inside QGIS, M2 own folder, M3 *user site*). Evidence on real
Windows:
- QGIS 3.34.15 (2026-11-01) and OSGeo4W QGIS 4.2.3 (2026-11-30, `verify_env` PASS 11/11 and
  1689/1697 tests): on both machines DuckDB was already in the *user site*
  (`%APPDATA%\Python\Python312\site-packages`) and worked, with QGIS's NumPy and PyArrow.
- F-13: installing another PyArrow on top of QGIS's fails with «DLL load failed».
- F-15: `pip install --upgrade` without `--no-deps` left another NumPy in the *user site* and broke scipy.

## Decision
- **Method M3, only `duckdb` and no dependencies:** from the QGIS Python console,
  `!pip install --user --no-deps duckdb==2.0.0` (the version certified on Windows).
- GeoDuck **does not run it itself** (ADR-0011). Diagnostics shows the exact command for that QGIS, ready
  to copy, when DuckDB is missing or older than the minimum.
- NumPy and PyArrow are never installed or upgraded; QGIS's are used (ADR-0009).
- Diagnostics already warns if NumPy, PyArrow or another QGIS package comes from the *user site*
  (`user_site`).

## Rejected alternatives
- **M1, inside the QGIS Python:** needs admin rights and is lost when QGIS is updated.
- **M2, own folder in `sys.path`:** GeoDuck would have to change `sys.path` for all of QGIS and load DLLs from
  outside QGIS; it affects other plugins without the user seeing it (ADR-0011).
- **GeoDuck installing DuckDB with a button:** still installing packages on the user's behalf; reviewed after
  0.12 if users ask for it.

## Consequences
- No admin rights and the QGIS folder is not touched; to remove it, `pip uninstall duckdb`.
- The *user site* is shared by the user's Python 3.12 installations (#63733): a separate Python 3.12 will see
  that `duckdb`. With `--no-deps` only `duckdb` is added, which replaces nothing of QGIS.
- Pending after 0.12: certify with DuckDB 1.5.x and a clean installation on Windows.
