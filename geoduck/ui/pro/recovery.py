# SPDX-License-Identifier: GPL-2.0-or-later
"""Files and recovery copy of Workspace Pro queries (workspace-pro-spec §5; ADR-0014).

- `read_query(path)`: the SQL of a `.sql`. A G7 notebook (with `-- %% cell` markers) opens as **one** query:
  its cells in order and each one's database as a comment; the query's database is the first cell's.
- `QueryRecovery`: the G7 recovery copy, now per query, **on by default**. After every change (with a short
  wait) it saves the SQL and database of each open query in the QGIS profile folder; a clean close deletes
  it. If, when GeoDuck opens, there is a copy left by a QGIS that crashed, a notice offers «Recover» or
  «Discard». Only the SQL and the database: never results or data.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QObject, QTimer

from geoduck.domain.notebook import Cell, Notebook
from geoduck.domain.notebook_file import loads
from geoduck.ui.i18n import tr

#: The same option as the G7 notebook copy (ADR-0014): on unless the user turns it off.
RECOVERY_SETTING = "geoduck/notebooks/recovery"
#: Wait after the last change before copying.
DELAY_MS = 1500
_MARKER = "-- %% cell"


def as_query(notebook: Notebook) -> tuple[str, str | None]:
    """A notebook as a single query: SQL and database."""
    if len(notebook.cells) == 1:
        cell = notebook.cells[0]
        return cell.sql, cell.database
    parts = []
    for cell in notebook.cells:
        head = f"-- {tr('database')}: {cell.database}\n" if cell.database else ""
        parts.append(head + cell.sql.strip("\n"))
    first = next((c.database for c in notebook.cells if c.database), None)
    return "\n\n".join(parts) + "\n", first


def read_query(path: str) -> tuple[str, str | None]:
    """SQL and database of a `.sql` (a G7 notebook, as a single query)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    if _MARKER not in text:
        return text, None
    return as_query(loads(text, Path(path).stem))


class QueryRecovery(QObject):
    """The recovery copy of the queries open in a workspace."""

    def __init__(self, workspace: Any, store: Any = None) -> None:
        super().__init__(workspace)
        self._workspace = workspace
        enabled = str(QgsSettings().value(RECOVERY_SETTING, "true")).lower() not in ("false", "0")
        if store is None and enabled:
            from geoduck.ui.notebook_store import RecoveryStore  # noqa: PLC0415

            store = RecoveryStore()
        self.store = store
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DELAY_MS)
        self._timer.timeout.connect(self.save)
        self.toast: Any = None

    def schedule(self) -> None:
        if self.store is not None:
            self._timer.start()

    def save(self) -> None:
        """Copies the SQL and database of each open query that has text."""
        if self.store is None:
            return
        notebooks = [
            Notebook(
                page.place.name,
                [Cell(sql=page.editor.text(), database=page.database)],
                page.place.path or None,
            )
            for page in self._workspace.query_pages()
            if page.editor.text().strip()
        ]
        with contextlib.suppress(OSError):
            self.store.save(notebooks)

    def offer(self) -> None:
        """If a copy was left by a QGIS that crashed, a notice with «Recover» and «Discard»."""
        if self.store is None:
            return
        orphans = self.store.orphans()
        if not orphans:
            return
        from geoduck.ui.pro.widgets import Toast  # noqa: PLC0415

        count = sum(len(self.store.read(folder)) for folder in orphans)
        if not count:
            for folder in orphans:
                self.store.discard(folder)
            return
        toast = Toast(
            self._workspace,
            tr("{} queries were not saved when QGIS closed unexpectedly").format(count),
            kind="busy",
            seconds=0,
        )
        toast.add_action(tr("Recover"), lambda: self.recover(orphans))
        toast.add_action(tr("Discard"), lambda: self.discard(orphans))
        toast.show_at_corner()
        self.toast = toast

    def recover(self, folders: list[Path]) -> None:
        """Opens each recovered query in a tab and deletes the old copy."""
        for folder in folders:
            for notebook in self.store.read(folder):
                sql, database = as_query(notebook)
                self._workspace.open_recovered(notebook.name, sql, database, notebook.path)
            self.store.discard(folder)
        self.save()

    def discard(self, folders: list[Path]) -> None:
        for folder in folders:
            self.store.discard(folder)

    def stop(self, *, keep_unsaved: bool = False) -> None:
        """Normal close: this session's copy is deleted. With `keep_unsaved` (when QGIS closes or GeoDuck
        unloads), file-less queries are kept apart and come back on open (GD-CFG-001)."""
        self._timer.stop()
        if self.store is None:
            return
        if keep_unsaved:
            unsaved = [
                Notebook(page.place.name, [Cell(sql=page.editor.text(), database=page.database)], None)
                for page in self._workspace.query_pages()
                if not page.place.path and page.editor.text().strip()
            ]
            with contextlib.suppress(OSError):
                self.store.keep(unsaved)
        self.store.stop()

    def restore_kept(self) -> int:
        """The unsaved queries from the previous close, in their tabs (with ● until saved)."""
        if self.store is None:
            return 0
        kept = self.store.take_kept()
        for notebook in kept:
            sql, database = as_query(notebook)
            self._workspace.open_recovered(notebook.name, sql, database, None)
        if kept:
            self.save()
        return len(kept)
