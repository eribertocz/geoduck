# SQL editor

<span class="gd-time">5 minutes</span>

**+** opens a new query. You write DuckDB SQL, with spatial functions (`ST_Area`, `ST_Buffer`,
`ST_Intersects`…).

![A query with its result](img/query.png)

## Run

- **Ctrl+Enter** (or the ▶ button) runs **everything**; if you select a part, only **the selection**.
- **Ctrl+Shift+Enter** runs only the **marked statement**: the one at the cursor, with the teal bar to the
  left of the text. Also the ▶ in the margin.
- **Esc** cancels while it runs.

The query runs in the active database ("Active database ▾" above the editor). Name another database in full:
`other.main.table`.

## Before deleting data

GeoDuck asks before running what deletes or changes data for good: `DROP` of a table, view or schema, `TRUNCATE`,
and `DELETE` or `UPDATE` without `WHERE`. Also before installing an extension that is not official DuckDB (for
example, `INSTALL h3 FROM community`). "Cancel" runs nothing of the script.

- **Do not ask again in this session**: until you start GeoDuck again.
- **Do not ask again for "h3"**: that extension no longer asks.

## The result

Below, the same grid as tables: sort, filter, copy, summary and detail. From its bar: **Export ▾** and **Load
in QGIS ▾**. **Ctrl+J** folds or opens the result.

If the query took more than 300 ms, GeoDuck stores the result once ("Preparing…") so scrolling, sorting or
exporting doesn't repeat it.

## Messages and errors

Each statement gets ✓, ✕ or – (didn't run) in the margin. An error opens **Messages** by itself, with the line
and the word where it is, and a button to fix it when the engine suggests something ("Change to «parcels»",
"Use TRY_CAST"…). Fixes only change the text: they never run anything. See [Common errors](errors.md).

Half a second after you stop typing, the parser checks the syntax and underlines what is wrong, without
running anything.

## Type fast

- Autocomplete for databases, tables, columns and functions (Ctrl+Space).
- When you open `(` after a function, its parameters.
- Snippets: type `sel`, `cnt`, `gb`, `join`… and press Tab.
- Double-clicking a column in the explorer writes its name in the editor.

All shortcuts: [Keyboard shortcuts](shortcuts.md).

## Save

**Ctrl+S** saves the query as `.sql`. While you type, GeoDuck keeps a recovery copy: if QGIS closes suddenly,
it offers **Recover** next time. If you close QGIS with new unsaved queries, they come back by themselves next
time, with ● until you save them.
