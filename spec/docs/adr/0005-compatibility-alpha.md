# ADR-0005: progressive certified compatibility and a long Alpha

**Status:** Accepted subject to G0 tests · **Date:** 2026-11-01

## Context
The product must support QGIS 3 and 4, Windows first, DuckDB >=1.5.0, a Python compatible with QGIS, PyArrow and the Qt5→Qt6 changes.

## Decision
A single code base for QGIS 3/4 through `qgis.PyQt` and minimal adapters. Real tests first on Windows QGIS 3.44 LTR and 4.2; earlier versions after a runtime feasibility matrix. QGIS 2 excluded. Releases with Alpha suffixes and no stable date.

## Consequences
- Do not promise every old QGIS 3: some use Python below 3.11, possibly incompatible with some DuckDB 1.5+/PyArrow combination; certify each environment without assuming compatibility.
- PyArrow and binaries must be checked in the QGIS Python/ABI.
- Plugin metadata does not replace installation and run tests.
- A packaging specific to each Windows environment may be needed, subject to a spike.

## Verification
AT-COMP-001; CI/QGIS E2E per matrix cell and precise release notes.
