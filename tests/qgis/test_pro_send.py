# SPDX-License-Identifier: GPL-2.0-or-later
"""Dragging between QGIS and GeoDuck in both directions (G9 · E5; workspace-pro-spec §9; AT-WSP-009).

Real QGIS, coordinator, DuckDB worker and layers panel; without `spatial`:

- «QGIS layers → DuckDB» in three steps (F-131): layers, where, and progress layer by layer; each layer on
  its own; «×» and «Cancel all»; in the background, the footer line and the notice with «×» (F-132);
- tables dragged from the sidebar and dropped on the map: a mini menu Copy / Connected and a single CRS for
  all those that have none.
"""

from __future__ import annotations

import contextlib
import gc

import pytest
from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsGeometry,
    QgsLayerTreeModel,
    QgsPointXY,
    QgsProject,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QDropEvent

from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.domain.sql import RunScope
from geoduck.ui.pro.drag import PLACES_MIME, PlacesDropHandler, layer_ids, places_from, places_mime
from geoduck.ui.pro.places import TABLE, Place
from geoduck.ui.pro.sidebar import DATABASE, ROLE, TARGET
from geoduck.ui.pro.workspace import ProWorkspace
from tests.qgis.conftest import wait_for

pytestmark = pytest.mark.qgis

TIMEOUT = 60
#: Target of the sends: the in-memory database keeps the CRS with DuckDB 1.5 and 2.0. (A new file database
#: with DuckDB 1.5 uses the old format, without CRS: there the dialog does open, and that is correct.)
DB = "memory"
_CREATED: list = []


class Store(dict):
    def value(self, key, defaultValue=None):  # noqa: N803
        return self.get(key, defaultValue)

    def setValue(self, key, value):
        self[key] = value


def points_table(name):
    from qgis.core import QgsVectorLayer

    layer = QgsVectorLayer("None?field=id:integer", name, "memory")
    QgsProject.instance().addMapLayer(layer)
    return layer


def points(name, n=5, *, crs="EPSG:4326"):
    from qgis.core import QgsVectorLayer

    layer = QgsVectorLayer(f"Point?crs={crs}&field=id:integer", name, "memory")
    feats = []
    for i in range(n):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([i])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-68 + i, -16)))
        feats.append(feature)
    layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(layer)
    return layer


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setenv("GEODUCK_RECOVERY_DIR", str(tmp_path / "recovery"))
    yield
    while _CREATED:
        widget = _CREATED.pop()
        with contextlib.suppress(RuntimeError):
            if hasattr(widget, "detach_coordinator"):
                widget.detach_coordinator()
            widget.close()
            widget.deleteLater()
    QgsProject.instance().clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture
def coordinator(qgis_app, iface, tmp_path):
    from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
    from geoduck.plugin import GeoDuckPlugin

    plugin = GeoDuckPlugin(iface)  # the plugin's coordinator: sends and loads into QGIS
    plugin.initGui()
    coordinator = plugin.coordinator
    coordinator.start_memory_session()
    assert wait_for(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    request = AttachRequest(str(tmp_path / "db.duckdb"), AccessMode.READ_WRITE, OpenAction.CREATE_NEW, "db")
    coordinator.attach_database(request)
    assert wait_for(lambda: coordinator.state is SessionState.READY and coordinator.catalog.get("db"))
    yield coordinator
    plugin.unload()


def workspace(coordinator, *, crs=None):
    asked: list = []

    def ask_crs(columns, _parent):
        asked.append(columns)
        return crs

    ws = ProWorkspace(coordinator, lambda: None, Store(), ask_crs=ask_crs)
    ws.asked = asked
    _CREATED.append(ws)
    ws.resize(1300, 800)
    ws.show()
    return ws


def layers_mime(layers):
    model = QgsLayerTreeModel(QgsProject.instance().layerTreeRoot())
    root = QgsProject.instance().layerTreeRoot()
    indexes = [model.node2index(root.findLayer(layer.id())) for layer in layers]
    return model, model.mimeData(indexes)


def database_item(ws, name):
    tree = ws.sidebar.tree
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        data = item.data(0, ROLE)
        if data and data[0] == DATABASE and item.text(0) == name:
            return item
    raise AssertionError(name)


def drop(tree, data, pos):
    buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    event = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, data, buttons, keys)
    tree.dropEvent(event)
    return event


def ended(coordinator, ws):
    return (
        not ws.to_duckdb.running
        and QgsApplication.taskManager().countActiveTasks() == 0
        and coordinator.state is SessionState.READY
    )


def to_step_two(ws):
    """The single dialog (#148): the target already read, with what happens to each row."""
    flow = ws.to_duckdb
    window = flow.window
    assert window.stack.currentIndex() == 0
    assert wait_for(lambda: window.send_dialog is not None and window.send_dialog.target_ready, TIMEOUT)
    flow.sync()
    return window.send_dialog


def add_all(ws, coordinator):
    """Step 2 → «Add» → waits for step 3 to finish."""
    ws.to_duckdb.add_button.click()
    assert wait_for(lambda: ended(coordinator, ws), 60)


def tables_in_db(coordinator):
    return {o.name for o in coordinator.catalog.objects_in(DB, "main")}


def has_tables(coordinator, names, *, present=True):
    coordinator.refresh_catalog()
    return wait_for(lambda: (set(names) <= tables_in_db(coordinator)) is present, TIMEOUT)


# -- QGIS → DuckDB ------------------------------------------------------------------------------------


def test_the_layers_panel_format_gives_the_dragged_layer_ids(coordinator):
    a, b = points("a"), points("b")
    _model, data = layers_mime([a, b])
    assert layer_ids(data) == [b.id(), a.id()]  # in panel order: the last one added, on top


def test_dropping_on_a_database_opens_the_three_steps_with_that_database(coordinator):
    """Drag → the single dialog (#148) with those layers and the database where they were dropped → the
    timeline."""
    ws = workspace(coordinator)
    a, b = points("meters", 12), points("zones", 3)
    points("other", 2)  # in the project, but not dragged
    item = database_item(ws, DB)
    assert tuple(item.data(0, TARGET)) == (DB, "main")
    tree = ws.sidebar.tree
    _model, data = layers_mime([a, b])
    dropped = []
    tree.layers_dropped.connect(lambda ids, target: dropped.append((ids, target)))
    drop(tree, data, tree.visualItemRect(item).center())
    assert dropped == [([b.id(), a.id()], (DB, "main"))]
    window = ws.to_duckdb.window
    assert window.isVisible() and window.stack.currentIndex() == 0
    assert set(window.chosen()) == {a.id(), b.id()} and len(window.rows) == 2  # only the dragged ones
    dialog = to_step_two(ws)
    assert dialog.destination_value == (DB, "main")
    assert (window.database.currentData(), window.schema.currentText()) == (DB, "main")
    assert window.title.text() == tr("Send to GeoDuck")
    assert window.source_chip.text.text() == tr("{0} QGIS layers").format(2)
    assert ws.to_duckdb.add_button.text() == tr("Send") + " " + tr("{0} layers").format(2)
    add_all(ws, coordinator)
    assert [s["state"] for s in ws.to_duckdb.states] == ["done", "done"]
    assert has_tables(coordinator, {"meters", "zones"})
    assert window.isVisible() and window.stack.currentIndex() == 1  # the timeline, in the same dialog
    assert window.timeline.title.text() == tr("Done: {0} layers in GeoDuck").format(2)
    assert window.timeline.pill.text().startswith("⚡ ")
    assert all(row.status.text().startswith("✓ ") for row in window.timeline.rows)
    assert not ws.progress.isVisible()


def test_each_layer_is_saved_on_its_own_and_one_can_be_removed(coordinator):
    ws = workspace(coordinator)
    layers = [points(name, 5) for name in ("one", "two", "three")]
    ws.send_layers([x.id() for x in layers], (DB, "main"))
    to_step_two(ws)
    ws.to_duckdb.add_button.click()
    ws.to_duckdb.remove(1)  # «×» on a waiting layer: not copied and the others go on
    assert wait_for(lambda: ended(coordinator, ws), 60)
    states = {s["name"]: s["state"] for s in ws.to_duckdb.states}
    assert list(states.values()).count("cancelled") == 1 and list(states.values()).count("done") == 2
    removed = next(name for name, state in states.items() if state == "cancelled")
    coordinator.refresh_catalog()
    assert wait_for(lambda: set(states) - {removed} <= tables_in_db(coordinator), TIMEOUT)
    assert removed not in tables_in_db(coordinator)
    assert tr("{0} cancelled ({1})").format(1, removed) in ws.to_duckdb.done_text()


def test_cancel_all_before_it_starts_adds_nothing(coordinator):
    ws = workspace(coordinator)
    layers = [points(name, 5) for name in ("a1", "a2")]
    ws.send_layers([x.id() for x in layers], (DB, "main"))
    to_step_two(ws)
    ws.to_duckdb.add_button.click()
    ws.to_duckdb.cancel_all()
    assert wait_for(lambda: ended(coordinator, ws), TIMEOUT)
    assert [s["state"] for s in ws.to_duckdb.states] == ["cancelled", "cancelled"]
    coordinator.refresh_catalog()
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    assert not {"a1", "a2"} & tables_in_db(coordinator)


def test_in_the_background_the_footer_brings_it_back_and_the_end_shows_a_closable_notice(coordinator):
    ws = workspace(coordinator)
    layer = points("background", 20)
    ws.send_layers([layer.id()], (DB, "main"))
    to_step_two(ws)
    ws.to_duckdb.add_button.click()
    ws.to_duckdb.background.click()  # «Continue in the background»
    window = ws.to_duckdb.window
    assert not window.isVisible()
    assert tr("Show progress: QGIS layers → GeoDuck") in [e.title for e in ws.palette_entries()]
    assert ws.progress_button.text().startswith("⟳ ")
    ws.progress_button.click()  # the footer line goes back to step 3
    assert window.isVisible() and window.stack.currentIndex() == 1
    window.hide()
    assert wait_for(lambda: ended(coordinator, ws), 60)
    toast = ws.last_toast
    assert [b.text() for b in toast.actions] == [tr("Open"), tr("Undo")]
    assert not toast.close_button.isHidden()  # F-132: «×» to close it
    toast.actions[0].click()  # «Open»
    assert ws.tabs.page(ws.tabs.bar.currentIndex()).place.name == "background"
    ws.to_duckdb.undo()
    assert wait_for(lambda: tr("Undone: {0}").format("")[:6] in ws.notice.text(), TIMEOUT)
    coordinator.refresh_catalog()
    assert wait_for(lambda: "background" not in tables_in_db(coordinator), TIMEOUT)


def test_a_layer_that_fails_is_marked_and_the_others_go_on(coordinator):
    ws = workspace(coordinator)
    first, second = points("clash", 3), points("still", 3)
    ws.send_layers([first.id(), second.id()], (DB, "main"))
    to_step_two(ws)
    coordinator.execute_sql("CREATE TABLE clash AS SELECT 1 AS x", RunScope.ALL)  # appears later
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    add_all(ws, coordinator)
    states = {s["name"]: s for s in ws.to_duckdb.states}
    assert states["clash"]["state"] == "failed" and states["clash"]["message"]
    assert states["still"]["state"] == "done"
    assert tr("{0} with error ({1})").format(1, "clash") in ws.to_duckdb.done_text()
    # #148: in the timeline, the failed step in red with its error card
    rows = {row.name.text(): row for row in ws.to_duckdb.window.timeline.rows}
    assert rows["clash"].status.text() == tr("Error")
    failed = [v for v in rows["clash"].views if v.node.state == "failed"]
    assert failed and failed[0]._card is not None
    assert rows["still"].status.text().startswith("✓ ")


def test_an_existing_name_proposes_name_2_and_can_replace_or_add_rows(coordinator):
    """#148, item 16: if the name already exists in DuckDB, «Use «zones_2»» (default), «Replace» or «Add
    rows»; the name is changed with a double click or F2."""
    from qgis.PyQt.QtTest import QTest

    from geoduck.domain.importing import ImportMode
    from geoduck.ui.pro.transfer import APPEND, RENAME, REPLACE

    ws = workspace(coordinator)
    layer = points("zones", 3)
    ws.send_layers([layer.id()], (DB, "main"))
    to_step_two(ws)
    add_all(ws, coordinator)
    ws.send_layers([layer.id()], (DB, "main"))
    dialog = to_step_two(ws)
    flow = ws.to_duckdb
    row = flow.window.rows[layer.id()]
    assert row.note.isVisibleTo(row) and row.choice == RENAME
    assert row.pills[RENAME].text() == tr("Use «{0}»").format("zones_2")
    assert dialog.request().items[0].table == "zones_2" and flow.add_button.isEnabled()
    row.pills[REPLACE].click()
    assert dialog.row_state(0).mode is ImportMode.REPLACE
    row.pills[APPEND].click()
    assert dialog.row_state(0).mode is ImportMode.APPEND
    row.start_edit()  # double click or F2
    assert row.editing
    QTest.keyClicks(row.edit, "districts")
    QTest.keyClick(row.edit, Qt.Key.Key_Return)
    assert not row.editing and row.name == "districts" and not row.note.isVisibleTo(row)
    assert dialog.request().items[0].table == "districts"
    row.setFocus()
    QTest.keyClick(row, Qt.Key.Key_F2)
    assert row.editing
    QTest.keyClick(row.edit, Qt.Key.Key_Escape)  # Esc leaves the name as it was
    assert not row.editing and row.name == "districts"
    add_all(ws, coordinator)
    assert has_tables(coordinator, {"zones", "districts"})


def test_add_layers_shows_every_layer_grouped_and_an_empty_project_says_so(coordinator):
    ws = workspace(coordinator)
    ws.add_layers()
    window = ws.to_duckdb.window
    assert window.empty.isVisible() and not ws.to_duckdb.add_button.isEnabled()
    window.hide()
    point = points("wells", 2)
    points_table("clients")
    ws.add_layers([point.id()])
    names = [row.name for row in window.names.rows]
    assert names == ["wells", "clients"]  # points first, tables without geometry afterwards
    assert window.names.rows[0].origin.text().startswith(tr("from: {0}").format("wells"))
    assert window.chosen() == [point.id()]  # those selected in QGIS, already checked
    assert ws.to_duckdb.count_label.text() == tr("1 layer chosen")


def test_while_adding_another_drop_shows_the_progress(coordinator):
    ws = workspace(coordinator)
    layer = points("busy", 5)
    ws.send_layers([layer.id()], (DB, "main"))
    to_step_two(ws)
    ws.to_duckdb.add_button.click()
    ws.send_layers([layer.id()], (DB, "main"))
    assert ws.notice.text() == tr("Finish or cancel these layers to add more.")
    assert ws.to_duckdb.window.stack.currentIndex() == 1
    assert wait_for(lambda: ended(coordinator, ws), 60)


def test_a_database_that_cannot_store_the_crs_says_so_in_step_two(coordinator):
    ws = workspace(coordinator)
    layer = points("meters", 4)
    ws.send_layers([layer.id()], ("db", "main"))
    dialog = to_step_two(ws)
    # with DuckDB 1.5 a new file database does not keep the CRS: «Send without CRS» appears; with 2.0, not
    if dialog.without_crs.isVisibleTo(dialog):
        assert not ws.to_duckdb.add_button.isEnabled()


def test_dropping_on_empty_space_goes_to_the_current_database(coordinator):
    ws = workspace(coordinator)
    layer = points("points", 4)
    tree = ws.sidebar.tree
    tree.setCurrentItem(database_item(ws, DB))
    dropped = []
    tree.layers_dropped.connect(lambda ids, target: dropped.append(target))
    _model, data = layers_mime([layer])
    drop(tree, data, QPoint(tree.viewport().width() // 2, tree.viewport().height() - 4))
    assert dropped == [(DB, "main")]
    assert to_step_two(ws).destination_value == (DB, "main")


def test_a_layer_dropped_on_the_editor_is_copied_never_moved(coordinator):
    """Dropping a layer on the editor does not delete it from QGIS (the editor accepted «move»): the editor
    does not take it; GeoDuck opens «Add» and the action is always «copy»."""
    from qgis.PyQt.QtGui import QDragEnterEvent

    ws = workspace(coordinator)
    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    page.editor.setText("SELECT 1;")
    layer = points("points", 4)
    _model, data = layers_mime([layer])
    viewport = page.editor.viewport()
    pos = QPoint(20, 10)
    # the QGIS layers panel proposes «move» (Shift forces that proposal here, as on Windows)
    buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier
    actions = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
    enter = QDragEnterEvent(pos, actions, data, buttons, keys)
    assert enter.proposedAction() == Qt.DropAction.MoveAction
    QCoreApplication.sendEvent(viewport, enter)
    assert (
        enter.isAccepted() and enter.dropAction() == Qt.DropAction.CopyAction
    )  # GeoDuck accepted it, copying
    event = QDropEvent(QPointF(pos), actions, data, buttons, keys)
    QCoreApplication.sendEvent(viewport, event)
    assert event.isAccepted() and event.dropAction() == Qt.DropAction.CopyAction
    assert page.editor.text() == "SELECT 1;"  # the editor pasted nothing
    assert ws.to_duckdb.window is not None and ws.to_duckdb.window.isVisible()  # «Add», step 2
    assert QgsProject.instance().mapLayer(layer.id()) is not None


def test_tables_dragged_to_the_map_ask_how_and_ask_the_crs_once(coordinator):
    coordinator.execute_sql(
        "CREATE TABLE with_src AS SELECT 1 AS id, 'POINT (1 2)'::GEOMETRY('OGC:CRS84') AS geom;"
        " CREATE TABLE without_a AS SELECT 1 AS id, 'POINT (1 2)'::GEOMETRY AS geom;"
        " CREATE TABLE without_b AS SELECT 2 AS id, 'POINT (3 4)'::GEOMETRY AS geom;",
        RunScope.ALL,
    )
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    ws = workspace(coordinator, crs={"without_a · geom": "EPSG:32719", "without_b · geom": "EPSG:32719"})
    places = [Place(TABLE, name, DB, "main") for name in ("with_src", "without_a", "without_b")]
    data = places_mime(places)
    assert places_from(data) == places
    handler = PlacesDropHandler(lambda: ws)
    assert handler.canHandleMimeData(data)
    handler.show_menu(ws, places, QPoint(200, 200))
    menu = handler.menu
    assert menu.actions()[0].defaultWidget().text() == tr("{} tables · how to load them?").format(3)
    [copy] = [a for a in menu.actions() if a.text() == tr("Copy (mode)")]
    copy.trigger()

    def loaded():
        names = {layer.name() for layer in QgsProject.instance().mapLayers().values()}
        return {"with_src", "without_a", "without_b"} <= names

    assert wait_for(lambda: loaded() and coordinator.state is SessionState.READY, TIMEOUT)
    assert ws.asked == [["without_a · geom", "without_b · geom"]]  # a single window, for both
    by_name = {layer.name(): layer for layer in QgsProject.instance().mapLayers().values()}
    assert by_name["without_a"].crs().authid() == "EPSG:32719"
    assert by_name["with_src"].crs().authid() == "OGC:CRS84"


def test_the_sidebar_drags_tables_but_not_queries(coordinator):
    coordinator.execute_sql("CREATE TABLE db.t AS SELECT 1 AS id", RunScope.ALL)
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    coordinator.refresh_catalog()
    assert wait_for(lambda: any(o.name == "t" for o in coordinator.catalog.objects))
    ws = workspace(coordinator)
    tree = ws.sidebar.tree
    found = tree.findItems("t", Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive)
    data = tree.mimeData(found)
    assert data.hasFormat(PLACES_MIME)
    assert places_from(data) == [Place(TABLE, "t", "db", "main")]


def test_dragging_tables_shows_the_duck_and_the_target_database_is_the_lake(coordinator):
    """Brand: when dragging tables, the duck shows how many it carries; the database where QGIS layers will be
    dropped is painted light blue, with the duck."""
    from qgis.PyQt.QtGui import QColor

    from geoduck.ui.pro.drag import drag_pixmap

    one, three = drag_pixmap(1), drag_pixmap(3)
    assert not one.isNull() and one.width() == three.width()
    image = three.toImage()
    assert image.pixelColor(48, 9).alpha() > 0  # the bubble with the «3»
    assert one.toImage().pixelColor(48, 9).alpha() == 0  # just one: no bubble
    ws = workspace(coordinator)
    tree = ws.sidebar.tree
    base = next(
        tree.topLevelItem(i)
        for i in range(tree.topLevelItemCount())
        if (tree.topLevelItem(i).data(0, ROLE) or ("",))[0] == DATABASE and tree.topLevelItem(i).text(0) == DB
    )
    tree.drop_item = base
    rect = tree.visualItemRect(base)
    shot = tree.viewport().grab().toImage()
    lake = QColor(ws.colors.accent_soft)
    assert shot.pixelColor(rect.left() + 4, rect.center().y()) == lake
    tree.drop_item = None


def test_a_connected_layer_from_memory_goes_to_a_file_database_inside_duckdb(coordinator):
    """#140 (E4b): a Connected layer of the «memory» database sent to a file database is copied inside DuckDB
    (`CREATE TABLE … AS SELECT`), without passing the features through QGIS: the bridge says so."""
    from geoduck.domain.importing import PATH_CONNECTED

    coordinator.execute_sql(
        # no geometry: a new file database with DuckDB 1.5 does not keep the CRS (F-120) and step 2 would
        # ask for it; the path (inside DuckDB) is the same
        "CREATE TABLE wells AS SELECT range AS id, 'well ' || range AS name FROM range(1000);",
        RunScope.ALL,
    )
    assert wait_for(lambda: coordinator.state is SessionState.READY)
    ws = workspace(coordinator)
    handler = PlacesDropHandler(lambda: ws)
    handler.show_menu(ws, [Place(TABLE, "wells", DB, "main")], QPoint(200, 200))
    [connected] = [a for a in handler.menu.actions() if a.text() == tr("Connected")]
    connected.trigger()

    def layer():
        return next((x for x in QgsProject.instance().mapLayers().values() if x.name() == "wells"), None)

    assert wait_for(lambda: layer() is not None and coordinator.state is SessionState.READY, TIMEOUT)
    assert layer().providerType() == "geoduck"
    ws.send_layers([layer().id()], ("db", "main"))
    flow = ws.to_duckdb
    assert flow._candidates[0].path == PATH_CONNECTED
    to_step_two(ws)
    add_all(ws, coordinator)
    assert flow.states[0]["state"] == "done"
    assert flow._route(0)[0]  # inside DuckDB: the read step is ⚡
    read = flow._steps(0)[1]
    assert read.icon == "bolt" and read.detail == tr("Copied inside the database (Connected layer)")
    rows = []
    coordinator.read_rows("SELECT count(*) FROM db.main.wells", 1, rows.append)
    assert wait_for(lambda: rows, TIMEOUT)
    assert rows[0].rows[0][0] in (1000, "1000")


def test_sending_again_does_not_repeat_the_options(coordinator):
    """«Selected only» and «More options» showed up once more on every send: the window is reused."""
    from qgis.PyQt.QtWidgets import QPushButton

    ws = workspace(coordinator)
    counts = []
    for n in range(3):
        ws.send_layers([points(f"other_time_{n}", 3).id()], (DB, "main"))
        to_step_two(ws)
        window = ws.to_duckdb.window
        more = [b for b in window.findChildren(QPushButton) if b.text() == tr("More options")]
        assert len(more) == 1, n
        counts.append(window.options.count())
        window.hide()
    assert counts == [counts[0]] * 3
