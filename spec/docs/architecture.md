# GeoDuck — Reference architecture

**Status:** ADR-001..ADR-004 proposed as the baseline. **Scope:** a local QGIS plugin with one process and one session executor.

## 1. Component view

```mermaid
flowchart TD
  UI[QGIS Dock UI / Explorer / SQL Editor] --> CMD[Application / Commands]
  CMD --> COORD[Session & Operation Coordinator]
  COORD --> W[DuckDB Session Worker - a single owner thread]
  W --> DB[(DuckDB in-memory root)]
  DB --> A[(ATTACH .duckdb files RO/RW)]
  W --> AR[Arrow RecordBatch stream]
  AR --> BQ[Bounded batch handoff / backpressure]
  BQ --> MAIN[Main-thread PyQGIS Converter / private memory layer]
  MAIN -->|commit after success| PROJECT[QgsProject / QGIS layers]
  COORD --> R[Result Registry: previews + metadata]
  UI --> R
```

## 2. Subsystems
**UI shell (PyQGIS/Qt):** `QDockWidget`, explorer, editor, result inspector, geometry and CRS selectors, accessible notifications. It never contains business SQL or direct DuckDB access.

**Application layer:** commands `StartSession`, `AttachDatabase`, `DetachDatabase`, `ExecuteScript`, `PreviewResult`, `LoadResultToQGIS`, `CancelOperation`, `CloseSession`; typed errors and flow state.

**Session Worker:** the only owner of `duckdb.DuckDBPyConnection`, created explicitly on its thread. A serial queue of operations that change state or consume readers. Do not use the global `duckdb.sql()` or `:default:`. Do not use the same `con` object from several threads at once.

**Result Registry:** keeps statement metadata, a bounded preview, re-runnable SQL when applicable, context and availability state; it does not hold a full result in memory or an indefinite Arrow reader.

**Arrow Bridge:** transfers `RecordBatch` with pressure control and a guaranteed reader close, after normalizing types in SQL (qgis-bridge-spec §7). Three targets (ADR-0012): memory layer (conversion on the main thread), GeoPackage in `/vsimem` (GDAL `WriteArrow` inside the worker operation) and Connected provider (pages on demand).

**QGIS Committer:** creates or feeds an unregistered temporary layer, only on the main thread. Publishes all the layers of the request after checking integrity, or discards all on failure.

**Connected (`qgis_bridge.provider`):** a PyQGIS provider that translates each QGIS request to SQL and sends it to the worker as priority pages. **Connected layer registry:** follows those layers to mark them unavailable or reconnect them on DETACH/ATTACH/close, and applies the atomic save with optimistic control (qgis-bridge-spec §5.4).

## 3. Session state machine
Session states (single source: `session-spec` §5): `DISCONNECTED → CONNECTING → READY ⇄ BUSY`, `READY → DETACHING → READY`, `* → CLOSING → DISCONNECTED`; `ERROR_RECOVERABLE` records failures that can be left by retrying, going back to `READY` (only if the connection and the transaction are still usable) or closing. The transition table of `session-spec` §5 is normative. Operation and delivery states (`cancelling`, `transferring`, `delivered`…) belong to the operation machine, not the session one.

- `READY`: accepts new operations.
- `BUSY`: serial operations hold the connection, including Arrow reads. `DETACH` is queued, waits or asks to cancel the previous operation.
- `CLOSING`: close readers, finish/cancel work, `DETACH` the databases that apply, close the instance and clean references.
- Avoid closing a reader early: in some DuckDB versions the contract can prevent concurrent queries while it is open.
- `ERROR_RECOVERABLE`: recoverable failure. If the cause is the invalidation of the connection (`SESSION_INVALIDATED`, `session-spec` §5), the only ways out are a new session or closing.

## 4. Load-layer sequence
1. The UI chooses a tabular result and its geometry/CRS.
2. The application checks that the query can be safely run again for that case; otherwise it explains why.
3. The worker prepares the relation `con.sql(read_query)` over the normalized query (qgis-bridge-spec §7) and opens `rel.to_arrow_reader(batch_size=config)` in `with`.
4. The worker delivers batches without access to Qt/QGIS objects of the main thread; a bounded queue and ACK keep memory predictable. In Snapshot, GDAL writes each batch to `/vsimem` inside the same operation.
5. The main thread validates fields, converts each batch and appends it to a **private** memory layer (Memory), or opens the private GeoPackage layer (Snapshot).

The **Connected** mode does not copy: it creates a layer with the `geoduck` provider and registers it; later reads are asked by QGIS and the provider as priority worker pages (qgis-bridge-spec §5).
6. If it is cancelled or fails, clean the reader and discard the private layer; nothing is published.
7. At the end, compare counts, schema and errors; register the layer(s) in `QgsProject` and report success.
8. From then on the ownership is QGIS's alone and the layer keeps no reference to DuckDB.

## 5. Concurrency and cancellation policy
- One serialized worker per session: keeps `TEMP`, `USE`, transactions and script context without surprises.
- Each operation has an `id`, a cooperative cancel token and an observable state.
- For long queries without batches, `interrupt()` is used only as a controlled exception and in the exact verified DuckDB versions (ADR-0007). In the others, cancellation is only cooperative. **Do not assume** immediate or safe cancellation without a test.
- Exclusive ownership of the connection, serial queue and Arrow readers with an explicit life cycle: ADR-0006.
- Closing GeoDuck or `DETACH` asks for cancellation and waits for an orderly release; a database is never detached in the middle of an active transfer.
- The project's PyQGIS/QObject functions are called on the main thread; `QgsVectorLayer`, `QgsProject`, widgets or data providers are forbidden inside the worker.
- Mandatory backpressure: at most n batches in transit; the size is decided with benchmarks.

## 6. Suggested structure of the code to implement

```text
geoduck/
  __init__.py
  metadata.txt
  plugin.py
  ui/
    dock.py, sql_editor.py, explorer.py, results.py, dialogs.py
  app/
    commands.py, coordinator.py, state.py, events.py
  duckdb/
    session.py, catalog.py, script_runner.py, relations.py
  bridge/
    transfer.py, arrow_adapter.py, qgis_types.py, geometry.py
  infra/
    compatibility.py, configuration.py, logging.py
  resources/
  tests/
    unit/, integration/, qgis/, perf/
```

It is an indicative structure: the implementation can simplify folders **without changing boundaries or requirements**, recording the change. Do not create abstract layers without real use or use distributed infrastructure.

## 7. Risks to test before freezing the implementation
1. QGIS 3/4 and the native SQL editor library: which PyQGIS bindings exist on Windows.
2. PyArrow/duckdb DLLs and dependencies inside QGIS's embedded Python.
3. Returning RecordBatches from the worker to the main thread without degrading latency/stability.
4. `USE`/`DETACH` in a script and revalidation of previous results.
5. Materializing several million rows in `QgsVectorLayer(memory)`: real RAM use.
6. QGIS 4 field typing and handling of geometries with CRS.

## 8. Source of truth
`docs/product-spec.md` and `specs/*.md` are the contracts. This architecture can be refined after a spike, but no optimization may violate the responsibility boundary with QGIS.
