# Contributing to GeoDuck

Thank you for your interest in GeoDuck! 🦆

## Reporting a bug

1. Open **GeoDuck › Diagnostics › Copy** and paste the result in a new
   [bug report](https://github.com/eribertocz/geoduck/issues/new/choose).
2. Describe the steps, what you expected and what happened instead.
3. Say whether any data was lost or a layer was left half-written: data-integrity bugs are treated as blockers.

You can write in English or Spanish.

## Proposing a change

- **Open an issue first** for anything bigger than a small fix, so we can agree on the scope before you write
  code.
- User-interface changes start with a **mockup** that is approved before any code is written.
- Changes to the specification (`spec/`) or to the architecture need an ADR
  ([template](.github/ISSUE_TEMPLATE/adr.md)).

## Pull requests

- One pull request per change, against `main`. The maintainer reviews and merges; nobody else merges, tags or
  releases.
- Reference the requirement (`GD-*`) and its acceptance evidence (`AT-*`) using the
  [pull request template](.github/PULL_REQUEST_TEMPLATE.md).
- The CI must be green: QGIS 3.34, 3.40, 3.44 and 4.2 × DuckDB 1.5.x and 2.x.
- If you change `spec/`, regenerate the master document: `python3 tools/spec_sync.py --write`.

## Development

```bash
python -m pip install -e ".[dev]"        # development tools (not for QGIS)
ruff check . && ruff format --check .
mypy
pytest tests/unit tests/architecture tests/engine
python tools/build_zip.py                 # builds dist/geoduck-<version>.zip
python tools/check_plugin.py dist/geoduck-<version>.zip   # same checks as plugins.qgis.org
```

The `tests/qgis` suite needs a real PyQGIS (see [`.github/workflows/ci.yml`](.github/workflows/ci.yml)). Run
one QGIS suite at a time.

## Ground rules

- GeoDuck never installs, loads or changes other people's packages, DuckDB extensions or settings without
  asking ([ADR-0011](spec/docs/adr/0011-coexistence-with-other-duckdb-plugins.md)).
- DuckDB errors are shown to the user as they are.
- Comments only where they are needed. New code and comments are written in English.
- By contributing you agree that your contribution is licensed under `GPL-2.0-or-later`.

## Code of conduct

Be kind and respectful. Harassment of any kind is not tolerated.
