# GeoDuck — Benchmark and profiling protocol

**Status:** experimental plan; **it contains no measured results**.

## 1. Purpose
Measure DuckDB SQL, Arrow, conversion to QGIS features, memory, responsiveness, cancelling and `DETACH`. Do not publish performance claims before running them under reproducible conditions.

## 2. Recorded machine and environment
Exact OS; CPU cores/frequency; RAM; SSD; QGIS version and Qt; Python `sys.version`/ABI; DuckDB; PyArrow; GeoDuck commit; batch sizes; `threads`, `memory_limit`, temperature/load; warm/cold cache state.

## 3. Reproducible generators
- T1: 100k simple tabular rows (INT/DOUBLE/VARCHAR/NULL).
- T2: 1M rows with 10 columns (dates, DECIMAL, strings, NULL).
- T3: 100k / 1M WKB points, declared CRS.
- T4: 100k polygons (several vertices); record the total size in bytes.
- T5: 2 geometries per row (POINT + POLYGON), 100k.
- T6: 1M+ rows aggregated by SQL to ~1k results (measure pushdown and bridge).
- T7: invalid data at a configurable position, for atomicity.

Deterministic scripts with a fixed seed, checksum/row checks and a dataset checksum in every run. Artificial test data: do not use sensitive data.

## 4. Metrics
1. **Preparation latency** of relation and schema.
2. **Time to first preview** (200 rows).
3. **Total QGIS load time**, split into DuckDB query, Arrow, conversion and `addFeatures`/commit.
4. Throughput in rows/s and MB/s in the measurable phases.
5. Peak QGIS RAM, worker memory and Arrow backlog.
6. Responsiveness: UI event latency while transferring (p95/p99 through a harness).
7. Time to cooperative cancellation and cleanup.
8. `DETACH` time and an external RW open test after releasing references.
9. Integrity of rows/fields/CRS and errors (always 0 silent losses).
10. Clean installation time and panel opening time.

## 5. Method
- Warm-up of 1 run per variant; >= 5 measured runs; median and p95; repeat under fixed conditions.
- Compare batch sizes 4k, 8k, 16k, 32k, 64k, 128k; choose by performance **and** responsiveness, not only throughput.
- A direct DuckDB `relation.to_arrow_reader` baseline separated from the GeoDuck→QGIS overhead.
- Do not use `fetchall()` of all rows in production tests.
- Inspect memory peak and event rate; invalidate runs with massive swapping or an external process saturating the disk.

## 6. Performance gates
Do not set universal targets of millions of rows/s without data. Initially:
- 0 crashes, 0 silently omitted rows, 0 incomplete layers published.
- Cancellation accepted at the next defined safe point; the observed latency is published.
- On a fixed machine/control, a median regression greater than 20 % in transfer time requires investigation/justification or a rollback of the change. Do not mix measurements between different hardware or QGIS versions.
- The RAM budget per dataset size must be documented; if the available RAM is exceeded, abort with a report, do not promise unlimited loading.
- Reference values are added to the repository with the evidence of the first E2E gate.

## 7. Results and artefacts
Keep `json`/`csv` metrics, commit, fixture files, environment, evolution charts and comparison by QGIS 3/4. A benchmark without the number of repetitions, version and hardware does not support a technical decision.
