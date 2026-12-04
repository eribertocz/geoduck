# SPEC GD-WSP — Workspace Pro (new interface)

**Status:** Proposed · G9 · `v0.10.0a1` (decisions of 2026-11-05 and 2026-11-06; ADR-0016) · **IDs:** GD-WSP-001..012

## 1. Goal and principles
A **new from scratch** database administration interface, modern and minimalist (TablePlus-like), that replaces the
G5–G8 one. The current one is not fixed or reused: it is built separately and replaces it when it covers everything
(§12). The engine, the session, the loads and the send to DuckDB (G1–G8) do not change: only what the user sees.

Principles (2026-11-05):
- **Tremendous ease without losing detail.** The common in one or two clicks, with correct defaults. Detail is not
  lost: it is one click away, visible when needed and hidden when not.
- **Less is more.** Every control earns its place; options appear only when they apply.
- **Short messages, in plain language**, without technical jargon in the common case.
- **Nothing that can break without undoing it**; what is irreversible is said beforehand.
- **Keyboard for those who want it** (Ctrl+K, shortcuts) and the mouse for everything.
- **Screenshots before building** each screen, approved before work starts (E0b onwards).
- **The balance between options and clarity, across the whole interface** (2026-11-06). More options complicate;
  removing them fails too. For each screen: the common in one click with the right default; the advanced one step
  back («More options…»), never removed; only what applies in that case is shown; each option says in one line what
  will happen, and before an action the user sees in one sentence what is going to happen. So the user always knows
  what they are doing.

## 2. Technology (GD-WSP-001; ADR-0016)
Qt Widgets from `qgis.PyQt`, in QGIS 3.34+ (Qt 5) and 4.x (Qt 6), with **its own design system** (§10). No web
engine (Qt WebEngine is not in every QGIS installation, ADR-0016) and no QML as the base. Hand-drawn components where
Qt looks dated (grid, tabs, sidebar, chips, notices, palette). The QGIS SQL editor (`QgsCodeEditorSQL`), the map
canvas and dragging from the layers panel are kept. New package `geoduck/ui/pro/` (the `ui` layer of ADR-0010); the
current interface is retired in E6.

## 3. Layout (GD-WSP-002)
- **Own window** (default) and **panel docked** in QGIS, with the same session and the same tabs (ADR-0013 still
  holds). «Dock into QGIS» / «Window» switches without losing anything.
- **DuckDB status** (2026-11-06: without one more bar): in the window, above the sidebar («GeoDuck» and «● Active»,
  with «⋯»: Refresh databases, **Close session**; without the database, which is shown in the explorer). **Each action
  in a single place** (2026-11-28; `orden` mockup): opening and creating databases, only in «+»; Diagnostics and
  About, at the bottom of the explorer and in «?», not in «⋯»; in the panel, in its header. The DuckDB version is not
  shown in the windows: only in «About» and in the diagnostics (2026-11-13, #149). States: «Active», «Busy», «With an
  error» and «Stopped» (no «Ready»: with «GeoDuck» in front it sounded wrong; 2026-11-13). The tab row has «Search ·
  Ctrl K» and «Dock into QGIS».
- **Button on the map** (G10, 2026-11-29; `flotante` mockup, «fixed logo» option): with the own window
  **minimized**, a white circle with the logo and the status dot (green active, amber busy, red with an error) appears
  at the bottom right of the QGIS map. On hover: «GeoDuck · status — click to go back». **One click** brings the window
  back as it was. **It can be dragged** inside the map and its distance to the bottom right corner is remembered
  (`geoduck/pro/map_button/offset`). It does not appear with the window open or hidden, or with GeoDuck docked. It is a
  GeoDuck widget inside the canvas: it changes nothing of QGIS (ADR-0011) and is deleted when the plugin unloads.
- **A single active database** (#168, 2026-11-13; `bases` mockup): DuckDB's default. In the explorer, a turquoise band
  and name with the «active» label; in the editor, «Active database ▾» shows the same one, and changing it there, with
  «Use as active database» (right-click) or with Ctrl+K changes it everywhere. All tabs run in it and new things go
  there («Send to GeoDuck», «Import files»); another database, with the full name in the SQL. A query saved with
  another database does not change it: «Activate «database»» is offered. **Close database**: any one, also the start
  `memory`, except the active one and the last one (greyed out, with the reason); an in-memory one with tables and
  without layers asks for confirmation. **«+» › New in-memory database…**, with an alias («memory» or the next free
  one). With Connected layers, see qgis-bridge-spec §5.5 (#183): a file database closes and its layers become
  unavailable; an in-memory one is saved as a file first; unsaved changes prevent it.
- **Delete table or view** (G10, 2026-11-28; `eliminar-tabla` mockup): right-click in the explorer › «Delete table…» /
  «Delete view…», at the end of the menu, separated and with the bin in red; in a read-only database, greyed out with
  the reason. A dialog with two buttons («Cancel», default, and «Delete table» in red): «Delete «t» from the database
  «b»?», rows (only of a table) and columns, «This cannot be undone». If QGIS Connected layers are loaded from that
  table or view, an amber notice says which will become «unavailable» (they come back if the table is created again).
  With unsaved changes in one of them, it is not deleted («save or discard them in QGIS first»). Underneath, `DROP
  TABLE` / `DROP VIEW` and the new catalog in a single operation; the open tab of that table closes and the footer
  says ««t» was deleted». If DuckDB cannot, its message as it is.
- **Start and close** (2026-11-06; name from #142): **«Start GeoDuck»** (a big button in the centre when it has not
  started) and **«Close session»** («⋯» menu). Before starting, **everything is greyed out** except «Start GeoDuck»,
  «Open database…», «Create database…», «Diagnostics» and «About».
- **Sidebar** (collapsible, Ctrl+B): search; **★ Favourites**; **Databases** (tree: databases, schemas, tables,
  views, temporary ones, with their access); «+» (open or create a database, import QGIS layers); at the bottom,
  «Diagnostics», «About» and the version.
- **Columns in the explorer** (#147, item 23; `explorador-columnas` mockup): each table and view expands and shows its
  columns, read when expanding from `duckdb_columns()` (the key, from `duckdb_constraints()`), without reading data
  and with «Loading…» meanwhile. A small grey icon by type (text, number, date, yes/no, other), a **key** for the
  primary key and the **geometry in turquoise**; the type on the right, grey and short. **Double click** writes the
  name at the query's cursor (or a new one's); **dragging** writes it where it is dropped; with several chosen, «zona,
  kwh»; quoted if needed (`"Nombre Cliente"`). Nothing is ever run. The search («Search tables and columns…») also
  finds columns (it opens the table and shows only the matching ones). After an `ALTER` or `CREATE OR REPLACE`, the
  columns of open tables are read again by themselves.
- **Tab area:** table and query tabs (§4, §5), with «+» (new query), close (×, Ctrl+W), reorder and remembering the
  open ones.
- **Footer:** the last notice (e.g. «Layer «consumidores» added to QGIS from GeoDuck · Connected · Show on map»). Only
  application notices (session, databases, loads, sends): information clears by itself after 6 s and an error stays
  until the next notice or until closed with ✕. What belongs to a query goes to its tab (result bar or «Messages»),
  never to the footer (#177, 2026-11-13).
- **Docked panel** (2026-11-07, after the Windows test; before, it did not go below 690 px; #147, item 28): **compact
  mode, minimum 320 px** with any tab (table, view, structure, query with a result or with an error card, history)
  and without anything overlapping; a test checks it with each one. The same options as the window, with an icon and
  tooltip where the text does not fit: ▶ without «Run», ■, the database without «Runs in», «Export» and «Load into
  QGIS» as icons, «View SQL» and the filter as icons, «Structure» as an ⓘ icon at the top; the row detail, closed. The
  **explorer** (#147, item 20; `explorador-lago` mockup) has «Explorer» and a 📌 at the top: **floating** (default) it
  opens **over** the content with the sidebar button (Ctrl+B), without repeating the session (it is in the panel
  header), and closes when something is chosen, with Esc or with a click outside; **pinned** it stays at the side
  (240 px; the editor gets narrower) and does not close by itself. It is remembered between sessions; in the window
  it is always at the side. **While layers or files are dragged it never closes**; dragging over ☰, the button lights
  up («Hold to open the explorer») and after ½ s the explorer opens, with the dotted guide «Drop on a database to take
  it to GeoDuck» (also when passing over the tree with something dragged). A window uses the same compact mode below
  640 px **or when the page does not fit with its texts**; it remembers how much it needed and goes back to the normal
  mode when it fits again (it never gets stuck: the window's minimum width is not set by the page).
- **Right-click on one or several tables** (Ctrl/Shift + click, as in Windows Explorer or QGIS) › «Load into QGIS ▸» /
  «Load N tables into QGIS ▸»: the same menu as when dropping them on the map (§9); with only one, also «More
  options…».
- **Spatial index (#154; `154` mockup, approved on 2026-11-14).** Nothing automatic. Right-click on a table with a
  geometry column and the spatial extension loaded › **«Create spatial index…»** (with two or more geometry columns, a
  «Spatial index ▸» submenu with each one). Before creating it, a two-button notice («Cancel» and «Create index») says
  what will happen: the map of its Connected layers draws faster when zooming in, and the index takes space in the
  database; if the table has no integer key, it says that its Connected layers will not use it (qgis-bridge-spec §5.2)
  and that editor queries will. While it is created, the footer says «Creating spatial index on «table»…» with
  «Cancel»; at the end, «Spatial index created on «table» (3.6 s)». A table with an index has the «index» mark in the
  explorer and the menu offers **«Remove spatial index»**, without asking (it can be created again). In a read-only
  database the option is greyed out with the reason. Errors, with DuckDB's text as it is. SQL: `CREATE INDEX
  "<table>_<column>_rtree" ON … USING RTREE (column)` / `DROP INDEX`; the catalog reads the indexes from
  `duckdb_indexes()`. Measured: with 10 million points, a close view goes from 233 ms to
  26 ms; with 1 million or with large views it does not change.

- **User guide (#150; `150` mockup, approved on 2026-11-15).** The guide (MkDocs Material, Spanish and English,
  `docs/guide/`) goes **inside the plugin** (`geoduck/guide/<language>/`, built by `tools/build_guide.py`) and opens
  in the browser, also without internet (search included); the language is QGIS's (Spanish or, for any other,
  English). Access: the **«?»** in the bar, next to the magnifier (User guide · F1, Start here, Keyboard shortcuts,
  What's new, Report a problem…, Environment diagnostics, About GeoDuck); **F1** opens the page of what is visible
  (the editor, a table or, without tabs, «Start here»); **«First time? Start here · 5 min»** when there are no tabs;
  **«More information»** on the error cards the guide explains; and **Database › GeoDuck › User guide**. «Report a
  problem…» copies the diagnostics (versions, never data) and opens the page that explains what to send. If an
  installation does not bring the guide, the footer says so. The CI checks that both guides have the same pages,
  anchors and images, and builds it with `--strict` (links and anchors). Screenshots are generated by
  `tools/guide_shots.py`. Publishing on the web, GIFs and the PDF shortcut sheet, in #200 (G11).

- **The brand** (2026-11-07): the **GeoDuck logo shows the session state** in the
  sidebar and the panel header: a dot in its corner (green ready, amber working, red with an error); without a
  session, the logo in grey and without a dot. A click on the logo opens the session menu, **only with what applies**:
  without a session «Start GeoDuck»; with a session «Close session» (never a greyed-out «Start»; one session at a
  time); also «Open database…», «Create database…», «Environment diagnostics» and «About GeoDuck». The GeoDuck button
  in the QGIS toolbar has the same dot. Without a session, the start screen shows the big logo in grey. Dialogs use
  the brand colours (main button and links in turquoise, warnings with an amber `#F2A33A` stripe; §10); «About» also
  has a turquoise band at the top and «Geo**Duck**». In the timeline (§9), the total is the lake with the duck at its
  tip. **«A duck to the lake»:** when dragging tables from the sidebar the duck is shown with how many it carries
  (amber bubble); the database where QGIS layers will be dropped is painted light turquoise with the duck (the image
  of the layers dragged from QGIS is drawn by QGIS). **The lake, more noticeable** (#147, item 21): on hover, the
  database row in soft turquoise with a border, «Drop here · main» and the duck with ripples expanding in a loop
  (1.2 s); on drop, a ring leaves the duck and crosses the row (0.4 s) and the duck gives a little jump; then the new
  table appears highlighted in turquoise with «new» and fades in 2 s, with the tree open down to it. With «fewer
  animations» in the system, the same states without movement.

## 4. Table tab (GD-WSP-003)
It opens with a **double click** on a table or view (sidebar, ★ or Ctrl+K). Read only in G9.
- **Data:** a fast paged grid (rows are asked from DuckDB on demand; never the whole table), with row numbers. It is
  **the same grid as a query result** (§5; #144, `resultado` and `filtros` mockups):
  - **Header: type icon and name** (`tipo-columna` mockup, 2026-11-13): before the name, a grey 16 px icon of the
    type family («123» integers, «1,2» decimals, «Aa» text, calendar date, clock date and time, «✓» boolean, «{}»
    lists, structs and JSON, «01» binary, «?» others). Geometries have the QGIS icons (points, lines, polygons; mixed
    if the rows of the page are mixed or there are none). The full type goes in the header help, in the row detail and
    in «Structure»: the column is as wide as its name and its data need.
  - **Sort:** the ⇅ icon that appears when hovering over the header (ascending, descending, no sort); the sorted
    column has its turquoise arrow. DuckDB runs it.
  - **Selection like a spreadsheet:** click on a cell (turquoise border), on a column name (the whole column) or on
    a row number (the whole row); Shift/Ctrl for several and Ctrl+A for all; **Ctrl+Space** chooses the whole columns
    of what is chosen and **Shift+Space** its rows (2026-11-28). Selecting whole columns is **logical**: it covers all
    filtered rows, not only the page, and does not bring the data to the screen.
  - **Ctrl+C** copies what is chosen separated by tabs, without headers; **Ctrl+Shift+C** and «Copy with headers» on
    the right-click, with them. With whole columns of a result longer than what is visible, DuckDB reads it. With
    nothing chosen, the whole result.
  - **«Export ▾» brings together copying and saving** (2026-11-28; `exportar` mockup): first «Copy to clipboard» —
    **TSV** (Excel, Google Sheets) or **CSV** with commas —, which copies **the whole result** with its filters and
    sort and **with headers**; then «Save to file». No separate copy button. When copying, the button turns into
    **✓** for about 2 s with «N rows copied». **No row cap** (2026-11-28): DuckDB writes the text (`COPY … TO` a
    temporary file, in the background), not Python; measured with 963 625 rows × 45 columns: 384 MB of text in about
    4 s.
  - **Summary of the chosen column** (in the footer): sum, average, minimum, maximum and nulls (in a non-numeric
    column, minimum, maximum and nulls), computed by DuckDB over all filtered rows.
  - **Filters** (joined with AND; DuckDB runs them page by page; DuckDB validates them before applying them: an
    error stays in red with its reason and the table **keeps the last valid filter**):
    - **A row of boxes under the headers**, **always visible** together with the `WHERE` bar (2026-11-29: without
      the funnel that showed or hid them, which was confused with «Clear filters»). It accepts text (contains),
      comparisons (`>50`, `10..50`, `=South`), `IS NULL` / `IS NOT NULL` (SQL as it is, never translated), regular expressions (`/…/`,
      `/…/i`, with `regexp_matches`) and SQL starting with an operator (`> 50 AND < 100`, `IN (1, 5)`, `LIKE 'a%'`,
      `BETWEEN`, `IS NULL`, `NOT IN`): each part joined with AND or OR starts with its operator and gets the column in
      front.
    - **One place per filter and removing without ambiguity** (2026-11-28; `filtros-ideal` mockup): each filter lives
      in a single place — a column's in its box, free SQL in `WHERE`, text in the search —; **no chips**. A column
      that filters paints its name in turquoise with ⏷ (also with the row of boxes hidden). **Remove one:** the **✕**
      inside its box, `WHERE` or the search (also Esc). **Remove several:** a single button next to the counter,
      **«Clear filters (N) ▾»** with the crossed-out funnel (in compact mode, only the funnel and the number), whose
      menu lists the active groups — «Column filters», «WHERE condition», «Search» — and «All filters». **Without
      rows**, the headers and their boxes stay and the body says «No row meets these filters. Fix or remove one above
      (✕), or use «Clear filters»». Sorting (⇅) is not a filter. Row numbers have their own background. Counter
      «1 234 of 1 000 000 rows».
    - **Right-click on one or several cells:** a **«Filter ▸»** submenu (2026-11-28; `copiar` mockup): equal to or
      different from those values; contains or does not contain (text only, case-insensitive; `ILIKE`, «does not
      contain» keeps the empty ones); greater, less, greater or equal, less or equal and «Between…» (only numbers and
      dates; «Between…» leaves the box with `BETWEEN v AND ` and the focus to write the other end); only empty or
      without empty. Those that do not fit the column, greyed out. Below, «Copy» and «Copy with headers». The same
      column is combined with «or» (`IN`), different columns with «and»; excluding is `IS DISTINCT FROM` / `NOT IN`
      (empty rows are not lost) and, with several columns, `NOT (… and …)`, which is written in the `WHERE` bar (where
      it is seen and deleted). The menu shows the exact condition before applying it; what concerns one column is
      written in its box.
    - **`WHERE` bar:** a free SQL condition (columns, functions, also spatial ones), with autocompletion
      (Ctrl+Space). A single condition: no `;`, no comments and with balanced parentheses and quotes (so it never
      changes the page, the sort or the total). **Collapsible, like Power BI's formula bar** (2026-11-28; `where` v3
      mockup): folded, one line; with ⌄, the whole text wrapped in lines, up to 5 and then with its own scrolling; ⌃
      folds it again, and **a click outside folds it by itself** (2026-11-29; the autocompletion list does not count
      as outside). Enter applies; Shift+Enter, a new line (if folded, it unfolds).
    - **«View SQL»** (`</>`, only in the tab of a table or view; `ver-sql` mockup, 2026-11-29) shows the full query
      (with filters and sort) and opens it in a query tab; it is at the top right, next to «Export» and «Load into
      QGIS», which use that same query. In a query it is not there: its SQL is already in the editor.
  - **Search** in the table (text in the text columns).
  - **Continuous scrolling** (#170, `scroll` mockup approved on 2026-11-13; performance-spec §9): no ‹ ›. The wheel,
    the keys (↑ ↓, PgUp/PgDn, Ctrl+Home/End) and a scrollbar of its own take you to any row (also with a billion: each
    step of the bar is several rows); while dragging it, «row 482 301». The grid has only the visible rows; missing
    blocks of 100 are asked for when it stops (by `rowid` if they are consecutive, otherwise with `OFFSET`) and look
    like light grey bars until they arrive; in memory, never more than a few thousand rows. The footer says what is
    visible, «Rows 482 301–482 308 of 1 000 000», on one line; with the total estimated from the metadata, «of ≈
    1 000 000» until it is counted.
  - **Row detail** (right panel): follows the chosen cell (click or ↑ ↓); each field with its type and its full value;
    the geometry summarized (type, CRS, number of vertices); copy value. No ✕: it is shown or hidden with its ◫ icon
    (turquoise = open). **It starts folded** (2026-11-28): it opens with ◫.
- **Structure:** columns (name, type, nulls, key), rows, approximate size and the `CREATE` statement.
- **Action buttons with an icon only** (2026-11-13), in the window and in the panel: «Export», «Load into QGIS»,
  «View SQL», «Search» (Ctrl+K), «Dock into QGIS» and «Copy error» of the error card, like the «Result» bar; the help
  and the accessible name say what they do.
- **Actions:** **at the top, to the right of the filter bar, in tables and in query results, in the same order**
  (2026-11-28): «Export ▾», «Load into QGIS ▾» and the row detail ◫ (in a table, «View SQL» `</>` goes before
  «Export»); the table footer keeps «Data | Structure» and the rows. Copying a value from the detail shows ✓. «Load
  into QGIS ▾» (§7), «Show on map» after loading, «Export ▾» (copy to clipboard and save to file), Ctrl+C on the
  selection.

## 5. Query tab (GD-WSP-004)
- The QGIS SQL editor with highlighting, line numbers and the G6 autocompletion (databases, tables, columns,
  functions).
- **Modern editor** (#146, items 17, 29 and 30). Everything in GeoDuck's editor, without touching the QGIS options
  (ADR-0011); none of this runs SQL (the parameter help only reads `duckdb_functions()`):
  - **Pairs and indentation:** `() [] {} '' ""` close by themselves (not before a word or inside a text or a
    comment); typing the closing one skips it; Backspace in an empty pair deletes both; with a selection, it wraps it.
    4-space indentation (never tabs): Enter keeps it and increases it after `(`, `CASE` and `WITH … AS (`; Enter
    between `(` and `)` leaves an indented line and moves the closing one down; `)` and `END` at the start of a line
    go down one level. Tab and Shift+Tab indent the selection; Backspace in the indentation removes 4 spaces.
  - **Scrolling:** the width of the horizontal bar is that of the longest line (measured after typing); Alt+Z wraps
    long lines to the window (remembered); Shift+wheel scrolls sideways.
  - **Find and replace** (Ctrl+F / Ctrl+H): a compact bar above the editor with the counter («3 of 12»), Enter/F3 and
    Shift+Enter/Shift+F3, case, whole word, regular expression and «in selection» (turned on by itself if the
    selection has several lines); all matches are marked; «Replace all» is a single undo step. Ctrl+G: «Go to line»,
    in the same bar.
  - **Editing:** Ctrl+/ comments or uncomments lines; Alt+↑/↓ moves lines; Shift+Alt+↓/↑ duplicates them;
    Ctrl+Shift+K deletes them; Ctrl+D selects the word and, again, its next occurrence (one more cursor); Alt+click
    adds a cursor; Shift+Alt+drag, rectangular selection; Ctrl+Shift+U, upper ↔ lower case; Shift+Alt+F formats the
    selection or everything (clauses on their own line, `SELECT` columns and `AND`/`OR` indented, keywords in upper
    case; it never changes texts, quoted names or comments; one undo step).
  - **Help while typing:** the usual autocompletion; when opening `(` after a function (or Ctrl+Shift+Space), its
    signatures from `duckdb_functions()`; on hover, what the name is (table or view with its location and columns,
    column with its type, function with its signatures); Ctrl+click on a table or view shows it in the explorer;
    named snippets + Tab (`sel`, `selw`, `cnt`, `cte`, `case`, `join`, `gb`, `ob`, `ins`, `ct`, `str`); keywords in
    upper case while typing, optional (off by default).
  - **View:** zoom (Ctrl++ / Ctrl+- / Ctrl+0), folding, the current line with a soft background, indentation guides,
    the matching bracket highlighted and the occurrences of the selected word marked.
  - **On save** (Ctrl+S or «Save as…», not the autosave, which runs while typing): no spaces at the end of lines and
    with a final line break.
  - Shortcuts are shown in the **editor's right-click** (with «Wrap long lines» and «Upper-case keywords while
    typing») and in the help of the search bar.
- **Files dropped on the editor** (#146, item 14): `FROM 'path';` per file (or `FROM ST_Read('path');` for GDAL ones,
  with `LOAD spatial;` visible in front if needed) on the line where they are dropped, not run, ready to add
  parameters (e.g. `FROM read_csv('path', delim = ';')`). «Write query» (qgis-import-spec §5.4) writes the same; never
  a `CREATE TABLE` (2026-11-13).
- **One idea per area** (#143; 2026-11-12, `consulta-maqueta` and `consulta-turquesa` mockups):
  - **The tab is the file.** Right-click on the tab: Save (Ctrl+S), Save as…, Open SQL file… (Ctrl+O) and Close
    (Ctrl+W). The ✕ on the tab and, with unsaved changes, the **amber ●** instead of its icon. **Double click on the
    name renames it** (Enter saves, Esc or leaving the field cancels): with a file, the `.sql` is renamed in the same
    folder; without a file, only the name changes (proposed when saving); if a file or a tab with that name already
    exists, it warns and changes nothing (it never overwrites). At the end of the tabs, a **«⋮»** (2026-11-28; `orden`
    mockup) with **«Open SQL file…»** (Ctrl+O; formerly «Open query…») and **«Close all tabs»**, which asks first
    about those with unsaved changes.
  - **The query bar only runs:** the ▶ (icon only; the help says what runs and the shortcuts) and **«Runs in
    [database ▾]»**. A ▶ in the margin, next to the first line of the marked statement, runs it with one click.
  - **The «Result» bar is about the rows:** only icons with their help: copy (the page, with the column names,
    separated by tabs), export the whole result ▾, load into QGIS ▾ and the detail.
  - **Query in progress:** after 300 ms (no flicker on fast ones), the «Result» bar shows **«the lake»** —a 3 px water
    line with the duck swimming from side to side—, «Running… N s» and **■ Cancel · Esc**; while it runs there is no
    copy, export or load. Esc cancels only while it runs (the rest of the time, Esc belongs to the editor). With
    «fewer animations» in the system, the duck stays still.
- **A single «▶ Run»** (Ctrl+Enter; 2026-11-06 and 2026-11-28): runs **everything** or, with a selection, **only the
  selection** («Run all (N statements)», «Run selection»). **Ctrl+Shift+Enter** runs **the marked statement**: an
  accent bar to the left of the text marks it and exactly that one runs (computed in GeoDuck, the same with DuckDB 1.5
  and 2.0; on a blank line between two, the previous one); also the ▶ in the margin and «Run statement · line 5» in the
  **editor's right-click** (at the top, above the usual menu); the button tooltip explains both shortcuts. No «All»
  button. The selection is shown with a turquoise clearly different from the background, in light and dark.
- **Running never fails silently** (#139): Ctrl+Enter and Ctrl+Shift+Enter are taken by the editor before any
  shortcut with the same key (from QGIS or another plugin) and they close the autocompletion list if it is open; if it
  cannot run (another query in progress —«Cancel» stops it—, another task, the session starting, the failed
  transaction or DuckDB not started) a notice says so. After «Load into QGIS» or «Export», the keyboard goes back to
  the editor. Shortcuts are written «Ctrl+Enter» and «Ctrl+Shift+Enter» also in Spanish.
- **Result** below (one tab per statement with a table; no tabs if there is one); **Messages** with the log: ✓ per
  statement and, in errors, «**Line N · near «word»** · message» and «Go» (no «column»; the word is named by DuckDB or
  is the one starting at its position). **On any error**, also a syntax one that let nothing run, «Messages» opens by
  itself (#139). The editor marks the run: ✓, ✕ or – (did not run) in a margin next to the text, the error line with a
  reddish background and the word with a wavy underline (on hover, the message); the bar says «✕ Error on line N, near
  «word»» and takes you to the error. What did not run is not repeated in a sentence: the mark and the summary say it
  («1 OK · 1 with an error · 1 not run»). When editing, the marks go away.
- **DuckDB errors as they are** (#189; `189-A` mockup): DuckDB's text is never lost or replaced by one that says
  something else. An error GeoDuck **does not recognize** shows DuckDB's whole message as the title (without the
  `LINE n` mark, which gives «where»), without folding. Outside the editor (open, close, export, send, start), GeoDuck
  says which action failed («The database was not opened.») followed by DuckDB's whole text. Only GeoDuck's own rules
  (which DuckDB does not know) carry GeoDuck text.
- **First-class errors** (#145, item 13; `errores-tipos` mockup). Each error is a **card** in «Messages», always in
  the same order: **what happened** (translated title) → **where** (line and word, or the file, or «the whole
  statement») → **why and the suggestion** → **button to fix it** (the first, the main one), «Go» and «Copy error» →
  DuckDB's **original message**, collapsible. Everything comes from DuckDB's native handling: the card is chosen by
  its error class (Parser, Binder, Catalog, Conversion, IO, Out of Memory, Constraint…); the place, from its `LINE n
  ^^^^` mark; the suggestions and buttons, only from what DuckDB proposes:
  - «Candidate bindings» / «Did you mean» → «Change to «x»»;
  - «exists in the spatial extension» → «Load «spatial»» (normally already loaded, #193; spatial-spec §10), which does
    not run the query again; another extension → «Write LOAD x» in the editor;
  - a value that does not convert → «Use TRY_CAST» (`CAST(` → `TRY_CAST(`, `x::T` → `TRY_CAST(x AS T)`);
  - a file that does not exist → «Choose file…» (changes the path) and «Open folder»;
  - out of memory → how much was used and «Raise memory_limit…» (writes `SET memory_limit` before the statement).
  Fixes **only change the editor text** (undone with Ctrl+Z) and never run anything; if the text changed since it
  ran, they say so and touch nothing. «More information» opens the section of the guide's «Common errors» that
  explains that error class (#150); for errors GeoDuck does not recognize, it does not appear.
- **Notice while typing** (#145): half a second after typing stops, DuckDB's parser (`json_serialize_sql`) checks
  **only the syntax** —it runs nothing and reads no data— and an error is underlined with its ✕ and its message on
  hover («DuckDB parser · not run yet»). Only with the session ready and nothing in progress; texts of more than
  200 000 characters are checked when run.
- **Collapsible result** (#144, item 10), like the sidebar: ⌄ to the left of «Result», Ctrl+J or a double click on its
  bar. Folded, only the bar stays (rows, time and icons at hand) and the editor uses the whole height; when opened, it
  goes back to the height it had. Dragging the splitter to the bottom folds it; running opens it by itself. Each tab
  remembers whether it is folded, and the height is remembered between sessions.
- **The result is the grid of the table tab** (§4, #144): selection, Ctrl+C, ⇅, column summary, detail and filters,
  which DuckDB applies over the query (`SELECT … FROM (query)`); the funnel of the «Result» bar shows the boxes and
  the `WHERE` bar; the counter row and «Clear filters (N) ▾» only appear with filters (no «View SQL»: the SQL is
  already in the editor). A write with rows (`… RETURNING`) is not repeated: no filters or sort.
- **The result is handled like the table tab** (2026-11-06, after the Windows test): the same footer at the bottom
  with «Rows 1–8 of 1 000 000 · 0.4 s» and the same continuous scrolling (#170; export and load, in the «Result»
  bar); and the same **row detail** on the right, collapsible. The first page arrives with the run; the others and the
  total repeat the read (`LIMIT`/`OFFSET`, `count(*)`) on the worker, without blocking. Without `ORDER BY`, the order
  between pages is not guaranteed. A write with rows (`… RETURNING`) is never repeated: it shows its first page,
  «Rows 1–8 of more than 100»: it can be scrolled, but brings no more. **Expensive query** (#170, E2b;
  performance-spec §8): if the run took more than 300 ms, the result is saved **once** in `temp.geoduck_result_<n>`,
  in the background, with «⟳ Preparing… 64 % · Cancel» in the footer (the percentage, with DuckDB 2.0; with 1.5, only
  «Preparing…»). From there it is read by position: scrolling, counting, sorting, filtering, exporting and «Copy» do
  not repeat the query («Connected» uses the original query, so the layer does not depend on a result that gets
  deleted). It is deleted when running again, closing the tab or the session. On cancel or failure, the query keeps
  being repeated with a window, and the tab says so.
- **Open and save** `.sql` (Ctrl+O, Ctrl+S) with autosave and a recovery copy on by default (ADR-0014, now per
  query; 2026-11-05). A G7 notebook opens as **one query** (its cells, in order; each cell's database, as a comment).

## 6. Ctrl+K (GD-WSP-005)
A single palette to go anywhere and do anything without the mouse: tables and views of all databases, open and
recent queries, and actions (new query, attach or create a database, send QGIS layers, load the current table,
diagnostics, dock). Tolerant search (letters in order, without accents or case), with the database and the kind of
each result. Enter opens; Esc closes.

## 7. Load into QGIS (GD-WSP-006; decision of 2026-11-05)
Two options, in plain language:
- **«Copy»:** «Copies the data to QGIS memory; it no longer depends on the database» (2026-11-07: without «fast»,
  which suggested speed; what defines it is that it is an in-memory copy). Inside, the Fast copy (GeoPackage in
  `/vsimem`, ADR-0012); the In-memory copy only as an **automatic fallback** if GDAL does not allow the fast one. The
  user never chooses between the two.
- **When saving the project** with some «Copy» (decision of 2026-11-05, after spike E0b: no copy survives reopening
  the project), GeoDuck warns and offers in one click **«Save the copies next to the project»**: a GeoPackage next to
  the `.qgz`, and each layer then reads that file and survives. With «No, thanks», when reopening, the layer is shown
  «unavailable» with its reason, never broken without an explanation.
- **«Connected»:** «Reads directly from the database, without copying; what you edit is saved in the database»
  (ADR-0012).
Reprojecting, splitting by type and CRS stay the same (spatial-spec), hidden until they apply.
- **The layer name at the top of the menu** (#148, item 15; `cargar-qgis` mockup): with a table or a result, «Layer
  name in QGIS», already filled with the tab's (or the table's); it can be edited and **Enter = Copy**, or the mode is
  chosen. With several geometries, the name is the prefix («Consumo por zona · geom»). With several tables, «Names:
  those of the tables · **Change names…**», which opens the single dialog (§9).
- **«More options…»** (#148, item 25): «Load into QGIS with options», with the **layer name**, Copy or Connected and
  «Which geometries · N columns» in a **fixed-height list (≈ 6 rows) with scrolling**; with more than 8 columns,
  «Search column…» and «All · None», and «1 of 10 chosen · scroll to see all». The dialog is never taller than the
  screen: name, options and buttons always visible.

## 8. Favourites (GD-WSP-007)
- **No «Recent» in the sidebar** (2026-11-06, after the Windows test): it got in the way and showed tables that could
  no longer be opened. What was opened recently only orders Ctrl+K, which never shows what no longer exists.
- **★ Favourites:** the user marks tables and queries; they appear at the top.
- They are remembered between QGIS restarts (2026-11-05). Only **names** are saved (database, schema, object; `.sql`
  path) in `QgsSettings`, never data. If an object no longer exists, it is shown dimmed with its reason.
- **Recent databases (G11, GD-CFG-001; `recientes` mockup, approved 2026-11-29):** GeoDuck remembers the last 5 file
  databases opened (only alias, path and mode; never data or SQL). They are offered on the start page («RECENT», under
  «Start GeoDuck»: one click starts GeoDuck with that database in its mode) and in «+ › Open recent ▸», which ends with
  «Clear the list». Only those that still exist on disk are shown.
- Opening a favourite or a table tab of a recent database that is not open opens it by itself, in its mode (and starts
  GeoDuck if needed).
- **Unsaved queries (G11):** on a clean close, queries without a file and with text are kept in the recovery copy;
  when GeoDuck opens again they reappear with ● and the notice «1 unsaved query was recovered.» (or «N … were
  recovered»). AT-CFG-001.

## 9. QGIS layers → GeoDuck (GD-WSP-008; qgis-import-spec)
**A single dialog for both directions** (#148, items 15, 16, 19 and 25; `dialogo-unico`, `progreso-traza`,
`cargar-qgis` and `flujo-completo` mockups; it replaces the three-step window of F-131). Both directions follow the
same steps: **choose → target and names → progress → done**. Ctrl+K and «+» → «Add QGIS layers to GeoDuck…»; in
QGIS, right-click on layers → GeoDuck › «Send to GeoDuck…» (#142); «Import files…» uses the same dialog («N files →
GeoDuck»). «Reproject to…» is still global.

| How it starts | Rows | Target |
|---|---|---|
| Dragging layers to GeoDuck | The dragged ones, checked | The database where they were dropped (or the current one) |
| Right-click › «Send to GeoDuck…» | Those selected in QGIS, checked | The current database |
| «Add QGIS layers to GeoDuck…» | All in the project; those selected in QGIS checked | The current database |

1. **At the top, from where to where:** «Send to GeoDuck» and «3 QGIS layers → GeoDuck» (or «3 GeoDuck tables →
   QGIS»). **«Target»** is the only thing that changes: towards GeoDuck, **database and schema** (always changeable;
   only writable databases, and «Temporary table (this session only)»); towards QGIS, **Copy or Connected**.
2. **Names:** each row has **a single name, the target's**, already filled; below, in grey, «from: predios · GPKG ·
   10 000». **Double click on the name (or F2)** changes it; Enter moves to the next; Esc leaves it as it was. **The
   source is never renamed.** If the name already exists in DuckDB: «Already exists in memory.main · **Use
   «lecturas_2»** (default) · Replace · Append rows» (and why not, if it cannot). Towards QGIS it only informs:
   «There is already a layer with this name in the project (it can be loaded anyway)». Those that cannot (raster…),
   in grey with their reason; without vector layers, the dialog says so. «Selected only», «More options» and the CRS,
   below, only when they apply. «Send N layers» / «Load N layers».
3. **Progress: the vertical timeline** (it replaces the horizontal traceability; the same design for importing
   layers, importing files, exporting and loading into QGIS). At the top the **total** (title, «memory · main · 2 of
   3», the time and **the lake**: the duck swims to the tip as it progresses, #143) and **a collapsible row per
   layer** («✓ 10 000 rows · 0.1 s», «Copying… 182 000 of 300 000», «Waiting»): the one in progress opens by itself
   and finished ones fold (unless the user opens them). Inside, the **steps**: **Source** (format, path, layer and
   filter) → **Read** (⚡ direct with DuckDB, «QGIS is skipped», or «Read with QGIS» and why) → **Copy to DuckDB**
   (rows, bar and «≈ 1 s left») → **Target** (memory.main.redes · rows · CRS), each with its time. Circles with an
   icon: green ✓ = done, spinning turquoise = now, dotted grey = waiting or skipped; **a step that fails turns red with
   the error card** (#145). «Cancel · Esc» while it runs (and «Keep in the background»); at the end, «Done: 3 layers in
   GeoDuck» with the pill «⚡ 1 directly by DuckDB · 2 by QGIS», **«Undo», «Open» and «Close»**. Export: Query →
   DuckDB writes the file → File, with «Open folder», «Load into QGIS» and «Close». Towards QGIS: Source → Copy to
   QGIS (or Connected layer) → Layer in QGIS, with «Show on map» and «Close».
4. **Shortcuts that skip step 2** with what is proposed: **drag and drop** onto a database (QGIS → GeoDuck, with the
   lake) and **Copy or Connected directly from the menu** (GeoDuck → QGIS: one click, with the «Show on map» notice).
   If that click is still loading after **2 s**, the timeline (step 3) opens with what has been done, without a
   separate notice; if it finishes earlier, the notice is enough (2026-11-13: the middle option).

- **Each layer is saved separately** (one transaction per layer; it replaces G8's «all or nothing», 2026-11-06):
  those that finished stay even if others are cancelled or fail; «Undo» deletes the new tables. Layers go one after
  the other (DuckDB writes one thing at a time).
- **In the background:** the footer shows «⟳ Adding 2 of 4 to GeoDuck · redes_bt 62 %»; a click (or Ctrl+K › «Show
  progress: QGIS layers → GeoDuck») goes back to the timeline. If more are added meanwhile, the progress in course is
  shown: «Finish or cancel these layers to add more». When it finishes with the window closed, a notice «N QGIS layers
  added to GeoDuck · prueba · Open · Undo · ×».
- **Where it is dropped, clearly:** the database under the cursor is highlighted with an accent border and the footer
  says «Drop to send N layers to «db»»; on an empty space or on the header, the current database.
- **Names** (#142, item 26, it replaces the G9 rule): in menus, buttons and titles it is always **«GeoDuck»** («Add …
  to GeoDuck», «Send to GeoDuck…»); «Load into QGIS» always ends in QGIS. **«DuckDB»** is not named in the interface
  (#184, 2026-11-14): only in «About» (version and trademark) and in the component check of «Diagnostics» (version,
  origin and installation). Elsewhere it says «GeoDuck», «the database» or «the engine» («Original message of the
  engine»); traceability says «⚡ read directly by GeoDuck», and the file filter, «Database (*.duckdb *.ddb *.db)». A
  test checks it.
- **Notices:** all have «×» to close them without doing anything else (F-132).

**Dragging, both ways** (2026-11-06; E5).
- **DuckDB → QGIS:** dropping one or several tables or views on the map or on the layers panel opens a **mini menu**
  «Copy» / «Connected»: one click loads everything dropped; Esc cancels. The CRS comes from the geometry column
  (`GEOMETRY('EPSG:4326')`); **only if one lacks it**, a single small window asks for one for all of them (a
  drop-down to choose per table).

## 10. Design system (GD-WSP-009)
- **Tokens** in a single place: colours, typography (the system's), sizes, spacing, radii, shadows, durations.
  **Light and dark** theme according to QGIS's. Styles are generated from the tokens and applied **only to GeoDuck**
  (ADR-0011: never to QGIS).
- **Components:** button (primary, secondary, danger, ghost), field, drop-down, chip, tab, tree, grid, notice, badge,
  palette, side panel.
- **Icons** from **Lucide** (2026-11-29; ISC licence, included), monochrome, following the text colour: **subtle**
  (#142) — 16 px, 1.75 stroke, in grey (turquoise if active); the text goes in the tooltip. Our own, with the same
  rules: the crossed-out funnel of «Clear filters», «Cancel» and the geometries (point, line, polygon). QGIS layer
  icons stay.
- **Visual identity** (#142; 2026-11-12, option 1 «lake turquoise»):
  - **Lake turquoise `#0E8A87`** (in dark `#3FC1BC`; the deep `#0A5E5C` for the brand text and the duck's eye); the
    beak stays amber `#F2A33A`. To read with AA contrast, the text and the main button use `#0B7C79` in light (and
    `#127C78` as background in dark).
  - **Logo** (`geoduck/resources/icon.svg`; refined in G10, 2026-11-29): a turquoise marker with a white duck and an
    amber beak. The turquoise goes in a subtle gradient (`#12A09C` → `#0E8A87` → `#0B7471`), the tail is a curve
    joined to the body, the beak is rounded and starts behind the head, and the eye has a highlight. It is
    recognizable at 16 px in light and in dark.
  - Turquoise marks only what is GeoDuck's: logo, ▶ and main button, active tab (stripe on top), focus and selection.
    The rest, in grey.
  - **Neutrals come from the QGIS theme:** background (`Base`), panels (`Window`) and text (`Text`) are read from its
    palette —it is never changed (ADR-0011)—; borders, separators and greys are mixed from those three. If the
    palette does not allow reading something with AA contrast (or it is light and dark at once), the theme's own
    tokens are used.
  - Fixed: the amber ● of «unsaved», the red of error and the green of success (at most, deeper to be readable on the
    QGIS background).
  - **Logo in the «GeoDuck» submenus:** Database › GeoDuck and the right-click on a layer (QGIS creates that submenu
    when the menu opens; GeoDuck only sets its logo, without touching anything else of the menu).
  - «About» says «DuckDB is a trademark of the DuckDB Foundation» and does not use the DuckDB logo.
- **Movement** short and measured (≤ 150 ms); nothing distracting.
- AA contrast in both themes.

## 11. Accessibility, language and states (GD-WSP-010)
- Everything with the keyboard (Tab, arrows, shortcuts); visible focus; accessible names and help on every action.
- English and Spanish according to the QGIS language (`.ts` catalog, as in G6). Numbers in the interface follow the
  language: «1 000 000 · 3,4» in Spanish and «1,000,000 · 3.4» in English, with singular and plural («1 row», «2
  rows»). Data cells of the table are shown as DuckDB gives them (#149).
- No visible text is written without `tr()`: `tools/i18n.py --check` checks it in CI, together with the plugin's card
  (`metadata.txt`) in English and Spanish (#149).
- Mandatory states in each view: DuckDB not started, loading, empty, error (with what to do), DuckDB busy.
- Few steps and the space for what matters (2026-11-06): a single thin bar per tab, notices in the footer, nothing
  that is not used.
- Narrow panel: it compacts without losing actions.

## 12. Switch and retirement (GD-WSP-011)
The new interface is built in parallel (E1–E5) and replaces the current one in E6, when it covers all its features.
Then the G5 workspace, the G6 editor and the G7 notebooks (the notebook list, the cells and their selector) are
retired. Saved notebooks that were open come back as queries. Presentation preferences (window or panel, panel area,
sidebar) are kept.

At the switch (E6, 2026-11-06), what the previous interface did and the new one did not yet:
- **Rolling back an aborted transaction:** a notice that does not go away by itself, «The transaction failed · Roll
  back», and Ctrl+K › «Roll back transaction». Without it the session cannot be used again except by closing it.
- **Show on map:** the notice of each load has «Show on map» (selects the layer and zooms; in the window, GeoDuck
  minimizes).
- **Run history:** Ctrl+K › «Run history» opens a tab with each statement (time, state, statement, duration,
  message), «All / OK / Error» and «Clear»; double click opens it in a new query without running it. Only in memory:
  not saved to disk or between restarts.
- The load notice keeps the source, the access and the notices (decision of 2026-11-02).
- **Incomplete environment** (without DuckDB or PyArrow): the start screen explains it, «Start» stays greyed out and
  offers «Diagnostics» (AT-BOOT-002).
- The «Send to GeoDuck…» layer menu does the same as dropping the layers (§9); «+» and Ctrl+K open the dialog to
  choose.

The advanced options of the G4 «Load into QGIS…» window are not lost (2026-11-06): they go in «Load into QGIS ▾» ›
**«More options…»** (E6b), the last, discreet line of the menu. It opens a short window: Copy / Connected; «Which
geometries» only if there are several or a WKB/WKT column («Use «x» as geometry»); «Reproject to…» only in a Copy and
«Split by geometry type» only in a Connected, each with a line that says what will happen; at the bottom, «N layers
will be loaded · Copy». A missing CRS is asked afterwards, once (also that of a WKB/WKT column). The columns in the
explorer tree are shown in «Structure» of the table tab (§4).

## 13. Performance (GD-WSP-012)
Targets on the reference machine (benchmarks.md), verified in E3–E6:
- opening a table of 1 million rows: first page visible in under 0.5 s;
- scrolling, sorting and filtering without freezing the interface (work goes to the worker);
- Ctrl+K with 1 000 objects: results while typing (< 50 ms per key);
- switching window and panel in under 0.2 s.

## 14. Out of G9's scope
Editing cells in the grid (after G9); charts; entity-relationship diagrams; several sessions at once; running several
queries at once in the background (the worker is still serial).

## 15. No regression
The session, SQL, the three loads (now with a unified «Copy»), the send to DuckDB, the diagnostics, coexistence
(ADR-0011) and session protections stay the same. The whole G0–G8 suite passes, with the interface tests rewritten for
the new interface in E6.
