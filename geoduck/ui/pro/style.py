# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro styles generated from the tokens (workspace-pro-spec §10; ADR-0011; F-123).

The stylesheet applies **only** to GeoDuck's root (`ROOT`) and its children: never to QGIS. Pieces are
selected by the `pro` property (`pro="primary"`, `pro="chip"`…), so a QGIS widget inside GeoDuck (the SQL
editor, a CRS selector) keeps its look except the text colour and the font.

F-123: with a stylesheet, Qt does not propagate the container's font to its children and the Qt 5
stylesheet does not accept several families; so the font goes in the general rule, with the first installed
family of the list.
"""

from __future__ import annotations

from functools import lru_cache

from qgis.PyQt.QtCore import QT_VERSION_STR
from qgis.PyQt.QtGui import QFont, QFontDatabase, QPalette
from qgis.PyQt.QtWidgets import QWidget

from geoduck.ui.pro import icons, tokens
from geoduck.ui.pro.tokens import FONT_FAMILIES, METRICS, MONO_FAMILIES, Colors, mix

#: Object name of the Workspace Pro root: the stylesheet does not go beyond it.
ROOT = "geoduckPro"
#: SQL editor size, in points (QScintilla does not accept pixels; 10 pt ≈ 13 px, GeoDuck's text).
EDITOR_POINTS = 10


def installed_families() -> set[str]:
    if QT_VERSION_STR.startswith("5"):
        return set(QFontDatabase().families())
    return set(QFontDatabase.families())


def first_family(candidates: tuple[str, ...]) -> str:
    """The first installed family of the list; if none, the last (Qt picks a similar one)."""
    installed = installed_families()
    return next((name for name in candidates if name in installed), candidates[-1])


def is_dark(widget: QWidget) -> bool:
    """The QGIS theme is dark if its palette background is (Workspace Pro follows it)."""
    return widget.palette().color(QPalette.ColorRole.Window).lightness() < 128


@lru_cache(maxsize=8)
def _colors(base: str, window: str, text: str, dark: bool) -> Colors:
    return tokens.from_palette(base, window, text, dark=dark)


def colors_for(widget: QWidget) -> Colors:
    """GeoDuck's colours in the widget's QGIS theme (#142): neutrals from its palette, teal of its own."""
    palette = widget.palette()
    role = QPalette.ColorRole
    return _colors(
        palette.color(role.Base).name(),
        palette.color(role.Window).name(),
        palette.color(role.Text).name(),
        is_dark(widget),
    )


def ui_font(size: int = METRICS.font, *, mono: bool = False, bold: bool = False) -> QFont:
    """GeoDuck's font in pixels (for hand painting: headers, grid, notices)."""
    font = QFont(first_family(MONO_FAMILIES if mono else FONT_FAMILIES))
    if mono:
        font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def stylesheet(c: Colors) -> str:
    m = METRICS
    family = first_family(FONT_FAMILIES)
    mono = first_family(MONO_FAMILIES)
    arrow = icons.file("chevron-down", c.muted)
    closed = icons.file("chevron-right", c.faint)
    opened = icons.file("chevron-down", c.faint)
    close = icons.file("close", c.muted, 7)
    r = f"#{ROOT}"
    return f"""
{r}, {r} QWidget {{ font-family: "{family}"; font-size: {m.font}px; color: {c.text}; }}
{r} {{ background: {c.bg}; }}
{r} *[pro="side"] {{ background: {c.side}; }}
{r} *[pro="head"] {{ background: {c.head}; }}
{r} *[pro="rule-bottom"] {{ border-bottom: 1px solid {c.border}; }}
{r} *[pro="rule-top"] {{ border-top: 1px solid {c.border}; }}
{r} *[pro="rule-right"] {{ border-right: 1px solid {c.border}; }}
{r} QFrame[pro="divider"] {{ background: {c.border}; border: 0; }}
{r} *[pro="rule-left"] {{ border-left: 1px solid {c.border}; }}

{r} QLabel {{ background: transparent; }}
{r} QLabel[pro="muted"] {{ color: {c.muted}; }}
{r} QLabel[pro="faint"] {{ color: {c.faint}; font-size: {m.font_tiny}px; }}
{r} QLabel[pro="title"] {{ font-size: {m.font_title}px; font-weight: 600; }}
{r} QLabel[pro="section"] {{ color: {c.muted}; font-size: {m.font_tiny}px; font-weight: 600; }}
{r} QLabel[pro="mono"] {{ font-family: "{mono}"; font-size: {m.font_small}px; }}
{r} QLabel[pro="null"] {{ color: {c.null}; font-style: italic; }}
{r} QLabel[pro="error"] {{ color: {c.error}; }}
{r} QLabel[pro="error-box"] {{ font-family: "{mono}"; font-size: {m.font_small}px; color: {c.error};
    background: {c.error_soft}; border: 1px solid {c.error}; border-radius: {m.radius}px; padding: 6px 8px; }}
{r} QLabel[pro="link"] {{ color: {c.accent}; }}
{r} QLabel[pro="code-block"] {{ font-family: "{mono}"; font-size: {m.font_small}px; background: {c.segment};
    border-radius: {m.radius_sm}px; padding: 8px 10px; }}
{r} QPushButton[pro="link"] {{ border: 0; background: transparent; color: {c.muted}; padding: 0;
    min-height: 0; text-align: left; }}
{r} QPushButton[pro="link"]:hover {{ color: {c.text}; }}
{r} QPushButton[pro="clear-filters"] {{ border: 1px solid {c.accent}; border-radius: {m.radius_sm}px;
    background: {c.accent_soft}; color: {c.accent}; font-weight: 600; padding: 2px 8px; min-height: 0; }}
{r} QPushButton[pro="clear-filters"]:hover {{ background: {c.bg}; }}
{r} QPushButton[pro="link-accent"] {{ border: 0; background: transparent; color: {c.accent}; padding: 0;
    min-height: 0; font-weight: 600; }}
{r} QPushButton[pro="link-accent"]:hover {{ text-decoration: underline; }}
{r} QFrame[pro="error-card"] {{ background: {c.bg}; border: 1px solid {c.error_soft};
    border-left: 4px solid {c.error}; border-radius: {m.radius}px; }}
{r} QFrame[pro="error-card"] QLabel {{ background: transparent; }}
{r} QFrame[pro="error-card"] QLabel[pro="code-block"] {{ background: {c.segment}; }}
{r} QLabel[pro="kbd"] {{ color: {c.faint}; font-size: {m.font_tiny}px; border: 1px solid {c.border};
    border-radius: 4px; padding: 0 4px; }}
{r} QLabel[pro="badge"] {{ color: {c.muted}; background: {c.segment}; font-size: {m.font_tiny}px;
    border-radius: 8px; padding: 1px 7px; }}

{r} QPushButton {{ min-height: {m.control - 2}px; padding: 0 {m.space_md}px; border-radius: {m.radius}px;
    border: 1px solid {c.border}; background: {c.bg}; color: {c.text}; }}
{r} QPushButton:hover {{ border-color: {c.faint}; }}
{r} QPushButton:focus {{ border-color: {c.accent}; outline: none; }}
{r} QPushButton:disabled {{ color: {c.null}; border-color: {c.line}; }}
{r} QPushButton[pro="primary"] {{ background: {c.accent_fill}; border-color: {c.accent_fill};
    color: {c.on_accent}; font-weight: 600; padding: 0 {m.space_lg - 2}px; }}
{r} QPushButton[pro="primary"][square="true"] {{ padding: 0; min-height: 0;
    border-radius: {m.radius_sm + 1}px; }}
{r} QPushButton[pro="primary"]:hover {{ background: {c.accent_hover}; border-color: {c.accent_hover}; }}
{r} QPushButton[pro="primary"]:disabled {{ background: {c.segment}; border-color: {c.segment};
    color: {c.null}; }}
{r} QPushButton[pro="danger"] {{ color: {c.error}; border-color: {c.error}; }}
{r} QPushButton[pro="danger"]:hover {{ background: {c.error_soft}; }}
{r} QPushButton[pro="danger-fill"] {{ background: {c.error}; border-color: {c.error}; color: #ffffff;
    font-weight: 600; padding: 0 {m.space_lg - 2}px; }}
{r} QPushButton[pro="danger-fill"]:hover {{ border-color: {c.text}; }}
{r} QFrame[pro="warn-note"] {{ background: {mix(c.warn, c.bg, 0.1)}; border: 1px solid {c.warn};
    border-radius: {m.radius}px; }}
{r} QPushButton[pro="ghost"] {{ border: 1px solid transparent; background: transparent; color: {c.muted}; }}
{r} QPushButton[pro="ghost"]:hover {{ background: {c.segment}; color: {c.text}; }}
{r} QPushButton[pro="ghost"]:disabled {{ color: {c.null}; }}
{r} QProgressBar[pro="thin"] {{ border: 0; border-radius: 2px; background: {c.segment}; max-height: 4px;
    min-height: 4px; }}
{r} QProgressBar[pro="thin"]::chunk {{ border-radius: 2px; background: {c.accent}; }}
{r} QPushButton[pro="add-chip"] {{ border: 1px dashed {c.null}; border-radius: {m.pill}px;
    background: transparent; color: {c.muted}; padding: 0 11px; }}
{r} QPushButton[pro="segment"] {{ border: 0; border-radius: {m.radius_sm}px; background: transparent;
    color: {c.muted}; min-height: {m.control - 6}px; padding: 0 {m.space_md}px; }}
{r} QPushButton[pro="segment"][compact="true"] {{ padding: 0 {m.space_sm - 2}px; }}
{r} QPushButton[pro="segment"]:checked {{ background: {c.bg}; color: {c.text}; font-weight: 600; }}
{r} QPushButton[pro="icon"] {{ border: 1px solid transparent; background: transparent; padding: 0;
    min-width: {m.control - 2}px; max-width: {m.control - 2}px; }}
{r} QPushButton[pro="icon"]:hover {{ background: {c.segment}; }}
{r} QPushButton[pro="icon"][compact="true"] {{ min-width: {m.control - 8}px; max-width: {m.control - 8}px; }}
{r} QPushButton[pro="icon"]:checked {{ background: {c.accent_soft}; }}
{r} QPushButton[pro="recent"] {{ text-align: left; padding: 0 {m.space_sm + 1}px; }}
{r} QPushButton[pro="search-button"] {{ text-align: left; color: {c.muted}; padding: 0 {m.space_sm + 1}px; }}

{r} QFrame[pro="segmented"] {{ background: {c.segment}; border-radius: {m.radius}px; }}
{r} QLineEdit[pro="filter-box"] {{ min-height: 0; padding: 0 6px; font-size: {m.font_small}px;
    border: 1px solid {c.border}; border-radius: {m.radius_sm}px; background: {c.bg}; }}
{r} QLineEdit[pro="filter-box"][active="true"] {{ border-color: {c.accent}; }}
{r} QPlainTextEdit[pro="where"] {{ font-family: "{mono}"; background: {c.bg}; border: 1px solid {c.border};
    border-radius: {m.radius}px; padding: 0 {m.space_sm - 1}px; selection-background-color: {c.accent_fill};
    selection-color: {c.on_accent}; }}
{r} QPlainTextEdit[pro="where"]:focus {{ border-color: {c.accent}; }}
{r} QLineEdit[pro="filter-box"][invalid="true"], {r} QPlainTextEdit[pro="where"][invalid="true"] {{
    border-color: {c.error}; background: {c.error_soft}; }}
{r} QFrame[pro="name-row"] {{ border: 0; border-bottom: 1px solid {c.line}; background: transparent; }}
{r} QFrame[pro="name-row"]:focus {{ background: {c.side}; }}
{r} QFrame[pro="name-note"] {{ border-radius: {m.radius}px; background: {c.segment}; }}
{r} QFrame[pro="name-note"][tone="conflict"] {{ background: {c.chip_bg}; border: 1px solid {c.warn}; }}
{r} QFrame[pro="name-note"][tone="error"] {{ background: {c.error_soft}; }}
{r} QPushButton[pro="name-pill"] {{ border: 1px solid {c.border}; border-radius: {m.pill}px;
    padding: 2px 10px; background: {c.bg}; color: {c.text}; }}
{r} QPushButton[pro="name-pill"]:checked {{ border: 1.5px solid {c.accent}; color: {c.accent};
    background: {c.accent_soft}; }}
{r} QFrame[pro="route-chip"] {{ background: {c.chip_bg}; border: 1px solid {c.chip_border};
    border-radius: {m.pill}px; }}
{r} QFrame[pro="timeline-row"] {{ background: {c.bg}; border: 1px solid {c.border};
    border-radius: {m.radius}px; }}
{r} QLabel[pro="timeline-pill"] {{ background: {c.accent_soft}; color: {c.accent}; border-radius: {m.pill}px;
    padding: 4px 12px; font-weight: 600; }}
{r} QLabel[pro="drop-guide"] {{ color: {c.accent}; background: {c.accent_soft}; border: 1px dashed {c.accent};
    border-radius: {m.radius}px; padding: 6px 10px; }}
{r} QPushButton[pro="icon"][drop="true"] {{ background: {c.accent_soft}; border: 1.5px solid {c.accent}; }}
{r} QFrame[pro="find-bar"] {{ background: {c.side}; border-bottom: 1px solid {c.line}; }}
{r} QLineEdit[pro="find"] {{ font-family: "{mono}"; min-height: {m.control - 6}px; }}
{r} QLineEdit[pro="find"][invalid="true"] {{ border-color: {c.error}; background: {c.error_soft}; }}
{r} QPushButton[pro="find-option"] {{ border: 1px solid transparent; background: transparent;
    color: {c.muted}; padding: 0; min-height: {m.control - 6}px; min-width: {m.control - 6}px;
    max-width: {m.control - 6}px; border-radius: {m.radius_sm}px;
    font-family: "{mono}"; font-size: {m.font_small}px; }}
{r} QPushButton[pro="find-option"]:hover {{ background: {c.segment}; }}
{r} QPushButton[pro="find-option"]:checked {{ background: {c.accent_soft}; color: {c.accent};
    border-color: {c.accent}; }}
{r} QFrame[pro="chip"] {{ background: {c.chip_bg}; border: 1px solid {c.chip_border};
    border-radius: {m.pill}px; }}
{r} QFrame[pro="field"] {{ background: {c.bg}; border: 1px solid {c.border}; border-radius: {m.radius}px; }}
{r} QFrame[pro="field"][focused="true"] {{ border-color: {c.accent}; }}
{r} QFrame[pro="card"] {{ background: {c.bg}; border: 1px solid {c.border}; border-radius: {m.radius_lg}px; }}
{r} QFrame[pro="toast"] {{ background: {c.toast}; border-radius: {m.radius_lg}px; }}
{r} QFrame[pro="toast"] QLabel {{ color: {c.toast_text}; }}
{r} QFrame[pro="toast"] QPushButton {{ border: 0; background: transparent; color: {c.toast_link};
    padding: 0 {m.space_xs}px; min-height: 0; }}
{r} QFrame[pro="toast"] QPushButton:hover {{ text-decoration: underline; }}

{r} QLineEdit {{ background: {c.bg}; border: 1px solid {c.border}; border-radius: {m.radius}px;
    padding: 0 {m.space_sm + 1}px; min-height: {m.control - 2}px; selection-background-color: {c.accent_fill};
    selection-color: {c.on_accent}; }}
{r} QLineEdit:focus {{ border-color: {c.accent}; }}
{r} QLineEdit:disabled {{ color: {c.null}; }}
{r} QFrame[pro="field"]:disabled {{ background: {c.side}; border-color: {c.line}; }}
{r} QFrame[pro="field"] QLineEdit {{ border: 0; background: transparent; padding: 0; }}
{r} QComboBox {{ background: {c.bg}; border: 1px solid {c.border}; border-radius: {m.radius}px;
    padding: 0 {m.space_sm}px; min-height: {m.control - 2}px; }}
{r} QComboBox::drop-down {{ border: 0; width: 22px; }}
{r} QComboBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}
{r} QComboBox QAbstractItemView {{ background: {c.bg}; border: 1px solid {c.border};
    selection-background-color: {c.accent_soft}; selection-color: {c.text}; outline: 0; }}
{r} QCheckBox {{ spacing: {m.space_sm}px; }}

{r} QScrollBar:vertical {{ width: 10px; background: transparent; margin: 0; }}
{r} QScrollBar::handle:vertical {{ background: {c.border}; border-radius: 5px; min-height: 30px; }}
{r} QScrollBar:horizontal {{ height: 10px; background: transparent; margin: 0; }}
{r} QScrollBar::handle:horizontal {{ background: {c.border}; border-radius: 5px; min-width: 30px; }}
{r} QScrollBar::handle:hover {{ background: {c.faint}; }}
{r} QScrollBar::add-line, {r} QScrollBar::sub-line {{ width: 0; height: 0; }}
{r} QScrollBar::add-page, {r} QScrollBar::sub-page {{ background: transparent; }}

{r} QToolTip {{ background: {c.toast}; color: {c.toast_text}; border: 0; padding: 4px 8px; }}

{r} QsciScintilla {{ font-family: "{mono}"; font-size: {EDITOR_POINTS}pt; }}
{r} QSplitter::handle {{ background: {c.border}; }}
{r} QMenu {{ background: {c.bg}; border: 1px solid {c.border}; padding: 4px; }}
{r} QMenu::item {{ padding: 6px 28px 6px 10px; border-radius: {m.radius_sm}px; }}
{r} QMenu::item:selected {{ background: {c.accent_soft}; color: {c.text}; }}
{r} QMenu::item:disabled {{ color: {c.null}; }}
{r} QMenu::separator {{ height: 1px; background: {c.line}; margin: 4px 6px; }}

{r} QTreeWidget[pro="nav"] {{ background: transparent; border: 0; outline: 0; show-decoration-selected: 1; }}
{r} QTreeWidget[pro="nav"]::item {{ min-height: 28px; border: 0; padding: 0 2px; }}
{r} QTreeWidget[pro="nav"]::item:hover {{ background: {c.segment}; }}
{r} QTreeWidget[pro="nav"]::item:selected {{ background: {c.accent_soft}; color: {c.text}; }}
{r} QTreeWidget[pro="nav"]::branch {{ background: transparent; }}
{r} QTreeWidget[pro="nav"]::branch:selected {{ background: {c.accent_soft}; }}
{r} QTreeWidget[pro="nav"]::branch:has-children:closed {{ image: url("{closed}"); }}
{r} QTreeWidget[pro="nav"]::branch:has-children:open {{ image: url("{opened}"); }}

{r} QTabBar[pro="tabs"] {{ background: transparent; }}
{r} QTabBar[pro="tabs"]::tab {{ height: {m.bar - 16}px; padding: 0 6px 0 12px; margin-right: 2px;
    color: {c.muted}; background: transparent; border: 1px solid transparent; border-bottom: 0;
    border-top-left-radius: {m.radius_lg}px; border-top-right-radius: {m.radius_lg}px; }}
{r} QTabBar[pro="tabs"]::tab:selected {{ color: {c.text}; background: {c.bg}; border-color: {c.border};
    border-top: 2px solid {c.accent}; font-weight: 600; }}
{r} QTabBar[pro="tabs"]::tab:hover:!selected {{ color: {c.text}; }}
{r} QTabBar[pro="tabs"]::close-button {{ image: url("{close}"); subcontrol-position: right; width: 16px;
    height: 16px; border-radius: 4px; }}
{r} QTabBar[pro="tabs"]::close-button:hover {{ background: {c.segment}; }}
{r} QTabBar[pro="tabs"] QToolButton {{ background: {c.head}; border: 0; }}

{r} QTableView[pro="grid"] {{ background: {c.bg}; border: 0; outline: 0; gridline-color: {c.line};
    selection-background-color: {c.row_selected}; selection-color: {c.text}; }}
{r} QTableView[pro="grid"]::item {{ padding: 0 10px; border-bottom: 1px solid {c.line}; }}
{r} QTableView[pro="grid"]::item:selected {{ background: {c.row_selected}; color: {c.text}; }}
{r} QTableView[pro="grid"]::item:focus {{ border: 1px solid {c.accent}; }}
{r} QTableView[pro="grid"] QHeaderView::section:vertical:checked {{ background: {c.accent_soft};
    color: {c.accent}; }}
{r} QTableView[pro="grid"] QHeaderView {{ background: {c.head}; }}
{r} QTableView[pro="grid"] QHeaderView::section:vertical {{ background: {c.side}; color: {c.faint}; border: 0;
    border-bottom: 1px solid {c.line}; padding: 0 10px 0 0; font-size: {m.font_small}px; }}
{r} QTableView[pro="grid"] QTableCornerButton::section {{ background: {c.head}; border: 0;
    border-bottom: 1px solid {c.border}; }}
{r} QHeaderView::section {{ background: {c.head}; color: {c.muted}; border: 0;
    border-bottom: 1px solid {c.border}; padding: 4px 8px; font-weight: 600; }}
{r} QTreeWidget {{ background: {c.bg}; border: 1px solid {c.border}; border-radius: {m.radius}px;
    outline: 0; }}
{r} QTreeWidget QLineEdit {{ min-height: {m.control - 8}px; border-color: {c.line}; }}
{r} QTableWidget[pro="list"] {{ background: {c.bg}; border: 0; outline: 0; gridline-color: {c.line}; }}
{r} QTableWidget[pro="list"]::item {{ padding: 0 10px; border-bottom: 1px solid {c.line}; }}
{r} QTableWidget[pro="list"] QHeaderView::section {{ background: {c.head}; color: {c.muted}; border: 0;
    border-bottom: 1px solid {c.border}; padding: 0 10px; height: {m.header}px; font-weight: 600; }}
{r} QPlainTextEdit[pro="code"] {{ background: {c.side}; border: 1px solid {c.border};
    border-radius: {m.radius}px; font-family: "{mono}"; font-size: {m.font_small}px; padding: 8px; }}
{r} QScrollArea[pro="plain"] {{ background: transparent; border: 0; }}
{r} QScrollArea[pro="plain"] > QWidget > QWidget {{ background: transparent; }}
{r} QFrame[pro="popup"] {{ background: {c.bg}; border: 1px solid {c.border}; }}
{r} QFrame[pro="menu-row"] {{ border-radius: {m.radius_sm}px; }}
{r} QFrame[pro="menu-row"]:hover {{ background: {c.accent_soft}; }}
{r} QFrame[pro="palette"] {{ background: {c.bg}; border: 1px solid {c.border};
    border-radius: {m.radius_lg}px; }}
{r} QFrame[pro="palette"] QLineEdit {{ border: 0; background: transparent; font-size: {m.font_title}px;
    min-height: 44px; padding: 0; }}
{r} QListWidget[pro="palette-list"] {{ background: transparent; border: 0; border-top: 1px solid {c.line};
    outline: 0; }}
"""


def apply(root: QWidget) -> Colors:
    """Turns `root` into the Workspace Pro root: its name, its background and the QGIS theme stylesheet."""
    from qgis.PyQt.QtCore import Qt  # noqa: PLC0415

    root.setObjectName(ROOT)
    root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    colors = colors_for(root)
    root.setStyleSheet(stylesheet(colors))
    return colors
