# SPDX-License-Identifier: GPL-2.0-or-later
"""G11 · block 6 (compatibility-distribution §4.4): when QGIS closes or GeoDuck is uninstalled, nothing of
GeoDuck stays outside its folder, except what the guide documents («Uninstall»): its options in the QGIS
`geoduck` group (no data or SQL) and the unsaved queries the user left open. Real PyQGIS with DuckDB."""

from __future__ import annotations

import tempfile

import duckdb
import pytest
from qgis.core import QgsSettings

from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope
from geoduck.plugin import GeoDuckPlugin
from geoduck.ui.pro.places import TABLE, Place
from tests.qgis.conftest import wait_for

pytestmark = pytest.mark.qgis

SECRET = "S3CR3T-9021"
#: The only things GeoDuck stores in the QGIS settings (guide, «Uninstall»).
DOCUMENTED = ("copy/", "notebooks/", "pro/", "send/", "sql/", "workspace/")


def geoduck_keys() -> dict[str, str]:
    settings = QgsSettings()
    settings.beginGroup("geoduck")
    try:
        return {key: str(settings.value(key)) for key in settings.allKeys()}
    finally:
        settings.endGroup()


def ready(co):
    return co.state is SessionState.READY and co.catalog is not None


def test_closing_leaves_nothing_outside_the_plugin_folder(iface, tmp_path, monkeypatch, recovery_folder):
    QgsSettings().remove("geoduck")  # like a fresh install
    system_temp = tmp_path / "temporal-of_the-system"
    system_temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(system_temp))
    path = tmp_path / "census.duckdb"
    con = duckdb.connect(str(path))
    con.execute(f"CREATE TABLE blocks AS SELECT '{SECRET}' AS key, range AS id FROM range(50)")
    con.close()

    plugin = GeoDuckPlugin(iface)
    plugin.initGui()
    ws, co = plugin.content, plugin.coordinator
    co.start_memory_session()
    assert wait_for(lambda: ready(co))
    assert co.engine_info.temp_directory.startswith(str(system_temp))
    co.execute_sql(f"ATTACH '{path}' AS census", RunScope.ALL)
    assert wait_for(lambda: ready(co) and any(d.name == "census" for d in co.catalog.databases))
    copied: list = []
    co.copy_text("SELECT * FROM census.blocks", "\t", True, copied.append)  # uses a temporary file
    assert wait_for(lambda: copied) and SECRET in copied[0]
    ws.open_place(Place(TABLE, "blocks", "census", "main"))
    plugin.unload()  # what QGIS does when it closes and when the plugin is uninstalled
    assert wait_for(lambda: co.state is SessionState.DISCONNECTED or co._engine is None)

    assert wait_for(lambda: not any(system_temp.iterdir())), list(system_temp.rglob("*"))
    assert not [p for p in recovery_folder.rglob("*") if p.is_file()]  # no unsaved queries: nothing
    stored = geoduck_keys()
    assert stored, "GeoDuck remembers its preferences"
    assert all(key.startswith(DOCUMENTED) for key in stored), sorted(stored)
    assert all(SECRET not in value for value in stored.values())
