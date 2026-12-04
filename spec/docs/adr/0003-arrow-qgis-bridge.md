# ADR-0003: Relational API + batched Arrow as the QGIS bridge

**Status:** Accepted; spike G3 closed · **Date:** 2026-11-01 · **Amended by [ADR-0012](0012-three-load-modes.md)** (2026-11-02): batched reading is the common source of the three modes; Snapshot converts with GDAL instead of PyQGIS

## Context
The product asks to use DuckDB >=1.5 and take advantage of lazy execution, without copying whole results to pandas to take them to QGIS.

## Decision
For read queries: `con.sql(...)` and `relation.to_arrow_reader(batch_size=...)`. Batches are converted to features of a QGIS memory layer; PyQGIS is only used on the main thread. Private transfer and commit at the end.

## Trade-offs
Pro: less intermediate materialization, Arrow type contracts, cancellation and progress per batch.

Con: it is not zero-copy; QGIS memory keeps the features and can run out of RAM. In DuckDB 1.5.x/2.x open readers hold their connection. Complexity of backpressure and worker/GUI.

## Verification
AT-BRD-001..005, latency/memory benchmarks and a responsive-UI test. Spike G3 can adjust batch sizes/worker strategy, not layer ownership.
