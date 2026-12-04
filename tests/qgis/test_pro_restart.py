# SPDX-License-Identifier: GPL-2.0-or-later
"""If the DuckDB engine crashes (G11, mockup `caida`): what is shown, what is kept and «Restart GeoDuck»
with the same databases. Real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import duckdb
import pytest
from qgis.PyQt.QtWidgets import QApplication

from geoduck.app.events import SessionRestored
from geoduck.domain.catalog import AccessMode
from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.ui.pro.places import TABLE, Place
from geoduck.ui.pro.workspace import ProWorkspace, session_text
from tests.qgis import test_pro_workspace as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_spatial_index import settle
from tests.qgis.test_pro_table import loaded
from tests.qgis.test_pro_workspace import _CREATED, Store, run, start

pytestmark = pytest.mark.qgis

coordinator = base.coordinator
delete_widgets_in_the_main_thread = base.delete_widgets_in_the_main_thread


def make_db(path, table):
    con = duckdb.connect(str(path))
    con.execute(f"CREATE TABLE {table} AS SELECT range AS id FROM range(25)")
    con.close()
    return path


def crash(coordinator):
    """A fatal engine error in the middle of an operation, as DuckDB reports it."""

    def boom(_handle, _token):
        raise duckdb.FatalException("FATAL Error: simulated")

    engine = coordinator._engine
    engine.submit(boom)
    assert wait_for(lambda: coordinator.failure is not None)
    QApplication.processEvents()


def workspace(coordinator):
    ws = ProWorkspace(coordinator, lambda: None, Store())
    _CREATED.append(ws)
    ws.resize(1100, 640)
    ws.show()
    return ws


def bases(coordinator):
    return {d.name: d.access for d in coordinator.catalog.databases}


def test_after_a_crash_the_page_explains_and_restart_brings_back_the_same_databases(coordinator, tmp_path):
    census = make_db(tmp_path / "census.duckdb", "blocks")
    padron = make_db(tmp_path / "padron.duckdb", "voters")
    start(coordinator)
    run(coordinator, f"ATTACH '{census}' AS census; ATTACH '{padron}' AS padron (READ_ONLY); USE census")
    ws = workspace(coordinator)
    settle(coordinator)
    assert wait_for(lambda: any(o.name == "blocks" for o in coordinator.catalog.objects))
    ws.open_place(Place(TABLE, "blocks", "census", "main"))
    assert wait_for(lambda: ws.tabs.bar.count() == 1)
    table = ws.tabs.page(0)
    assert wait_for(lambda: loaded(table))
    ws.new_query()
    query = ws.tabs.page(ws.tabs.bar.currentIndex())
    query.set_sql("SELECT 42")

    crash(coordinator)
    assert coordinator.state is SessionState.ERROR_RECOVERABLE
    assert coordinator.lost_databases == ["census", "padron"]
    assert session_text(coordinator) == ("error", tr("Stopped by an error"))
    assert ws.state_title.text() == tr("GeoDuck stopped because of an error")
    assert "«census», «padron»" in ws.state_text.text()
    assert ws.failure_text.isVisibleTo(ws) and "simulated" in ws.failure_text.text()
    assert ws.restart_button.isVisibleTo(ws) and ws.restart_button.isEnabled()
    assert ws.copy_error_button.isVisibleTo(ws) and not ws.start_button.isVisibleTo(ws)
    assert ws.notice.text() == ""  # the centre explains it, not a technical message in the footer
    hint = ws.sidebar.tree.topLevelItem(ws.sidebar.tree.topLevelItemCount() - 1).text(0)
    assert hint == tr("Restarting opens again: {0}").format("census, padron")
    assert ws.tabs.bar.count() == 2 and query.editor.text() == "SELECT 42"  # nothing of the interface is lost

    ws.copy_error_button.click()
    assert "simulated" in QApplication.clipboard().text()

    restored = []
    coordinator.subscribe(lambda e: restored.append(e) if isinstance(e, SessionRestored) else None)
    ws.restart_button.click()
    assert wait_for(lambda: restored)
    settle(coordinator)
    assert restored[0] == SessionRestored(("census", "padron"), ())
    assert wait_for(lambda: coordinator.catalog.default == "census")  # the previous active one
    assert bases(coordinator)["census"] is AccessMode.READ_WRITE
    assert bases(coordinator)["padron"] is AccessMode.READ_ONLY  # the same mode
    assert coordinator.failure is None and coordinator.lost_databases == []
    assert ws.notice.text() == tr("GeoDuck restarted and opened again: {0}.").format("«census», «padron»")
    assert session_text(coordinator)[0] == "ok"
    assert not ws.failure_text.isVisibleTo(ws)
    assert wait_for(lambda: loaded(table))  # the table tab loads again by itself


def test_a_database_that_cannot_open_again_says_which_and_why(coordinator, tmp_path):
    census = make_db(tmp_path / "census.duckdb", "blocks")
    start(coordinator)
    run(coordinator, f"ATTACH '{census}' AS census")
    ws = workspace(coordinator)
    settle(coordinator)
    crash(coordinator)
    census.unlink()
    ws.restart_button.click()
    assert wait_for(lambda: tr("«{0}» was not opened:").format("census") in ws.notice.text())
    settle(coordinator)
    assert ws.notice.property("pro") == "error"
    assert "census" not in bases(coordinator)
    assert coordinator.state is SessionState.READY


def test_a_normal_start_after_a_crash_forgets_what_to_reopen(coordinator, tmp_path):
    census = make_db(tmp_path / "census.duckdb", "blocks")
    start(coordinator)
    run(coordinator, f"ATTACH '{census}' AS census")
    ws = workspace(coordinator)
    settle(coordinator)
    crash(coordinator)
    coordinator.start_memory_session()
    settle(coordinator)
    assert coordinator.failure is None and coordinator.lost_databases == []
    assert "census" not in bases(coordinator)
    assert ws.state_title.text() != tr("GeoDuck stopped because of an error")


class Garbage(Store):
    """Damaged settings: any GeoDuck key returns garbage, whatever its type."""

    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, "{junk")


def test_damaged_settings_never_stop_geoduck(coordinator, iface):
    from qgis.core import QgsSettings

    from geoduck.ui.pro.shell import ProController

    real = QgsSettings()
    keys = ("geoduck/pro/result_height", "geoduck/notebooks/recovery", "geoduck/send/open_after")
    for key in keys:
        real.setValue(key, "{junk")
    try:
        start(coordinator)
        run(coordinator, "CREATE TABLE t AS SELECT 1 AS a")
        iface.mainWindow().resize(1000, 700)
        iface.mainWindow().show()
        iface.mapCanvas().show()
        ws = ProWorkspace(coordinator, lambda: None, Garbage())
        _CREATED.append(ws)
        controller = ProController(iface, ws, Garbage())
        controller.set_visible(True)
        settle(coordinator)
        ws.open_place(Place(TABLE, "t", "memory", "main"))
        ws.new_query()
        controller.minimize_for_map()
        assert controller.mode.value == "window"  # the garbage goes back to the default mode
        assert controller.map_button.isVisible()  # its damaged position goes back to the corner
        controller.set_visible(True)
        assert ws.tabs.bar.count() == 2
        controller.unload()
    finally:
        for key in keys:
            real.remove(key)
