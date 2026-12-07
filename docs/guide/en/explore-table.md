# Explore a table

<span class="gd-time">4 minutes</span>

Double-click a table or view in the explorer (or find it with **Ctrl+K**).

![An open table](img/table.png)

## Scroll

The wheel, the arrows, Page Up/Page Down, Ctrl+Home/End or the scroll bar take you to any row, even with a
billion. GeoDuck only asks for the rows you see; while they arrive, you see grey bars.

## Sort and filter

- **Sort:** hover over the header and click ⇅.
- **Filter by column:** type in the box under each header. It accepts:
    - text (contains): `south`
    - comparisons: `>50`, `10..50`, `=South`
    - empty values: `IS NULL`, `IS NOT NULL` (filters are SQL as they are)
    - regular expressions: `/^A\d+/i`
    - SQL starting with an operator: `> 50 AND < 100`, `IN (1, 5)`, `LIKE 'a%'`
- **Right-click on cells › Filter ▸:** equal to, not equal to, contains, does not contain, greater, less,
  greater or equal, less or equal, between… (type the other end in the box), only empty or without empty.
- **WHERE bar:** any SQL condition, spatial too: `ST_Area(geom) > 1000`. **⌄** expands it to see the whole
  text on several lines and **⌃** folds it; **Enter** applies and **Shift+Enter** adds a line.

Each filter lives in one place: its box, the WHERE bar or Search. Filtering columns show in teal. To remove
**one**, its box's **✕** (or **Esc**). To remove **several**, **Clear filters ▾** next to the counter: the
columns, the WHERE condition, the search or everything. If no row matches, the boxes stay visible to fix them.

If a filter has an error, it stays red with its reason and the table keeps the last valid filter.

## Select and copy

Click a cell, a column name or a row number; Shift or Ctrl for several. **Ctrl+Space** selects the whole
column and **Shift+Space** the row.

- **Ctrl+C** copies the selection, tab-separated, ready for a spreadsheet; **Ctrl+Shift+C**, with the headers.
  Also on the right-click menu.
- **Export ▾ › Copy to clipboard** (TSV or CSV) copies **the whole result** with headers, with no
  row limit; the button shows ✓ when done. Note: Excel pastes at most 1,048,576 rows.

## Summary and detail

- Pick a column: the footer shows sum, average, minimum, maximum and nulls over **all** filtered rows.
- The right panel (◫) shows the chosen row in full, with the geometry summarised.

## See the SQL

The **</>** icon (top right, next to Export and Load into QGIS) opens the exact query of the table, with filters
and order, in a new query tab. It is not shown in a query: its SQL is already in the editor.
