# ADR-0007: cancellation through `interrupt()` as a controlled exception

**Status:** Accepted (architect's final ruling, 2026-11-01) — revision 4
**Records:** architecture decision of 2026-11-01 («cancellation from another thread will be a controlled
exception, only after checking that it is safe»)
**Related:** ADR-0006; `spec/docs/architecture.md` §5; `spec/specs/qgis-bridge-spec.md` §5;
`spec/specs/session-spec.md` §4 (transactions)

**Changes from revision 1:** the observed latency is corrected (1.5–180 ms, not 1–3 ms); the exact set of
verified versions is fixed; and what was implemented in G0 is separated from what is left for G1/G2: the
`TRANSACTION_ABORTED` mark does not exist yet, because G0 does not run user SQL.

**Changes from revision 2:** item 3 refers to the session invalidation of C13 §4 bis (requirement 3 of the
ruling): closing a session whose connection does not respond is an invalidation and is reported.

**Changes from revision 3 (final ruling):** item 5 requires checking the transaction state before reusing
the connection after a cancellation or an error; the record of resolutions is added.

## Context

The contract forbids calling «unverified DuckDB interruption APIs from another thread». The decision of
2026-11-01 allows them only as a controlled exception and after checking that they are safe.

Evidence (F-09): `interrupt()` called from
another thread stopped a long `execute()` and an Arrow reader in **all** versions 1.5.0, 1.5.1, 1.5.2,
1.5.3, 1.5.4, 1.5.5, 1.5.6 and 2.0.0, with observed latencies between 1.5 and 180 ms. In all of them, the
connection answered `SELECT 1` afterwards. In `execute()` the error arrives as `InterruptException`; inside
a reader, as `OSError` with the text `INTERRUPT Error`.

## Decision

1. **Two levels of cancellation.**
   - *Cooperative*, always available: a `CancelToken` the worker checks between batches and before each
     operation. An operation still in the queue is cancelled without running.
   - *Engine interruption*, the controlled exception: `interrupt()` only if the exact DuckDB version is in
     `INTERRUPT_VERIFIED` (`engine/compat.py`). Today it contains 1.5.0–1.5.6 and 2.0.0. With any other
     version, including 1.5.7, 2.0.1 and pre-releases, there is only cooperative cancellation.
2. **A single call site.** Only `SessionWorker._interrupt_current_locked()`, called from `cancel(op_id)` or
   `close()`, calls `interrupt()`. It does so with the worker *lock* held and only if an operation is in
   progress: the worker cannot switch operations meanwhile, so the interruption only reaches the current
   operation. It is the **only** call to the connection allowed outside the owner thread.
3. **Classification and later check.** The worker classifies `InterruptException` and `OSError` with
   `INTERRUPT` as `OperationCancelledError` (code `CANCELLED`). Then it checks on its own thread that the
   connection responds (`SELECT 1`); if it does not, it **invalidates the session** instead of going on with
   a doubtful connection: it stops accepting work, fails what is pending, closes the connection and reports
   it once with the code `SESSION_INVALIDATED`, according to C13 §4 bis. No later operation reaches DuckDB. In G0 new work is already
   rejected and what is pending fails; the notification to the coordinator is implemented in G1.
4. **Never success after cancelling.** A cancelled read returns `completed = False` even if all batches had
   already been read.
5. **Pending for G1/G2 (not implemented in G0).** If the cancelled operation was inside an explicit
   transaction, the session must be marked `TRANSACTION_ABORTED` so the UI offers `ROLLBACK` (related to
   C12: after an error, `COMMIT` rolls back without notice). It will be implemented when GeoDuck runs user
   SQL.
6. **Transaction check before reusing the connection.** After a cancellation or an error, the connection is
   only used again for new work if (a) it responds (item 3) and (b) its transaction state is known and
   usable: no open transaction, or an open transaction that GeoDuck has identified and told the user about.
   If the transaction state cannot be determined, or the transaction was aborted and the user has not
   resolved it (`ROLLBACK`), the session does not go back to `READY` (C13 §4 bis). If the connection is not
   recoverable, it is invalidated. Implemented together with item 5.

## Consequences

- Pro: long queries without batches can be cancelled, which is impossible with the cooperative way alone.
- Con: each new DuckDB version, including patch releases, starts without `interrupt()` until the
  cancellation suite passes on it and it is added to `INTERRUPT_VERIFIED`.
- Con: reusing the connection after a failure depends on being able to read the transaction state; until
  G1/G2 implement it, a session with user SQL cannot go back to `READY` without that check.
- Dependencies: ADR-0006 (owner thread and queue); C13 §4 bis (session invalidation); D5 (the CI matrix
  versions define what can be verified).

## Current implementation and verification

- Code: `geoduck/engine/worker.py` (`cancel`, `cancel_current`, `_interrupt_current_locked`,
  `_connection_responds`), `geoduck/engine/compat.py` (`INTERRUPT_VERIFIED`, `is_interrupt_error`).
- Tests (`tests/engine/test_cancellation.py` and `tests/unit/test_engine_compat.py`):
  - `test_interrupt_stops_long_execute_and_session_recovers` (under 5 s and a usable connection afterwards);
  - `test_interrupt_during_arrow_read_is_never_complete`;
  - `test_cooperative_cancel_between_batches`, `test_cancel_queued_operation_never_runs`;
  - `test_unverified_version_does_not_call_interrupt`;
  - capability table: 1.5.7 and 2.0.1 without verified interruption.
- The UI shows «immediate cancellation available» or «cancellation between batches» depending on the
  version (verified on Windows with DuckDB 2.0.0).

## Resolutions of the final ruling (2026-11-01)

1. The wording of item 3 is accepted: an unrecoverable connection is invalidated (C13 §4 bis).
2. `interrupt()` only in exact verified versions; new versions, including patch releases, start with
   cooperative cancellation only.
3. `TRANSACTION_ABORTED` stays pending in this ADR for G1/G2, with the transaction check of item 6 as a
   requirement before reusing the connection.
