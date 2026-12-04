# ADR-0013 — One workspace, two presentations

**Status:** Accepted (2026-11-02) · **Phase:** G5 · Workspace UX (`v0.6.0a1`) · **Issue:** #49
**Related:** ADR-0010 (boundaries), ADR-0012 (three modes), ui-ux-spec §8, session-spec §2.

## Context
GeoDuck lives today in a `QDockWidget`. The design approved in issue #49 asks to work in a wide window of its
own (default) or in a docked panel that leaves the map visible, with the same content. The DuckDB session,
the worker, the results, loads in progress and the editing of Connected layers cannot be duplicated or
restarted by switching presentation.

## Decision
- A **single** `WorkspaceController` (state and coordination) and `WorkspaceContent` (explorer, editor,
  results, log and status) per GeoDuck instance.
- Two interchangeable shells: `WindowShell` (`QMainWindow`, child of the QGIS main window) and `DockShell`
  (`QDockWidget`). Only one is visible.
- Switching = moving `WorkspaceContent` from one shell to the other on the GUI thread, keeping identity and
  connections. Tasks belong to the controller and services, never to a shell.
- Closing or hiding a shell does not close the session.
- Presentation preferences in `QgsSettings` (`geoduck/workspace/`) with a schema version.

## Rejected alternatives
- **Two synchronized interfaces:** duplicates signals and state; risk of double runs.
- **A floating `QDockWidget` as a window:** does not give a real work window (menus, size, focus) on Windows.
- **Recreating editor and results when switching:** loses cursor, selection and results, or repeats queries.
- **A second DuckDB session:** a file in write mode accepts a single process and the state is not shared.

## Consequences
- Explicit Qt ownership: the content is never left without a parent or with two.
- Signals connected to the controller only once (idempotent); a test of 20 switches (AT-UX-012).
- Reversible move: if it fails, the source shell keeps working and nothing is repeated (AT-UX-014).
- G6 (SQL Professional) is built on `WorkspaceContent`, without new shells.

## Invariants and rollback
No repeated SQL or loads, no `COMMIT`/`ROLLBACK`/`DETACH` for switching, no pending changes lost, no
extensions loaded silently. Going back to the single panel (G4 behaviour) is possible by removing
`WindowShell`: the content and the controller do not depend on it.
