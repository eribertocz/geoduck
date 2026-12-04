# ADR-0010: package structure and verified import boundaries

**Status:** Accepted (architect's final ruling, 2026-11-01) — revision 3
**Related:** `spec/docs/architecture.md` §2, §6 (the indicative structure can be simplified «without
changing boundaries»); ADR-0006; ADR-0011

**Changes from revision 2 (final ruling):** the `qgis_bridge` row is approved.

**Changes from revision 1:** the table reflects exactly what the test enforces. Access to the root module
`geoduck` (only `__version__`), the rules planned for `qgis_bridge` (G3) and the complementary rule of
ADR-0011 are made explicit.

## Context

The indicative structure uses a `geoduck/duckdb/` subpackage. Inside the package, that name is confused with
the external `duckdb` package and makes it hard to read what each module imports. Besides, the boundaries
between layers only hold if something checks them automatically on every PR.

## Decision

1. **Packages:** `domain/` (pure), `app/` (use cases), `engine/` (formerly `duckdb/` in the indicative
   structure), `infra/`, `ui/`, `qgis_bridge/` (formerly `bridge/`, created in G3) and `plugin.py` as the
   composition root. `__init__.py` only exposes `__version__` and `classFactory`, which imports `plugin`
   lazily.
2. **Import rules** («root» = the `geoduck` module, only for `__version__`):

| Package | May import | May not import |
|---|---|---|
| `domain` | standard library, `domain` | everything else |
| `app` | standard library, `domain`, `app` | `duckdb`, `pyarrow`, `qgis`, `PyQt*`, `engine`, `infra`, `ui`, `qgis_bridge` |
| `engine` | standard library, `domain`, `engine`, `duckdb`, `pyarrow` | `qgis`, `PyQt*`, `app`, `infra`, `ui`, `qgis_bridge` |
| `infra` | standard library, root, `domain`, `infra`; **dynamic** import of dependencies to diagnose them | static import of `duckdb`/`pyarrow`/`qgis`; `app`, `engine`, `ui` |
| `ui` | standard library, root, `domain`, `app`, `infra`, `ui`, `qgis` (including `qgis.PyQt`) | `duckdb`, `pyarrow`, `engine`, `qgis_bridge` |
| `qgis_bridge` (created in G3) | standard library, `domain`, `qgis_bridge`, `pyarrow`, `qgis`, `osgeo` (QGIS's GDAL; ADR-0012) | `duckdb`, `engine`, `app`, `ui` |
| `plugin.py` | everything (composition root); `engine` only with a lazy import | — |

3. **Automatic verification.** A test without external dependencies (`tests/architecture`, AST analysis of
   all imports, including lazy ones inside functions) enforces the table on every PR. The test includes a
   case that checks that the rule detects a violation.
4. **Complementary rule (ADR-0011).** No module of `geoduck/` changes import paths, packages, environment
   variables or other plugins (`tests/architecture/test_no_foreign_mutation.py`).

## Consequences

- Pro: a crossed boundary, such as the UI using DuckDB or the engine touching QGIS, fails in CI.
- Pro: `domain`, `app` and `engine` are tested without QGIS.
- Con: changing a rule means changing this ADR and the test together.
- When `qgis_bridge` is created in G3, its (already approved) row is added to the test.

## Current implementation and verification

- `tests/architecture/test_import_boundaries.py`: one test per module, plus `test_only_engine_imports_duckdb`,
  `test_engine_never_imports_qt_or_qgis`, `test_rules_detect_a_violation` and `test_every_package_is_covered`.
- `tests/architecture/test_no_foreign_mutation.py` (ADR-0011).
- It runs in the CI job «lint · types · architecture · unit».

## Resolutions of the final ruling (2026-11-01)

1. The `qgis_bridge` row is approved. **Update (2026-11-02, ADR-0012):** `qgis_bridge` may import `osgeo`
   for the Snapshot mode. It talks to the session only through the protocol it gets from the composition
   root, never by importing `engine` or `app`.
2. `plugin.py` importing `engine` only lazily is accepted.
3. `infra` importing `duckdb`, `pyarrow` and `qgis` only dynamically, to diagnose them, is accepted.
