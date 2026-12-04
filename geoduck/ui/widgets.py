# SPDX-License-Identifier: GPL-2.0-or-later
"""Visual helpers shared by the panel, native to QGIS 3 and 4 and valid in light and dark themes."""

from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPaintEvent, QPalette
from qgis.PyQt.QtWidgets import QLabel, QSizePolicy, QWidget


def secondary_color(widget: QWidget) -> QColor:
    """Secondary text colour derived from the active theme.

    `PlaceholderText` is not used: in Qt5 it can be transparent and hide the text (seen in QGIS 3.44).
    """
    color = widget.palette().color(QPalette.ColorRole.WindowText)
    color.setAlpha(170)
    return color


def secondary(label: QLabel) -> QLabel:
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, secondary_color(label))
    label.setPalette(palette)
    label.setWordWrap(True)
    return label


class ElidedLabel(QLabel):
    """Label that, if `elide` is on, is drawn on one line trimmed with «…»; `text()` and the tooltip keep the
    full text (inventory P3)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.elide = False

    def set_elide(self, elide: bool) -> None:
        self.elide = elide
        self.setWordWrap(not elide)
        width = QSizePolicy.Policy.Ignored if elide else QSizePolicy.Policy.Preferred
        self.setSizePolicy(width, QSizePolicy.Policy.Preferred)
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self.setToolTip(text if text else "")

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if not self.elide:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        first_line = self.text().split("\n")
        text = " · ".join(part for part in first_line if part)
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, rect.width()),
        )


def offset_from(text: str, line: int, index: int) -> int:
    """Position in `text` of the editor's (line, index)."""
    lines = text.split("\n")
    return sum(len(t) + 1 for t in lines[:line]) + index


def line_index_from(text: str, offset: int) -> tuple[int, int]:
    """The editor's (line, index) of a position in `text`."""
    before = text[:offset]
    line = before.count("\n")
    return line, offset - (before.rfind("\n") + 1)
