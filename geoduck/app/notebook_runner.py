# SPDX-License-Identifier: GPL-2.0-or-later
"""Running the cells of a notebook (G7 · E1, GD-NB-001/002; sql-editor-spec §7 «G7 · Notebook»).

Each cell runs as a script (`RunScope.ALL`) with its database: the coordinator runs `USE` of it and then the
SQL, in a single worker operation. «Run all» goes through the cells in order and stops at the first one
that fails, is rejected or is cancelled; the following ones are left unrun. The next cell is queued with
the `dispatcher`, after the coordinator finishes processing the previous one (e.g. reading the catalog again
after `CREATE` or after the database change).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from geoduck.app.coordinator import SessionCoordinator
from geoduck.app.events import AppEvent, ScriptFinished, ScriptRejected
from geoduck.app.ports import Dispatcher
from geoduck.domain.errors import GeoDuckError
from geoduck.domain.notebook import Cell
from geoduck.domain.sql import DEFAULT_PREVIEW_LIMIT, RunScope, ScriptRun


@dataclass
class CellOutcome:
    cell: Cell
    run: ScriptRun | None = None
    #: Reason if the cell never ran (detached database, rejected request…).
    error: str | None = None
    #: The reason was already published as an event (`ScriptRejected`): the interface does not repeat it.
    notified: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None and self.run is not None and not self.run.failed


@dataclass
class _Batch:
    cells: list[Cell]
    preview_limit: int
    outcomes: list[CellOutcome] = field(default_factory=list)


class NotebookRunner:
    """Runs one cell or several in order. Replies arrive through `on_cell` (each cell) and `on_done` (all:
    the list of results, shorter than the cells if it stopped)."""

    def __init__(self, coordinator: SessionCoordinator, dispatcher: Dispatcher) -> None:
        self._coordinator = coordinator
        self._dispatcher = dispatcher
        self._batch: _Batch | None = None
        self._current: Cell | None = None
        #: The cell and the `run_id` of its run, just requested (its events carry that `run_id`).
        self.on_start: Callable[[Cell, int], None] = lambda _c, _r: None
        self.on_cell: Callable[[CellOutcome], None] = lambda _o: None
        self.on_done: Callable[[list[CellOutcome]], None] = lambda _o: None
        self._unsubscribe = coordinator.subscribe(self._on_event)

    @property
    def running(self) -> bool:
        return self._batch is not None

    def run(self, cells: Sequence[Cell], *, preview_limit: int = DEFAULT_PREVIEW_LIMIT) -> bool:
        """Runs `cells` in order (a single one: «Run cell»). Empty ones are skipped. Returns whether it
        started."""
        if self._batch is not None:
            return False
        self._batch = _Batch([c for c in cells if c.sql.strip()], preview_limit)
        self._next()
        return True

    def _next(self) -> None:
        batch = self._batch
        if batch is None:
            return
        if len(batch.outcomes) == len(batch.cells):
            self._finish()
            return
        cell = batch.cells[len(batch.outcomes)]
        problem = cell.database_problem(self._coordinator.catalog)
        if problem is not None:
            self._record(CellOutcome(cell, error=problem))
            return
        self._current = cell
        try:
            run_id = self._coordinator.execute_sql(
                cell.sql, RunScope.ALL, preview_limit=batch.preview_limit, database=cell.database
            )
        except GeoDuckError as exc:  # e.g. busy session or DETACH with unsaved Connected layers
            self._current = None
            self._record(CellOutcome(cell, error=exc.message))
            return
        self.on_start(cell, run_id)

    def _on_event(self, event: AppEvent) -> None:
        cell = self._current
        if cell is None:
            return
        if isinstance(event, ScriptFinished):
            self._current = None
            cell.follow_use(event.run.current_database, self._coordinator.catalog)
            self._record(CellOutcome(cell, run=event.run))
        elif isinstance(event, ScriptRejected):
            self._current = None
            self._record(CellOutcome(cell, error=event.message, notified=True))

    def _record(self, outcome: CellOutcome) -> None:
        batch = self._batch
        if batch is None:
            return
        batch.outcomes.append(outcome)
        self.on_cell(outcome)
        if not outcome.ok:
            self._finish()
            return
        self._dispatcher.post(self._next)  # after what the coordinator does with this cell

    def _finish(self) -> None:
        batch, self._batch = self._batch, None
        if batch is not None:
            self.on_done(batch.outcomes)

    def detach(self) -> None:
        self._unsubscribe()
