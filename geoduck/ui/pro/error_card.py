# SPDX-License-Identifier: GPL-2.0-or-later
"""The card of a DuckDB error in «Messages» (#145, item 13; mockup `errores-tipos`).

Always in the same order: what happened (the title, translated) → where (line and word, file or object) →
why and DuckDB's suggestion → the buttons to fix it (the first is the main one), «Go» and «Copy error» →
DuckDB's original message, collapsible. The query tab decides what each button does: the fixes only change
the editor text (loading `spatial` asks for permission).
"""

from __future__ import annotations

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from geoduck.domain.sql_errors import LOAD_EXTENSION, ErrorCard, Fix
from geoduck.ui import guide
from geoduck.ui.i18n import tr
from geoduck.ui.pro.style import ui_font
from geoduck.ui.pro.tokens import METRICS, Colors
from geoduck.ui.pro.widgets import button, icon_button, label


class ErrorCardView(QFrame):
    """A card. `fix_requested(Fix)` when a fix is pressed; `go_requested()` with «Go»."""

    fix_requested = pyqtSignal(object)
    go_requested = pyqtSignal()

    def __init__(self, card: ErrorCard, colors: Colors) -> None:
        super().__init__()
        self.card = card
        self.setProperty("pro", "error-card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(card.title)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(6)
        self.title = label(card.title, "error")
        self.title.setFont(ui_font(METRICS.font_title - 1, bold=True))
        self.title.setWordWrap(True)
        if card.raw:
            self.title.setTextFormat(Qt.TextFormat.PlainText)
            self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.title)
        if card.where:
            self.where = label(card.where)
            self.where.setWordWrap(True)
            box.addWidget(self.where)
        if card.explanation:
            self.explanation = label(card.explanation, "muted")
            self.explanation.setWordWrap(True)
            self.explanation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(self.explanation)
        self._buttons(box, card, colors)
        self.toggle = button("▸ " + tr("Original engine message"), "link")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._toggled)
        box.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.original = label(card.original, "mono")
        self.original.setProperty("pro", "code-block")
        self.original.setWordWrap(True)
        self.original.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.original.setTextFormat(Qt.TextFormat.PlainText)
        self.original.hide()
        box.addWidget(self.original)
        if card.raw:  # the title is already DuckDB's message: nothing to expand
            self.toggle.hide()

    def _buttons(self, box: QVBoxLayout, card: ErrorCard, colors: Colors) -> None:
        """The fixes (the first is the main one), «Go» and «Copy error»."""
        row = QHBoxLayout()
        row.setSpacing(8)
        box.addLayout(row)  # before its buttons: without a parent, a visible one would be a loose window
        self.fix_buttons: list[QPushButton] = []
        for index, fix in enumerate(card.fixes):
            item = button(fix.label, "primary" if index == 0 else None)
            item.setToolTip(_fix_help(fix))
            item.clicked.connect(lambda _c=False, f=fix: self.fix_requested.emit(f))
            row.addWidget(item)
            self.fix_buttons.append(item)
        self.go_button = button(tr("Go"))
        self.go_button.setToolTip(tr("Goes to the error in the editor"))
        self.go_button.clicked.connect(self.go_requested.emit)
        self.go_button.setVisible(card.line is not None)
        row.addWidget(self.go_button)
        # only the icon, in the window and in the panel; the tooltip says what it copies
        self.copy_button = icon_button(
            "copy", tr("Copies the engine's original message (to search for it or report it)"), colors
        )
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(card.original))
        row.addWidget(self.copy_button)
        # #150: «More information», on the errors the guide explains
        self.section = guide_section(card)
        self.more_button: QPushButton | None = None
        if self.section and guide.available():
            self.more_button = button(tr("More information"), "link-accent")
            self.more_button.setToolTip(tr("Opens the user guide: what this error means and how to fix it"))
            self.more_button.clicked.connect(lambda: guide.open_page(guide.ERRORS, self.section))
            row.addWidget(self.more_button)
        row.addStretch(1)

    def _toggled(self, open_: bool) -> None:
        self.original.setVisible(open_)
        self.toggle.setText(("▾ " if open_ else "▸ ") + tr("Original engine message"))


def guide_section(card: ErrorCard) -> str:
    """The «Frequent errors» section that explains this error, or "" if the guide does not cover it."""
    if card.raw:
        return ""
    if any(f.kind == LOAD_EXTENSION for f in card.fixes):
        return "spatial"
    return guide.ERROR_SECTIONS.get(card.kind, "")


def _fix_help(fix: Fix) -> str:
    if fix.kind == "extension":
        return tr("Asks before installing or loading the extension (only for this session)")
    if fix.kind == "folder":
        return fix.value
    return tr("Only changes the text in the editor; nothing runs until you press ▶")
