# Measured performance

Numbers measured with the benchmark [`tools/perf/bench.py`](../tools/perf/bench.py) (performance-spec §2 and §7):
the real plugin, without a screen, with **1,000,000 rows** (table T2 and points T3 of `spec/qa/benchmarks.md`,
fixed seed) and 3 repetitions per run. **Only numbers from the same machine are compared.**

- **Median:** the median of the runs (each run gives the median of its 3 repetitions).
- **Maximum:** the slowest repetition of all.
- **Max. UI pause:** the longest time the QGIS thread did not respond during the operation (what would be
  felt as a stutter). None goes over 0.2 s.

The other QGIS versions (3.34 and 3.40) pass the same tests in CI; the benchmark runs on 3.44 and 4.2.

## QGIS 3.44.14 · Qt 5.15.15 · DuckDB 2.0.0 · CI (GitHub, Ubuntu 24.04, 4 cores) · 6 runs

| Operation | Median | Maximum | Max. UI pause |
|---|---|---|---|
| Query: first page (10 columns) | 32 ms | 43 ms | 7 ms |
| Query: aggregate by zone | 6 ms | 13 ms | 5 ms |
| Load into QGIS · Copy (points) | 1,993 ms | 2,894 ms | 18 ms |
| Load into QGIS · Connected (points) | 83 ms | 114 ms | 7 ms |
| QGIS layer → DuckDB (through QGIS, points) | 3,701 ms | 6,028 ms | 49 ms |
| Parquet file → DuckDB (through DuckDB) | 50 ms | 50 ms | 8 ms |
| Export ▾ · parquet | 192 ms | 286 ms | 16 ms |
| Export ▾ · csv | 409 ms | 646 ms | 16 ms |
| Cancel · heavy query | 4 ms | 5 ms | 0 ms |
| Cancel · export | 87 ms | 194 ms | 7 ms |
| Cancel · load into QGIS (Copy) | 25 ms | 65 ms | 5 ms |
| Cancel · QGIS layer → DuckDB | 48 ms | 53 ms | 5 ms |
| Cancel · file → DuckDB | 29 ms | 33 ms | 5 ms |
| Cancel · save a query result | 12 ms | 25 ms | 5 ms |

## QGIS 4.2.3 · Qt 6.11.2 · DuckDB 2.0.0 · CI (GitHub, Ubuntu 24.04, 4 cores) · 7 runs

| Operation | Median | Maximum | Max. UI pause |
|---|---|---|---|
| Query: first page (10 columns) | 33 ms | 43 ms | 7 ms |
| Query: aggregate by zone | 6 ms | 8 ms | 5 ms |
| Load into QGIS · Copy (points) | 2,046 ms | 2,927 ms | 53 ms |
| Load into QGIS · Connected (points) | 91 ms | 114 ms | 7 ms |
| QGIS layer → DuckDB (through QGIS, points) | 3,854 ms | 5,732 ms | 47 ms |
| Parquet file → DuckDB (through DuckDB) | 50 ms | 50 ms | 8 ms |
| Export ▾ · parquet | 151 ms | 261 ms | 14 ms |
| Export ▾ · csv | 287 ms | 614 ms | 17 ms |
| Cancel · heavy query | 4 ms | 13 ms | 8 ms |
| Cancel · export | 40 ms | 168 ms | 6 ms |
| Cancel · load into QGIS (Copy) | 39 ms | 65 ms | 5 ms |
| Cancel · QGIS layer → DuckDB | 49 ms | 58 ms | 5 ms |
| Cancel · file → DuckDB | 29 ms | 33 ms | 5 ms |
| Cancel · save a query result | 10 ms | 15 ms | 5 ms |

## QGIS 3.44.14 · Qt 5.15.15 · DuckDB 1.5.4 · CI (GitHub, Ubuntu 24.04, 4 cores) · 2 runs

| Operation | Median | Maximum | Max. UI pause |
|---|---|---|---|
| Query: first page (10 columns) | 7 ms | 14 ms | 5 ms |
| Query: aggregate by zone | 6 ms | 8 ms | 5 ms |
| Load into QGIS · Copy (points) | 2,316 ms | 2,800 ms | 14 ms |
| Load into QGIS · Connected (points) | 82 ms | 119 ms | 7 ms |
| QGIS layer → DuckDB (through QGIS, points) | 4,712 ms | 5,914 ms | 37 ms |
| Parquet file → DuckDB (through DuckDB) | 50 ms | 50 ms | 5 ms |
| Export ▾ · parquet | 136 ms | 168 ms | 15 ms |
| Export ▾ · csv | 238 ms | 297 ms | 17 ms |
| Cancel · heavy query | 4 ms | 5 ms | 0 ms |
| Cancel · export | 34 ms | 39 ms | 6 ms |
| Cancel · load into QGIS (Copy) | 50 ms | 65 ms | 5 ms |
| Cancel · QGIS layer → DuckDB | 48 ms | 49 ms | 5 ms |
| Cancel · file → DuckDB | 30 ms | 30 ms | 5 ms |
| Cancel · save a query result | 7 ms | 13 ms | 5 ms |

## QGIS 4.2.3 · Qt 6.11.2 · DuckDB 1.5.4 · CI (GitHub, Ubuntu 24.04, 4 cores) · 2 runs

| Operation | Median | Maximum | Max. UI pause |
|---|---|---|---|
| Query: first page (10 columns) | 6 ms | 11 ms | 5 ms |
| Query: aggregate by zone | 6 ms | 6 ms | 0 ms |
| Load into QGIS · Copy (points) | 2,470 ms | 2,924 ms | 14 ms |
| Load into QGIS · Connected (points) | 82 ms | 119 ms | 7 ms |
| QGIS layer → DuckDB (through QGIS, points) | 4,670 ms | 5,799 ms | 44 ms |
| Parquet file → DuckDB (through DuckDB) | 50 ms | 50 ms | 6 ms |
| Export ▾ · parquet | 138 ms | 156 ms | 14 ms |
| Export ▾ · csv | 242 ms | 292 ms | 18 ms |
| Cancel · heavy query | 4 ms | 9 ms | 5 ms |
| Cancel · export | 30 ms | 44 ms | 6 ms |
| Cancel · load into QGIS (Copy) | 46 ms | 65 ms | 5 ms |
| Cancel · QGIS layer → DuckDB | 46 ms | 48 ms | 5 ms |
| Cancel · file → DuckDB | 30 ms | 30 ms | 5 ms |
| Cancel · save a query result | 6 ms | 10 ms | 5 ms |

## QGIS 4.2.3 · Qt 6.11.1 · DuckDB 2.0.0 · Windows laptop · 1 run

Measured on 2026-11-29; the numbers are as the benchmark printed them.

- **Machine:** laptop with an Intel Core i7-1185G7 (11th gen, 3.0 GHz; 4 cores, 8 threads), 16 GB of RAM,
  1 TB NVMe SSD.
- **QGIS:** 4.2.3 from OSGeo4W (Python 3.12).
- **Peak RAM:** 1,994.8 MB.

| Operation | Median | Maximum | Max. UI pause |
|---|---|---|---|
| Query: first page (10 columns) | 52 ms | 95 ms | 6 ms |
| Query: aggregate by zone | 12 ms | 24 ms | 6 ms |
| Load into QGIS · Copy (points) | 3,897 ms | 4,271 ms | 31 ms |
| Load into QGIS · Connected (points) | 103 ms | 154 ms | 22 ms |
| QGIS layer → DuckDB (through QGIS, points) | 21,247 ms | 23,828 ms | 57 ms |
| Parquet file → DuckDB (through DuckDB) | 65 ms | 65 ms | 8 ms |
| Export ▾ · parquet | 169 ms | 220 ms | 42 ms |
| Export ▾ · csv | 196 ms | 207 ms | 15 ms |
| Cancel · heavy query | 9 ms | 47 ms | 7 ms |
| Cancel · export | 71 ms | 71 ms | 12 ms |
| Cancel · load into QGIS (Copy) | 75 ms | 78 ms | 16 ms |
| Cancel · QGIS layer → DuckDB | 93 ms | 97 ms | 6 ms |
| Cancel · file → DuckDB | 37 ms | 39 ms | 5 ms |
| Cancel · save a query result | 204 ms | 205 ms | 6 ms |

The longest UI pause is 57 ms. «QGIS layer → DuckDB (through QGIS)» is the slowest operation on this machine
(21 s for a million points); it is not compared with the Linux numbers above, which come from other machines.

## Other measurements

- **1-hour stress test** (#175): QGIS 3.34, 3.44 and 4.2 with DuckDB 2.0, 4,446 rounds without a failure; RAM
  grows between +0.6 % and +3.5 % from minute 10 on.
- **Spatial index** (#154): with 10 million points, a close view of a Connected layer goes from 233 ms to 26 ms.

## Regressions

In each PR, CI runs the benchmark of the new version and of the base on the **same** runner, in alternating
rounds, and fails if an operation takes more than 20 % **and** more than 50 ms longer than on the base
([`tools/perf/compare.py`](../tools/perf/compare.py)). These stored numbers are not used for comparison: CI
runners vary between 30 % and 180 % from one run to another.
