# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck button over the QGIS map while its own window is minimized (workspace-pro-spec §3).

A white circle with the logo and the session state dot, bottom right of the canvas. A click brings the
window back; it can be dragged and its place is remembered as the distance to the bottom-right corner. It is
a GeoDuck widget inside the canvas: it changes nothing of QGIS (ADR-0011) and is deleted when the plugin
unloads.
"""

from __future__ import annotations

from typing import Any

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPen
from qgis.PyQt.QtWidgets import QApplication, QWidget

from geoduck.ui.i18n import tr
from geoduck.ui.pro.places import PREFIX
from geoduck.ui.pro.tokens import Colors
from geoduck.ui.pro.widgets import LOGO

SIZE = 52
SHADOW = 6
MARGIN = 16
LOGO_SIDE = 32
OFFSET_KEY = PREFIX + "map_button/offset"


class MapButton(QWidget):
    """The floating button. `clicked` on release without dragging; dragging moves it within the canvas."""

    clicked = pyqtSignal()

    def __init__(self, canvas: QWidget, colors: Colors, settings: Any) -> None:
        super().__init__(canvas)
        self.setObjectName("GeoDuckMapButton")
        self.colors = colors
        self.settings = settings
        self.state = "off"
        self.text = ""
        self.offset = self._saved_offset()
        self._press: QPoint | None = None
        self._grab = QPoint()
        self._dragging = False
        side = SIZE + 2 * SHADOW
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("GeoDuck"))
        self._tip()
        canvas.installEventFilter(self)
        self.hide()

    def set_status(self, state: str, text: str) -> None:
        self.state, self.text = state, text
        self._tip()
        self.update()

    def appear(self) -> None:
        self.place()
        self.show()
        self.raise_()

    def place(self) -> None:
        canvas = self.parentWidget()
        if canvas is None:
            return
        x = canvas.width() - self.width() - self.offset.x()
        y = canvas.height() - self.height() - self.offset.y()
        self.move(self._clamped(QPoint(x, y)))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self.place()
        return False

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._press = _global(event)
        self._grab = self._press - self.pos()
        self._dragging = False

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self._press is None:
            return
        point = _global(event)
        if not self._dragging:
            moved = (point - self._press).manhattanLength()
            self._dragging = moved >= QApplication.startDragDistance()
        if self._dragging:
            self.move(self._clamped(point - self._grab))

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            super().mouseReleaseEvent(event)
            return
        self._press = None
        if self._dragging:
            self._dragging = False
            self._remember()
            return
        self.clicked.emit()

    def paintEvent(self, _event: object) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        circle = QRectF(SHADOW, SHADOW - 2, SIZE, SIZE)
        for spread, alpha in ((5, 14), (3, 22), (1, 34)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawEllipse(circle.adjusted(-spread, -spread + 3, spread, spread + 3))
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(circle)
        logo = QIcon(LOGO).pixmap(LOGO_SIDE, LOGO_SIDE)
        center = circle.center()
        painter.drawPixmap(int(center.x() - LOGO_SIDE / 2), int(center.y() - LOGO_SIDE / 2), logo)
        color = {"ok": self.colors.ok, "busy": self.colors.warn, "error": self.colors.error}.get(self.state)
        if color:
            painter.setPen(QPen(QColor("#ffffff"), 2.5))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(circle.right() - 15, circle.bottom() - 15, 13, 13))
        painter.end()

    def _tip(self) -> None:
        tip = tr("GeoDuck · {} — click to return").format(self.text) if self.text else ""
        self.setToolTip(tip or tr("GeoDuck — click to return"))
        self.setAccessibleDescription(self.toolTip())

    def _clamped(self, point: QPoint) -> QPoint:
        canvas = self.parentWidget()
        if canvas is None:
            return point
        x = max(0, min(point.x(), canvas.width() - self.width()))
        y = max(0, min(point.y(), canvas.height() - self.height()))
        return QPoint(x, y)

    def _remember(self) -> None:
        canvas = self.parentWidget()
        if canvas is None:
            return
        right = canvas.width() - self.width() - self.x()
        bottom = canvas.height() - self.height() - self.y()
        self.offset = QPoint(right, bottom)
        self.settings.setValue(OFFSET_KEY, f"{right},{bottom}")

    def _saved_offset(self) -> QPoint:
        try:
            right, bottom = (int(part) for part in str(self.settings.value(OFFSET_KEY, "") or "").split(","))
        except ValueError:
            return QPoint(MARGIN - SHADOW, MARGIN - SHADOW)
        return QPoint(max(0, right), max(0, bottom))


def _global(event: Any) -> QPoint:
    if hasattr(event, "globalPosition"):
        return event.globalPosition().toPoint()
    return event.globalPos()
