# SPDX-License-Identifier: GPL-2.0-or-later
"""G4/E4: geometry diagnosis and repair (AT-SPA-004; spatial-spec §9; F-98).

Different states (NULL, empty, unreadable, invalid, valid); diagnosing changes nothing; repairing creates a
new copy with the reported changes; cancelling publishes nothing. Without the `spatial` extension.
"""

from __future__ import annotations

import pytest
from qgis.core import QgsProject, QgsWkbTypes
from qgis.PyQt.QtWidgets import QDialog

import geoduck
from geoduck.app.events import LoadFinished
from geoduck.domain.load import LoadMode
from geoduck.domain.validity import GeometryDiagnosis, RepairReport
from geoduck.qgis_bridge.validity import CancelledError, DiagnoseTask, RepairTask
from geoduck.ui.validity_dialog import ValidityDialog
from tests.qgis.conftest import wait_for
from tests.qgis.test_multi_geometry import TIMEOUT, Session

pytestmark = pytest.mark.qgis

#: 1 valid, 2 invalid (bow tie; degenerate ring), 1 empty, 1 NULL.
GEOMS = (
    "CREATE TABLE geoms (id INTEGER PRIMARY KEY, g GEOMETRY, w BLOB); INSERT INTO geoms VALUES "
    "(1, 'POLYGON((0 0, 2 0, 2 2, 0 2, 0 0))', NULL), "
    "(2, 'POLYGON((0 0, 1 1, 1 0, 0 1, 0 0))', NULL), "
    "(3, 'POLYGON((0 0, 1 0, 0 0))', NULL), "
    "(4, 'POLYGON EMPTY', NULL), "
    "(5, NULL, NULL)"
)


@pytest.fixture
def session(qgis_app):
    s = Session()
    s.sql(GEOMS)
    yield s
    s.close()
    QgsProject.instance().removeAllMapLayers()


def load(session, mode=LoadMode.MEMORY, **kw):
    kw.setdefault("crs_override", "")
    ev = session.load(mode, 'SELECT id, g FROM "memory"."main"."geoms"', "geoms", **kw)
    assert isinstance(ev, LoadFinished), getattr(ev, "message", ev)
    return QgsProject.instance().mapLayer(ev.report.layer_id)


def run_task(task):
    """Runs a QgsTask in this thread and returns what it hands to `on_done`."""
    out = []
    task._on_done = out.append
    ok = task.run()
    task.finished(ok)
    return out[0]


def snapshot_of(layer):
    return {f["id"]: f.geometry().asWkt() for f in layer.getFeatures()}


@pytest.mark.parametrize("mode", list(LoadMode))
def test_diagnosis_counts_each_state_and_changes_nothing(session, mode):
    kw = {"source": ("memory", "main", "geoms"), "source_kind": "table"} if mode is LoadMode.CONNECTED else {}
    layer = load(session, mode, **kw)
    before = snapshot_of(layer)
    source_before = session.rows("SELECT hash(g) FROM geoms ORDER BY id")
    diag = run_task(DiagnoseTask(layer, None))
    assert isinstance(diag, GeometryDiagnosis)
    assert (diag.examined, diag.valid, diag.invalid, diag.empty, diag.null, diag.unreadable) == (
        5,
        1,
        2,
        1,
        1,
        0,
    )
    by_id = {f.id(): f["id"] for f in layer.getFeatures()}
    assert sorted(by_id[f] for f in diag.invalid_fids) == [2, 3]
    reasons = dict(diag.reasons)
    assert "Self-intersection" in reasons[diag.invalid_fids[0]] or "intersec" in str(diag.reasons).lower()
    assert snapshot_of(layer) == before  # the layer does not change
    assert session.rows("SELECT hash(g) FROM geoms ORDER BY id") == source_before  # nor the source
    assert "Invalid: 2" in "\n".join(diag.lines())


def test_connected_marked_wkb_counts_unreadable_apart_from_null(session):
    session.sql(
        "UPDATE geoms SET w = CASE id WHEN 1 THEN ST_AsWKB(g) WHEN 2 THEN from_hex('0101') ELSE NULL END"
    )
    ev = session.load(
        LoadMode.CONNECTED,
        'SELECT id, w FROM "memory"."main"."geoms"',
        "w",
        geometry="w",
        formats=(("w", "wkb"),),
        crs_override="",
        source=("memory", "main", "geoms"),
        source_kind="table",
    )
    assert isinstance(ev, LoadFinished), getattr(ev, "message", ev)
    layer = QgsProject.instance().mapLayer(ev.report.layer_id)
    diag = run_task(DiagnoseTask(layer, None))
    assert (diag.valid, diag.unreadable, diag.null) == (1, 1, 3)
    assert [f["id"] for f in layer.getFeatures() if f.id() in diag.unreadable_fids] == [2]


def test_repair_makes_a_new_copy_and_reports_every_change(session):
    layer = load(session)
    before = snapshot_of(layer)
    diag = run_task(DiagnoseTask(layer, None))
    report = run_task(RepairTask(layer, diag.invalid_fids, None))
    assert isinstance(report, RepairReport)
    assert report.repaired == 2 and report.failed_fids == ()
    assert report.changed_type == 2  # bow-tie → MultiPolygon; degenerate ring → LineString (F-98)
    assert report.changed_parts >= 1
    names = set(report.layers)
    assert names == {
        "geoms (repaired) — Polygon",
        "geoms (repaired) — LineString",
        "geoms (repaired) — no geometry",
    }
    copies = {lyr.name(): lyr for lyr in QgsProject.instance().mapLayers().values() if lyr.name() in names}
    assert sum(lyr.featureCount() for lyr in copies.values()) == 5
    polys = copies["geoms (repaired) — Polygon"]
    assert all(f.geometry().isGeosValid() or f.geometry().isEmpty() for f in polys.getFeatures())
    assert QgsWkbTypes.isMultiType(polys.wkbType())
    assert snapshot_of(layer) == before  # the original does not change
    text = report.message()
    assert "2 geometries repaired" in text and "2 changed type" in text and "does not change" in text


def test_cancel_publishes_nothing(session):
    layer = load(session)
    count = len(QgsProject.instance().mapLayers())
    diag = run_task(DiagnoseTask(layer, None))
    task = RepairTask(layer, diag.invalid_fids, None)
    task.cancel()
    result = run_task(task)
    assert isinstance(result, CancelledError)
    assert len(QgsProject.instance().mapLayers()) == count
    cancelled = DiagnoseTask(layer, None)
    cancelled.cancel()
    assert isinstance(run_task(cancelled), CancelledError)


def test_dialog_asks_before_repairing():
    diag = GeometryDiagnosis("id", "layer", 3, 1, 2, 0, 0, 0, (1, 2), (), ((1, "Self-intersection"),))
    calls = []
    answers = [False, True]
    dialog = ValidityDialog(diag, on_repair=lambda: calls.append(1), confirm=lambda *_: answers.pop(0))
    assert dialog.repair_button.isEnabled()
    assert "Invalid: 2" in dialog.summary_label.text() and "Self-intersection" in dialog.summary_label.text()
    dialog.repair_button.click()
    assert calls == []
    dialog.repair_button.click()
    assert calls == [1]
    valid = GeometryDiagnosis("id", "layer", 1, 1)
    assert not ValidityDialog(valid, on_repair=lambda: None).repair_button.isEnabled()


def test_layer_menu_action_diagnoses_and_selects(iface, session):
    plugin = geoduck.classFactory(iface)
    plugin.initGui()
    try:
        assert plugin.validity.action in iface.layer_actions
        shown = []

        class Auto(ValidityDialog):
            def exec(self):
                shown.append(self)
                return QDialog.DialogCode.Rejected

        plugin.validity.dialog_factory = Auto
        layer = load(session)
        plugin.validity.register([layer.id()])
        assert layer.id() in iface.layer_actions[plugin.validity.action]
        iface.active_layer = layer
        plugin.validity.action.trigger()
        assert wait_for(lambda: bool(shown), TIMEOUT)
        assert sorted(f["id"] for f in layer.selectedFeatures()) == [2, 3]
        assert "2 invalid" in plugin.content.notice.text()
    finally:
        plugin.unload()
    assert not iface.layer_actions
