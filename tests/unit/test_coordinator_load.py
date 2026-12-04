# SPDX-License-Identifier: GPL-2.0-or-later
"""Loading into QGIS from the coordinator, without QGIS or DuckDB (G3/E2; ADR-0012)."""

from __future__ import annotations

from concurrent.futures import Future

import pytest

from geoduck.app.coordinator import SessionCoordinator
from geoduck.app.events import (
    LoadFailed,
    LoadFinished,
    LoadPrepared,
    LoadPrepareFailed,
    LoadProgressed,
    LoadStarted,
)
from geoduck.domain.bridge_types import build_load_plan
from geoduck.domain.errors import ErrorCode, GeoDuckError, SessionStateError
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest
from geoduck.domain.session import SessionState as S
from geoduck.domain.sql import RunScope, ScriptRun, SqlStatement, detach_target
from tests.unit.test_coordinator import INFO, FakeEngine, QueueDispatcher


class FakeTask:
    def __init__(self, done):
        self.done = done
        self.cancelled = False

    def cancel(self):
        self.cancelled = True
        self.done(GeoDuckError("Loading cancelled", code=ErrorCode.CANCELLED))


class FakeLoader:
    def __init__(self, fail_start=False):
        self.tasks = []
        self.fail_start = fail_start
        self.progress = None

    def availability(self):
        return {LoadMode.MEMORY: None, LoadMode.SNAPSHOT: "without GDAL", LoadMode.CONNECTED: None}

    unsaved: dict  # database → layers with unsaved changes
    sessions: list

    def unsaved_layers(self, database=None):
        layers = getattr(self, "unsaved", {})
        if database is None:
            return [n for names in layers.values() for n in names]
        return list(layers.get(database, []))

    def unsaved_by_database(self):
        return {k.lower(): list(v) for k, v in getattr(self, "unsaved", {}).items() if v}

    def session_changed(self, engine):
        self.__dict__.setdefault("sessions", []).append(engine)

    def unavailable(self):
        return {}

    def in_memory(self):
        return {}

    def database_saved(self, alias, path):
        self.__dict__.setdefault("saved", []).append((alias, path))

    def catalog_changed(self, bases, objects=None):
        self.__dict__.setdefault("catalogs", []).append(bases)

    def start(self, engine, request, *, on_progress, on_done):
        if self.fail_start:
            raise GeoDuckError("no se could")
        self.progress = on_progress
        task = FakeTask(on_done)
        task.request, task.engine = request, engine
        self.tasks.append(task)
        return task


class PreparingEngine(FakeEngine):
    def __init__(self):
        super().__init__()
        self.prepared = Future()

    def prepare_load(self, sql, geometry=None, formats=None, *, database=None):
        return self.prepared


@pytest.fixture
def env():
    engines = []

    def factory():
        engines.append(PreparingEngine())
        return engines[-1]

    loader = FakeLoader()
    dispatcher = QueueDispatcher()
    coordinator = SessionCoordinator(factory, dispatcher, loader)
    events = []
    coordinator.subscribe(events.append)
    coordinator.start_memory_session()
    engines[-1].started.set_result(INFO)
    dispatcher.drain()
    assert coordinator.state is S.READY
    return coordinator, dispatcher, engines, events, loader


REQ = LoadRequest(sql="SELECT 1", mode=LoadMode.MEMORY, layer_name="layer")


def test_load_keeps_the_session_busy_until_done(env):
    coordinator, _, engines, events, loader = env
    load_id = coordinator.load(REQ)
    assert coordinator.state is S.BUSY
    assert loader.tasks[0].engine is engines[-1]
    loader.progress(1000)
    loader.tasks[0].done(LoadReport("L1", "layer", LoadMode.MEMORY, 1000))
    assert coordinator.state is S.READY
    assert [type(e) for e in events if type(e).__name__.startswith("Load")] == [
        LoadStarted,
        LoadProgressed,
        LoadFinished,
    ]
    assert next(e for e in events if isinstance(e, LoadFinished)).load_id == load_id


def test_cancel_current_operation_cancels_the_load(env):
    coordinator, _, _, events, loader = env
    coordinator.load(REQ)
    assert coordinator.cancel_current_operation()
    assert loader.tasks[0].cancelled
    failed = next(e for e in events if isinstance(e, LoadFailed))
    assert failed.cancelled
    assert coordinator.state is S.READY


def test_unavailable_mode_is_rejected_with_its_reason(env):
    coordinator, *_ = env
    with pytest.raises(SessionStateError, match="without GDAL"):
        coordinator.load(LoadRequest(sql="SELECT 1", mode=LoadMode.SNAPSHOT, layer_name="x"))
    assert coordinator.state is S.READY


def test_start_error_returns_to_ready_and_reports(env):
    coordinator, _, _, events, loader = env
    loader.fail_start = True
    with pytest.raises(GeoDuckError):
        coordinator.load(REQ)
    assert coordinator.state is S.READY
    assert any(isinstance(e, LoadFailed) and not e.cancelled for e in events)


def test_load_requires_a_ready_session(env):
    coordinator, *_ = env
    coordinator.load(REQ)
    with pytest.raises(SessionStateError):
        coordinator.load(REQ)


def test_without_loader_every_mode_is_unavailable():
    coordinator = SessionCoordinator(FakeEngine, QueueDispatcher())
    assert all(reason for reason in coordinator.load_modes().values())


def test_prepare_publishes_the_plan_or_the_error(env):
    coordinator, dispatcher, engines, events, _ = env
    token = coordinator.prepare_load("SELECT 1 AS a")
    plan = build_load_plan("SELECT 1 AS a", [("a", "INTEGER")])
    engines[-1].prepared.set_result(plan)
    dispatcher.drain()
    assert LoadPrepared(token, plan) in events
    engines[-1].prepared = Future()
    token2 = coordinator.prepare_load("SELECT x")
    engines[-1].prepared.set_exception(GeoDuckError("Binder Error", code=ErrorCode.ENGINE_ERROR))
    dispatcher.drain()
    assert any(isinstance(e, LoadPrepareFailed) and e.token == token2 for e in events)
    assert coordinator.state is S.READY


# -- Connected layers with unsaved changes (qgis-bridge-spec §5.5, G3/E7) ---------------------------


def test_loader_follows_the_session(env):
    coordinator, _, engines, _, loader = env
    assert loader.sessions == [engines[-1]]
    coordinator.close_session()
    assert loader.sessions[-1] is None


def test_unsaved_connected_edits_block_detach_close_and_sql_detach(env):
    coordinator, _, _, _, loader = env
    loader.unsaved = {"data": ["plots"]}
    with pytest.raises(SessionStateError, match="«plots»"):
        coordinator.detach_database("data")
    with pytest.raises(SessionStateError, match="close the session"):
        coordinator.request_close()
    assert coordinator.state is S.READY
    coordinator.detach_database("other")  # another database: allowed
    assert coordinator.state is S.DETACHING


def _statement(kind, text):
    return SqlStatement(0, kind, text, 0, len(text))


def test_sql_detach_is_vetoed_only_for_real_detach_statements(env):
    """§5.5: statement type from the parser, not a text search."""
    coordinator, dispatcher, engines, _, loader = env
    coordinator.execute_sql("SELECT 1", RunScope.ALL)
    assert engines[-1].scripts[-1]["guard"] is None  # no unsaved changes: no veto
    engines[-1].scripts[-1]["future"].set_result(ScriptRun(1, RunScope.ALL, ()))
    dispatcher.drain()
    loader.unsaved = {"Data": ["plots"]}
    coordinator.execute_sql("x", RunScope.ALL)
    guard = engines[-1].scripts[-1]["guard"]
    assert "«plots»" in guard(_statement("DETACH", "DETACH data"))
    assert "«plots»" in guard(_statement("DETACH", '/* c */ detach DATABASE IF EXISTS "DATA"'))
    assert guard(_statement("DETACH", "DETACH other")) is None
    assert guard(_statement("SELECT", "SELECT 'DETACH data' -- DETACH data")) is None
    assert guard(_statement("ATTACH", "ATTACH 'x.duckdb' AS detach_data")) is None
    assert "«plots»" in guard(_statement("DETACH", "DETACH"))  # unreadable name: protected


@pytest.mark.parametrize(
    ("kind", "text", "target"),
    [
        ("DETACH", "DETACH d", "d"),
        ("DETACH", 'detach database if exists "My ""Base""";', 'My "Base"'),
        ("DETACH", "-- comment\nDETACH /* x */ DATABASE d2", "d2"),
        ("SELECT", "SELECT 'DETACH d'", None),
        ("DETACH", "DETACH", ""),
    ],
)
def test_detach_target(kind, text, target):
    assert detach_target(_statement(kind, text)) == target
