# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck stress test (G10 · E5; performance-spec §6; AT-PERF-005), with the real plugin.

    QT_QPA_PLATFORM=offscreen python tools/perf/stress.py [--minutes 60] [--rows 200000] [--out folder]

Repeats rounds of mixed operations until the time is up, with `GeoDuckPlugin`, its coordinator and its real
DuckDB worker (headless). Each round:

1. starts a session, creates T2 (tabular) and T3 (points with CRS) and opens a new file database (`ATTACH`);
2. queries and checks the counts;
3. loads T3 into QGIS as Copy and as Connected (all rows) and cancels a big load;
4. sends the Copy to the file database (same rows) and undoes it (the table is gone);
5. exports to Parquet (same rows when read back) and cancels another export (no half-written files);
6. broken data (T7): a Parquet cut in half, a CSV with an invalid value in row N and a broken GeoJSON.
   Each gives a clear error, leaves no tables and the session stays ready;
7. closes the file database (`DETACH`): another process opens it for writing;
8. removes the layers and closes the session.

Criteria: 0 crashes, 0 lost rows, 0 half-written layers or tables, and the process RAM at the end of the last
round at most 10 % above that of minute 10 (before that QGIS and DuckDB warm up: caches and memory they keep
for reuse). A test shorter than 10 minutes compares with the first round. Writes
`stress-<qgis>-<duckdb>.json` and a Markdown summary.
"""

from __future__ import annotations

import argparse
import faulthandler
import gc
import json
import os
import platform
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from procmem import rss_mb
from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.PyQt.QtCore import QT_VERSION_STR, QCoreApplication, QEvent

#: Maximum RAM growth between minute 10 and the last round (performance-spec §6).
RAM_GROWTH = 0.10
#: Warm-up minutes before the round the RAM is compared with.
WARMUP_MINUTES = 10


def until(condition: Any, timeout: float = 600.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            faulthandler.dump_traceback(all_threads=True)  # where each thread was, for the report
            raise TimeoutError("the operation did not finish in time")
        QCoreApplication.processEvents()
        time.sleep(0.002)


def warm_lap(laps: list[dict[str, Any]]) -> int:
    """The first round that starts after the warm-up; 0 if the test is shorter."""
    elapsed = 0.0
    for i, lap in enumerate(laps):
        if elapsed >= WARMUP_MINUTES * 60:
            return i
        elapsed += lap["seconds"]
    return 0


def main() -> None:  # noqa: PLR0915 - the whole round, in order
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=60.0)
    parser.add_argument("--rows", type=int, default=200_000)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="geoduck-stress-"))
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
        SendUndoFailed,
        SendUndone,
    )
    from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
    from geoduck.domain.export import ExportFormat, ExportRequest
    from geoduck.domain.importing import ImportMode, SendItem, SendRequest
    from geoduck.domain.load import LoadMode, LoadRequest
    from geoduck.domain.session import SessionState
    from geoduck.domain.sql import RunScope
    from geoduck.plugin import GeoDuckPlugin
    from geoduck.ui.pro.timeline import TimelineWindow
    from tests.qgis.fake_iface import FakeIface

    plugin = GeoDuckPlugin(FakeIface())
    plugin.initGui()
    co = plugin.coordinator
    events: list[Any] = []
    co.subscribe(events.append)
    project = QgsProject.instance()
    rows = args.rows

    def ready() -> bool:
        return co.state is SessionState.READY

    def run(sql: str) -> None:
        co.execute_sql(sql, RunScope.ALL)
        until(ready)

    def value(sql: str) -> Any:
        out: list[Any] = []
        co.read_rows(sql, 10, out.append)
        until(lambda: bool(out))
        if isinstance(out[0], BaseException):
            raise out[0]
        return out[0].rows[0][0] if out[0].rows else None

    def wait_event(*kinds: type, timeout: float = 600.0) -> Any:
        until(lambda: any(isinstance(e, kinds) for e in events), timeout)
        return next(e for e in events if isinstance(e, kinds))

    def check(condition: bool, what: str) -> None:
        if not condition:
            raise AssertionError(what)

    def cancel_soon(start: Any, wait_s: float = 0.2) -> None:
        start()
        begin = time.monotonic()
        while time.monotonic() - begin < wait_s:
            QCoreApplication.processEvents()
        co.cancel_current_operation()
        until(ready, 120)

    def close_windows() -> None:
        from qgis.PyQt.QtWidgets import QApplication

        for window in QApplication.topLevelWidgets():
            if isinstance(window, TimelineWindow) and window.isVisible():
                window.close()
        QCoreApplication.processEvents()

    def broken_files(n: int) -> list[Path]:
        """T7: broken data, with the error position depending on the round."""
        con = duckdb.connect()
        whole = work / f"whole_{n}.parquet"
        con.execute(f"COPY (SELECT range AS id, md5(range::VARCHAR) AS s FROM range(50000)) TO '{whole}'")
        con.close()
        cut = work / f"cut_{n}.parquet"
        data = whole.read_bytes()
        cut.write_bytes(data[: len(data) // 2])  # cut in the middle of a file
        whole.unlink()
        bad_csv = work / f"bad_{n}.csv"
        lines = ["id,kwh"] + [f"{i},{i * 1.5}" for i in range(2000)]
        lines[1 + (n * 37) % 2000] = f"{n},not-a-number"
        bad_csv.write_text("\n".join(lines), encoding="utf-8")
        bad_json = work / f"broken_{n}.geojson"
        bad_json.write_text('{"type": "FeatureCollection", "features": [{"type": "Feature", "geom', "utf-8")
        return [cut, bad_csv, bad_json]

    started = time.monotonic()
    laps: list[dict[str, Any]] = []
    failures: list[str] = []
    baseline_layers = set(project.mapLayers())
    n = 0
    while time.monotonic() - started < args.minutes * 60:
        lap_start = time.monotonic()
        lap: dict[str, Any] = {"round": n}
        try:
            events.clear()
            co.start_memory_session()
            until(lambda: ready() and co.catalog is not None)
            run(
                "CREATE TABLE t2 AS SELECT i AS id, 'customer ' || (i % 1000) AS name,"
                " (i * 7919) % 10000 / 10.0 AS kwh, (i % 50) AS zone"
                f" FROM range({rows}) r(i);"
                " CREATE TABLE t3 AS SELECT i AS id, 'p' || i AS name,"
                " ST_SetCRS(('POINT(' || (i * 7919) % 100000 || ' ' || (i * 104729) % 100000 || ')')"
                "::GEOMETRY,"
                f" 'EPSG:32719') AS geom FROM range({rows}) r(i);"
            )
            database = work / f"base_{n}.duckdb"
            co.attach_database(
                AttachRequest(str(database), AccessMode.READ_WRITE, OpenAction.CREATE_NEW, alias="data")
            )
            until(lambda: ready() and co.catalog is not None and co.catalog.get("data") is not None)

            # 2. queries
            check(value("SELECT count(*) FROM t2") == rows, "t2 count")
            check(value("SELECT count(DISTINCT zone) FROM t2") == 50, "t2 aggregate")

            # 3. loads
            loaded = {}
            for label, mode in (("copy", LoadMode.SNAPSHOT), ("connected", LoadMode.CONNECTED)):
                events.clear()
                co.load(
                    LoadRequest(
                        "SELECT * FROM t3", mode, f"t3_{label}", "geom", source=("memory", "main", "t3")
                    )
                )
                done = wait_event(LoadFinished, LoadFailed)
                check(isinstance(done, LoadFinished), f"load {label}: {getattr(done, 'message', '')}")
                layer = project.mapLayer(done.report.layer_id)
                check(layer is not None and layer.featureCount() == rows, f"rows of layer {label}")
                loaded[label] = layer
            before = set(project.mapLayers())
            cancel_soon(
                lambda: co.load(
                    LoadRequest("SELECT a.* FROM t3 a, range(20)", LoadMode.SNAPSHOT, "big", "geom")
                )
            )
            check(set(project.mapLayers()) == before, "a cancelled load left a layer")

            # 4. send and undo
            events.clear()
            co.send_layers(
                SendRequest(
                    (SendItem(loaded["copy"].id(), "sent", ImportMode.CREATE),), "data", "main", False
                )
            )
            sent = wait_event(SendFinished, SendFailed)
            check(isinstance(sent, SendFinished), f"send: {getattr(sent, 'message', '')}")
            check(value('SELECT count(*) FROM "data"."main"."sent"') == rows, "rows sent")
            events.clear()
            co.undo_send(list(sent.report.tables))
            undone = wait_event(SendUndone, SendUndoFailed)
            check(isinstance(undone, SendUndone), "undo the send")
            check(
                value("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'sent'") == 0,
                "the undone table is still there",
            )

            # 5. export and cancel
            target = work / f"output_{n}.parquet"
            events.clear()
            co.export(ExportRequest("SELECT * FROM t2", str(target), ExportFormat.PARQUET, None))
            exported = wait_event(ExportFinished, ExportFailed)
            check(isinstance(exported, ExportFinished), "export")
            check(
                duckdb.connect().execute(f"SELECT count(*) FROM '{target}'").fetchone()[0] == rows,
                "exported rows",
            )
            target.unlink()
            cancelled = work / f"cancelled_{n}.parquet"
            heavy = ExportRequest(
                "SELECT a.* FROM t2 a, range(30)", str(cancelled), ExportFormat.PARQUET, None
            )
            events.clear()
            cancel_soon(lambda r=heavy: co.export(r))
            ended = wait_event(ExportFinished, ExportFailed)
            if isinstance(ended, ExportFinished):  # finished before cancelling: the file is valid
                lap["export_already_finished"] = True
                cancelled.unlink()
            leftovers = [p.name for p in work.iterdir() if p.name.startswith(("cancelled_", "."))]
            check(not leftovers, f"cancelled export left {leftovers}")

            close_windows()  # like the user: «Close» on the windows left open at the end

            # 6. broken data (T7)
            for path in broken_files(n):
                scanned: list[Any] = []
                co.scan_files([str(path)], scanned.append)
                until(lambda s=scanned: bool(s))
                result = scanned[0]
                if isinstance(result, BaseException) or not result or result[0].problem:
                    path.unlink()
                    continue  # clear error when reading it: nothing to send
                events.clear()
                item = SendItem("file:0", f"broken_{n}", ImportMode.CREATE, file=result[0])
                co.send_layers(SendRequest((item,), "memory", "main", False))
                outcome = wait_event(SendFinished, SendFailed)
                if isinstance(outcome, SendFinished):
                    # a CSV with a text among numbers is readable: DuckDB takes the column as text, and
                    # so no row is lost
                    check(path.suffix == ".csv", f"{path.name}: a broken file was read")
                    check(value(f"SELECT count(*) FROM broken_{n}") == 2000, f"{path.name}: lost rows")
                    run(f"DROP TABLE broken_{n}")
                else:
                    check(bool(outcome.message), f"{path.name}: no clear error")
                check(
                    value(f"SELECT count(*) FROM duckdb_tables() WHERE table_name = 'broken_{n}'") == 0,
                    "broken table half-written",
                )
                path.unlink()
            check(ready(), "the session was not ready after the broken data")

            # 7. close the file database: another process opens it for writing
            co.detach_database("data")
            until(lambda: ready() and co.catalog.get("data") is None)
            other = duckdb.connect(str(database))
            other.execute("CREATE TABLE probe AS SELECT 1")
            other.close()
            database.unlink()

            # 8. remove the layers and close the session
            for layer_id in set(project.mapLayers()) - baseline_layers:
                project.removeMapLayer(layer_id)
            co.close_session().result(120)
            until(lambda: co.state is SessionState.DISCONNECTED, 120)
            check(set(project.mapLayers()) == baseline_layers, "half-loaded layers")
        except Exception as exc:  # a failed round is recorded and the next one starts clean
            failures.append(f"round {n}: {type(exc).__name__}: {exc}")
            traceback.print_exc()
            for layer_id in set(project.mapLayers()) - baseline_layers:
                project.removeMapLayer(layer_id)
            if co.state is not SessionState.DISCONNECTED:
                try:
                    co.close_session().result(120)
                    until(lambda: co.state is SessionState.DISCONNECTED, 120)
                except Exception:
                    failures.append(f"round {n}: the session could not be closed")
                    break
        # Without the QGIS event loop, Qt 5 does not delete what waits for `deleteLater()` (closed windows):
        # done here as QGIS would, to measure the real RAM and not what is only waiting for its turn.
        QCoreApplication.sendPostedEvents(None, getattr(QEvent, "Type", QEvent).DeferredDelete)
        gc.collect()
        lap["seconds"] = round(time.monotonic() - lap_start, 1)
        lap["ram_mb"] = round(rss_mb(), 1)
        laps.append(lap)
        print(f"round {n}: {lap['seconds']} s · RAM {lap['ram_mb']} MB", flush=True)
        n += 1

    base = warm_lap(laps)
    first, warm, last = laps[0]["ram_mb"], laps[base]["ram_mb"], laps[-1]["ram_mb"]
    growth = (last - warm) / warm if warm else 0.0
    report = {
        "environment": {
            "qgis": Qgis.QGIS_VERSION.split("-")[0],
            "qt": QT_VERSION_STR,
            "duckdb": duckdb.__version__,
            "python": platform.python_version(),
            "system": platform.platform(),
            "cpus": os.cpu_count(),
            "rows": rows,
            "minutes": round((time.monotonic() - started) / 60, 1),
        },
        "rounds": len(laps),
        "failures": failures,
        "ram_first_mb": first,
        "ram_base_round": base,
        "ram_base_mb": warm,
        "ram_last_mb": last,
        "ram_growth": round(growth, 4),
        "passed": not failures and growth <= RAM_GROWTH,
        "details": laps,
    }
    env = report["environment"]
    name = f"stress-qgis{env['qgis']}-duckdb{env['duckdb']}"
    out = Path(args.out) if args.out else work
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = [
        f"QGIS {env['qgis']} · Qt {env['qt']} · DuckDB {env['duckdb']} · {env['cpus']} cores ·"
        f" {rows:,} rows · {env['minutes']} min",
        "",
        f"- Rounds: {len(laps)} · failures: {len(failures)}",
        f"- RAM: {first:.0f} MB at start · {warm:.0f} MB at round {base}"
        f" (minute {WARMUP_MINUTES if base else 0}) → {last:.0f} MB at the end"
        f" ({growth:+.1%} since round {base}; maximum {RAM_GROWTH:.0%})",
        f"- Passed: {'yes' if report['passed'] else 'no'}",
    ]
    summary += [f"  - {f}" for f in failures]
    (out / f"{name}.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary), flush=True)
    plugin.unload()
    os._exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
