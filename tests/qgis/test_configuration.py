# SPDX-License-Identifier: GPL-2.0-or-later
"""AT-CFG-001 (G11, GD-CFG-001): restarting GeoDuck keeps preferences, favorites, recent databases and
tabs; GeoDuck stores no data or SQL in the QGIS settings, and its temporary folder goes away with the
session. Real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import os

import duckdb
import pytest
from qgis.core import QgsSettings
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QPushButton

from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope
from geoduck.plugin import GeoDuckPlugin
from geoduck.ui.pro.confirm_sql import TRUSTED_KEY
from geoduck.ui.pro.places import TABLE, Place
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_table import loaded

pytestmark = pytest.mark.qgis

SECRET = "S3CR3T-4417"


def geoduck_settings():
    settings = QgsSettings()
    settings.beginGroup("geoduck")
    try:
        return {key: settings.value(key) for key in settings.allKeys()}
    finally:
        settings.endGroup()


def ready(co):
    return co.state is SessionState.READY and co.catalog is not None


def reopen_and_check(iface, place, path):
    again = GeoDuckPlugin(iface)
    again.initGui()
    try:
        ws2 = again.content
        assert again.coordinator.state is SessionState.DISCONNECTED  # no autostart, no saved session
        assert [f.key for f in ws2.places.favorites] == [place.key]
        assert place.key in [p.key for p in ws2.tabs.places()]  # the table tab comes back
        assert again.coordinator.trusted_extensions == {"h3"}
        # the unsaved query comes back, with ● until it is saved
        queries = ws2.query_pages()
        assert [q.editor.text() for q in queries] == [
            "SELECT zone, count(*) FROM census.blocks GROUP BY zone"
        ]
        assert queries[0].modified and ws2.notice.text() == tr("1 unsaved query was recovered.")
        # recent databases: only alias, path and mode; one click starts GeoDuck with that database
        recent = ws2.recent_databases()
        assert [(r.alias, r.path, r.access) for r in recent] == [("census", str(path), "READ_WRITE")]
        assert ws2.recents_box.isVisibleTo(ws2)
        buttons = [w for w in ws2.recents_box.findChildren(QPushButton) if "census" in w.text()]
        assert len(buttons) == 1
        buttons[0].click()
        co2 = again.coordinator
        assert wait_for(lambda: ready(co2) and any(d.name == "census" for d in co2.catalog.databases))
        table = next(
            ws2.tabs.page(i) for i in range(len(ws2.tabs)) if ws2.tabs.page(i).place.key == place.key
        )
        assert wait_for(lambda: loaded(table))  # its tab loads by itself
    finally:
        again.unload()
        QgsSettings().remove(TRUSTED_KEY)


def test_restarting_keeps_preferences_and_never_stores_data(iface, tmp_path, monkeypatch):
    monkeypatch.setenv("GEODUCK_RECOVERY_DIR", str(tmp_path / "recovery"))
    path = tmp_path / "census.duckdb"
    con = duckdb.connect(str(path))
    con.execute(f"CREATE TABLE blocks AS SELECT '{SECRET}' AS key, range AS id FROM range(5)")
    con.close()
    QgsSettings().remove(TRUSTED_KEY)

    plugin = GeoDuckPlugin(iface)
    plugin.initGui()
    ws, co = plugin.content, plugin.coordinator
    co.start_memory_session()
    assert wait_for(lambda: ready(co))
    temp = co.engine_info.temp_directory if co.engine_info is not None else ""
    co.execute_sql(
        f"ATTACH '{path}' AS census; CREATE TABLE memory_tbl AS SELECT '{SECRET}' AS c", RunScope.ALL
    )
    assert wait_for(lambda: co.state is SessionState.READY)
    co.refresh_catalog()
    assert wait_for(lambda: any(o.name == "blocks" for o in co.catalog.objects))
    place = Place(TABLE, "blocks", "census", "main")
    ws.places.toggle_favorite(place)
    ws.open_place(place)
    ws.new_query()
    query = ws.tabs.page(ws.tabs.bar.currentIndex())
    query.editor.setText("SELECT zone, count(*) FROM census.blocks GROUP BY zone")
    query.extension_trusted.emit("h3")
    QTest.qWait(300)
    plugin.unload()
    assert wait_for(lambda: co.state is SessionState.DISCONNECTED or co._engine is None)

    stored = geoduck_settings()
    assert stored.get("sql/trusted_extensions") == "h3"
    assert all(SECRET not in str(value) for value in stored.values())  # no data or SQL in the settings
    assert all("count(*)" not in str(value) for value in stored.values())
    if temp:
        assert wait_for(
            lambda: not os.path.exists(temp)
        )  # DuckDB's temporary folder went away with the session

    reopen_and_check(iface, place, path)


def test_a_favorite_of_a_recent_database_opens_it(iface, tmp_path, monkeypatch):
    monkeypatch.setenv("GEODUCK_RECOVERY_DIR", str(tmp_path / "recovery"))
    path = tmp_path / "padron.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE voters AS SELECT range AS id FROM range(3)")
    con.close()
    plugin = GeoDuckPlugin(iface)
    plugin.initGui()
    ws, co = plugin.content, plugin.coordinator
    try:
        co.start_memory_session()
        assert wait_for(lambda: ready(co))
        co.execute_sql(f"ATTACH '{path}' AS padron (READ_ONLY)", RunScope.ALL)
        assert wait_for(lambda: ready(co) and any(d.name == "padron" for d in co.catalog.databases))
        co.close_session()
        assert wait_for(lambda: co.can_start)
        assert [r.access for r in ws.recent_databases()] == ["READ_ONLY"]
        ws.sidebar._fill_recent_menu()  # «+ › Open recent ▸»
        entries = [a.text() for a in ws.sidebar.recent_menu.actions() if a.text()]
        assert entries[0].startswith("padron\t") and entries[-1] == tr("Clear the list")
        ws.open_place(Place(TABLE, "voters", "padron", "main"))  # double click on the favorite
        assert wait_for(lambda: ready(co) and any(d.name == "padron" for d in co.catalog.databases))
        assert next(d for d in co.catalog.databases if d.name == "padron").access.value == "READ_ONLY"
        assert wait_for(lambda: loaded(ws.tabs.page(ws.tabs.bar.currentIndex())))
        ws.clear_recents()
        assert ws.recent_databases() == []
    finally:
        plugin.unload()
