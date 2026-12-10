# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro design system (G9 · E1; workspace-pro-spec §10, §11; AT-WSP-001 partial).

Real PyQGIS on Qt 5 and Qt 6: the stylesheet only affects GeoDuck, follows the QGIS theme, and the pieces
have an accessible name, help and keyboard.
"""

from __future__ import annotations

import pytest
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtGui import QColor, QFocusEvent, QFontInfo, QPalette
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from geoduck.ui.pro import icons, style
from geoduck.ui.pro.tokens import DARK, FONT_FAMILIES, LIGHT, METRICS
from geoduck.ui.pro.widgets import Chip, SearchField, Segmented, Toast, button, icon_button, label

pytestmark = pytest.mark.qgis


def root(dark: bool = False) -> QWidget:
    """A widget with the palette of a QGIS theme, light or dark (base, window and text)."""
    widget = QWidget()
    palette = widget.palette()
    role = QPalette.ColorRole
    palette.setColor(role.Window, QColor("#31363b" if dark else "#f0f0f0"))
    palette.setColor(role.Base, QColor("#232629" if dark else "#ffffff"))
    palette.setColor(role.Text, QColor("#eff0f1" if dark else "#1f1f1f"))
    widget.setPalette(palette)
    QVBoxLayout(widget)
    return widget


def test_the_style_stays_inside_geoduck(qgis_app):
    before = QApplication.instance().styleSheet()
    outside = QPushButton("of QGIS")
    pro = root()
    colors = style.apply(pro)
    inside = button("of GeoDuck", "primary")
    pro.layout().addWidget(inside)
    pro.show()
    outside.show()
    QApplication.processEvents()
    assert QApplication.instance().styleSheet() == before  # QGIS does not change (ADR-0011)
    assert pro.objectName() == style.ROOT and not colors.dark
    assert outside.styleSheet() == "" and outside.window() is not pro
    family = style.first_family(FONT_FAMILIES)
    assert QFontInfo(inside.font()).pixelSize() == METRICS.font or family not in style.installed_families()
    pro.close()
    outside.close()


def test_it_follows_the_qgis_theme(qgis_app):
    """#142: the neutrals are the QGIS theme's (only read); the teal is GeoDuck's."""
    dark, light = style.apply(root(dark=True)), style.apply(root(dark=False))
    assert dark.dark and not light.dark
    assert (dark.bg, dark.side, dark.text) == ("#232629", "#31363b", "#eff0f1")
    assert (light.bg, light.side, light.text) == ("#ffffff", "#f0f0f0", "#1f1f1f")
    assert dark.accent == DARK.accent and light.accent_fill == LIGHT.accent_fill  # turquoise
    for colors in (dark, light):  # at most, a little deeper to read on the QGIS background
        red, green, blue = (int(colors.accent[i : i + 2], 16) for i in (1, 3, 5))
        assert green > red and blue > red


def test_the_qgis_palette_is_only_read(qgis_app):
    """ADR-0011: GeoDuck reads the QGIS palette and never changes it."""
    before = QApplication.instance().palette().color(QPalette.ColorRole.Base).name()
    widget = root(dark=True)
    mine = widget.palette().color(QPalette.ColorRole.Base).name()
    style.apply(widget)
    assert widget.palette().color(QPalette.ColorRole.Base).name() == mine
    assert QApplication.instance().palette().color(QPalette.ColorRole.Base).name() == before


def test_buttons_always_have_a_name_and_help(qgis_app):
    colors = LIGHT
    for widget in (button("View SQL", "ghost"), icon_button("refresh", "Reload the databases", colors)):
        assert widget.accessibleName() and widget.toolTip()
    assert icon_button("more", "More actions", colors).text() == ""  # icon only, but never silent


def test_chip_is_removed_with_its_button_or_the_keyboard(qgis_app):
    chip = Chip("UsageKwh", ">", "50", LIGHT, remove_tip="Remove filter")
    removed = []
    chip.removed.connect(lambda: removed.append(1))
    chip.close_button.click()
    chip.show()
    chip.setFocus()
    QTest.keyClick(chip, Qt.Key.Key_Delete)
    assert removed == [1, 1]
    assert chip.accessibleName() == "UsageKwh > 50"
    assert chip.close_button.accessibleName() == "Remove filter"


def test_segmented_has_one_option_at_a_time(qgis_app):
    seg = Segmented(["Data", "Structure"], accessible_name="View")
    changes = []
    seg.changed.connect(changes.append)
    assert seg.current == 0
    seg.buttons[1].click()
    assert seg.current == 1 and changes == [1]
    assert seg.buttons[0].isChecked() is False


def test_search_field_marks_its_focus(qgis_app):
    pro = root()
    style.apply(pro)
    field = SearchField("Find tables…", LIGHT, shortcut="Ctrl K", accessible_name="Find")
    pro.layout().addWidget(field)
    pro.show()
    QApplication.sendEvent(field.edit, QFocusEvent(QEvent.Type.FocusIn))  # no active window (offscreen)
    assert field.property("focused") is True
    QApplication.sendEvent(field.edit, QFocusEvent(QEvent.Type.FocusOut))
    assert field.property("focused") is False
    assert field.edit.accessibleName() == "Find"
    pro.close()


def test_toast_runs_its_action_and_goes_away(qgis_app):
    pro = root()
    style.apply(pro)
    pro.resize(800, 500)
    pro.show()
    toast = Toast(pro, "Tbl <b>zones</b> created", seconds=0)
    opened = []
    action = toast.add_action("Open", lambda: opened.append(1))
    toast.show_at_corner()
    assert toast.isVisible() and toast.geometry().right() <= pro.width()
    action.click()
    assert opened == [1] and not toast.isVisible()
    pro.close()


def test_every_icon_renders_in_any_color(qgis_app):
    for name in icons.PATHS:
        for color in (LIGHT.text, DARK.text):
            pix = icons.pixmap(name, color, 16)
            assert not pix.isNull()
            image = pix.toImage()
            painted = any(
                image.pixelColor(x, y).alpha() > 0
                for x in range(0, image.width(), 2)
                for y in range(0, image.height(), 2)
            )
            assert painted, name


def test_labels_carry_their_role(qgis_app):
    assert label("NULL", "null").property("pro") == "null"
    assert isinstance(label("x"), QLabel) and label("x").property("pro") is None


def test_icons_for_stylesheets_are_png_files(qgis_app):
    from pathlib import Path

    path = Path(icons.file("chevron-down", LIGHT.muted))
    assert path.is_file() and path.suffix == ".png"
    assert icons.file("chevron-down", LIGHT.muted) == path.as_posix()  # once per name and colour


def test_a_dark_qgis_theme_wins_over_a_light_native_palette(qgis_app, monkeypatch):
    """On Windows, Qt's native style can give widgets the system's light palette while QGIS shows «Night
    Mapping» with a stylesheet: GeoDuck reads the active theme's own palette and turns dark too."""
    from qgis.core import QgsApplication

    from geoduck.ui import theme

    folder = QgsApplication.uiThemes().get("Night Mapping")
    if not folder:
        pytest.skip("this QGIS has no «Night Mapping» theme")
    monkeypatch.setattr(QgsApplication, "themeName", staticmethod(lambda: "Night Mapping"))
    colors = style.apply(root(dark=False))
    assert colors.dark and theme.is_dark(root(dark=False))
    assert (colors.bg, colors.side, colors.text) == ("#202020", "#535353", "#dddddd")


def test_the_default_theme_keeps_the_widget_palette(qgis_app, monkeypatch):
    from qgis.core import QgsApplication

    monkeypatch.setattr(QgsApplication, "themeName", staticmethod(lambda: "default"))
    assert not style.apply(root(dark=False)).dark
    assert style.apply(root(dark=True)).dark
