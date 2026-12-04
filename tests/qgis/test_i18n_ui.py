# SPDX-License-Identifier: GPL-2.0-or-later
"""Interface language with the real Qt catalog (G6 · E4, GD-I18N-001, AT-I18N-001; AT-WSP-010).

Each case starts QGIS in a separate process: module texts are translated when imported, and the language is
chosen once, when the plugin loads (as in real QGIS)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from qgis.core import QgsSettings
from qgis.PyQt.QtCore import QCoreApplication

from tests.conftest import spanish_catalog

pytestmark = pytest.mark.qgis

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import QLocale
app = QgsApplication([], True); app.initQgis()
s = QgsSettings()
if sys.argv[2] == "system":
    s.remove("locale/overrideFlag"); s.remove("locale/userLocale")
else:
    s.setValue("locale/overrideFlag", True); s.setValue("locale/userLocale", sys.argv[2])
before = (QgsApplication.locale(), QLocale().name())
from tests.qgis.conftest import FakeIface
import geoduck
iface = FakeIface()
plugin = geoduck.classFactory(iface); plugin.initGui()
ws = plugin.content
out = {
    "start": ws.start_button.text(),
    "state": ws.state_title.text(),
    "status": ws.sidebar.status.text(),
    "dock": ws.dock_button.toolTip(),  # only its icon, in the window and in the panel
    "after": [QgsApplication.locale(), QLocale().name()],
    "before": list(before),
}
from geoduck.domain.sql_text import quote_identifier
try:
    quote_identifier("")
except Exception as exc:
    out["error"] = str(exc)
plugin.unload()
print("JSON" + json.dumps(out, ensure_ascii=False))
"""


def run_qgis(locale: str, tmp_path: Path) -> dict:
    # own settings (HOME/XDG): it does not touch those of the other tests, which see QGIS in Spanish
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "HOME": str(tmp_path),
        "XDG_CONFIG_HOME": str(tmp_path),
    }
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(ROOT), locale],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=120,
    )
    line = next((x for x in result.stdout.splitlines() if x.startswith("JSON")), None)
    assert line is not None, result.stdout[-2000:] + result.stderr[-2000:]
    return json.loads(line[4:])


def test_qgis_in_english_shows_geoduck_in_english(tmp_path):
    out = run_qgis("en_US", tmp_path)
    assert (out["start"], out["state"], out["status"]) == (
        "Start GeoDuck",
        "GeoDuck is not started",
        "Stopped",
    )
    assert out["dock"] == "Shows GeoDuck as a QGIS panel, with the same session"
    assert "cannot be empty" in out["error"]  # engine messages too
    assert out["after"] == out["before"]  # QGIS's language does not change


def test_qgis_in_spanish_shows_geoduck_in_spanish(tmp_path):
    out = run_qgis("es_ES", tmp_path)
    assert (out["start"], out["state"], out["status"]) == (
        "Iniciar GeoDuck",
        "GeoDuck no está iniciado",
        "Detenido",
    )
    assert out["dock"] == "Muestra GeoDuck como un panel de QGIS, con la misma sesión"
    assert "no puede estar vacío" in out["error"]
    assert out["after"] == out["before"]


def test_another_language_falls_back_to_english(tmp_path):
    out = run_qgis("de_DE", tmp_path)
    assert out["start"] == "Start GeoDuck" and out["after"] == out["before"]


def test_translating_never_calls_qt_so_the_engine_thread_can_do_it(qgis_app, monkeypatch):
    """F-107: the engine thread translates messages; GeoDuck does not call Qt to translate."""
    from geoduck.domain import i18n
    from geoduck.ui import i18n as ui_i18n

    def forbidden(*_args, **_kwargs):
        raise AssertionError("QCoreApplication.translate must not be used")

    monkeypatch.setattr(QCoreApplication, "translate", forbidden)
    settings = QgsSettings()
    settings.setValue("locale/userLocale", "es_ES")
    assert ui_i18n.install() == "es"
    try:
        results = []
        worker = threading.Thread(target=lambda: results.append(i18n.tr("Operation cancelled")))
        worker.start()
        worker.join(5)
        assert results == [spanish_catalog()["Operation cancelled"]]
        assert i18n.tr("Start GeoDuck") == "Iniciar GeoDuck"
    finally:
        settings.setValue("locale/userLocale", "en_US")
        ui_i18n.uninstall()
