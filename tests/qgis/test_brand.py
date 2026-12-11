# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck's visual identity (#142; workspace-pro-spec §10): teal logo, logo in the «GeoDuck» submenus,
«Send to GeoDuck…» and the DuckDB brand only as technical information."""

from __future__ import annotations

from pathlib import Path

import pytest
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtWidgets import QMenu

import geoduck
from geoduck.domain.i18n import tr
from geoduck.plugin import brand_submenu
from geoduck.ui.about_dialog import AboutDialog

pytestmark = pytest.mark.qgis

LOGO = Path(geoduck.__file__).resolve().parent / "resources" / "icon.svg"


def test_the_logo_is_lake_turquoise_with_an_amber_beak():
    svg = LOGO.read_text(encoding="utf-8")
    drawing = svg.split("-->", 1)[1]
    assert 'stop-color="#0E8A87"' in drawing and 'stop-color="#F2A33A"' in drawing
    assert 'fill="#0A5E5C"' in drawing
    assert "#2F5FD0" not in drawing  # nothing of the old blue


def test_qt_draws_the_logo_with_its_gradient(qgis_app):
    image = QIcon(str(LOGO)).pixmap(128, 128).toImage()
    top, bottom = QColor(image.pixel(64, 12)), QColor(image.pixel(64, 108))
    assert top.green() > bottom.green()  # the teal goes from light at the top to deep at the bottom
    assert abs(top.red() - 0x12) < 12 and abs(bottom.red() - 0x0B) < 12


def test_only_the_geoduck_submenu_gets_the_logo(qgis_app):
    menu = QMenu()
    ours = menu.addMenu("&GeoDuck")
    other = menu.addMenu("&Another plugin")
    plain = menu.addAction("GeoDuck")  # a loose action with that name is not the submenu
    assert brand_submenu(menu)
    assert not ours.menuAction().icon().isNull()
    assert other.menuAction().icon().isNull() and plain.icon().isNull()  # others untouched (ADR-0011)
    assert not brand_submenu(QMenu())


def test_the_layer_menu_says_send_to_geoduck(iface):
    plugin = geoduck.classFactory(iface)
    plugin.initGui()
    try:
        [action] = [a for a in iface.layer_actions if a.objectName() == "geoduckSendToDuckDB"]
        assert action.text() == tr("Send to GeoDuck…")
        assert "DuckDB" not in action.text() and "DuckDB" not in action.toolTip()
    finally:
        plugin.unload()


def test_about_names_duckdb_only_as_the_engine(qgis_app):
    dialog = AboutDialog(None, None)
    assert dialog.trademark.text() == tr("DuckDB is a trademark of the DuckDB Foundation.")
    dialog.deleteLater()


@pytest.mark.parametrize(("version", "warned"), [("1.0.0rc1", True), ("0.13.0a2", True), ("1.0.0", False)])
def test_only_a_pre_release_carries_the_test_version_note(qgis_app, monkeypatch, version, warned):
    from geoduck.ui import about_dialog

    monkeypatch.setattr(about_dialog, "__version__", version)
    dialog = AboutDialog(None, None)
    assert dialog.note.isVisibleTo(dialog) is warned
    dialog.deleteLater()


def test_about_has_a_discreet_support_link(qgis_app):
    from geoduck.ui.about_dialog import SPONSOR_URL

    dialog = AboutDialog(None, None)
    text = dialog.links.text()
    assert SPONSOR_URL == "https://github.com/sponsors/eribertocz"
    assert f'href="{SPONSOR_URL}"' in text and "Support GeoDuck" in text
    assert text.index(SPONSOR_URL) > text.index("LICENSE")  # the last of the links
    dialog.deleteLater()
