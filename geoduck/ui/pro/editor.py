# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro SQL editor: QGIS's `QgsCodeEditorSQL` with GeoDuck's colours (workspace-pro-spec §5, §10).

The QGIS editor uses its own colour scheme, which does not follow the interface theme: with GeoDuck in dark
mode it stayed white. The colours are set **on this editor** (its lexer and margins, QScintilla API), never
in the QGIS settings (ADR-0011). `QgsCodeEditor.setCustomAppearance` is not available in Python.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtGui import QColor, QFont

from geoduck.domain.files import editor_readable
from geoduck.ui.pro.drag import LAYERS_MIME, file_paths
from geoduck.ui.pro.tokens import Colors

#: SQL lexer styles that get coloured (the rest keep the text colour).
_STYLES = {
    "comment": ("Comment", "CommentLine", "CommentDoc", "CommentLineHash"),
    "keyword": ("Keyword",),
    "string": ("SingleQuotedString", "DoubleQuotedString"),
    "number": ("Number",),
}


def paint(editor: Any, colors: Colors, *, dark: bool) -> None:
    """Background, text, margins, cursor, selection and SQL highlighting with the theme tokens."""
    background, text = QColor(colors.bg), QColor(colors.text)
    tones = {
        "comment": QColor(colors.faint),
        "keyword": QColor(colors.accent),
        "string": QColor("#7fc58a" if dark else "#1a7f45"),
        "number": QColor("#e8a35c" if dark else "#955b00"),
    }
    lexer = editor.lexer()
    font = _monospace()
    if lexer is not None:
        lexer.setDefaultPaper(background)
        lexer.setDefaultColor(text)
        lexer.setDefaultFont(font)
        for style in range(128):
            if lexer.description(style):
                lexer.setPaper(background, style)
                lexer.setColor(text, style)
                lexer.setFont(font, style)  # GeoDuck's stylesheet sets every widget's font (Qt 5): not here
        with contextlib.suppress(ImportError, AttributeError):
            from qgis.PyQt.Qsci import QsciLexerSQL  # noqa: PLC0415 - QScintilla, only for the colour

            for tone, names in _STYLES.items():
                for name in names:
                    style = getattr(QsciLexerSQL, name, None)
                    if style is not None:
                        lexer.setColor(tones[tone], style)
    editor.setMarginsFont(font)
    editor.setMarginsBackgroundColor(QColor(colors.side))
    editor.setMarginsForegroundColor(QColor(colors.faint))
    editor.setCaretForegroundColor(text)
    editor.setCaretLineBackgroundColor(QColor(colors.segment))
    editor.setSelectionBackgroundColor(QColor(colors.selection))
    editor.setSelectionForegroundColor(text)
    editor.setFoldMarginColors(QColor(colors.side), QColor(colors.side))


def _monospace() -> QFont:
    """GeoDuck's monospaced font, the same family and size its stylesheet gives the editor: if they differ,
    QScintilla measures the text with one font and draws it with another, and the letters overlap."""
    from geoduck.ui.pro.style import EDITOR_POINTS, first_family  # noqa: PLC0415
    from geoduck.ui.pro.tokens import MONO_FAMILIES  # noqa: PLC0415

    font = QFont(first_family(MONO_FAMILIES))  # in points: QScintilla does not accept pixel sizes
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(EDITOR_POINTS)
    return font


def free_keys(editor: Any, keys: tuple[str, ...]) -> None:
    """Removes those keys from this editor's QScintilla commands so they reach GeoDuck's shortcuts (e.g.
    Ctrl+Enter). Only in GeoDuck's editors."""
    from qgis.PyQt.QtGui import QKeySequence  # noqa: PLC0415

    commands = editor.standardCommands()
    for key in keys:
        sequence = QKeySequence(key)
        code = int(sequence[0].toCombined()) if hasattr(sequence[0], "toCombined") else int(sequence[0])
        command = commands.boundTo(code)
        if command is not None:
            if command.key() == code:
                command.setKey(0)
            else:
                command.setAlternateKey(0)


_SCI_POSITIONFROMPOINT = 2022


class _LayerDrops(QObject):
    """QGIS layers dragged onto the editor: the editor does not take them as text (it «moved» them and QGIS
    deleted them); they go on to GeoDuck, which adds them to DuckDB as anywhere else (workspace-pro-spec §9),
    always as a copy."""

    _KINDS = (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop)

    def __init__(self, editor: Any) -> None:
        super().__init__(editor)
        self._editor = editor
        #: Files dropped on the editor (the query page sets it): returns whether it took them.
        self.on_files: Callable[[list[str]], bool] | None = None

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        if event.type() not in self._KINDS:
            return False
        data = event.mimeData()
        if data.hasFormat(LAYERS_MIME):
            event.ignore()  # not accepted: Qt passes it to the container (the work area opens the dialog)
            return True
        paths = file_paths(data)
        if not paths:
            return False
        # Files on the editor: take them to DuckDB with SQL without
        # running it. If none is read with SQL (Arrow, unsupported), they go on to the work area.
        if self.on_files is None or not any(editor_readable(p) for p in paths):
            event.ignore()
            return True
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if event.type() == QEvent.Type.Drop:
            # where it is dropped (#146, item 14): the cursor goes to that line and it is written there
            point = event.position().toPoint() if hasattr(event, "position") else event.pos()
            position = self._editor.SendScintilla(_SCI_POSITIONFROMPOINT, point.x(), point.y())
            line, _index = self._editor.lineIndexFromPosition(position)
            self._editor.setCursorPosition(line, len(self._editor.text(line).rstrip("\r\n")))
            self.on_files(paths)
        return True


def insert_sql(editor: Any, text: str) -> None:
    """Writes `text` at the cursor: if the line already has text, after it and with a blank line, so each
    statement stays apart. The cursor ends at the first statement written."""
    line, _index = editor.getCursorPosition()
    current = editor.text(line).rstrip("\r\n") if line < editor.lines() else ""
    if current.strip():
        editor.setCursorPosition(line, len(current))
        text = "\n\n" + text
        line += 2
    editor.insert(text + "\n")
    editor.setCursorPosition(line, 0)
    editor.setFocus()


#: Marker (QScintilla) of the statement «Run» will run, in a thin margin to the left of the text.
MARK = 20
_MARK_MARGIN = 1


def prepare_mark(editor: Any, colors: Colors) -> None:
    """A 4 px margin with a bar in the accent colour (workspace-pro-spec §5)."""
    from qgis.PyQt.Qsci import QsciScintilla  # noqa: PLC0415

    editor.setMarginType(_MARK_MARGIN, QsciScintilla.MarginType.SymbolMargin)
    editor.setMarginWidth(_MARK_MARGIN, 4)
    editor.setMarginMarkerMask(_MARK_MARGIN, editor.marginMarkerMask(_MARK_MARGIN) | (1 << MARK))
    editor.markerDefine(QsciScintilla.MarkerSymbol.FullRectangle, MARK)
    editor.setMarkerBackgroundColor(QColor(colors.accent), MARK)
    editor.setMarkerForegroundColor(QColor(colors.accent), MARK)


#: ▶ in the margin, next to the marked statement: a click runs it.
PLAY = 19  # 25–31 belong to Scintilla folds; 20–24, to the mark and the states
_PLAY_MARGIN = 3


def prepare_play(editor: Any, colors: Colors, on_click: Any) -> None:
    """A narrow margin with ▶ on the first line of the marked statement; `on_click(line)` when pressed."""
    from qgis.PyQt.Qsci import QsciScintilla  # noqa: PLC0415

    from geoduck.ui.pro import icons  # noqa: PLC0415

    editor.setMarginType(_PLAY_MARGIN, QsciScintilla.MarginType.SymbolMargin)
    editor.setMarginWidth(_PLAY_MARGIN, 16)
    editor.setMarginMarkerMask(_PLAY_MARGIN, 1 << PLAY)
    for margin in (m for m in range(_STATUS_MARGIN + 1) if m != _PLAY_MARGIN):  # the ▶, only in its margin
        editor.setMarginMarkerMask(margin, editor.marginMarkerMask(margin) & ~(1 << PLAY))
    editor.setMarginSensitivity(_PLAY_MARGIN, True)
    # at scale 1: QScintilla paints the bitmap at its real size, without the screen density
    editor.markerDefine(icons.pixmap("play", colors.accent, 11, scale=1.0), PLAY)
    editor.marginClicked.connect(
        lambda margin, line, _keys: on_click(line) if margin == _PLAY_MARGIN else None
    )


def mark_play(editor: Any, line: int | None) -> None:
    editor.markerDeleteAll(PLAY)
    if line is not None:
        editor.markerAdd(line, PLAY)


def mark_lines(editor: Any, lines: tuple[int, int] | None) -> None:
    """Marks the lines `lines` (first and last, inclusive); `None` removes the mark."""
    editor.markerDeleteAll(MARK)
    if lines is not None:
        for line in range(lines[0], lines[1] + 1):
            editor.markerAdd(line, MARK)


#: State of each statement after running (#139): ✓, ✕ or – in a margin next to the text; the error line
#: with a reddish background and the word underlined with a squiggle.
OK_MARK, ERROR_MARK, SKIPPED_MARK, ERROR_LINE = 21, 22, 23, 24
_STATUS_MARGIN = 4
_ERROR_INDICATOR = 20
_SCI_SETMOUSEDWELLTIME = 2264
_DWELL_MS = 400


def _symbol(text: str, color: str, size: int) -> Any:
    from qgis.PyQt.QtGui import QPainter, QPixmap  # noqa: PLC0415

    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    font = QFont()
    font.setPixelSize(max(9, size - 4))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), text)
    painter.end()
    return pixmap


class StatusMarks(QObject):
    """The last run's marks in the editor: `show()` sets them, `clear()` removes them. Hovering over the error
    word shows its message."""

    def __init__(self, editor: Any, colors: Colors) -> None:
        from qgis.PyQt.Qsci import QsciScintilla  # noqa: PLC0415

        super().__init__(editor)
        self._editor = editor
        self._errors: list[tuple[int, int, str]] = []  # (start, end) in characters and message
        height = max(12, editor.fontMetrics().height())
        editor.setMarginType(_STATUS_MARGIN, QsciScintilla.MarginType.SymbolMargin)
        editor.setMarginWidth(_STATUS_MARGIN, 0)
        editor.setMarginSensitivity(_STATUS_MARGIN, False)
        mask = (1 << OK_MARK) | (1 << ERROR_MARK) | (1 << SKIPPED_MARK)
        editor.setMarginMarkerMask(_STATUS_MARGIN, mask)
        for margin in range(_STATUS_MARGIN):  # the symbols only in their margin
            editor.setMarginMarkerMask(margin, editor.marginMarkerMask(margin) & ~mask)
        self._width = height + 4
        editor.markerDefine(_symbol("✓", colors.ok, height), OK_MARK)
        editor.markerDefine(_symbol("✕", colors.error, height), ERROR_MARK)
        editor.markerDefine(_symbol("–", colors.faint, height), SKIPPED_MARK)
        editor.markerDefine(QsciScintilla.MarkerSymbol.Background, ERROR_LINE)
        tint = QColor(colors.error)
        tint.setAlpha(28)
        editor.setMarkerBackgroundColor(tint, ERROR_LINE)
        editor.indicatorDefine(QsciScintilla.IndicatorStyle.SquiggleIndicator, _ERROR_INDICATOR)
        editor.setIndicatorForegroundColor(QColor(colors.error), _ERROR_INDICATOR)
        editor.SendScintilla(_SCI_SETMOUSEDWELLTIME, _DWELL_MS)
        editor.SCN_DWELLSTART.connect(self._dwell)
        editor.SCN_DWELLEND.connect(self._dwell_end)

    @property
    def shown(self) -> bool:
        return self._editor.marginWidth(_STATUS_MARGIN) > 0

    def show(self, marks: list[tuple[int, int]], errors: list[tuple[int, int, str]]) -> None:
        """`marks`: (line, marker) per statement; `errors`: (start, end, message) in characters."""
        self.clear()
        editor = self._editor
        for line, marker in marks:
            editor.markerAdd(line, marker)
        text = editor.text()
        for start, end, _message in errors:
            line, index = _line_index(text, start)
            last, last_index = _line_index(text, max(start + 1, end))
            editor.markerAdd(line, ERROR_LINE)
            editor.fillIndicatorRange(line, index, last, last_index, _ERROR_INDICATOR)
        self._errors = list(errors)
        editor.setMarginWidth(_STATUS_MARGIN, self._width if marks or errors else 0)

    def clear(self) -> None:
        editor = self._editor
        for marker in (OK_MARK, ERROR_MARK, SKIPPED_MARK, ERROR_LINE):
            editor.markerDeleteAll(marker)
        lines = max(1, editor.lines())
        editor.clearIndicatorRange(0, 0, lines - 1, len(editor.text(lines - 1)), _ERROR_INDICATOR)
        editor.setMarginWidth(_STATUS_MARGIN, 0)
        self._errors = []

    def message_at(self, position: int) -> str:
        """The error message at that text position (characters), or empty."""
        for start, end, message in self._errors:
            if start <= position <= max(start + 1, end):
                return message
        return ""

    def _dwell(self, position: int, x: int, y: int) -> None:
        from qgis.PyQt.QtCore import QPoint  # noqa: PLC0415
        from qgis.PyQt.QtWidgets import QToolTip  # noqa: PLC0415

        if position < 0 or not self._errors:
            return
        line, index = self._editor.lineIndexFromPosition(position)
        message = self.message_at(_offset(self._editor.text(), line, index))
        if message:
            QToolTip.showText(self._editor.viewport().mapToGlobal(QPoint(x, y)), message, self._editor)

    def _dwell_end(self, *_args: int) -> None:
        from qgis.PyQt.QtWidgets import QToolTip  # noqa: PLC0415

        QToolTip.hideText()


def _line_index(text: str, offset: int) -> tuple[int, int]:
    before = text[:offset]
    line = before.count("\n")
    return line, offset - (before.rfind("\n") + 1)


def _offset(text: str, line: int, index: int) -> int:
    lines = text.split("\n")
    return sum(len(t) + 1 for t in lines[:line]) + index


class RunKeys(QObject):
    """Ctrl+Enter and Ctrl+Shift+Enter in the editor (#139). The editor takes them before any shortcut (from
    QGIS or another plugin with the same key, which would make the shortcut ambiguous and useless) and
    closes the completion list if it is open: so «Run» always works while typing. Esc, only while
    `cancel()` says there is something to cancel (#143): the rest of the time, Esc belongs to the editor."""

    _KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter)

    def __init__(
        self, editor: Any, run: Callable[[bool], None], cancel: Callable[[], bool] | None = None
    ) -> None:
        super().__init__(editor)
        self._editor = editor
        self._run = run
        self._cancel = cancel

    def _wanted(self, event: Any) -> bool:
        modifiers = event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        others = modifiers & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
        return control and not others and event.key() in self._KEYS

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt API
        kind = event.type()
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape and self._cancel is not None:
            return self._cancel()  # True: there was something to cancel and the key was used
        if not self._wanted(event):
            return False
        event.accept()
        if kind == QEvent.Type.ShortcutOverride:
            return True  # the editor will get the key: no shortcut takes it first
        if event.isAutoRepeat():
            return True
        editor = self._editor
        with contextlib.suppress(AttributeError):
            if editor.isListActive():
                editor.cancelList()
            if editor.isCallTipActive():
                editor.cancelCallTip()
        self._run(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        return True


def make(colors: Colors, *, dark: bool) -> Any:
    """A GeoDuck `QgsCodeEditorSQL`: line numbers, no frame, theme colours, the query shortcuts free
    (Ctrl+Enter, Ctrl+Shift+Enter, Ctrl+S, Ctrl+O, Ctrl+W) and the last run's marks (`editor.status`)."""
    from qgis.gui import QgsCodeEditorSQL  # noqa: PLC0415
    from qgis.PyQt.QtWidgets import QFrame  # noqa: PLC0415

    editor = QgsCodeEditorSQL()
    editor.setLineNumbersVisible(True)
    editor.setFrameShape(QFrame.Shape.NoFrame)
    free_keys(editor, ("Ctrl+Return", "Ctrl+Shift+Return", "Ctrl+S", "Ctrl+O", "Ctrl+W", "Ctrl+T", "Ctrl+J"))
    paint(editor, colors, dark=dark)
    editor.layer_drops = _LayerDrops(editor)
    editor.viewport().installEventFilter(editor.layer_drops)
    editor.status = StatusMarks(editor, colors)
    return editor
