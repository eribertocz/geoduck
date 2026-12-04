# ADR-0006: exclusive ownership of the connection, serialization and life cycle of Arrow readers

**Status:** Accepted (architect's ruling, 2026-11-01) — revision 2 · **Amendment by ADR-0012 (2026-11-02):** the queue is still serial, but the read pages of the Connected provider have priority over queued work, without interrupting the operation in progress
**Records:** architecture decision of 2026-11-01 («no DuckDB connection may be used by two threads at the
same time; exclusive ownership, serialization and control of the life cycle of readers»)
**Related:** ADR-0001, ADR-0003, ADR-0007; `spec/docs/architecture.md` §2, §5;
`spec/specs/qgis-bridge-spec.md` §3; `spec/specs/session-spec.md` §1, §5

**Changes from revision 1:** closing is described as the code implements it (non-blocking; the deadline is
applied by the application layer). Two rules already implemented are added: reads bounded by `execute()`
and use of `con.sql()` only for GeoDuck's read relations (C11).

## Context

The approved architecture already foresees «a single owner thread» of the connection. The G0 audit showed
that in DuckDB 1.5.x the engine does **not** protect that contract:

- **F-02:** using one connection from two threads at once brings the process down in 1.5.0
  non-deterministically (segfault, abort or hang). In 1.5.6 it was not observed in 3 runs, which does not
  prove it is safe. In 2.0.0 the engine rejects it with `ResourceInUseException`.
- **F-01:** with an Arrow reader open, another statement is accepted and the reader delivers 1 000 of
  100 000 rows **without an error** (1.5.0, 1.5.6). In 2.0.0 it is rejected.

The protection must be in GeoDuck and behave the same in 1.5.x and 2.x.

## Decision

1. **One owner thread.** `SessionWorker` creates the connection `duckdb.connect(":memory:")` inside its own
   thread and is the only code that references it. No other module receives the connection object.
2. **Serialization.** Every operation is queued in a FIFO queue and runs on that thread. The sender gets a
   `Future`. There are no concurrent operations on the connection.
3. **Thread check.** `ConnectionHandle` checks on every call that the current thread is the owner;
   otherwise it raises `WrongThreadError` without touching DuckDB.
4. **Readers with an explicit life cycle.** Arrow readers are only opened with the context manager
   `ConnectionHandle.arrow_batches()`. While one is open, any other statement raises `ActiveResultError`
   (code `ACTIVE_RESULT` of `session-spec` §5) **before** reaching DuckDB. When leaving the context —at the
   end, on error or on cancellation— the reader is always closed.
5. **A read is complete only if exhausted.** `read_arrow()` returns `ReadSummary.completed = True` only if
   the reader was exhausted without cancellation. Cancellation or error return `completed = False`, which
   the upper layers treat as a failure and never as success. An exception from the batch consumer
   propagates.
6. **Bounded reads.** `execute()` returns at most `max_rows` rows (200 by default) and never materializes
   unbounded results (NF-02). In 2.x it frees the open result with `complete()`.
7. **`con.sql()` only for read relations built by GeoDuck.** User statements go through `execute()`. In
   1.5.x `con.sql()` of DDL returns `None` and in 2.x it returns a relation that runs again on every read
   (F-08, C11).
8. **Non-blocking close.** `close()` rejects new work, cancels the pending and the current one (ADR-0007)
   and returns a `Future` that completes when the connection is already closed on the owner thread. The
   thread ends right after. The maximum wait is applied by the application layer
   (`SessionCoordinator.shutdown`, 10 s when unloading the plugin).
9. **The same in 1.5.x and 2.x.** GeoDuck's guard applies in both branches; in 2.x the engine error stays
   as a second barrier.

## Consequences

- Pro: removes F-01 and F-02 by construction, with the same behaviour in all versions.
- Pro: the session state (`USE`, `TEMP`, transactions) is consistent because there is a single executor.
- Con: a long query holds the queue; the UI must show «busy» and offer to cancel (ADR-0007).
- Con: two reads cannot be interleaved; «Load all» will process results in series (G3).
- Dependency: ADR-0007 defines the only exception to rule 1 (the `interrupt()` call).

## Current implementation and verification

- Code: `geoduck/engine/worker.py` (`SessionWorker`, `ConnectionHandle`, `CancelToken`),
  `geoduck/domain/errors.py`, `geoduck/domain/operations.py`.
- Tests (`tests/engine/test_session_worker.py`, CI with DuckDB 1.5.0, 1.5.6 and 2.0.0 on Python 3.12 and
  3.14, and with PyArrow 18.1.0 + NumPy 1.26.4):
  - `test_open_reader_rejects_other_statements_and_stays_complete`: regression of F-01;
  - `test_concurrent_submitters_are_serialized`: 4 threads × 200 operations, the F-02 scenario;
  - `test_connection_cannot_be_used_from_another_thread`;
  - `test_read_arrow_complete_with_exact_counts`, `test_consumer_failure_propagates_and_reader_is_closed`;
  - `test_execute_is_bounded_and_frees_the_connection`, `test_insert_returning_runs_once`;
  - `test_queued_operations_fail_cleanly_when_session_closes`, `test_close_is_idempotent_and_safe_before_start`.
- Architecture: `tests/architecture` prevents any other package from importing `duckdb` (ADR-0010).
- Windows: session started and closed in QGIS 3.34.15 (smoke test, not certification).
