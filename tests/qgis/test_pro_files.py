# SPDX-License-Identifier: GPL-2.0-or-later
"""Files → DuckDB (qgis-import-spec §10), with real QGIS, coordinator and DuckDB worker. DuckDB reads and
copies everything, never QGIS:

- «Import files…» with the picker → the three steps with «Files → DuckDB»;
- files dropped on a database in the sidebar (the lake) or anywhere;
- dropped on the editor: their read at the cursor, without running it;
- a format that is not in the list, greyed out with «open it in QGIS first»;
- a GDAL file without `spatial`: the note asks for permission and GeoDuck does not load it without that click.
"""

from __future__ import annotations

import duckdb
import pyarrow as pa
import pytest
from pyarrow import feather
from qgis.PyQt.QtCore import QCoreApplication, QMimeData, QPoint, QPointF, Qt, QUrl
from qgis.PyQt.QtGui import QDragEnterEvent, QDropEvent

from geoduck.domain.files import file_filters, unsupported_lines
from geoduck.domain.i18n import tr
from geoduck.ui.pro.add_layers import NEEDS_SPATIAL
from geoduck.ui.pro.drag import accepts, file_paths
from geoduck.ui.pro.widgets import lines_html
from geoduck.ui.pro.workspace import ProWorkspace
from tests.qgis import test_pro_send as send
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_send import (
    _CREATED,
    DB,
    Store,
    add_all,
    database_item,
    drop,
    has_tables,
    to_step_two,
)

pytestmark = pytest.mark.qgis

#: The «QGIS layers → DuckDB» fixtures: the plugin with a ready session and the cleanup.
coordinator = send.coordinator
clean = send.clean

TIMEOUT = 60


def _spatial_available() -> bool:
    try:
        con = duckdb.connect()
        con.execute("LOAD spatial")
        con.close()
    except duckdb.Error:
        return False
    return True


def workspace(coordinator, files=()):
    asked: list = []

    def ask_files(title, filters):
        asked.append((title, filters))
        return list(files)

    ws = ProWorkspace(coordinator, lambda: None, Store(), ask_files=ask_files)
    ws.asked = asked
    _CREATED.append(ws)
    ws.resize(1300, 800)
    ws.show()
    return ws


@pytest.fixture
def data(tmp_path):
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT i AS id, 'n' || i AS name FROM range(9) r(i)")
    con.execute(f"COPY t TO '{tmp_path / 'readings.parquet'}' (FORMAT parquet)")
    con.execute(f"COPY t TO '{tmp_path / 'clients.csv'}' (FORMAT csv, HEADER)")
    con.close()
    feather.write_feather(pa.table({"id": [1, 2, 3]}), str(tmp_path / "measures.arrow"))
    (tmp_path / "old.sqlite").write_bytes(b"SQLite format 3\x00")
    (tmp_path / "layer.gpkg").write_bytes(b"")
    return tmp_path


def urls_mime(paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def wait_scanned(ws):
    return wait_for(lambda: not ws.to_duckdb._scanning and ws.to_duckdb._candidates, TIMEOUT)


def test_import_files_lists_them_and_duckdb_copies_them(coordinator, data):
    paths = [data / "readings.parquet", data / "clients.csv", data / "measures.arrow"]
    ws = workspace(coordinator, [str(p) for p in paths])
    ws.import_files()
    _title, filters = ws.asked[0]
    assert filters == file_filters() and "*.parquet" in filters[0] and "*.sqlite" not in filters[0]
    flow = ws.to_duckdb
    window = flow.window
    assert wait_scanned(ws)
    assert window.title.text() == tr("Import to GeoDuck")
    assert window.source_chip.text.text() == tr("{0} files").format(3)
    assert len(window.chosen()) == 3 and not window.note.isVisible()
    detail = window.rows["file:0"].origin.text()
    assert "Parquet" in detail and tr("{0} rows").format(9) in detail
    dialog = to_step_two(ws)
    assert not dialog.reproject_row.isVisible()  # DuckDB copies it as it is
    add_all(ws, coordinator)
    assert [s["state"] for s in flow.states] == ["done"] * 3
    assert has_tables(coordinator, {"readings", "clients", "measures"})
    assert tr("{0} tables added to GeoDuck from files").format(3) in flow.done_text()


def test_files_dropped_on_a_database_go_there_and_light_up_the_lake(coordinator, data):
    ws = workspace(coordinator)
    item = database_item(ws, DB)
    tree = ws.sidebar.tree
    mime = urls_mime([data / "readings.parquet"])
    assert accepts(mime) and file_paths(mime) == [str(data / "readings.parquet")]
    pos = tree.visualItemRect(item).center()
    enter = QDragEnterEvent(
        pos, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    )
    tree.dragEnterEvent(enter)
    assert enter.isAccepted() and tree.drop_item is item  # the duck into the lake
    dropped = []
    tree.files_dropped.connect(lambda paths, target: dropped.append((paths, target)))
    event = drop(tree, mime, pos)
    assert event.dropAction() == Qt.DropAction.CopyAction
    assert dropped == [([str(data / "readings.parquet")], (DB, "main"))]
    assert wait_scanned(ws) and ws.to_duckdb._destination == (DB, "main")


def test_unsupported_files_get_a_clear_notice_and_the_others_go_on(coordinator, data):
    """A file outside the list does not enter the dialog; the notice
    says which ones, what to do and that the others continue, with «Open in QGIS»."""
    ws = workspace(coordinator)
    other = data / "flat.dwg"
    other.write_bytes(b"x")
    ws.import_files(paths=[str(data / "old.sqlite"), str(other), str(data / "readings.parquet")])
    text = ws.last_toast.text.text()
    lines = unsupported_lines([str(data / "old.sqlite"), str(other)], 1)
    assert lines == [
        tr("«{0}» is not in GeoDuck's list").format("old.sqlite"),
        tr("Read it with SQL in the editor, or open it in QGIS and then add the layer"),
        tr("GeoDuck cannot read: {0}").format("flat.dwg"),
        tr("The other file goes on to «Files → GeoDuck»"),
    ]
    assert text == lines_html(lines)
    assert wait_scanned(ws)
    assert list(ws.to_duckdb.window.rows) == ["file:0"]  # only the compatible one
    assert ws.to_duckdb._candidates[0].name == "readings"


def test_only_unsupported_files_open_no_dialog_and_qgis_can_open_them(coordinator, tmp_path):
    import sqlite3

    from qgis.core import QgsProject

    path = tmp_path / "old.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("INSERT INTO clients VALUES (1, 'a')")
    con.commit()
    con.close()
    ws = workspace(coordinator)
    ws.import_files(paths=[str(path)])
    assert ws.to_duckdb.window is None and ws.last_toast is not None
    before = len(QgsProject.instance().mapLayers())
    ws.open_in_qgis([str(path)])  # «Open in QGIS»
    assert len(QgsProject.instance().mapLayers()) == before + 1


@pytest.mark.skipif(_spatial_available(), reason="here `spatial` can already be loaded without installing")
def test_a_gdal_file_without_spatial_asks_before_installing(coordinator, data):
    ws = workspace(coordinator)
    ws.import_files(paths=[str(data / "layer.gpkg")])
    assert wait_scanned(ws)
    window = ws.to_duckdb.window
    assert ws.to_duckdb._candidates[0].problem == NEEDS_SPATIAL
    assert window.note.isVisible() and "GeoPackage" in window.note_text.text()
    assert window.spatial_button.text() == tr("Install and continue")


def test_without_the_click_geoduck_does_not_load_spatial(coordinator, data):
    ws = workspace(coordinator)
    ws.import_files(paths=[str(data / "layer.gpkg")])
    assert wait_scanned(ws)
    assert ws.to_duckdb.window.note.isVisible()
    rows = []
    coordinator.read_rows(
        "SELECT loaded FROM duckdb_extensions() WHERE extension_name = 'spatial'", 1, rows.append
    )
    assert wait_for(lambda: rows, TIMEOUT)
    assert not rows[0].rows or not rows[0].rows[0][0]


def drop_on_editor(page, mime):
    viewport = page.editor.viewport()
    pos = QPoint(20, 10)
    buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(pos, Qt.DropAction.CopyAction, mime, buttons, keys)
    QCoreApplication.sendEvent(viewport, enter)
    event = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, mime, buttons, keys)
    QCoreApplication.sendEvent(viewport, event)
    return enter, event


def test_files_dropped_on_the_editor_write_from_where_they_are_dropped_without_running(coordinator, data):
    """#146, item 14: dropping files on the editor writes `FROM 'path';` per file on the line where they are
    dropped (not where the cursor was), in the same tab and without running."""
    ws = workspace(coordinator)
    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    page.editor.setText("SELECT 1;\nSELECT 2;")
    page.editor.setCursorPosition(1, 3)  # the cursor on another line: where it is dropped wins
    paths = [data / "readings.parquet", data / "clients.csv"]
    enter, event = drop_on_editor(page, urls_mime(paths))  # over the first line
    assert enter.isAccepted() and event.isAccepted()
    assert page.editor.text() == f"SELECT 1;\n\nFROM '{paths[0]}';\n\nFROM '{paths[1]}';\n\nSELECT 2;"
    assert page.editor.getCursorPosition() == (2, 0)  # in the first written statement
    assert ws.to_duckdb.window is None and not page.results  # nothing ran or opened


def test_layers_dropped_on_the_editor_open_the_dialog(coordinator):
    from tests.qgis.test_pro_send import layers_mime, points

    ws = workspace(coordinator)
    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    page.editor.setText("")
    _model, mime = layers_mime([points("layer", 3)])
    drop_on_editor(page, mime)
    assert page.editor.text() == ""
    assert ws.to_duckdb.window is not None and ws.to_duckdb.window.isVisible()


def test_an_arrow_file_dropped_on_the_editor_goes_to_the_import(coordinator, data):
    ws = workspace(coordinator)
    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    page.editor.setText("")
    drop_on_editor(page, urls_mime([data / "measures.arrow"]))
    assert page.editor.text() == ""
    assert wait_scanned(ws) and ws.to_duckdb.window.isVisible()


@pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")
def test_with_the_click_spatial_loads_and_the_layers_appear(coordinator, tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("CREATE TABLE p AS SELECT i AS id, ST_Point(i, i) AS geom FROM range(3) r(i)")
    path = tmp_path / "wells.gpkg"
    con.execute(f"COPY p TO '{path}' (FORMAT gdal, DRIVER 'GPKG')")
    con.close()
    ws = workspace(coordinator)
    ws.import_files(paths=[str(path)])
    assert wait_scanned(ws)
    window = ws.to_duckdb.window
    assert window.note.isVisible()
    assert wait_for(lambda: window.spatial_button.text() == tr("Retry"), TIMEOUT)
    window.spatial_button.click()  # «Retry»
    assert wait_for(lambda: not window.note.isVisible() and "file:0" in window.rows, TIMEOUT)
    assert wait_for(lambda: ws.to_duckdb._candidates[0].problem is None, TIMEOUT)
    assert window.rows["file:0"].name == "wells"
    to_step_two(ws)
    add_all(ws, coordinator)
    assert has_tables(coordinator, {"wells"})


def test_write_query_reads_a_file_outside_the_list_with_sql(coordinator, data):
    """«Write query»: DuckDB's GDAL reads it; a tab with its `FROM ST_Read(…)`, without running (the same as
    dropping it on the editor, never a CREATE TABLE)."""
    ws = workspace(coordinator)
    path = str(data / "old.sqlite")
    ws.write_query([path])
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert wait_for(lambda: "ST_Read" in page.editor.text(), TIMEOUT)
    text = page.editor.text()
    assert "spatial;" in text.splitlines()[0]  # visible: the user decides when running
    assert f"FROM ST_Read('{path}');" in text and "CREATE TABLE" not in text
    assert not page.results


# -- smart «QGIS layers → DuckDB» (qgis-import-spec §5.4; measured 2026-11-07: 8–23× faster) ----


def gpkg_layer(tmp_path, name="wells", n=50):
    from qgis.core import QgsProject, QgsVectorLayer

    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("SET geometry_always_xy = true")
    path = tmp_path / f"{name}.gpkg"
    con.execute(
        f"COPY (SELECT i AS id, ST_SetCRS(ST_Point(i, i), 'EPSG:32719') AS geom FROM range({n}) r(i)) "
        f"TO '{path}' (FORMAT gdal, DRIVER 'GPKG')"
    )
    con.close()
    layer = QgsVectorLayer(str(path), name, "ogr")
    assert layer.isValid()
    QgsProject.instance().addMapLayer(layer)
    return layer


@pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")
def test_a_layer_from_a_file_offers_to_speed_up_and_never_blocks(coordinator, tmp_path):
    from geoduck.domain.importing import PATH_GDAL, PATH_QGIS, path_label

    layer = gpkg_layer(tmp_path)
    ws = workspace(coordinator)
    ws.send_layers([layer.id()], (DB, "main"))
    flow = ws.to_duckdb
    assert flow._candidates[0].path == PATH_GDAL
    window = flow.window
    assert wait_for(window.note.isVisible, TIMEOUT)  # without `spatial` (#193): the notice and «Retry»
    assert window.spatial_button.text() == tr("Retry")
    dialog = to_step_two(ws)  # without the click: QGIS copies it, as always
    assert flow._candidates[0].path_for(False, False, dialog.duckdb_reads) == PATH_QGIS
    window.spatial_button.click()  # in the same dialog (#148)
    assert wait_for(lambda: flow._spatial_loaded and not window.note.isVisible(), TIMEOUT)
    dialog = to_step_two(ws)
    assert dialog.duckdb_reads and path_label(PATH_GDAL) in dialog.summary.text()
    add_all(ws, coordinator)
    assert [s["state"] for s in flow.states] == ["done"]
    assert has_tables(coordinator, {"wells"})
    rows = []
    coordinator.read_rows("SELECT count(*), any_value(typeof(geom)) FROM memory.main.wells", 1, rows.append)
    assert wait_for(lambda: rows, TIMEOUT)
    assert rows[0].rows[0][0] == 50 and "32719" in rows[0].rows[0][1]


def read_one(coordinator, sql):
    rows = []
    coordinator.read_rows(sql, 1, rows.append)
    assert wait_for(lambda: rows, TIMEOUT)
    return rows[0].rows[0]


def add_with_spatial(ws, coordinator, layer):
    ws.send_layers([layer.id()], (DB, "main"))
    window = ws.to_duckdb.window
    assert wait_for(window.note.isVisible, TIMEOUT)
    window.spatial_button.click()
    assert wait_for(lambda: ws.to_duckdb._spatial_loaded, TIMEOUT)
    to_step_two(ws)
    add_all(ws, coordinator)
    return ws.to_duckdb


@pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")
def test_a_filter_that_duckdb_understands_is_read_directly_with_the_same_rows(coordinator, tmp_path):
    """§5.4: the layer's filter goes as WHERE; DuckDB gives the same rows as QGIS: bridge and ✓."""
    layer = gpkg_layer(tmp_path, "filtered")
    layer.setSubsetString('"id" < 10')
    ws = workspace(coordinator)
    flow = add_with_spatial(ws, coordinator, layer)
    assert flow.states[0]["state"] == "done" and not flow.states[0].get("fallback")
    assert flow._route(0)[0] and flow.states[0]["checked"]
    assert tr("same rows as in QGIS") in flow._steps(0)[1].detail
    assert read_one(coordinator, "SELECT count(*) FROM memory.main.filtered")[0] == 10


@pytest.mark.skipif(not _spatial_available(), reason="spatial extension not installed here")
def test_a_filter_that_gives_other_rows_in_duckdb_falls_back_to_qgis(coordinator, tmp_path):
    """SQLite's `typeof` says «integer»; DuckDB's, «BIGINT»: other rows → DuckDB writes nothing and the layer
    is copied by QGIS, with no error for the user, with the reason in its trace."""
    layer = gpkg_layer(tmp_path, "odd")
    layer.setSubsetString("typeof(\"id\") = 'integer'")
    assert layer.featureCount() == 50
    ws = workspace(coordinator)
    flow = add_with_spatial(ws, coordinator, layer)
    assert flow.states[0]["state"] == "done" and flow.states[0]["fallback"]
    assert not flow._route(0)[0]
    assert tr("GeoDuck does not understand its filter, so QGIS applies it") in flow._steps(0)[1].detail
    assert read_one(coordinator, "SELECT count(*) FROM memory.main.odd")[0] == 50


def test_a_filtered_geoparquet_layer_is_copied_by_duckdb_without_spatial(coordinator, tmp_path):
    """#140: DuckDB copies a filtered GeoParquet layer (`read_parquet`), without asking for `spatial` and with
    the row check: bridge, ✓ and «same rows as in QGIS»."""
    from qgis.core import QgsProject, QgsVectorLayer

    from geoduck.domain.importing import PATH_GDAL
    from tests.qgis.test_import_layers import make_parquet

    make_parquet(tmp_path / "rios.parquet")
    layer = QgsVectorLayer(str(tmp_path / "rios.parquet"), "rios", "ogr")
    layer.setSubsetString("\"name\" <> 'río 0'")
    QgsProject.instance().addMapLayer(layer)
    ws = workspace(coordinator)
    ws.send_layers([layer.id()], (DB, "main"))
    flow = ws.to_duckdb
    candidate = flow._candidates[0]
    assert candidate.path == PATH_GDAL and not candidate.needs_spatial
    dialog = to_step_two(ws)
    assert candidate.path_for(False, False, dialog.duckdb_reads) == PATH_GDAL  # without `spatial`
    add_all(ws, coordinator)
    assert flow.states[0]["state"] == "done" and not flow.states[0].get("fallback")
    assert flow._route(0)[0] and flow.states[0]["checked"]
    assert read_one(coordinator, "SELECT count(*) FROM memory.main.rios")[0] == 3


def test_closing_the_window_while_reading_the_files_cancels_the_reading(coordinator, data, monkeypatch):
    """#171: if the window closes while DuckDB reads the files, the read (which nobody will see) is cancelled;
    the session stays ready."""
    cancelled = []
    original = coordinator.cancel_operation
    monkeypatch.setattr(coordinator, "cancel_operation", lambda op: cancelled.append(op) or original(op))
    paths = [data / "readings.parquet", data / "clients.csv", data / "measures.arrow"]
    ws = workspace(coordinator, [str(p) for p in paths])
    ws.import_files()
    flow = ws.to_duckdb
    op = flow._scan_op
    assert flow._scanning and op
    flow.window.close()
    assert cancelled == [op]
    assert wait_for(lambda: not flow._scanning, TIMEOUT)
    assert wait_for(lambda: coordinator.state.value == "READY", TIMEOUT)
