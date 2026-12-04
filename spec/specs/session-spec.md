# SPEC GD-SES — DuckDB sessions and databases

**Status:** Alpha baseline · **IDs:** GD-SES-001..005

## 1. General semantics
GeoDuck keeps a **single logical session** with a physical root connection in `:memory:`. Selecting a persistent file on the start screen is equivalent to attaching it with an alias assigned to its visible main database. The file can be `DETACH`ed without closing all of GeoDuck. **Active database** (#168, 2026-11-13): only one per session, DuckDB's default (`USE`); the explorer and the editor show the same one. Any database can be `DETACH`ed, also the start `memory`, **except the active one and the last one**: one always remains. A new in-memory database can be attached with an alias (`ATTACH ':memory:' AS <alias>`; by default `memory`, or `memory_2`… if it exists): in the same «Open database…» dialog, by writing `:memory:` as the path; there is no separate entry (2026-11-28).

The session is owned exclusively by the Session Worker; there is no `con` object shared with the UI at the same time. Temporary objects persist during the session; when it ends they disappear.

## 2. Operation contracts
### `StartSession(mode, path?, access?)`
- `mode=memory`: uses `duckdb.connect(":memory:")`; no extra path needed.
- `mode=file`: creates the `:memory:` root, checks the file/path, asks for `READ_ONLY` or `READ_WRITE` mode, then `ATTACH '...duckdb' AS <alias> (<mode>)`.
- No files are invented by default unless the user asked to create them. There are two explicit actions: **«Open existing»** (the file must exist; otherwise `DB_NOT_FOUND`) and **«Create new»** (the file must not exist; it is never overwritten). No file is created implicitly (decision of 2026-11-01).
- If the initial attach fails, the session can stay in memory and the user gets explicit information about what happened.

### `AttachDatabase(path, alias?, access)`
- Validates a unique alias, a valid path and an explicit mode.
- Uses parameterized statements when possible or correct quoting of identifiers/paths; never naive interpolation of user text.
- Updates the explorer after success, not before.
- Allows `ATTACH` from SQL without interfering: the database register is reconciled with `duckdb_databases()` after the statement.
- The engine decides when the same file can or cannot be attached at the same time or in RW mode because of locks.

### `DetachDatabase(alias)`
- Checks that the database is attached and that it is **not the active one** (default) or **the last one** (#168). It never changes the active one silently in order to close it: another one has to be activated first. The start `memory` is closed like any other.
- Rejects or queues the operation when there are active transfers/queries or an open transaction; the interface greys out «Close database» with the reason.
- An in-memory database with tables asks for confirmation («Close and lose N tables»), and warns if Connected layers read it (they will be left without data).
- Runs a real `DETACH`; checks that it is gone from the catalog; frees its own related readers/results.
- **Does not change or delete QGIS layers delivered before** (Memory and Snapshot).
- **Connected** layers of that database (qgis-bridge-spec §5.5): if any has unsaved changes, the DETACH is rejected with the list of layers; otherwise they become «unavailable» and come back when the database is attached again with the same alias.
- If it fails, it reports the error and does not mark the database as disconnected.
- Even a successful `DETACH` does not guarantee that another process does not keep external locks. Test an RW open from an independent process.

### `ExecuteSQL("ATTACH ..." / "DETACH ...")`
- Runs through the same serialized worker.
- After operations that change the catalog, it queries the real state again before updating the UI.
- Do not turn `DETACH` into deleting a file or a fake close.

### `ListColumns(database, schema, object)` (G6 · GD-CAT-002)
- The explorer asks for it when expanding a table or view, and autocompletion when it needs the columns of an object. All columns of all databases are never listed.
- It runs on the same serialized worker, with `duckdb_columns()` filtered by database, schema and object; metadata only, never rows. It returns, in table order: name, exact type as DuckDB reports it and whether it accepts `NULL`.
- The answer carries the `catalog_epoch` of the request (sql-editor-spec §2). After `ATTACH`/`DETACH`, DDL from SQL or session invalidation (INV-1..INV-5) the stored columns are discarded, and an answer from an earlier epoch is not shown.
- If the object no longer exists, the error is shown on the node and the catalog is refreshed; it does not block the session.

### `CloseSession()`
Only «Close session» or unloading GeoDuck starts it. Hiding or closing the own window or the panel (ui-ux-spec §8) is **not** `CloseSession`: there is no `DETACH`, `ROLLBACK`, cancellation or invalidated layers.

- Ask for cooperative cancellation; close the readers; close the connection and keep no references.
- **Open transaction on close** (decision of 2026-11-01): the user is asked with three options, `COMMIT`, `ROLLBACK` or **Cancel close**. Cancelling does not change the transaction and the session stays open. If `COMMIT` is not valid (for example, an aborted transaction, `TRANSACTION_ABORTED`), the `COMMIT` option is disabled.
- Do not delete user files or QGIS layers.
- **Connected** layers with unsaved changes: the close is cancelled and the user is asked to save or discard them. After closing, all connected layers become «unavailable».

## 3. Read-only and writing
- `READ_ONLY` protects that database according to DuckDB's rules. It is **not** a process sandbox and does not prevent writing to memory or to other allowed files.
- The full SQL is kept. Potentially destructive actions can require UX confirmation, but security will not depend only on parsing heuristics.
- Do not try to raise permissions with a second write channel to an RO database.

## 4. Transactions
- `BEGIN`, `COMMIT`, `ROLLBACK` accepted as real SQL.
- In DuckDB: in the certified versions, a failed statement inside a transaction can leave it aborted until `ROLLBACK`; show a clear recovery, never a silent `COMMIT`.
- A script run without an explicit `BEGIN` is not rolled back as a whole if a later statement fails.
- The QGIS load operation that repeats a query must know whether it relies on temporary objects or open transactions; do not change cursors/contexts arbitrarily.
- After a cancellation or an error, the connection is only reused if it responds and its transaction state is known and usable; if it cannot be determined, or the transaction was aborted and not resolved, the session does not go back to `READY` (ADR-0007). `TRANSACTION_ABORTED` is implemented in G1/G2.

## 5. States and errors
`DISCONNECTED`, `CONNECTING`, `READY`, `BUSY`, `DETACHING`, `CLOSING`, `ERROR_RECOVERABLE`.

Normative transitions:

| From | Can go to |
|---|---|
| `DISCONNECTED` | `CONNECTING` |
| `CONNECTING` | `READY`, `ERROR_RECOVERABLE`, `CLOSING` |
| `READY` | `BUSY`, `DETACHING`, `CLOSING`, `ERROR_RECOVERABLE` (only through invalidation) |
| `BUSY` | `READY`, `CLOSING`, `ERROR_RECOVERABLE` |
| `DETACHING` | `READY`, `ERROR_RECOVERABLE`, `CLOSING` |
| `CLOSING` | `DISCONNECTED` |
| `ERROR_RECOVERABLE` | `CONNECTING`, `READY` (only if the connection responds and its transaction state is usable; never after an invalidation), `CLOSING`, `DISCONNECTED` |

Operation and delivery states are not part of this machine.

Distinguishable operational messages: `DB_NOT_FOUND`, `DB_LOCKED`, `DB_ALIAS_CONFLICT`, `DB_READ_ONLY`, `ACTIVE_RESULT`, `DEFAULT_CATALOG`, `TRANSACTION_ABORTED`, `DETACH_FAILED`, `SESSION_INVALIDATED`. The code is for the logic; when the error comes from DuckDB, the message shown is DuckDB's, as it is and complete (#189).

`SESSION_INVALIDATED`: the connection is no longer usable (it does not respond after an interruption, the owner thread ended or the engine reported a fatal error). The engine reports it once, after rejecting all new work and failing what is pending. The session moves to `ERROR_RECOVERABLE` and can only leave towards a new session (`CONNECTING`), `CLOSING` or `DISCONNECTED`; it never goes back to `READY` with the same connection. No later operation reaches DuckDB. A mandatory G1 requirement.

**Recovering after a crash (G11, 2026-11-29; `caida` mockup).** The interface does not show a technical notice in the
footer: the centre says «GeoDuck stopped because of an error», that the tabs and queries are still there, which
databases will open again and that what was only in memory was lost; below, DuckDB's message as it is (selectable).
Two buttons: «Restart GeoDuck» and «Copy the error». The header says «Stopped by an error» (red dot) and the
explorer, «On restart these open again: …». When it crashes, GeoDuck remembers the open file databases, with their
mode (read or write) and the active one. «Restart GeoDuck» starts a new session and opens them again one after the
other; it ends with `SessionRestored(reopened, failed)`, activates the previous active database again and the footer
says «GeoDuck restarted and these opened again: …»; if one does not open, the footer (as an error) says which and
DuckDB's message. Table tabs reload by themselves. A normal start («Start GeoDuck») forgets what had to be reopened.

## 6. Minimum test cases
- Memory: create/query a temporary table and close the session.
- Existing file in RO: reading OK; writing to the same catalog rejected.
- RW file: writing and persistence; locks recovered on `DETACH`.
- `ATTACH` in SQL is reflected in the UI; `DETACH` in the UI invalidates future reads of that alias.
- A layer already delivered keeps working after `DETACH` and after closing the plugin.
- `USE <alias>` followed by `DETACH <alias>`: rejected (it is the active one) without a hidden change; with another one active, the start `memory` is closed and the reference moves to the active one (#168).
- Open Arrow reader: `DETACH` does not get ahead of releasing the reader.
- Locked external database: a clear error, a consistent catalog, no ghost state.
- Session invalidation (G1): INV-1 a single `SESSION_INVALIDATED` notification; INV-2 pending work and the Arrow read in progress end with an error, never with a result or as a complete read; INV-3 every later operation is rejected without calling DuckDB; INV-4 `ERROR_RECOVERABLE` without going back to `READY`, and «New session» with a new thread and connection; INV-5 a close requested by the user does not emit the notification.
