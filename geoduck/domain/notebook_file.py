# SPDX-License-Identifier: GPL-2.0-or-later
"""Notebook as an `.sql` file (G7; ADR-0014).

A normal SQL file: each cell starts with a comment line that marks the cell and its database.

    -- %% cell · database: db
    SELECT consumidor, medidor FROM main.consumidores LIMIT 3;

    -- %% cell · database: memory
    SELECT * FROM db.main.tabla2;

Since the marks are comments, the file opens in any editor and runs as it is in DuckDB. When reading it,
`celda` and `base` (Spanish) are also accepted. An `.sql` without marks opens as a single cell; text before
the first mark, if any, is a cell without a database. An SQL line starting with `-- %% cell` would split
the cell when reopened.
"""

from __future__ import annotations

import re

from geoduck.domain.notebook import Cell, Notebook

#: Extension of saved notebooks.
SUFFIX = ".sql"
_MARKER = re.compile(r"^--\s*%%\s*(?:cell|celda)\b(?P<rest>.*)$", re.IGNORECASE)
_DATABASE = re.compile(r"(?:database|base)\s*:\s*(?P<name>.+?)\s*$", re.IGNORECASE)


def dumps(notebook: Notebook) -> str:
    """The file text: a mark and the SQL of each cell, separated by a blank line."""
    parts = []
    for cell in notebook.cells:
        marker = "-- %% cell" + (f" · database: {cell.database}" if cell.database else "")
        parts.append(marker + "\n" + cell.sql.strip("\n") + "\n")
    return "\n".join(parts)


def loads(text: str, name: str) -> Notebook:
    """The notebook of a file (`name`: its name, e.g. the file name without extension)."""
    cells: list[Cell] = []
    database: str | None = None
    lines: list[str] = []
    started = False

    def close() -> None:
        sql = "\n".join(lines).strip("\n")
        if started or sql.strip():
            cells.append(Cell(sql=sql, database=database))

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = _MARKER.match(line.strip())
        if match is None:
            lines.append(line)
            continue
        close()
        started = True
        lines = []
        found = _DATABASE.search(match.group("rest"))
        database = found.group("name") if found else None
    close()
    return Notebook(name, cells or [Cell()])
