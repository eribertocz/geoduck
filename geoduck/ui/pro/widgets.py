# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro pieces (workspace-pro-spec §10): buttons, chips, segmented control, search field, badges,
state dot and notice. `style` gives their look through the `pro` property; here only the structure, the
behaviour and the accessibility (accessible name and tooltip on every action).
"""

from __future__ import annotations

import html
from collections.abc import Callable
from pathlib import Path
from typing import Any

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QPropertyAnimation, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPen, QTextDocument
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons
from geoduck.ui.pro.style import colors_for
from geoduck.ui.pro.tokens import METRICS, Colors


def label(text: str, kind: str | None = None) -> QLabel:
    """Text with its role: `muted`, `faint`, `title`, `section`, `mono`, `null`, `error`, `link`, `kbd`…"""
    widget = QLabel(text)
    if kind:
        widget.setProperty("pro", kind)
    return widget


class ElidedLabel(QLabel):
    """One-line text trimmed with «…» if it does not fit, without widening its container (the docked panel
    header, the session state). The full text stays in the tooltip."""

    def __init__(self, text: str = "", kind: str | None = None) -> None:
        super().__init__(text)
        if kind:
            self.setProperty("pro", kind)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        self.style().drawItemText(
            painter,
            rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            self.palette(),
            self.isEnabled(),
            text,
            QPalette.ColorRole.WindowText,
        )
        painter.end()


def button(
    text: str,
    kind: str | None = None,
    *,
    icon: str | None = None,
    tooltip: str = "",
    colors: Colors | None = None,
) -> QPushButton:
    """Button: without `kind`, secondary; `primary`, `danger`, `ghost`. `icon`: in its text colour."""
    widget = QPushButton(text)
    if kind:
        widget.setProperty("pro", kind)
    if icon and colors is not None:
        color = colors.on_accent if kind == "primary" else colors.muted if kind == "ghost" else colors.text
        widget.setIcon(icons.icon(icon, color))
    widget.setToolTip(tooltip or text)
    widget.setAccessibleName(text or tooltip)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def icon_button(icon: str, tooltip: str, colors: Colors, *, size: int = 16) -> QPushButton:
    """Square icon-only button; its accessible name and tooltip are `tooltip` (never a mute button)."""
    widget = QPushButton()
    widget.setProperty("pro", "icon")
    widget.setIcon(icons.icon(icon, colors.muted, size))
    widget.setToolTip(tooltip)
    widget.setAccessibleName(tooltip)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


class Chip(QFrame):
    """A filter: «column operator value ×». Emits `removed` when removed (click on × or Delete with focus)."""

    removed = pyqtSignal()

    def __init__(
        self, column: str, operator: str, value: str, colors: Colors, *, remove_tip: str, text: str = ""
    ) -> None:
        """With `text` (#144: the filter boxes, the `WHERE` bar), the chip is that single condition."""
        super().__init__()
        self.setProperty("pro", "chip")
        self.setFixedHeight(METRICS.control)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(text or f"{column} {operator} {value}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 3, 0)
        row.setSpacing(6)
        if text:
            shown = label(text if len(text) <= 48 else text[:47] + "…", "mono")
            shown.setToolTip(text)
            row.addWidget(shown)
        else:
            row.addWidget(label(column, "muted"))
            row.addWidget(label(operator))
            row.addWidget(label(value, "mono"))
        self.close_button = icon_button("close", remove_tip, colors, size=12)
        self.close_button.setFixedSize(22, 22)
        self.close_button.clicked.connect(self.removed.emit)
        row.addWidget(self.close_button)

    def keyPressEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):  # type: ignore[attr-defined]
            self.removed.emit()
            return
        super().keyPressEvent(event)  # type: ignore[arg-type]


def add_chip_button(text: str, tooltip: str) -> QPushButton:
    """«+ Filter»: dotted border, like a slot for the next chip."""
    widget = button(f"+ {text}", "add-chip", tooltip=tooltip)
    widget.setFixedHeight(METRICS.control)
    return widget


class Segmented(QFrame):
    """Segmented control («Data | Structure»): one option at a time. Emits `changed(index)`."""

    changed = pyqtSignal(int)

    def __init__(self, options: list[str], *, accessible_name: str) -> None:
        super().__init__()
        self.setProperty("pro", "segmented")
        self.setAccessibleName(accessible_name)
        # Its size, always: if what is next to it is hidden («Structure»), it does not stretch
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for index, text in enumerate(options):
            item = button(text, "segment")
            item.setCheckable(True)
            self.group.addButton(item, index)
            self.buttons.append(item)
            row.addWidget(item)
        self.buttons[0].setChecked(True)
        for index, item in enumerate(self.buttons):
            item.clicked.connect(lambda _checked=False, i=index: self.changed.emit(i))

    def set_compact(self, compact: bool) -> None:
        """Narrower in the docked panel (less padding in each option)."""
        for item in self.buttons:
            item.setProperty("compact", compact)
            item.style().unpolish(item)
            item.style().polish(item)

    @property
    def current(self) -> int:
        return self.group.checkedId()

    def set_current(self, index: int) -> None:
        self.buttons[index].setChecked(True)


class SearchField(QFrame):
    """Search field with a magnifier and, if given, the shortcut on the right («Ctrl K»). `edit` is the
    `QLineEdit`."""

    def __init__(
        self, placeholder: str, colors: Colors, *, shortcut: str = "", accessible_name: str = ""
    ) -> None:
        super().__init__()
        self.setProperty("pro", "field")
        self.setFixedHeight(METRICS.control + 2)
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 0, 6, 0)
        row.setSpacing(7)
        glass = QLabel()
        glass.setPixmap(icons.pixmap("search", colors.muted, 14))
        row.addWidget(glass)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setAccessibleName(accessible_name or placeholder)
        self.edit.setClearButtonEnabled(True)
        self.edit.installEventFilter(self)
        row.addWidget(self.edit, 1)
        if shortcut:
            row.addWidget(label(shortcut, "kbd"))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self.edit and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.setProperty("focused", event.type() == QEvent.Type.FocusIn)  # «focus» is Qt's (hasFocus)
            self.style().unpolish(self)
            self.style().polish(self)
        return False


#: The GeoDuck logo.
LOGO = str(Path(__file__).resolve().parents[2] / "resources" / "icon.svg")


#: Colours of the state dot on the GeoDuck button in the QGIS toolbar.
BADGE = {"ok": "#2E9E5B", "busy": "#F2A33A", "error": "#D64545"}


def logo_icon(state: str) -> QIcon:
    """The GeoDuck button in the QGIS toolbar: the logo and, with a session, a dot with its state (brand,
    2026-11-07); without a session, only the logo."""
    if state not in BADGE:
        return QIcon(LOGO)
    side = 64
    image = QIcon(LOGO).pixmap(side, side)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#FFFFFF"), 5))
    painter.setBrush(QColor(BADGE[state]))
    painter.drawEllipse(38, 38, 24, 24)
    painter.end()
    return QIcon(image)


class LogoBar(QProgressBar):
    """The step-3 bar of «QGIS layers → DuckDB» (brand, 2026-11-07): a thin line and the GeoDuck logo at its
    tip, moving with the layer; with no known progress, the logo goes back and forth."""

    def __init__(self, colors: Colors) -> None:
        super().__init__()
        self.colors = colors
        self.setTextVisible(False)
        self.setFixedHeight(20)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._phase = (self._phase + 0.02) % 2.0
        self.update()

    def paintEvent(self, _event: object) -> None:  # noqa: N802 - Qt API
        busy = self.maximum() == self.minimum()
        if busy and not self._timer.isActive() and self.isVisible():
            self._timer.start()
        elif not busy and self._timer.isActive():
            self._timer.stop()
        width = self.width() - 16
        if busy:
            at = self._phase if self._phase <= 1 else 2 - self._phase  # back and forth
        else:
            span = max(1, self.maximum() - self.minimum())
            at = (self.value() - self.minimum()) / span
        head = 8 + int(width * at)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.colors.line))
        painter.drawRoundedRect(8, 15, width, 4, 2, 2)
        painter.setBrush(QColor(self.colors.accent_fill))
        start = max(8, head - width // 5) if busy else 8
        painter.drawRoundedRect(start, 15, max(0, head - start), 4, 2, 2)
        painter.drawPixmap(head - 7, 0, QIcon(LOGO).pixmap(14, 14))
        painter.end()


def reduced_motion(widget: QWidget) -> bool:
    """The system asks for fewer animations (Qt: widget animation duration = 0)."""
    from qgis.PyQt.QtWidgets import QStyle  # noqa: PLC0415

    hint = getattr(QStyle.StyleHint, "SH_Widget_Animation_Duration", None)
    return hint is not None and widget.style().styleHint(hint) == 0


class Lake(QWidget):
    """«The lake»: GeoDuck's progress. A 3 px water line and a duck swimming in it. With progress
    (`set_progress(0..1)`), the water fills with teal with a soft shine and the duck rides the tip, rocking;
    without progress (`None`), the duck swims from side to side with ripples behind. With «fewer animations»
    in the system, the duck stays still."""

    DUCK = 22

    def __init__(self, colors: Colors, *, accessible_name: str = "") -> None:
        super().__init__()
        self.colors = colors
        self.progress: float | None = None
        self.phase = 0.0
        self.setFixedHeight(self.DUCK + 4)
        self.setMinimumWidth(80)
        self.setAccessibleName(accessible_name or tr("Progress"))
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_progress(self, progress: float | None) -> None:
        self.progress = None if progress is None else min(1.0, max(0.0, progress))
        self.update()

    @property
    def animated(self) -> bool:
        return self._timer.isActive()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if not reduced_motion(self):
            self._timer.start()

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        self.phase = (self.phase + 0.012) % 2.0
        self.update()

    def duck_x(self) -> float:
        """Where the duck is (its centre), in pixels."""
        s = self.DUCK / 22.0  # the tail on the left, the beak on the right: always whole
        left, right = 13 * s, self.width() - 16 * s
        if self.progress is not None:
            at = self.progress
        else:  # back and forth, easing at the shores
            import math  # noqa: PLC0415

            t = self.phase if self.phase <= 1 else 2 - self.phase
            at = (1 - math.cos(math.pi * t)) / 2
        return left + (right - left) * at

    def paintEvent(self, _event: object) -> None:  # noqa: N802 - Qt API
        import math  # noqa: PLC0415

        from qgis.PyQt.QtCore import QRectF  # noqa: PLC0415
        from qgis.PyQt.QtGui import QLinearGradient  # noqa: PLC0415

        c = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        water = self.height() - 4.0
        width = float(self.width())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.border))
        painter.drawRoundedRect(QRectF(0, water, width, 3), 1.5, 1.5)
        x = self.duck_x()
        if self.progress is not None and self.progress > 0:
            fill = QLinearGradient(0, 0, x, 0)
            fill.setColorAt(0, QColor(c.accent_fill))
            shine = QColor(c.accent)
            shine.setAlpha(230)
            fill.setColorAt(1, shine)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(0, water, x, 3), 1.5, 1.5)
        facing = 1
        if self.progress is None and self.phase > 1:
            facing = -1  # on the way back, it faces left
        # the ripples behind the duck
        ripple = QColor(c.accent)
        for k in range(3):
            ripple.setAlpha(max(0, 120 - 40 * k))
            pen = QPen(ripple, 1.2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            r = 4 + 4 * k + 3 * ((self.phase * 3) % 1)
            painter.drawArc(QRectF(x - facing * (8 + 3 * k) - r, water - 1.5, 2 * r, 3), 0, 180 * 16)
        bob = math.sin(self.phase * math.pi * 6) * 1.2 if self.animated else 0.0
        self._paint_duck(painter, x, water - 1 + bob, facing)
        painter.end()

    def _paint_duck(self, painter: QPainter, x: float, y: float, facing: int) -> None:
        """The logo's duck, in profile, floating at (x, y): teal body and head, amber beak."""
        from qgis.PyQt.QtCore import QPointF, QRectF  # noqa: PLC0415
        from qgis.PyQt.QtGui import QPainterPath  # noqa: PLC0415

        from geoduck.ui.pro.tokens import BEAK  # noqa: PLC0415

        c = self.colors
        s = self.DUCK / 22.0
        painter.save()
        painter.translate(x, y)
        painter.scale(facing * s, s)
        body = QPainterPath()
        body.moveTo(-10, -6)
        body.cubicTo(-12, -1, -6, 1, 0, 1)
        body.cubicTo(7, 1, 10, -2, 9, -7)
        body.cubicTo(5, -5, -3, -5, -10, -6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.accent if c.dark else c.accent_fill))
        painter.drawPath(body)
        painter.drawEllipse(QPointF(5.5, -11), 4.6, 4.6)  # the head
        beak = QPainterPath()
        beak.moveTo(9.4, -12)
        beak.quadTo(14.5, -11, 14.5, -9.8)
        beak.quadTo(14.5, -8.6, 9.4, -8.4)
        beak.closeSubpath()
        painter.setBrush(QColor(BEAK))
        painter.drawPath(beak)
        painter.setBrush(QColor(c.on_accent))
        painter.drawEllipse(QPointF(6.6, -12.2), 1.1, 1.1)  # the eye
        wing = QColor(c.on_accent)
        wing.setAlpha(110)
        painter.setPen(QPen(wing, 1.2))
        painter.drawArc(QRectF(-5, -8, 9, 5), 200 * 16, 140 * 16)
        painter.restore()


class StatusDot(QWidget):
    """Session state: `ok` (ready), `busy`, `error`, `off` (no session).

    With `logo` (brand, 2026-11-07): the GeoDuck logo with a dot in the corner that shows the state; without
    a session, the logo in grey and no dot. A click emits `clicked` (opens the session menu)."""

    clicked = pyqtSignal()

    def __init__(self, colors: Colors, state: str = "off", *, logo: bool = False) -> None:
        super().__init__()
        self.colors = colors
        self.state = state
        self.logo = logo
        side = 24 if logo else 10
        self.setFixedSize(side, side)
        if logo:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(tr("Session"))
            self.setAccessibleName(tr("Session"))

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        if self.logo and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(event)

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def paintEvent(self, _event: object) -> None:  # noqa: N802 - Qt API
        color = {
            "ok": self.colors.ok,
            "busy": self.colors.warn,
            "error": self.colors.error,
        }.get(self.state, self.colors.null)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.logo:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(1, 1, 8, 8)
            painter.end()
            return
        mode = QIcon.Mode.Disabled if self.state == "off" else QIcon.Mode.Normal
        painter.drawPixmap(0, 0, QIcon(LOGO).pixmap(22, 22, mode))
        if self.state != "off":
            painter.setPen(QPen(QColor(self.colors.side), 2))
            painter.setBrush(QColor(color))
            painter.drawEllipse(14, 14, 9, 9)
        painter.end()


def lines_html(lines: list[str]) -> str:
    """A notice in lines: the first in bold (what happened), the rest below (details)."""
    if not lines:
        return ""
    head, *rest = (html.escape(line) for line in lines)
    return "<br>".join([f"<b>{head}</b>", *rest])


class Toast(QFrame):
    """Floating notice at the bottom right: colour dot, text and actions («Open», «Undo»). It appears and
    goes with a short fade; it closes by itself after `seconds` (0 = no) and never steals focus."""

    def __init__(self, parent: QWidget, text: str, *, kind: str = "ok", seconds: int = 8) -> None:
        super().__init__(parent)
        self.setProperty("pro", "toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(text)
        colors = colors_for(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 9, 10, 9)
        row.setSpacing(10)
        dot = StatusDot(colors, kind)
        row.addWidget(dot)
        self.text = QLabel(text)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        # a short notice, on one line; a long one (source, access, warnings) wraps at 520 px
        self.text.setWordWrap(True)
        plain = QTextDocument()
        plain.setHtml(text)
        bold = QFont(self.text.font())
        bold.setBold(True)
        width = max(
            QFontMetrics(bold).horizontalAdvance(line) for line in plain.toPlainText().splitlines() or [""]
        )
        width += 4
        self.text.setMinimumWidth(min(width, 520))
        self.text.setMaximumWidth(520)
        row.addWidget(self.text)
        self.actions: list[QPushButton] = []
        self.seconds = seconds
        #: F-132: «×» to close the notice without doing anything else; always last, after the actions.
        self.close_button = icon_button("close", tr("Close"), colors, size=14)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.close_button.clicked.connect(self.dismiss)
        #: Called when closed with «×» (e.g. to remember nothing was decided).
        self.on_closed: Callable[[], None] | None = None
        self.close_button.clicked.connect(lambda: self.on_closed() if self.on_closed else None)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(METRICS.motion)
        self.hide()

    def add_action(self, text: str, callback: Callable[[], None]) -> QPushButton:
        action = button(text)
        action.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        action.clicked.connect(callback)
        action.clicked.connect(self.dismiss)
        self.layout().addWidget(action)  # type: ignore[union-attr]
        self.actions.append(action)
        return action

    def show_at_corner(self, margin: int = METRICS.space_lg, bottom: int = 64) -> None:
        parent = self.parentWidget()
        self.layout().addWidget(self.close_button)  # type: ignore[union-attr]
        self.adjustSize()
        if parent is not None:
            self.move(
                QPoint(parent.width() - self.width() - margin, parent.height() - self.height() - bottom)
            )
        self.raise_()
        self.show()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        if self.seconds:
            QTimer.singleShot(self.seconds * 1000, self.dismiss)

    def dismiss(self) -> None:
        self.hide()
        self.deleteLater()


def relayout(root: QWidget) -> None:
    """Redoes the measurements of `root` and its children: when switching mode (compact or not) a hidden page
    does not notify its layouts, which kept the previous minimum width (#147: the panel would not go below
    524 px)."""
    from qgis.PyQt.QtWidgets import QLayout  # noqa: PLC0415

    for layout in root.findChildren(QLayout):
        layout.invalidate()
    if root.layout() is not None:
        root.layout().invalidate()
    for widget in root.findChildren(QWidget):
        widget.updateGeometry()
    root.updateGeometry()


def spacer() -> QWidget:
    widget = QWidget()
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return widget
