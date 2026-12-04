# SPEC GD-UX — A modern, minimalist and professional interface

**Status:** Alpha baseline · **ID:** GD-UX-001 · The interface of §2 and §8–§10 is replaced in G9 by that of workspace-pro-spec (ADR-0016); the principles of §1 and §5–§7 still apply.

## 1. Philosophy
A single coherent surface inside QGIS: **explore, write, query and deliver**. A native Qt UI, respecting QGIS's light/dark theme, system typography, generous spacing, discreet controls, consistent icons and visible states. No landing pages, dashboards or unnecessary animations.

## 2. Dock layout
```text
┌─ GeoDuck ───────────── [Session: memory | File RO/RW] [Status] ──┐
│ Catalog explorer       │ SQL editor [tab 1] [tab 2]               │
│   ▶ memory             │ [Run] [Current] [Selection] [All]        │
│   ▼ comercial (RO)     │ SELECT ...                               │
│     schemas            │                                          │
│       tables/views     ├──────────────────────────────────────────┤
│   + Attach / Detach    │ Results [#1] [#2] [Runs]                 │
│                        │ Paged preview / error / plan             │
│                        │ [Load active into QGIS] [Load chosen]    │
└────────────────────────┴──────────────────────────────────────────┘
```

The explorer can be collapsed; the editor and results area has adjustable splitters. The dock can be resized, with informative empty states.

## 3. Defined interactions
- **Start:** a discreet «In memory» / «File» card, a file selector, a «Read only / Read and write» toggle, a «Start session» button. The UI unlocks when the session is confirmed.
- **ATTACH:** a `+` icon next to the catalogs; a dialog with path, alias, RO/RW; feedback at the end.
- **DETACH:** a «Detach» context menu with confirmation if GeoDuck's own operations are active. Do not show a false warning that QGIS layers already delivered will be lost. If there are layers connected to that database, warn that they will be unavailable until it is attached again.
- **Table/View:** double click or right-click «Load into QGIS…» with the three modes and the spatial selector if applicable. Every table loaded as Connected is editable; views and queries are read-only (qgis-bridge-spec §5.1).
- **Load mode:** a single small dialog with three options and a help line each: «In-memory copy — compatible, for small results», «Fast copy — fast and with little memory», «Connected — no copy, always up to date». It remembers the last choice. Unavailable options are shown disabled with the reason. No technical terms (`/vsimem`, GeoArrow, provider).
- **SQL:** the main «Run» button works on the current statement if there is no selection, or on the selection according to an explicit preference; unambiguous «All» and «Selection» commands.
- **Results:** tabs per statement with a readable name and ID; switching tabs selects only that result. `Load into QGIS` always labels the target result.
- **Several geometries:** a small selector with a checkbox per column, name/type/CRS; allow one or several (one layer per column). No modal for every query when there is no ambiguity.
- **Spatial options of the load dialog (G4, spatial-spec):** «Use as geometry: WKB/WKT» for `BLOB`/`VARCHAR` columns (never marked by default); «Mixed types: one layer per type» (Memory and Snapshot, on) or «Split by type» (Connected, off); «Reproject to…» (only Memory and Snapshot, off, with a known CRS).
- **Layer loaded by GeoDuck:** a «Diagnose geometries…» context menu; the result offers «Repair in a copy…» (spatial-spec §9).
- **Session:** no action for `spatial`; `LOAD`/`INSTALL` are written by the user in the editor (spatial-spec §10).
- **Progress:** operation name, state, rows processed, time, cancel; no invented percentage when there is no total.
- **Errors:** an understandable title, an expandable detail, a recovery action; keep the SQL so it can be fixed.

## 4. Visual design
- A monochrome design by default with an accent taken from the QGIS theme; semantically accessible states (success/warning/error).
- Controls with consistent heights and spacing; avoid icons without text or a tooltip.
- Non-intrusive contextual autocompletion; SQL errors highlighted without covering code.
- Closable tabs, well-known shortcuts (Ctrl+Enter runs everything or the selection, Ctrl+Shift+Enter runs the current statement — 2026-11-28 —, Esc cancels where it is safe), configurable. **F5 is not used** (in QGIS it refreshes the map); shortcuts only act with the focus inside GeoDuck (decision of 2026-11-02).
- A responsive UI inside the dock; do not use fixed sizes that make a narrow panel unusable.

## 5. Accessibility and internationalization
- Full keyboard, visible focus, accessible labels, contrast, tooltips and screen readers where Qt allows.
- Spanish first; internationalization through translation catalogs with English ready to add. **From G6 (GD-I18N-001, issue #68):** the texts in the code are in English and Spanish comes through the `i18n/geoduck_es.ts` catalog (Qt Linguist format), according to the QGIS language. GeoDuck reads it and translates with a dictionary, without `QTranslator` or `.qm`: the engine thread also translates messages and calling Qt from it is not safe; there is no GeoDuck option of its own and the QGIS language is not changed. Without a translation, the English text is shown, never an empty text. SQL, object names, data and DuckDB messages are not translated. QGIS's terms in each language are kept (SRC/CRS, entidades/features).
- Local number formats in the UI without changing SQL syntax or internal precision.

## 6. Mandatory states
`no session`, `connecting`, `ready`, `running`, `preview available`, `spatial resolution`, `transferring`, `cancelling`, `delivered`, `recoverable failure`.

For «delivered», do not show «layer ready» until the QGIS project has registered complete layers. When a database is detached, the explorer is updated; delivered layers do not appear as «disconnected» because they are independent.

## 7. UX QA
A guided task test with a non-programmer: attach a database, open a table, load points, detach and check that the layer is still visible. An advanced SQL test: create a temporary table, several SELECTs, switch results, load only one. Test the UI on Qt5 and Qt6 with different DPI sizes.

## 8. Workspace UX (G5 · `v0.6.0a1`; ADR-0013; issue #49; decisions of 2026-11-02)
A single workspace (`WorkspaceController` + `WorkspaceContent`: explorer, editor, results, log and status) with **two presentations**: own window (`QMainWindow`, **default**) and docked panel (`QDockWidget`). The diagram of §2 describes the panel; the mockup approved in issue #49 is the visual reference of both.

**Own window.** Session bar (status, «Dock into QGIS»; the DuckDB version only in «About», #149); a resizable side explorer, with «Start session» / «Close session» at the bottom; editor and results with a splitter; a collapsible bottom log with All/OK/Error filters; a status bar (task, last load with mode and source, «Show on map», «Environment diagnostics…», «About…», version). It is a **child of the QGIS main window**: it stays above QGIS, minimizes with it and has no taskbar entry of its own. The **X hides it**; the GeoDuck toolbar button shows it again.

**Docked panel.** Its own title bar («GeoDuck», «Open in a window», an X that hides the panel) and session status; Explorer / SQL / Log tabs (with an error counter); in SQL, editor and results stacked with a splitter; «Load into QGIS ▾» visible; a compact message of the last load with the detail accessible. In a narrow panel labels are compacted; actions are never removed.

**Switching.** It is a presentation operation: the content changes container on the GUI thread keeping its identity and connections; SQL or a load is never repeated, nothing is cancelled and there is no `COMMIT`, `ROLLBACK` or `DETACH`. If the move fails, the source shell keeps working and it is reported.

**Where the existing actions are.**
- Explorer «+»: «Open existing…» and «Create new…»; a button to refresh the catalog.
- Context menu of a database: «Detach» (with the G3 protections).
- Bottom of «Databases»: «Start session» without an active session and «Close session» with one (decision of 2026-11-02). The help «Double click or right-click → Load into QGIS…» is on each table and view of the tree.
- Session bar: «Roll back transaction» only with the transaction aborted.
- There is no «Activate spatial…» action (decision of 2026-11-02): the user writes `INSTALL spatial; LOAD spatial;` in the editor, as in any DuckDB client (spatial-spec §10).
- Visual identity: corporate palette, shape and typography of, applied only to GeoDuck's widgets (ADR-0011).
- GeoDuck layers: «Diagnose geometries…» in the QGIS layer menu (no changes).

**«Load into QGIS ▾».** The menu shows the three modes with their description and the unavailable ones disabled with the reason. Choosing one opens **the G4 dialog with that mode checked** (geometries, CRS, «Reproject to…», mixed types); nothing changes in G3/G4.

**«Show on map».** Brings QGIS to the front and selects the layer in the layers panel. In the own window, GeoDuck minimizes to leave the map visible (decision of 2026-11-02); the GeoDuck toolbar button restores it. In the docked panel nothing is minimized. If the layer has a valid extent (not empty, finite, transformable to the project CRS with its transform context), it zooms to it. If not (table without geometry, without geometries, unknown or non-transformable extent), it does not zoom and says so: «The layer has no valid extent: it was selected without zooming». If the layer is no longer in the project, the action is disabled.

**Preferences** (`QgsSettings`, prefix `geoduck/workspace/`, with a schema version): mode, window geometry (corrected if its screen no longer exists), panel area, explorer width and splitters per mode, active tab, log filter and preview limit. Never rows, saved SQL of other processes or DuckDB state. Corrupt or old settings → safe values.

**Closing.** Hiding or closing the window or the panel is not «Close session» (session-spec §2); unloading GeoDuck follows the existing safe close.


## 9. SQL Professional (G6 · `v0.7.0a1`; decisions of 2026-11-02)

Everything lives in the same G5 `WorkspaceContent` and looks the same in the own window and in the panel; no new windows, panels or connections are created.

- **Columns in the explorer (GD-CAT-002).** Each table and view can be expanded and shows its columns as `name · TYPE`, with an icon of their own for `GEOMETRY` ones (by the type, never by the name). Help: exact type and «Accepts NULL: yes/no». They are read when expanding (session-spec `ListColumns`), with a «Loading…» node meanwhile. The search still filters by tables and views, not by columns. **Double click or dragging a column** into the editor inserts its name (quoted if needed) at the cursor position; double click on a table or view is still «Load into QGIS…» (§3).
- **Autocompletion.** A small list under the cursor, which does not cover the line being typed; the kind of each suggestion (column, table, view, schema or database, function) with its QGIS icon; keywords, without an icon. Order: columns of the statement's objects, tables, views, schemas, databases, functions and keywords. It replaces `QgsCodeEditorSQL`'s word autocompletion, so there are not two lists.
- **Editor tabs.** Above the editor («Query 1», «Query 2»…), with «+» for a new one and a close button on each tab (also with the keyboard); Ctrl+T new, Ctrl+W close, only with the focus in GeoDuck. In GeoDuck's editors, Ctrl+T no longer swaps lines (QScintilla command).
- **History.** «Open in the editor» in the context menu of each log row.
- **«Explain»** (removed in G7: `EXPLAIN` is written in the cell). A button in the «Run» row, with help that explains it does not run the statement; in a narrow row, only its icon (it does not increase GeoDuck's minimum width).
- **Language.** §5.

## 10. Notebook (G7 · `v0.8.0a1`; decisions of 2026-11-03)

Visual reference: the DuckDB UI (screenshots of 2026-11-03), **without embedding it** (roadmap, decision
2026-11-03). Everything in the same G5 `WorkspaceContent`, in window and panel.

- **Left column (window):** «Notebooks» (list, «+» new, rename, close; «⋯» with «Open notebook…» (Ctrl+O), «Save
  notebook» (Ctrl+S), «Save notebook as…» and «Recovery copy if QGIS closes unexpectedly», checked; also in the
  panel, next to the selector; ADR-0014) above «Databases» (the G5–G6 explorer, unchanged). It is a collapsible
  sidebar, like the DuckDB UI's: «◫» to the left of the notebook name, or Ctrl+B, hides and shows it; it is
  remembered (decision of 2026-11-03). It is never narrower than its titles and buttons. In the panel, notebooks go
  in the selector of the SQL tab.
- **Centre:** the notebook's cells, one under the other, with scrolling (DuckDB UI screenshots, 2026-11-03). Each
  cell:
  - **Left margin:** a «⠿» handle to **drag** the cell to another position (its text, database and result move
    with it; nothing runs) and three «˅» to **fold** separately the whole cell, the editor and the result. Above
    each cell, «+» on hover inserts a cell there.
  - **Header:** a ▶ button (runs the cell) with a ▾ menu («Run cell», «Run selection», «Run cell and advance», each
    with its shortcut, like the DuckDB UI) and, on the right, the database selector: a drop-down with the database
    icon, its name and «▾», with a border, so it does not look like a button (2026-11-03).
  - **Editor** (grows with its text, from one line; with line numbers) and, below, the **result** with its own
    background and a line above it: on top «N rows in X ms» (with several statements, «N rows · K statements in
    X ms», like the DuckDB UI) and its buttons; below, the table, with a soft grid and the height its rows need.
    With a single result its tab is not shown (the label already says it); with several statements, one tab each.
    A cell without a table (`CREATE`) shows only the label, without buttons (decision of 2026-11-03: option A). The
    buttons: «Load ▾» (layer icon and short text; the help and accessible name say «Load into QGIS») and «Export ▾»
    (CSV or Parquet, the whole query). No «Copy» button: Ctrl+C copies the selected cells of the table, separated by
    tabs (with the whole table selected, also the column names). The «N rows in X ms ⓘ» label has as its help the
    **summary** of the result (GD-NB-004): «N rows · M columns» and each column with its type, without new queries.
  - **Right margin:** «⛶ Sheet view» (Ctrl+E): the cell takes the whole centre, with the editor above and the result
    below separated by a splitter; ⛶ again (or Escape) goes back to the list of cells. Below, a «⋯» menu, like the
    DuckDB UI: «Move cell up» (Ctrl+↑), «Move cell down» (Ctrl+↓), separator, «Duplicate cell» and «Delete» (with
    confirmation if it has SQL). Folding stays in the left margin.
  - The active cell has the accent border. At the end, «+ Add cell».
  - Keyboard (besides the mouse): Ctrl+↑/↓ moves the active cell up or down.
- **Docked panel:** minimalist, only the essentials (decision of 2026-11-03): in one row, the notebook selector,
  «▶ Run all» and «Cancel»; cells with ▶, database, editor and result; «Export ▾» and «Load into QGIS ▾» at the
  bottom, for the active cell.
- **Cell as a card:** rounded border; the active one with the accent border; the left (⠿ ˅) and right (⛶ ⋯) margins
  stay outside the card; the database as a drop-down (in red if it was detached).
- **No right column** (decision of 2026-11-03): the summary repeated the table; it stays as the ⓘ help.
- **Log** (window): folded by default into one line, «▸ Log · All (N) · OK (N) · Error (N)»; «▸», or choosing a
  filter, opens it; it is remembered. In the panel it goes in its tab, always open.
- **Notebook top bar:** «◫», notebook name, «▶ Run all» (no shortcut) and «Cancel»; no row selector (fixed preview
  of 20, sql-editor-spec §4). No «Statement», «Selection» or «Explain» (decision of 2026-11-03): those live in the
  ▶ of each cell.
- **Shortcuts** (only with the focus in GeoDuck, like the DuckDB UI): Ctrl+Enter runs the active cell;
  Ctrl+Shift+Enter, only its selection; Shift+Enter runs the cell and moves to the next one (creating it if it is
  the last); Alt+↑/↓ changes cell; Ctrl+↑/↓ moves it; Ctrl+E sheet view.
- Performance: a result is created when its cell finishes and its height is bounded (its own scrolling). Measured in
  E3 (QGIS 3.34 · Qt 5 and 4.2 · Qt 6): 100 cells are created in under 1 s (12 ms the next one), run in 4–5 s with
  200 rows each and take ~0.5 MB per result; scrolling and switching notebooks are smooth. That is why all cells
  keep their table (those not visible are not freed).
