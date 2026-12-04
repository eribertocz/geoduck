# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro measurements (G9 · E7; workspace-pro-spec §13; AT-WSP-012) with the real interface.

    QT_QPA_PLATFORM=offscreen python tools/pro_bench.py [repetitions]

With a real `ProWorkspace`, its real (in-memory) DuckDB session and a `ProController` with a test `iface`:

1. open a 1-million-row table: time until the first page is seen;
2. sort, filter with two chips, search and scroll to the middle: time until the result is seen and the
   interface's longest pause meanwhile (a 5 ms timer measures whether the main thread blocks);
3. Ctrl+K with 1,000 objects: time of each key (filter and paint the list);
4. switch window ↔ panel.

Prints a Markdown table (median and maximum of the repetitions).
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QT_VERSION_STR, QCoreApplication, QElapsedTimer, QTimer

ROWS = 1_000_000
OBJECTS = 1_000


class Stall:
    """The main thread's longest pause: a 5 ms timer records the largest gap between ticks."""

    def __init__(self) -> None:
        self.clock = QElapsedTimer()
        self.timer = QTimer()
        self.timer.setInterval(5)
        self.timer.timeout.connect(self._tick)
        self.worst = 0.0

    def _tick(self) -> None:
        gap = self.clock.restart()
        self.worst = max(self.worst, float(gap))

    def __enter__(self) -> Stall:
        self.worst = 0.0
        self.clock.start()
        self.timer.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.timer.stop()


def until(condition, timeout: float = 30.0) -> float:
    """Processes events until `condition()`; returns the elapsed ms."""
    start = time.perf_counter()
    while not condition():
        QCoreApplication.processEvents()
        if time.perf_counter() - start > timeout:
            raise TimeoutError
        time.sleep(0.0005)
    return (time.perf_counter() - start) * 1000


def main() -> None:  # noqa: PLR0915 - all the measurements, in order
    repeat = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    os.environ.setdefault("GEODUCK_RECOVERY_DIR", tempfile.mkdtemp())
    app = QgsApplication([], True)
    app.initQgis()
    from geoduck.app.coordinator import SessionCoordinator
    from geoduck.domain.browse import GT, LT, Filter
    from geoduck.domain.session import SessionState
    from geoduck.domain.sql import RunScope
    from geoduck.plugin import make_memory_engine
    from geoduck.ui.dispatcher import QtDispatcher
    from geoduck.ui.pro.places import Place
    from geoduck.ui.pro.shell import Mode, ProController
    from geoduck.ui.pro.table_page import TablePage
    from geoduck.ui.pro.workspace import ProWorkspace
    from tests.qgis.conftest import FakeIface
    from tools.pro_shots import Store

    coordinator = SessionCoordinator(make_memory_engine, QtDispatcher())
    coordinator.start_memory_session()
    until(lambda: coordinator.state is SessionState.READY and coordinator.catalog is not None)
    tables = "; ".join(f"CREATE TABLE o_{i:04d} (x INTEGER)" for i in range(OBJECTS))
    coordinator.execute_sql(
        f"CREATE TABLE meters AS SELECT range AS id, 'METER ' || range AS name,"
        f" (range * 7919) % 10000 / 10.0 AS kwh, range % 50 AS zone FROM range({ROWS}); {tables};",
        RunScope.ALL,
    )
    until(lambda: coordinator.state is SessionState.READY, 120)
    coordinator.refresh_catalog()
    until(lambda: len(coordinator.catalog.objects) > OBJECTS)

    ws = ProWorkspace(coordinator, lambda: None, Store())
    ws.resize(1440, 900)
    ws.show()
    QCoreApplication.processEvents()
    results: dict[str, list[tuple[float, float]]] = {}

    def record(name: str, ms: float, stall: float) -> None:
        results.setdefault(name, []).append((ms, stall))

    for _ in range(repeat):
        # 1. open the 1-million-row table
        with Stall() as stall:
            ws.open_place(Place("table", "meters", "memory", "main"))
            page = ws.tabs.page(ws.tabs.bar.currentIndex())
            assert isinstance(page, TablePage)
            ms = until(lambda p=page: p.model.rowCount() > 0)
        record("Open 1 million rows: first page", ms, stall.worst)
        until(lambda p=page: p.total == ROWS)

        def measured(name: str, action, page=page) -> None:
            page.model.set_page((), (), 0)  # empty: shown when the new page arrives
            with Stall() as stall:
                action()
                ms = until(lambda: page.model.rowCount() > 0)
            record(name, ms, stall.worst)

        measured("Sort by a column", lambda p=page: p.data.sort_by(2))
        measured("Filter: first chip", lambda p=page: p.add_filter(Filter("kwh", GT, "100")))
        measured("Filter: second chip", lambda p=page: p.add_filter(Filter("zone", LT, "10")))
        page.search.edit.setText("METER 9")
        measured("Search", page._search_changed)
        until(lambda p=page: p.total is not None)
        with Stall() as stall:  # continuous scrolling (#170): until the rows at that position are seen
            page.data.scroll_to(ROWS // 2)
            ms = until(lambda p=page: p.model.rowCount() > 0 and not p.model.missing())
        record("Scroll to the middle", ms, stall.worst)
        ws.tabs.close_tab(ws.tabs.bar.currentIndex())

        # 3. Ctrl+K with 1,000 objects, key by key
        palette = ws.command_palette
        palette.open()
        for text in ("o", "o_", "o_0", "o_09", "o_099", "o_0999"):
            clock = time.perf_counter()
            palette.edit.setText(text)  # filters at once (without waiting for the worker)
            palette.repaint()
            record("Ctrl+K: one key (1,000 objects)", (time.perf_counter() - clock) * 1000, 0.0)
        palette.close_palette()

    # 4. window ↔ panel, with the real controller
    iface = FakeIface()
    controller = ProController(iface, ws, Store())
    controller.set_visible(True)
    for _ in range(repeat):
        for mode in (Mode.DOCK, Mode.WINDOW):
            clock = time.perf_counter()
            controller.set_mode(mode)
            QCoreApplication.processEvents()
            record("Toggle window ↔ panel", (time.perf_counter() - clock) * 1000, 0.0)

    qt = QT_VERSION_STR
    print(f"| Measure (Qt {qt}, {repeat} repetitions) | Median | Maximum | Max. UI pause |")
    print("|---|---|---|---|")
    for name, values in results.items():
        times = [v[0] for v in values]
        stalls = [v[1] for v in values]
        stall_text = f"{max(stalls):.0f} ms" if any(stalls) else "—"
        print(f"| {name} | {statistics.median(times):.1f} ms | {max(times):.1f} ms | {stall_text} |")
    sys.stdout.flush()
    controller.unload()
    coordinator.shutdown(10)
    os._exit(0)  # like pro_shots: without PyQt5's cleanup on exit


if __name__ == "__main__":
    main()
