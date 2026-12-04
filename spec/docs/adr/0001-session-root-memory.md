# ADR-0001: one DuckDB session with an in-memory root

**Status:** Accepted for Alpha · **Date:** 2026-11-01

## Context
The user needs to start `:memory:` or pick a `.duckdb` file RO/RW, and to attach/detach databases from the UI or SQL without keeping files open after `DETACH`.

## Decision
GeoDuck creates an explicit physical connection to `:memory:`. Files —including the one chosen at start— are added as `ATTACH` catalogs. The Session Worker keeps the life cycle; the internal root is protected against a detach from the UI.

## Consequences
Pro: it is always possible to go back to the root catalog and detach the main database without destroying the editor; temporary objects independent of files.

Con: it helps to explain what the «visible main database» is versus the physical root, and to check that `USE`/catalog names do not confuse the user. The root is not a second engine.

## Verification
AT-SES-001..005, especially external locks after detach and no hidden references.
