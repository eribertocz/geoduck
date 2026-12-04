# Open, create and close databases

<span class="gd-time">3 minutes</span>

## Open a database

1. "+" in the explorer › **Open database…**
2. Choose the file (`.duckdb`, `.ddb` or `.db`).
3. If you only want to read it, tick **Read only**.

The database name in the explorer is the file name (without the extension). If that name is taken, GeoDuck
suggests another.

## Recent databases

GeoDuck remembers the last 5 databases you opened (only their name, path and mode; never data).

- On the start page, under **Start GeoDuck**, the **RECENT** list: one click starts GeoDuck with that database.
- With GeoDuck started: **+ › Open recent ▸**. At the end, **Clear the list**.
- A favorite or a tab of a closed recent database opens it by itself, in its mode.

## Create a database

- **Create database…**: a new file. GeoDuck never overwrites an existing one.
- **In memory:** in **Open database…** type `:memory:` as the file. It has no file: lost when the session
  closes, unless you save it as a file.

## Use as active database

Right-click a database › **Use as active database**. Also from "Active database ▾" in the editor or with
**Ctrl+K**. Queries run in the active database.

## Close a database

Right-click › **Close database**. The active database and the last one cannot be closed: the menu says so in
grey.

- If it has **Connected layers**, they become "unavailable" and come back with **Open again**.
- If it is **in memory** and has layers, GeoDuck asks you to save it as a file first.
- If a layer has **unsaved changes**, save or discard them in QGIS first.

## Delete a table or a view

Right-click the table › **Delete table…** (or **Delete view…**). GeoDuck shows its rows and columns and asks you
to confirm: it cannot be undone.

- If **Connected layers** read it, the warning says which: they will become "unavailable".
- If one of those layers has **unsaved changes**, save or discard them in QGIS first.
- In a database opened **read-only**, the option is greyed out.
- If DuckDB cannot delete it (for example, another table uses it as a key), its message is shown as it is.
