# ADR-0011: coexistence with other plugins that use their own DuckDB

**Status:** Accepted (architect's ruling, 2026-11-01)
**Related:** ADR-0005 (compatibility), ADR-0009 (dependencies by matrix), `spec/docs/security.md`,
`spec/docs/technology.md` (Packaging).

## Context

In the Windows test of 2026-11-01 (QGIS 3.34.15), the **QDuckDB** plugin was active and **bundles its own
copy of DuckDB 1.4.4** in its folder (`plugins/qduckdb/embedded_external_libs/duckdb`).

All QGIS plugins share one process and one Python interpreter. In that interpreter there can only be **one**
`duckdb` module loaded: the first one imported stays for everyone. Two situations were observed:

- Before installing anything, `import duckdb` returned QDuckDB's 1.4.4, below GeoDuck's minimum (1.5.0).
- After installing `duckdb==2.0.0` in the user *site* and restarting QGIS with QDuckDB active, GeoDuck got
  2.0.0, and **QDuckDB started running with DuckDB 2.0.0** instead of its 1.4.4. Whether QDuckDB works like
  that was not checked.

Which version wins depends on the load order and on `sys.path`, which GeoDuck does not control. It is a
coexistence risk (R11) with any plugin that bundles or pins its own DuckDB.

## Decision

1. **GeoDuck does not silently change or replace other plugins' dependencies.** Specifically, GeoDuck never:
   - installs, upgrades or uninstalls packages on its own (already established: no silent `pip`);
   - alters `sys.path`, `sys.modules` or the load order to impose its `duckdb` version;
   - changes, disables or writes into other plugins' folders.
2. **GeoDuck diagnoses and explains.** The diagnostics show the **effective version** of DuckDB and **where
   it was loaded from**. If it comes from another plugin's folder, it warns and names that plugin («DuckDB
   origin» check, PR #21). If the effective version is below the minimum, the diagnostics fail and the panel
   does not allow starting a session, as with any other unsupported version.
3. **The decision is the user's.** GeoDuck's install instructions warn that, if another plugin uses its own
   DuckDB, installing one in the QGIS environment can change the version that plugin gets. Before
   installing, the user should check the diagnostics.
4. **Pending risk.** Coexistence with QDuckDB is documented as an open risk. Any solution beyond diagnosis
   needs a new ADR: coordination with QDuckDB's maintainers, isolating the engine in a separate process or
   an agreed compatible version range. It will be re-evaluated in G11 (Reliability & Distribution;
   renumbered on 2026-11-02, 2026-11-03 and 2026-11-05).

## Update (#193, 2026-11-14)

The official `spatial` extension is part of GeoDuck: each GeoDuck session loads it at start and, if
missing, installs it from DuckDB's signed official repository (spatial-spec §10). Nothing of the above
changes: GeoDuck still does not touch other plugins' packages, `sys.path`, folders or configuration, and no
other extension is installed or loaded on its own. The extension stays in the user's DuckDB extension
directory, as when the user runs `INSTALL spatial`.

## Alternatives rejected for now

| Alternative | Why not |
|---|---|
| Bundle our own DuckDB under another module name | DuckDB's native extension registers itself as `duckdb`; renaming it is not a supported path and would duplicate binaries in the ZIP, which does not accept binaries (plugins.qgis.org) |
| Force GeoDuck's version by changing `sys.path` or `sys.modules` | It silently replaces another plugin's dependency: it contradicts decision 1 |
| Run DuckDB in a separate process | It changes the session architecture (ADR-0001, ADR-0006) and the Arrow transport; out of the current Alpha scope |
| Disable the other plugin automatically | It acts on the user's configuration without consent |

## Consequences

- Pro: GeoDuck does not break other plugins on its own initiative, and the user sees the real cause when
  there is a conflict.
- Con: with a plugin that bundles an old DuckDB, GeoDuck can be unusable until the user decides (disable
  that plugin, or accept that it gets another version).
- Certification evidence must record which plugins with DuckDB were active in each cell.

## Verification

- `tests/unit/test_diagnostics.py`: «DuckDB origin» warning with the real path observed on Windows
  (`plugins/qduckdb/embedded_external_libs/duckdb`) and on Linux; version 1.4.4 → DuckDB FAIL (PR #21).
- `tests/architecture`: no GeoDuck module changes `sys.path` or `sys.modules`. The rule is added when this
  ADR is approved.
- Windows certification: repeat the cell with QDuckDB active and inactive and record the effective version.
