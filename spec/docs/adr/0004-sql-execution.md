# ADR-0004: editor with full DuckDB SQL and results per statement

**Status:** Accepted for Alpha · **Date:** 2026-11-01

## Context
The user needs any statement DuckDB supports, mixed scripts (`CREATE`, `ATTACH`, `SELECT`) and an explicit choice of which result to load into QGIS.

## Decision
DuckDB parses and runs scripts sequentially, one state per statement and one tab per result. Reads use the relational API when useful; DDL/DML and administration, the Connection API. Loading into QGIS is a separate action.

## Consequences
- Do not pick the first/last SELECT arbitrarily.
- Do not run DDL/DML or `RETURNING` again to build layers.
- For a replayable SELECT, run only the query again, with a notice about the current state. If the source no longer exists, a clear error.
- Previews are not equivalent to complete datasets or immutable snapshots.
- Warn that a SELECT can contain functions with side effects or depend on a mutable order.

## Verification
AT-SQL-001..007 and the adversarial `INSERT RETURNING` test.
