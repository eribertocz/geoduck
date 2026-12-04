# SPDX-License-Identifier: GPL-2.0-or-later
"""Notebooks of SQL cells (G7 · Notebook, GD-NB-001..005; sql-editor-spec §7 «G7 · Notebook»).

Model without Qt: which cells there are, in which order, with which SQL and which database. The single
session runs them (`SessionCoordinator.execute_sql(..., database=cell.database)`); «Run all» is ordered by
`geoduck.app.notebook_runner`. Nothing here runs SQL or saves to disk (GD-SQL-008).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from geoduck.domain.catalog import CatalogSnapshot, catalog_key
from geoduck.domain.errors import InvalidArgumentError
from geoduck.domain.i18n import tr

_ids = itertools.count(1)


@dataclass
class Cell:
    """A cell: its SQL and its database (`None`: the session's database in use)."""

    sql: str = ""
    database: str | None = None
    id: int = field(default_factory=lambda: next(_ids))

    def database_problem(self, catalog: CatalogSnapshot | None) -> str | None:
        """Reason why the cell cannot run with its database, or `None` if it can."""
        if self.database is None:
            return None
        if catalog is None or catalog.get(self.database) is None:
            return tr("The database «{0}» of the cell is no longer attached: choose another one").format(
                self.database
            )
        return None

    def follow_use(self, current_database: str | None, catalog: CatalogSnapshot | None) -> None:
        """After running it: if a `USE` written in the cell changed the database, the selector reflects it."""
        if current_database is None or self.database is None:
            return
        if catalog_key(current_database) != catalog_key(self.database):
            listed = catalog.get(current_database) if catalog is not None else None
            self.database = listed.name if listed is not None else current_database


@dataclass
class Notebook:
    """Notebook: name and cells in order. It always has at least one cell."""

    name: str
    cells: list[Cell] = field(default_factory=list)
    #: `.sql` file of the notebook («Save notebook…», ADR-0014); `None` if never saved.
    path: str | None = None

    def __post_init__(self) -> None:
        if not self.cells:
            self.cells.append(Cell())

    def index_of(self, cell_id: int) -> int:
        for i, cell in enumerate(self.cells):
            if cell.id == cell_id:
                return i
        raise InvalidArgumentError(f"Cell {cell_id} is not in the notebook")

    def insert(self, index: int, database: str | None = None, sql: str = "") -> Cell:
        """New cell at `index` (0 = the first; `len(cells)` = at the end)."""
        cell = Cell(sql=sql, database=database)
        self.cells.insert(max(0, min(index, len(self.cells))), cell)
        return cell

    def duplicate(self, cell_id: int) -> Cell:
        source = self.cells[self.index_of(cell_id)]
        return self.insert(self.index_of(cell_id) + 1, source.database, source.sql)

    def move(self, cell_id: int, target: int) -> None:
        """Moves the cell to position `target` (text, database and result go with it; nothing runs)."""
        cell = self.cells.pop(self.index_of(cell_id))
        self.cells.insert(max(0, min(target, len(self.cells))), cell)

    def remove(self, cell_id: int) -> Cell:
        """Removes the cell; if it was the last one, an empty one with the same database stays."""
        cell = self.cells.pop(self.index_of(cell_id))
        if not self.cells:
            self.cells.append(Cell(database=cell.database))
        return cell
