# ADR-0014 — Notebooks on disk: an explicit `.sql` file and a recovery copy

**Status:** Accepted (2026-11-03) · **Phase:** G7 · Notebook (`v0.8.0a1`)
**Related:** security.md §4, sql-editor-spec §7 («G7 · Notebook»), ui-ux-spec §10, GD-SQL-008.

## Context
Until now notebooks lived only in memory (GD-SQL-008, no phase): when closing QGIS, or if it hung, the SQL
written was lost. security.md §4 did not allow saving SQL to disk without an explicit preference, because SQL
can carry paths or keys (`ATTACH`, `CREATE SECRET`). Being able to save and open notebooks, and not losing
work if QGIS closes because of a failure, was requested.

## Decision
- **A `.sql` file the user chooses** («Save notebook…», «Open notebook…», Ctrl+S and Ctrl+O). Open format
  (`geoduck.domain.notebook_file`): each cell starts with `-- %% cell · database: <database>`; since these are
  comments, the file can be edited in any editor and runs as it is in DuckDB. An `.sql` without marks opens
  as one cell. A notebook with a file **saves itself** to it after each change.
- **Recovery copy**, **on by default** and can be turned off («⋯» of «Notebooks»): after each change, the SQL
  and the database of each cell of all notebooks (never results) in the QGIS profile folder
  (`geoduck/recuperacion/<session>/`). Each open QGIS uses its own folder with a `QLockFile`; a clean close
  deletes it. If, when GeoDuck opens, there is a folder whose lock is free (its QGIS no longer exists),
  «Recover» or «Discard» is offered; in both cases it is deleted.
- Every write is atomic (temporary file next to the target and rename).
- When QGIS starts, the saved notebooks that were open are reopened: `QgsSettings` holds only their paths and
  that of the active one (not their SQL); the help of each notebook says where it is saved.

## Rejected alternatives
- **Saving notebooks on their own when QGIS closes, without a chosen file** (like the DuckDB UI): writes the
  user's SQL to disk permanently without being asked.
- **Own format (JSON):** it does not open or run outside GeoDuck.
- **Saving inside the `.qgz` project:** mixes the SQL with the project and shares it unintentionally.

## Consequences
- security.md §4 changes: SQL is written to disk only (a) in the file the user chose and (b) in the recovery
  copy in their profile, which is deleted on a clean close and can be turned off. If the SQL has a key, it
  stays in those files: the guide and the option's help warn about it.
- An SQL line starting with `-- %% cell` would split the cell when the file is reopened.
- If the user edits the same file outside GeoDuck while it is open, the last one to save wins.
