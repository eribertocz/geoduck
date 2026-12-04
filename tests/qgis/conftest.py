# SPDX-License-Identifier: GPL-2.0-or-later
"""Real PyQGIS in headless mode (QT_QPA_PLATFORM=offscreen)."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qgis_core = pytest.importorskip("qgis.core")

from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402

from geoduck.ui.pro.places import RECENT_DATABASES_KEY  # noqa: E402
from tests.qgis.fake_iface import FakeIface  # noqa: E402 - the tests import it from here

_APP = None


@pytest.fixture(autouse=True)
def recovery_folder(qgis_app, tmp_path, monkeypatch):
    """Each test gets its own folder of notebook recovery copies (ADR-0014): never the profile's, and no
    copy from another test shows up as «QGIS closed unexpectedly». With `qgis_app` first (F-129): a
    `QgsSettings` created before the application leaves QGIS 3.34 without the CRS authority."""
    folder = tmp_path / "recovery"
    monkeypatch.setenv("GEODUCK_RECOVERY_DIR", str(folder))
    settings = qgis_core.QgsSettings()
    settings.remove("geoduck/notebooks/open")  # no saved notebooks from another test at start
    settings.remove("geoduck/notebooks/active")
    settings.remove(RECENT_DATABASES_KEY)  # no recent databases from another test
    return folder


@pytest.fixture(scope="session")
def qgis_app():
    global _APP  # noqa: PLW0603
    if _APP is None:
        _APP = qgis_core.QgsApplication([], True)
        _APP.initQgis()
        # QGIS in English: GeoDuck shows the texts of the code (tests/qgis/test_i18n_ui.py checks Spanish)
        settings = qgis_core.QgsSettings()
        settings.setValue("locale/overrideFlag", True)
        settings.setValue("locale/userLocale", "en_US")
    yield _APP
    # Like QGIS when closing: without exitQgis(), the GDAL pool connections (e.g. GeoPackage in /vsimem
    # from the Snapshot) are destroyed after GDAL shuts down and QGIS 4.2 ends with a segmentation fault.
    qgis_core.QgsProject.instance().removeAllMapLayers()
    settings = qgis_core.QgsSettings()
    settings.remove("locale/overrideFlag")
    settings.remove("locale/userLocale")
    _APP.exitQgis()


def wait_for(predicate, timeout=20.0):
    """Processes main-thread events until `predicate()` is true."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


def reset_workspace_settings():
    """Display preferences as in a clean install: those of G5 and of Workspace Pro (G9), and the open
    notebooks of G7."""
    settings = qgis_core.QgsSettings()
    for group in ("geoduck/workspace", "geoduck/pro", "geoduck/notebooks/open", "geoduck/notebooks/active"):
        settings.remove(group)


@pytest.fixture
def iface(qgis_app):
    reset_workspace_settings()
    yield FakeIface()
    reset_workspace_settings()


@pytest.fixture(autouse=True)
def accept_sql_warnings(monkeypatch):
    """The warnings before running editor SQL (security.md §2 and §3) are accepted automatically in tests: a
    modal dialog would stop them. The warning tests change it on their own tab."""
    from geoduck.ui.pro.query_page import QueryPage

    monkeypatch.setattr(QueryPage, "_ask_confirmation", lambda _self, _dialog: True)
