# SPDX-License-Identifier: GPL-2.0-or-later
"""Warnings before running editor SQL (security.md §2 and §3; G11, mockup `avisos-sql`).

A two-button dialog («Cancel» by default): the statement as written, what it does and a check box to not ask
again (in this session, if it deletes data; for that extension, if it is unofficial). Accepted extensions are
stored in the QGIS settings.
"""

from __future__ import annotations

import html
from typing import Any

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from geoduck.domain.sql_risk import RiskKind, SqlRisk, extension_name
from geoduck.ui.i18n import tr
from geoduck.ui.pro import style
from geoduck.ui.pro.widgets import button, label

#: Unofficial extensions the user accepted («Don't ask again for …»), comma-separated.
TRUSTED_KEY = "geoduck/sql/trusted_extensions"
#: Statements shown in the dialog; the rest are counted.
SHOWN = 3


def trusted_extensions(settings: Any) -> set[str]:
    raw = str(settings.value(TRUSTED_KEY, "") or "")
    return {name.strip().lower() for name in raw.split(",") if name.strip()}


def trust_extension(settings: Any, name: str) -> set[str]:
    names = trusted_extensions(settings) | {name.lower()}
    settings.setValue(TRUSTED_KEY, ",".join(sorted(names)))
    return names


def _title(risk: SqlRisk) -> str:
    if risk.kind is RiskKind.EXTENSION:
        return tr("Install an extension that is not official?")
    if risk.kind is RiskKind.UPDATE_ALL:
        return tr("Run it? This changes data and cannot be undone")
    return tr("Run it? This deletes data and cannot be undone")


def _what(risk: SqlRisk) -> str:
    target = f"<code>{html.escape(risk.target)}</code>"
    return {
        RiskKind.DROP: tr("Deletes {0} for good.").format(target),
        RiskKind.TRUNCATE: tr("Deletes <b>all the rows</b> of {0}.").format(target),
        RiskKind.DELETE_ALL: tr("Deletes <b>all the rows</b> of {0} (no <code>WHERE</code>).").format(target),
        RiskKind.UPDATE_ALL: tr("Changes <b>all the rows</b> of {0} (no <code>WHERE</code>).").format(target),
        RiskKind.EXTENSION: tr(
            "It does not come from the official extension repository: other people publish it. "
            "Install it only if you trust its author."
        ),
    }[risk.kind]


class ConfirmSqlDialog(QDialog):
    def __init__(self, risks: tuple[SqlRisk, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        style.apply(self)
        first = risks[0]
        self.risk = first
        extension = first.kind is RiskKind.EXTENSION
        self.setWindowTitle(tr("GeoDuck"))
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 16)
        box.setSpacing(8)
        title = label(_title(first), "title")
        title.setWordWrap(True)
        box.addWidget(title)
        shown = "\n".join(risk.statement.strip() for risk in risks[:SHOWN])
        if len(risks) > SHOWN:
            shown += "\n" + tr("…and {0} more").format(len(risks) - SHOWN)
        self.sql = label(shown, "code-block")
        self.sql.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sql.setWordWrap(True)
        box.addWidget(self.sql)
        what = QLabel(_what(first))
        what.setTextFormat(Qt.TextFormat.RichText)
        what.setWordWrap(True)
        box.addWidget(what)
        self.never = QCheckBox(
            tr("Do not ask again for «{0}»").format(extension_name(first.target))
            if extension
            else tr("Do not ask again in this session")
        )
        box.addSpacing(4)
        box.addWidget(self.never)
        box.addSpacing(8)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = button(tr("Cancel"))
        self.cancel_button.clicked.connect(self.reject)
        self.run_button = button(
            tr("Install") if extension else tr("Run"), "primary" if extension else "danger-fill"
        )
        self.run_button.clicked.connect(self.accept)
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus()
        row.addWidget(self.cancel_button)
        row.addWidget(self.run_button)
        box.addLayout(row)
        self.setFixedWidth(520)
