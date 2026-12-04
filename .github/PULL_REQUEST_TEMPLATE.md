## Phase / version
<!-- e.g. G12 · v0.13.0a1 -->

## Summary
<!-- what changes and why -->

## Requirements (`GD-*`) and issues
<!-- Closes #N · GD-SES-001 -->

## Acceptance evidence (`AT-*`)
<!-- command run, combination (QGIS/Python/DuckDB/PyArrow) and result; link to the CI artifact -->

| Test | Combination | Result |
|---|---|---|

## Risks and known limitations
<!-- a failing test or a real limitation is documented here, never hidden -->

## Dependency changes
<!-- none / details and justification -->

## Alternatives considered

## UI screenshots (if any)

## Checklist
- [ ] The DuckDB connection is only used inside the Session Worker (except the documented cancellation case).
- [ ] No QGIS/Qt project object or widget is touched outside the main thread.
- [ ] No contract change in `spec/` (if there is one, link the approved ADR and run `tools/spec_sync.py --write`).
- [ ] Tested with DuckDB 1.5.x and 2.x.
- [ ] `CHANGELOG.md` updated.

> Only the maintainer merges into `main`.
