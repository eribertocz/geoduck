# GeoDuck — Windows compatibility and distribution

**Status:** certification plan. Declared compatibility ≠ verified compatibility.

## 1. Horizon and policy
- Host: QGIS Desktop **3.x and 4.x**, without QGIS 2.
- **Minimum version: QGIS 3.34** (`qgisMinimumVersion`, D8). From it on, GeoDuck must work in **all** later
  3.x and 4.x versions (decision of 2026-11-02). Differences in the QGIS API between versions are solved in a
  single compatibility module (`geoduck/qgis_bridge/qgis_compat.py`), never with assumptions about the
  version.
- **CI matrix (Linux, headless PyQGIS):** the minimum (3.34), each LTR (3.40, 3.44) and the latest published
  (4.2), with DuckDB 1.5.4 and 2.0.0. When an LTR or a new major version is published, it is added.
  Intermediate versions share the API with their neighbours and are covered by them.
- **Initial test anchors as of 2026-11-01**: QGIS 3.44.15 LTR (Qt5) and QGIS 4.2.3 (Qt6).
- Windows 11 x64 first. Other OSes in later phases through recorded decisions.
- DuckDB >= 1.5.4: check the wheels and the Python versions supported by DuckDB 1.5.x and 2.x separately.
  Always use the Python of the installed QGIS.
- PyArrow needs matching ABI, architecture and real wheels; check it in QGIS's `sys.executable`.

## 2. Support matrix
| Combination | Alpha policy | Status when writing the docs |
|---|---|---|
| Windows x64 + QGIS 4.2.3 + DuckDB 1.5.x / 2.x | P0 certification | **Pending test in real QGIS** |
| Windows x64 + QGIS 3.44.15 + DuckDB 1.5.x / 2.x | P0 certification | **Pending test** |
| Windows x64 + QGIS 4.0.x | P1 | Pending |
| Windows x64 + QGIS 3.40 / 3.34 / 3.28 | P2 depending on the feasibility of QGIS's Python | Pending / might not be compatible |
| QGIS 2.x | excluded | not applicable |
| Linux / macOS with QGIS 3/4 | later | pending |

`qgisMaximumVersion=4.99` or equivalent metadata only make the plugin visible in the repository; they **do not prove** that it works. Package with imports through `qgis.PyQt` and Qt5/Qt6 tests.

## 3. Installation diagnostics
When the plugin is enabled: detect the exact QGIS and Qt, Python/ABI/architecture, the `duckdb` import, the `duckdb` version, the `pyarrow` import, its version, loading `spatial` and the rights to install/read extensions.

If a requirement fails: show a clear report, do not leave a cryptic exception or try a silent `pip install`. Propose instructions specific to the verified QGIS environment; never run an external installer without consent.

## 4. Distribution strategy
Phase 0: an installation spike on Windows, comparing a plugin ZIP with guided dependency resolution, packaging compatible wheels and the OSGeo4W alternative. Choose a single main method with evidence (ADR-0017).

Constraints:
1. Do not include wheel files without reviewing licences and compatibility.
2. Do not mix DLLs/Qt of an independent Python with QGIS, or change a global Python.
3. Do not download packages automatically every time the plugin opens.
4. Clean installation and clean uninstallation test on each anchor version. G11: when GeoDuck unloads nothing
   of its own is left in the temporary folder (DuckDB sessions and icons, one folder per process; those of a
   QGIS that closed suddenly are deleted when the next session starts). Only these remain, documented in the
   guide (FAQ): its options in QGIS's `geoduck` group, the unsaved queries and DuckDB's `spatial` extension
   (shared, ADR-0011). Test: `tests/qgis/test_install_clean.py`.
5. Keep reproducible versioned artifacts and release notes with concrete compatibility.
6. Before publishing, the ZIP passes `tools/check_plugin.py`: the same scanners as plugins.qgis.org (Bandit,
   detect-secrets, Flake8 and files), without critical findings; also in the CI.

## 5. Backward policy
Compatibility with QGIS 3 is a **realistic goal through the matrix**, not a promise to support any 3.x since its first release. Do not assume compatibility with any Python embedded in QGIS: determine the real DuckDB and PyArrow wheels in each matrix cell and report incompatibility when they are missing.

## 6. Condition to mark «supported»
Only when these pass: clean installation, panel load, start/attach/detach, multi-statement SQL, Arrow streaming, CRS geometry and QGIS layer delivery on the corresponding test machine. The QGIS Plugin Checker complements but does not replace tests.

## DuckDB minimum 1.5.4
Since 2026-11-15 (#154; before, 1.5.0): 1.5.0–1.5.3 skip rows when filtering a large reopened file database by a bounding box.
GeoDuck must not require DuckDB 2.0. The 1.5.x branch is a first-class support target along with 2.x. An independent matrix per QGIS, embedded Python, DuckDB, Spatial and PyArrow is needed. Installation must not force an upgrade of a compatible DuckDB 1.5.x installation.
