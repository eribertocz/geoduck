# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck benchmark (G10 · E1; performance-spec §2; AT-PERF-001), with the real plugin.

    QT_QPA_PLATFORM=offscreen python tools/perf/bench.py [--rows 1000000] [--repeat 3] [--out folder]

With `GeoDuckPlugin`, its coordinator and its real DuckDB worker (headless), measures every operation end
to end with generated data (fixed seed; T2 tabular and T3 points from `spec/qa/benchmarks.md`):

- query and first page; count;
- «Load into QGIS» as Copy and as Connected;
- QGIS layer → DuckDB (through QGIS) and Parquet file → DuckDB (through DuckDB);
- «Export ▾» to Parquet and to CSV;
- cancelling a query, an export and a load: time until the session is ready again.

For each: time (median and maximum of the repetitions), the longest pause and the p95 of the interface
thread's pauses (a 5 ms timer) and the process's peak memory. Writes `bench-<qgis>-<duckdb>.json` and a
Markdown table. Only numbers measured here: different machines are not compared (benchmarks §6).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from procmem import peak_mb
from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.PyQt.QtCore import QT_VERSION_STR, QCoreApplication, QElapsedTimer, QTimer


class Stall:
    """Pauses of the interface thread: a 5 ms timer records the gap between ticks."""

    def __init__(self) -> None:
        self.clock = QElapsedTimer()
        self.timer = QTimer()
        self.timer.setInterval(5)
        self.timer.timeout.connect(self._tick)
        self.gaps: list[float] = []

    def _tick(self) -> None:
        self.gaps.append(float(self.clock.restart()))

    def __enter__(self) -> Stall:
        self.gaps = []
        self.clock.start()
        self.timer.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.timer.stop()

    @property
    def worst(self) -> float:
        return max(self.gaps, default=0.0)

    @property
    def p95(self) -> float:
        if not self.gaps:
            return 0.0
        ordered = sorted(self.gaps)
        return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


def until(condition: Any, timeout: float = 600.0) -> float:
    """Processes events until `condition()`; returns the elapsed ms."""
    start = time.perf_counter()
    while not condition():
        QCoreApplication.processEvents()
        if time.perf_counter() - start > timeout:
            raise TimeoutError
        time.sleep(0.0005)
    return (time.perf_counter() - start) * 1000


def main() -> None:  # noqa: PLR0915 - all the measurements, in order
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    rows, repeat = args.rows, args.repeat
    work = Path(tempfile.mkdtemp(prefix="geoduck-bench-"))
    os.environ.setdefault("GEODUCK_RECOVERY_DIR", str(work / "recovery"))
    app = QgsApplication([], True)
    app.initQgis()
    import duckdb

    from geoduck.app.events import (
        ExportFailed,
        ExportFinished,
        LoadFailed,
        LoadFinished,
        SendFailed,
        SendFinished,
    )
    from geoduck.domain.export import ExportFormat, ExportRequest
    from geoduck.domain.importing import ImportMode, SendItem, SendRequest
    from geoduck.domain.load import LoadMode, LoadRequest
    from geoduck.domain.session import SessionState
    from geoduck.domain.sql import RunScope
    from geoduck.plugin import GeoDuckPlugin
    from tests.qgis.fake_iface import FakeIface

    plugin = GeoDuckPlugin(FakeIface())
    plugin.initGui()
    co = plugin.coordinator
    events: list[Any] = []
    co.subscribe(events.append)
    co.start_memory_session()
    until(lambda: co.state is SessionState.READY and co.catalog is not None)

    def ready() -> bool:
        return co.state is SessionState.READY

    def run(sql: str) -> None:
        co.execute_sql(sql, RunScope.ALL)
        until(ready)

    def got(*kinds: type) -> bool:
        return any(isinstance(e, kinds) for e in events)

    # T2 (tabular, 10 columns) and T3 (points with CRS), with deterministic values
    run(
        "CREATE TABLE t2 AS SELECT i AS id, 'customer ' || (i % 1000) AS name,"
        " (i * 7919) % 10000 / 10.0 AS kwh,"
        " DATE '2020-01-01' + (i % 2000)::INT AS date, (i % 50) AS zone, i % 3 = 0 AS active,"
        " (i * 31) % 100000 AS code, CASE WHEN i % 17 = 0 THEN NULL ELSE 'note ' || i END AS note,"
        " (i % 997)::DECIMAL(10,2) AS amount, TIMESTAMP '2024-01-01' + INTERVAL (i % 86400) SECOND AS ts"
        f" FROM range({rows}) r(i);"
        " CREATE TABLE t3 AS SELECT i AS id, 'p' || i AS name,"
        " ST_SetCRS(('POINT(' || (i * 7919) % 100000 || ' ' || (i * 104729) % 100000 || ')')::GEOMETRY,"
        " 'EPSG:32719') AS geom"
        f" FROM range({rows}) r(i);"
    )
    parquet = work / "t2.parquet"
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT i AS id, 'customer ' || (i % 1000) AS name, (i * 7919) % 10000 / 10.0 AS kwh"
        f" FROM range({rows}) r(i)) TO '{parquet}' (FORMAT parquet)"
    )
    con.close()

    results: dict[str, list[dict[str, float]]] = {}

    def measure(name: str, start: Any, done: Any, timeout: float = 900.0) -> None:
        events.clear()
        with Stall() as stall:
            begin = time.perf_counter()
            start()
            until(done, timeout)
            ms = (time.perf_counter() - begin) * 1000
        results.setdefault(name, []).append(
            {"ms": ms, "max_pause_ms": stall.worst, "p95_pause_ms": stall.p95, "peak_ram_mb": peak_mb()}
        )
        until(ready)

    def cancel(name: str, start: Any, wait_ms: int = 300) -> None:
        events.clear()
        start()
        begin = time.perf_counter()
        while (time.perf_counter() - begin) * 1000 < wait_ms:
            QCoreApplication.processEvents()
        with Stall() as stall:
            begin = time.perf_counter()
            cancelled = co.cancel_current_operation()
            until(ready, 120)
            ms = (time.perf_counter() - begin) * 1000
        results.setdefault(name, []).append(
            {
                "ms": ms,
                "max_pause_ms": stall.worst,
                "p95_pause_ms": stall.p95,
                "had_to_cancel": float(cancelled),
            }
        )

    heavy = "SELECT count(*) FROM t2 a JOIN t2 b ON a.zone = b.zone AND a.kwh < b.kwh"
    for n in range(repeat):
        measure(
            "Query: first page (10 columns)",
            lambda: co.execute_sql("SELECT * FROM t2", RunScope.ALL),
            ready,
        )
        measure(
            "Query: aggregate by zone",
            lambda: co.execute_sql("SELECT zone, count(*), avg(kwh) FROM t2 GROUP BY zone", RunScope.ALL),
            ready,
        )
        for label, mode in (("Copy", LoadMode.SNAPSHOT), ("Connected", LoadMode.CONNECTED)):
            request = LoadRequest(
                "SELECT * FROM t3",
                mode,
                f"t3_{label}_{n}",
                "geom",
                source=("memory", "main", "t3"),
                source_kind="table",
            )
            measure(
                f"Load into QGIS · {label} (points)",
                lambda r=request: co.load(r),
                lambda: got(LoadFinished, LoadFailed),
            )
            assert not got(LoadFailed), [e for e in events if isinstance(e, LoadFailed)]
        copia = next(
            layer for layer in QgsProject.instance().mapLayers().values() if layer.name() == f"t3_Copy_{n}"
        )
        send = SendRequest(
            (SendItem(copia.id(), f"from_qgis_{n}", ImportMode.CREATE),), "memory", "main", False
        )
        measure(
            "QGIS layer → DuckDB (through QGIS, points)",
            lambda r=send: co.send_layers(r),
            lambda: got(SendFinished, SendFailed),
        )
        assert not got(SendFailed), [e for e in events if isinstance(e, SendFailed)]
        scanned: list[Any] = []
        co.scan_files([str(parquet)], scanned.append)
        until(lambda s=scanned: bool(s))
        item = SendItem("file:0", f"from_file_{n}", ImportMode.CREATE, file=scanned[0][0])
        measure(
            "Parquet file → DuckDB (through DuckDB)",
            lambda i=item: co.send_layers(SendRequest((i,), "memory", "main", False)),
            lambda: got(SendFinished, SendFailed),
        )
        assert not got(SendFailed), [e for e in events if isinstance(e, SendFailed)]
        for fmt in (ExportFormat.PARQUET, ExportFormat.CSV):
            target = work / f"output_{n}{fmt.suffix}"
            measure(
                f"Export ▾ · {fmt.value}",
                lambda f=fmt, t=target: co.export(ExportRequest("SELECT * FROM t2", str(t), f, None)),
                lambda: got(ExportFinished, ExportFailed),
            )
        cancel("Cancel · heavy query", lambda: co.execute_sql(heavy, RunScope.ALL))
        cancel(
            "Cancel · export",
            lambda n=n: co.export(
                ExportRequest(
                    "SELECT a.* FROM t2 a, range(20)",
                    str(work / f"c_{n}.parquet"),
                    ExportFormat.PARQUET,
                    None,
                )
            ),
        )
        big = LoadRequest("SELECT a.* FROM t3 a, range(10)", LoadMode.SNAPSHOT, f"cancelled_{n}", "geom")
        cancel("Cancel · load into QGIS (Copy)", lambda r=big: co.load(r))
        # #171: also sending a layer and a file to DuckDB, and saving a query result
        layer_send = SendRequest(
            (SendItem(copia.id(), f"cancelled_qgis_{n}", ImportMode.CREATE),), "memory", "main", False
        )
        cancel("Cancel · QGIS layer → DuckDB", lambda r=layer_send: co.send_layers(r), wait_ms=150)
        file_send = SendRequest(
            (SendItem("file:0", f"cancelled_file_{n}", ImportMode.CREATE, file=scanned[0][0]),),
            "memory",
            "main",
            False,
        )
        cancel("Cancel · file → DuckDB", lambda r=file_send: co.send_layers(r), wait_ms=20)
        saved: list[Any] = []  # saving the result does not go through BUSY: measured until it really ends
        co.save_result(f"cancelled_{n}", "SELECT a.* FROM t2 a, range(20)", saved.append)
        begin = time.perf_counter()
        while time.perf_counter() - begin < 0.3:  # that the save is running
            QCoreApplication.processEvents()
        with Stall() as stall:
            begin = time.perf_counter()
            co.cancel_current_operation()
            until(lambda found=saved: bool(found), 120)
            ms = (time.perf_counter() - begin) * 1000
        results.setdefault("Cancel · save a query result", []).append(
            {
                "ms": ms,
                "max_pause_ms": stall.worst,
                "p95_pause_ms": stall.p95,
                "had_to_cancel": float(isinstance(saved[0], BaseException)),
            }
        )
        left: list[Any] = []
        co.read_rows(
            "SELECT table_name FROM duckdb_tables() WHERE table_name LIKE 'cancelad%'", 100, left.append
        )
        until(lambda found=left: bool(found))
        assert not left[0].rows, left[0].rows  # nothing half-done
        leftovers = [p.name for p in work.iterdir() if p.name.startswith("c_") or p.name.startswith(".")]
        assert not leftovers, leftovers
        for layer in list(QgsProject.instance().mapLayers().values()):
            QgsProject.instance().removeMapLayer(layer.id())
        run("; ".join(f"DROP TABLE IF EXISTS {t}_{n}" for t in ("from_qgis", "from_file")) + ";")

    summary = {}
    for name, runs in results.items():
        times = [r["ms"] for r in runs]
        summary[name] = {
            "median_ms": round(statistics.median(times), 1),
            "max_ms": round(max(times), 1),
            "max_pause_ms": round(max(r["max_pause_ms"] for r in runs), 1),
            "p95_pause_ms": round(max(r["p95_pause_ms"] for r in runs), 1),
        }
        if "had_to_cancel" in runs[0]:  # False = already finished: measurement invalid
            summary[name]["still_running"] = all(r["had_to_cancel"] for r in runs)
    report = {
        "environment": {
            "qgis": Qgis.QGIS_VERSION.split("-")[0],
            "qt": QT_VERSION_STR,
            "duckdb": duckdb.__version__,
            "python": platform.python_version(),
            "system": platform.platform(),
            "cpus": os.cpu_count(),
            "rows": rows,
            "repetitions": repeat,
            "peak_ram_mb": round(peak_mb(), 1),
        },
        "measurements": summary,
    }
    out = Path(args.out) if args.out else work
    out.mkdir(parents=True, exist_ok=True)
    env = report["environment"]
    name = f"bench-qgis{env['qgis']}-duckdb{env['duckdb']}"
    (out / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [
        f"QGIS {env['qgis']} · Qt {env['qt']} · DuckDB {env['duckdb']} · {env['cpus']} cores ·"
        f" {rows:,} rows ·"
        f" {repeat} repetitions · peak RAM {env['peak_ram_mb']} MB",
        "",
        "| Operation | Median | Maximum | Max. UI pause | p95 pause |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {k} | {v['median_ms']:,.0f} ms | {v['max_ms']:,.0f} ms | {v['max_pause_ms']:.0f} ms |"
        f" {v['p95_pause_ms']:.0f} ms |"
        for k, v in summary.items()
    ]
    (out / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    plugin.unload()
    # On return from `main`, Python would destroy the QGIS objects in the wrong order and Qt 5 crashes (the
    # measurements are already written): exit here, successfully.
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
