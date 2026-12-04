# SPDX-License-Identifier: GPL-2.0-or-later
"""«Delete table» / «Delete view» (workspace-pro-spec §3; mockup `eliminar-tabla`).

A two-button dialog: what is deleted and from which database, its rows and columns, that it cannot be undone
and, if QGIS Connected layers read it, which will become unavailable.
"""

from __future__ import annotations

import html

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from geoduck.domain.catalog import DropFacts
from geoduck.ui.i18n import tr
from geoduck.ui.pro import style
from geoduck.ui.pro.widgets import button, label


def facts_text(facts: DropFacts) -> str:
    columns = tr("1 column") if facts.columns == 1 else tr("{} columns").format(f"{facts.columns:,}")
    parts = [columns]
    if facts.rows is not None:
        rows = tr("1 row") if facts.rows == 1 else tr("{} rows").format(f"{facts.rows:,}")
        parts.insert(0, rows)
    return (" · ".join(parts) + ". " + tr("This cannot be undone.")).replace(",", " ")


def layers_text(layers: list[str]) -> str:
    names = ", ".join(f"«{name}»" for name in layers)
    if len(layers) == 1:
        return tr("1 connected QGIS layer reads it ({0}): it will become «unavailable».").format(names)
    return tr("{0} connected QGIS layers read it ({1}): they will become «unavailable».").format(
        len(layers), names
    )


class DropDialog(QDialog):
    def __init__(
        self,
        name: str,
        database: str,
        facts: DropFacts,
        layers: list[str],
        *,
        view: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        style.apply(self)
        self.setWindowTitle(tr("Delete view") if view else tr("Delete table"))
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(8)
        question = QLabel(
            tr("Delete <b>{0}</b> from the database <b>{1}</b>?").format(
                html.escape(name), html.escape(database)
            )
        )
        question.setTextFormat(Qt.TextFormat.RichText)
        question.setWordWrap(True)
        box.addWidget(question)
        details = label(facts_text(facts), "muted")
        details.setWordWrap(True)
        box.addWidget(details)
        self.warning: QLabel | None = None
        if layers:
            note = QFrame()
            note.setProperty("pro", "warn-note")
            inner = QVBoxLayout(note)
            inner.setContentsMargins(12, 9, 12, 9)
            self.warning = QLabel(layers_text(layers))
            self.warning.setWordWrap(True)
            inner.addWidget(self.warning)
            box.addSpacing(4)
            box.addWidget(note)
        box.addSpacing(8)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = button(tr("Cancel"))
        self.cancel_button.clicked.connect(self.reject)
        self.drop_button = button(tr("Delete view") if view else tr("Delete table"), "danger-fill")
        self.drop_button.clicked.connect(self.accept)
        self.cancel_button.setDefault(True)
        row.addWidget(self.cancel_button)
        row.addWidget(self.drop_button)
        box.addLayout(row)
        self.setFixedWidth(500)
