# ADR-0009: PyArrow according to the real matrix of QGIS, Python, NumPy and DuckDB

**Status:** Accepted (architect's final ruling, 2026-11-01) — revision 3
**Records:** architecture decision of 2026-11-01 («the PyArrow version must be chosen from the real matrix
of QGIS, Python, NumPy and DuckDB»)
**Related:** ADR-0005, ADR-0011; `spec/docs/technology.md` (PyArrow decision, Packaging);
`spec/docs/compatibility-distribution.md`

**Changes from revision 2 (final ruling):** minimum 18.1.0 (before «>= 18»), explicit priority of QGIS's
PyArrow and installation referred to issue #10.

**Changes from revision 1:** adds the Windows evidence (F-13, F-15). The main rule becomes using the
PyArrow QGIS bundles when there is one. Before, revision 1 fixed a version per cell.

## Context

- **F-03** (Linux): PyArrow 26.0.0 does not import if NumPy is 1.x («requires NumPy 2.0»); PyArrow 21.0.0
  to 25.0.1 work with NumPy 1.26.4.
- **F-13** (Windows, QGIS 3.34.15): QGIS bundles its own **PyArrow 18.1.0**. A different PyArrow in the user
  *site* (25.0.1) fails with `ImportError: DLL load failed … The specified procedure could not be found`.
  The likely cause is that QGIS's Arrow DLL is already loaded in the process with another version.
- **F-15** (Windows): `pip install … --upgrade` without `--no-deps` installed NumPy 2.5.4 on top of QGIS's
  NumPy 1.26.4 and broke scipy's declared compatibility.
- Verified (Linux, CI): GeoDuck works with DuckDB 1.5.0 and 2.0.0 + PyArrow 18.1.0 + NumPy 1.26.4. It is
  API compatibility, not Windows certification.
- Wheel availability (`pip download`): PyArrow 26 publishes no wheel for Python 3.10; DuckDB 2.0 needs
  Python ≥ 3.11.

## Decision

1. **If QGIS bundles PyArrow, that one is used** (priority over the matrix cell version, as long as it meets
   the minimum of item 5). GeoDuck and its install instructions only install `duckdb`. They never install
   another PyArrow in a QGIS installation that already has one (F-13).
2. **If QGIS does not bundle PyArrow**, the version is chosen per cell of `compat/matrix.toml` according to
   that installation's Python and NumPy, and pinned in `constraints/<cell>.txt`.
3. **NumPy belongs to the QGIS environment.** It is never installed or upgraded; every installation uses
   `--no-deps` (F-15).
4. **Verified rules the diagnostics apply at run time:**
   - PyArrow ≥ 26 needs NumPy ≥ 2 when NumPy is present (F-03);
   - a `DLL load failed` when importing PyArrow points to a clash with QGIS's PyArrow and is explained so
     (F-13);
   - NumPy or PyArrow loaded from the user *site* are warned about (QGIS #63733, F-13, F-15).
   New rules are only added with reproducible evidence.
5. **PyArrow minimum: 18.1.0** (`pyarrow >= 18.1.0`), the lowest verified version and the one QGIS 3.34.15
   bundles on Windows. No range is widened without passing the matrix.
6. **Mandatory distinction.** Ubuntu CI jobs that reproduce the versions of a cell prove API
   compatibility, **not** Windows certification.
7. **Installation method.** The final installation procedure is decided in issue #10 (spike G0-A), not in
   this ADR.

## Consequences

- Pro: native DLLs are not mixed with QGIS's, the cause of the failures observed.
- Pro: less for the user to install (only `duckdb`).
- Con: GeoDuck depends on the PyArrow QGIS chooses; if a future QGIS version brings an incompatible
  PyArrow, it is detected in the matrix and in the diagnostics, not fixed by installing another one.
- Dependencies: ADR-0011, because other plugins' dependencies are not changed; the installation method
  decision (spike G0-A, now ADR-0017).

## Current implementation and verification

- `geoduck/infra/diagnostics.py`: `_check_pyarrow`, the `DLL load failed` message and `_check_user_site`.
- `tests/unit/test_diagnostics.py`: PyArrow 26 + NumPy 1 → FAIL; PyArrow 26 + NumPy 2 → OK; real Windows
  `DLL load failed` error → FAIL with an action; NumPy in the user *site* → WARN; real QGIS 3.34.15
  combination → usable.
- CI (`.github/workflows/ci.yml`): engine with PyArrow 25.0.1 and with PyArrow 18.1.0 + NumPy 1.26.4.
- `compat/matrix.toml`, `constraints/win-qgis-3.34-py312.txt` (only `duckdb`).
- 

## Resolutions of the final ruling (2026-11-01)

1. PyArrow minimum: 18.1.0.
2. The PyArrow bundled with QGIS has priority.
3. The final installation is decided in issue #10.
