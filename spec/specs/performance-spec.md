# GeoDuck — Performance (G10 · `v0.11.0a1`)

**Status:** Approved (2026-11-12: plan, proposed targets and «first-rate» optimization). **Requirements:** GD-PERF-001..010, which detail
GD-BRD-003 (progress and cancellation without touching QGIS from the worker) and GD-QA-001 (benchmarks without fabricated
metrics). **Measurement protocol:** `spec/qa/benchmarks.md`.

## 1. Goal and principles

GeoDuck exists for performance (decision of 2026-11-07). G10 turns it into measured guarantees:

1. **QGIS never freezes** because of GeoDuck: heavy work goes to the worker or to tasks; the interface thread only
   paints and responds.
2. **Everything long can be cancelled**, quickly, and leaves nothing half done (table, file or layer).
3. **Memory is bounded**: no operation grows without a limit; if it does not fit, it is said beforehand, with an alternative.
4. **Every published number was measured** (machine, versions, repetitions, median and p95). Without a measurement, there is no promise.

## 2. Measurement bench (GD-PERF-001)

- `tools/perf/`: generators T1–T7 of `benchmarks.md` (fixed seed, checksums) and a runner that measures each operation
  end to end with the real interface (without a screen) and writes JSON results.
- **Operations measured:** query and first page; opening a table; «Load into QGIS» Copy and Connected (drawing and
  panning the map); layers and files → DuckDB along each path (§5 of qgis-import-spec); «Export ▾» per format;
  cancelling each of them; `DETACH`.
- **Baseline** on the CI machine (Linux) for QGIS 3.44 and 4.2 × DuckDB 1.5 and 2.0, and on the project's Windows
  machine with the manual guide. Numbers from different machines or versions are not mixed.
- **Regression:** on the same machine, a median > 20 % worse must be justified or reverted (benchmarks §6). In the
  CI, an informative performance job (non-blocking) compares with the baseline.

## 3. Robust cancellation (GD-PERF-002; spike G10-A)

- **Every long operation has a visible «Cancel»**: query, export, files/layers → DuckDB, load into QGIS, reading file
  metadata and drawing a Connected layer.
- **Response time (proposed):** p95 ≤ 1 s from the click until the work stops, in the operations of §2 with T2/T3 of
  1 million rows. Measured per DuckDB version (`interrupt()` in 1.5 and 2.0, ADR-0007) and published.
- **No leftovers:** a half table is rolled back (transaction), a half file does not appear (temporary folder, #130), a
  half layer is not published (GD-BRD-004). After cancelling, the session goes back to `READY` or stays in an
  explicit state with its reason (session-spec §5); never in an unknown state.
- **Measured (#171):** with 1 million rows, each operation stops in p95 ≤ 66 ms with DuckDB
  1.5 and 2.0, without leftovers; also sending a layer or a file to DuckDB and saving the result of a query (#170).
  Reading file metadata is cancelled when the window closes. An interrupted `BEGIN` no longer leaves a transaction
  open (#157).
- **Cancellation that always ends (#175):** an interruption arriving right before DuckDB starts the statement was
  lost; now it is repeated while the cancelled statement is still running (editor queries and export). And cancelling
  a DuckDB 2.0 `COPY … TO` sometimes got stuck forever inside DuckDB (its asynchronous write); GeoDuck uses
  `async_threads = 0` only while a `COPY … TO` runs (export or the editor) and then leaves it as it was: it writes just
  as fast and reads stay asynchronous.
- **Spike G10-A:** measure `interrupt()` and cooperative cancellation per kind of operation (long SQL, `COPY`,
  `CREATE TABLE AS` with `ST_Read`, batched read towards QGIS, PyArrow) in DuckDB 1.5 and 2.0; cases that do not
  respond and their fix (checkpoints between batches, smaller batches, closing the reader).

## 4. Backpressure and memory (GD-PERF-003)

- **Bounded channels** in both directions (they already exist, qgis-bridge-spec §2): their occupancy and the peak RAM
  of QGIS and the worker are measured per operation and size (T1–T5, up to 10 million rows).
- **Copy budget (#172):** half the free memory at the start (Linux `/proc/meminfo`, Windows `GlobalMemoryStatusEx`,
  macOS `sysctl`; if unknown, no budget). With the total rows the grid already shows, after the first 10 000 rows the
  final size is estimated (bytes written ÷ rows × total); without a total, it is measured while copying. If it does not
  fit, the Copy stops right then: it publishes nothing and frees what was written.
- **If it does not fit:** a two-button window (interface principles): «Predios» does not fit as a Copy / «It would take
  about 9.2 GB and QGIS has 6 GB free. As Connected, QGIS reads the data directly from the database, without copying
  it.» [Cancel] [**Load as Connected**]. The second loads the same layer as Connected (the timeline switches to
  «Connected layer»). If «Connected» is not possible, it is not offered: the error with the reason stays.
- **DuckDB memory:** the GeoDuck session is its own (ADR-0011 only protects what belongs to others). The default
  `memory_limit` is kept and each session uses its own `temp_directory` folder (`<temp>/geoduck/duckdb-<pid>-<n>`,
  deleted on close), with `max_temp_directory_size` = the lower of 20 GB and half the free disk (at least 1 GB), so
  DuckDB uses disk instead of failing for memory, without filling the disk. «Diagnostics» shows the folder and the cap.

## 5. Interface response (GD-PERF-004)

- **Freezes of the interface thread (proposed):** p95 ≤ 50 ms and maximum ≤ 200 ms while any operation of §2 runs;
  measured with an event timer (benchmarks §4.6).
- **Opening a table the first time:** ≤ 100 ms (today 140–220 ms, a G9 finding).
- **Typing in the editor** and scrolling the grid are not affected by a transfer in progress.
- F-129 (two `test_pro_load` tests in QGIS 3.34 run alone): solved in E4 (#173), it came from the test environment.

## 6. Stress (GD-PERF-005)

- An automatic 1-hour cycle in QGIS 3.44 and 4.2 (proposed): start/close session, `ATTACH`/`DETACH`, queries, load and
  cancel, send and «Undo», export and cancel, with T1–T7 data. **0 QGIS crashes, 0 rows lost, 0 half layers**; QGIS RAM
  does not grow more than 10 % between minute 10 and the last round (in the first minutes QGIS and DuckDB warm up:
  caches and memory kept for reuse; a leak would keep growing).
- Invalid data files (T7) and a cut in the middle of a file: a clear error, no crash.

## 7. Publishing (GD-PERF-006)

`docs/performance.md`: a table per operation, size, QGIS and DuckDB version and machine, with the median, the maximum
and the longest interface pause. Only numbers measured with the bench of §2. «About» links to «Performance › Measured
numbers» of the guide (inside the plugin; #150), with the summary. **Regressions (#176):** in each PR, the new version
against the base, on the same runner and in alternating rounds; it fails with more than 20 % and more than 50 ms in an
operation (`tools/perf/compare.py`). Never against stored numbers: runners vary 30–180 % between runs. Windows: the
manual measurement guide.

## 8. Query results on demand (GD-PERF-007; 2026-11-12)

Today the interface gets only 100 rows, but each next page **runs the query again** (`LIMIT/OFFSET`) and the total is
another run. New contract:

- **Adaptive (spike G10-A):** always saving is not the best: on a cheap query it costs 3–4
  times the run, and repeating it already takes < 0.2 s with 10 million rows. Therefore:
  1. The **first page** arrives as a stream, as soon as DuckDB produces it (as today).
  2. If the query was **cheap** (proposed: the total is counted in ≤ 300 ms), the next pages repeat it with a window;
     the user notices no difference.
  3. If it was **expensive**, the result is saved **once** in a temporary table of the GeoDuck session
     (`temp.geoduck_result_<n>`; DuckDB moves it to disk if it does not fit in memory, §4), in the background and with
     «Cancel»; from there, any page is read by position in 1–4 ms and the total is immediate. While it is being saved,
     the footer says so («Preparing the full result… N rows»).
- **Continuous scrolling** in the grid: it asks for blocks of rows by row number as the user scrolls down (and releases
  them when moving away: the interface never holds more than a few thousand rows). No page buttons; the footer says
  «Rows 1–100 of 1 000 000» according to what is visible. Mockup approved before building.
- **Sorting by column** in the result, solved by DuckDB over the temporary table.
- **«Export ▾» and «Load into QGIS»** read that result, without running the query again.
- **Life:** the result is deleted when running again, closing the tab or the session. A configurable disk cap
  (proposed: 20 GB or 50 % of the free space, whichever is lower): beyond it, it is saved up to there and said clearly
  («Partial result: N rows; export it to have it complete»).
- **Statements that cannot be saved** (`RETURNING`, `EXPLAIN`, `PRAGMA`): as today, the first page.
- **Target:** next page and jumping to any row ≤ 200 ms on a cheap query and ≤ 50 ms on a saved one, with 10 million
  rows; an expensive query never runs more than once.

## 9. Tables, loads and catalog (GD-PERF-008..010)

- **Table (GD-PERF-008):** the same continuous scrolling; pages by position (`rowid`) when there is no sort or filter,
  instead of `OFFSET`; total estimated instantly (metadata) and exact afterwards. Target: going anywhere in a table of
  100 million rows ≤ 100 ms without a filter.
- **Load into QGIS (GD-PERF-009):** «Connected»: immediate cancellation of what is no longer visible and minimal per-row
  conversion (E4b: a cache per extent does not help, the cost is per row delivered). The
  «Copy» written directly by DuckDB was discarded (2026-11-14): the spatial index costs the same on both paths and no
  improvement was measured. Real progress (E4b, #174): the progress DuckDB reports (1.5 and 2.0, with
  `progress_bar_time = 0` from the start of the session) in export, in the layers and files DuckDB reads and in the
  saved result. The QGIS selection read by DuckDB was discarded: the QGIS path is already fast.
- **Catalog (GD-PERF-010):** columns and autocompletion loaded in parts; databases with 10 000 tables without pauses
  (sidebar ≤ 100 ms when expanding, Ctrl+K ≤ 50 ms per key). Done in E4b (#174): what is folded is created when
  expanded; Ctrl+K searches each letter among what already matched.

## 10. Out of G10's scope

New interface features; the redesigned traceability (after all phases, decision of 2026-11-12); parallelizing QGIS;
changing the transport format (ADR-0008).

## 11. Acceptance criteria

| AT | Scenario |
|---|---|
| AT-PERF-001 | The bench produces the reproducible baseline (JSON with machine, versions and repetitions) in QGIS 3.44 and 4.2 × DuckDB 1.5 and 2.0 |
| AT-PERF-002 | Cancelling each operation of §2 with 1 million rows: it stops in p95 ≤ 1 s, without leftovers, session in `READY` |
| AT-PERF-003 | A Copy that does not fit the budget stops without publishing anything and offers «Load as Connected»; with `temp_directory`, a query that exceeds memory ends up using disk |
| AT-PERF-004 | Interface: p95 ≤ 50 ms and maximum ≤ 200 ms during transfers; first table open ≤ 100 ms |
| AT-PERF-005 | 1 h stress without crashes, losses or half layers; QGIS RAM +10 % at most from minute 10 |
| AT-PERF-006 | `docs/performance.md` published with measured numbers; regressions > 20 % detected by the CI job |
| AT-PERF-007 | An expensive query of 10 million rows runs once; scrolling, sorting, counting, exporting and loading do not repeat it (page ≤ 50 ms); a cheap one answers ≤ 200 ms per page; the saved result is deleted on close |
| AT-PERF-008 | Table of 100 million rows: scrolling anywhere ≤ 100 ms without a filter; immediate estimated total |
| AT-PERF-009 | «Copy» directly through DuckDB with the same rows and CRS as the current path, and its measured improvement; «Connected» cancels what is no longer visible |
| AT-PERF-010 | Catalog of 10 000 tables without pauses > 100 ms |
