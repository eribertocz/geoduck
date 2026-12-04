# ADR-0002: QGIS owns the delivered layers

**Status:** Accepted for Alpha · **Date:** 2026-11-01 · **Amended by [ADR-0012](0012-three-load-modes.md)** (2026-11-02): it applies to the Memory and Snapshot modes; the Connected mode keeps a link with the session according to ADR-0012

## Context
The product must load DuckDB tables and queries into QGIS and allow `DETACH` without removing or breaking layers loaded before.

## Decision
The output is a full copy in `QgsVectorLayer(provider="memory")`, independent of the source. After registering the layer in the QGIS project, GeoDuck stops managing, refreshing or linking it to DuckDB.

## Consequences
Pro: a simple mental model; `DETACH` and closing GeoDuck do not affect layers; a smaller UI.

Con: RAM use, no automatic update, inherent risk of temporary data if QGIS closes without saving. The UI can remind the user that QGIS manages saving, without taking it over.

## Rejected alternative
A dynamic DuckDB provider for QGIS. It can be evaluated in a future phase, but it would change the boundary of responsibilities and needs a new ADR.

## Verification
AT-BRD-005 and AT-SES-004.
