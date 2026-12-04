# GeoDuck — Security model and SQL effects

**Status:** Alpha baseline. GeoDuck runs **local SQL chosen by the user**, not a remote SQL service.

## 1. Trust model
- The user can enter SQL with read/write, network or filesystem effects depending on DuckDB's permissions and the QGIS process.
- GeoDuck does not present itself as a *sandbox* for untrusted SQL. Do **not** automatically run external scripts, repositories or agent-generated SQL without review.
- The RO control of an `ATTACH` catalog is specific to that database and does not prevent a `COPY` to another file or changes in other databases.

## 2. DuckDB extensions
- The official `spatial` extension: part of GeoDuck (#193). It is installed from DuckDB's signed official repository and loaded when the session starts, with its state visible in «Diagnostics»; if it cannot be (no network), a notice with «Retry» is shown. No other extension is installed or loaded on GeoDuck's own initiative.
- Do not allow unsigned extensions by default.
- Prefer allowing official extensions and restricting community ones by configuration, without arbitrarily blocking the editor as if it were a different SQL.
- Installing/loading uncontrolled external extensions: show a warning/explicit permission and record the local decision.
- Never `INSTALL`/`LOAD` from a remote file silently.

## 3. Destructive operations
- Contextual warning for `DROP`, `TRUNCATE`, `DELETE` without a filter, overwrites, RW attach or operations clearly identified as a risk.
- Warnings are **UX** and not a blocking guarantee: UDFs, macros and complex subqueries can have unexpected effects.
- Keep confirmation actions readable and do not use regex rules as a supposed security policy.

## 4. Data protection
- By default, do not persist previews, layer content or full histories that may contain sensitive data.
- Save SQL/history only through an explicit preference or a configurable policy; sanitize logging of paths and sensitive literals. Notebooks (ADR-0014): SQL is written only to the `.sql` file the user chose and to the recovery copy in their QGIS profile (on by default, can be turned off, deleted on a clean close; G11: on a clean close only the unsaved queries that never had a file are kept, and they come back when GeoDuck opens with ● until saved; the copy stays in the user's profile and never in the QGIS options). The QGIS options keep only the paths of open saved notebooks, to reopen them. The log history is still not written to disk.
- Local configuration with catalog/alias, recent paths and preferences, with a «clear recents» option (G11: up to 5 recent databases, only alias, path and mode; «+ › Open recent › Clear the list»). Do not store passwords or tokens in plain text.
- Data can be in QGIS's RAM after delivery; this is part of the memory layer contract and depends on QGIS.
- A temporary buffer on disk needs an ADR and deletion/encryption controls; not included in the initial Alpha.

## 5. Concurrency and locking
- A single session, serial worker: avoids a `DETACH` concurrent with an active GeoDuck read.
- RW conflict with another process: a clear error; never force the release of third-party locks.
- Do not use a hidden second channel that keeps the database open after a `DETACH`.

## 6. Summary threat model
| Threat | Mitigation | Residual risk |
|---|---|---|
| Accidental destructive SQL | confirmation and feedback | a query can hide effects |
| Malicious extension | only allowed signatures/categories and confirmation | signatures do not replace an audit |
| Data in the log | redaction and opt-in | voluntary previews in the UI |
| SQL or path injected from a dialog | strict quoting/parameterization | SQL written by the user runs as such |
| File locks | real `DETACH`, cleanup and external test | third parties can lock |
| RAM exhaustion | batches, backpressure, warnings | QgsVectorLayer(memory) keeps a full copy |
| QGIS crash because of threads | PyQGIS main-thread only | external bindings/plugins |

## 7. QA and exit criteria
Do not publish an external Alpha if it loads unsigned extensions by default, ignores read-only, keeps DuckDB references after `DETACH`, logs sensitive SQL by default, or manipulates QGIS from the worker causing crashes.

## 8. State in G11 (2026-11-29, AT-SEC-001)
Checked with tests (`tests/qgis/test_security.py`, real PyQGIS and DuckDB):
- The GeoDuck session does not allow unsigned extensions (`allow_unsigned_extensions = false`).
- After creating tables, exporting to Parquet, CSV and GeoPackage and reading a Parquet, the only extension loaded
  by GeoDuck besides those DuckDB loads by itself is `spatial`.
- Nothing GeoDuck does changes a database opened read-only: «Delete table» fails with DuckDB's message, exporting
  writes another file and the database file stays identical (same SHA-256).
- The GeoDuck log does not keep the user's SQL or its values; nor DuckDB's message of a crash (only its code; the
  message is shown in GeoDuck).
- After `DETACH` no references to the database remain (tests in `tests/engine/test_detach.py`).

Notices before running editor SQL (§2 and §3; approved on 2026-11-29, `avisos-sql` mockup): a two-button dialog
(«Cancel» by default) with the statement as written and what it does.
- Deletes or changes data with no way back: `DROP` of a table, view or schema; `TRUNCATE`; `DELETE` or `UPDATE`
  without `WHERE`. «Do not ask again in this session» lasts until GeoDuck starts again.
- A non-official extension: `INSTALL … FROM <repository>` other than `core`, or `INSTALL`/`LOAD` of a file or an
  address. «Do not ask again about «x»» is saved in the QGIS options (`geoduck/sql/trusted_extensions`).
- The statement type comes from DuckDB's parser; within it, the text is checked without comments or literals. If
  any statement of the script calls for a notice, nothing runs until confirmed (the whole script or nothing). What
  GeoDuck does with its own buttons does not ask here: it already confirms in its dialog. It is UX, not a policy.
