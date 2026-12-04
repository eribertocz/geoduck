# SPDX-License-Identifier: GPL-2.0-or-later
"""G11 · block 2: where the time of «QGIS layer → DuckDB» goes (the `LayerReader` path).

Measures the per-feature loop in three ways:
1. on the main thread (the pure cost of reading the features from Python);
2. on another thread, with the main thread in an event loop like QGIS (what a user sees);
3. on another thread, with the main thread like the benchmark (`bench.py`: processEvents + 0.5 ms pause).

If 2 is close to 1, the cost is reading the features; if 3 is much larger than 2, the benchmark's slowness
comes from GIL contention in its own loop and the user does not see it.

Usage (Windows, OSGeo4W): python-qgis.bat tools\\perf\\send_stages.py [--rows 1000000]
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def layer(rows: int) -> Any:
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    result = QgsVectorLayer("Point?crs=EPSG:32719&field=id:long&field=name:string", "points", "memory")
    features = []
    for i in range(rows):
        feature = QgsFeature()
        feature.setAttributes([i, f"p{i}"])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY((i * 7919) % 100000, (i * 104729) % 100000)))
        features.append(feature)
    result.dataProvider().addFeatures(features)
    return result


def read_all(source: Any) -> int:
    """The same per-feature work as `LayerReader._read`: attributes, `_value` and WKB."""
    from qgis.core import QgsFeatureRequest

    from geoduck.qgis_bridge.importer import _value

    rows: list[list[Any]] = []
    wkbs: list[bytes | None] = []
    for feature in source.getFeatures(QgsFeatureRequest()):
        attrs = feature.attributes()
        rows.append([_value(attrs[0]), _value(attrs[1])])
        geometry = feature.geometry()
        wkbs.append(None if geometry.isNull() else bytes(geometry.asWkb()))
    return len(rows)


def in_thread(work: Callable[[], Any], wait: Callable[[threading.Thread], None]) -> None:
    thread = threading.Thread(target=work)
    thread.start()
    wait(thread)
    thread.join()


def wait_like_qgis(thread: threading.Thread) -> None:
    from qgis.PyQt.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(50)  # like `LayerImport`'s progress notice
    poll.timeout.connect(lambda: None if thread.is_alive() else loop.quit())
    poll.start()
    loop.exec()
    poll.stop()


def wait_like_bench(thread: threading.Thread) -> None:
    from qgis.PyQt.QtCore import QCoreApplication, QTimer

    stall = QTimer()
    stall.setInterval(5)  # like bench.py's `Stall`
    stall.timeout.connect(lambda: None)
    stall.start()
    while thread.is_alive():
        QCoreApplication.processEvents()
        time.sleep(0.0005)
    stall.stop()


def measure(rows: int) -> dict[str, float]:
    from qgis.core import QgsVectorLayerFeatureSource

    source = QgsVectorLayerFeatureSource(layer(rows))
    results: dict[str, float] = {}
    stages: list[tuple[str, Callable[[], Any]]] = [
        ("1 main thread (pure cost)", lambda: read_all(source)),
        ("2 another thread, like QGIS", lambda: in_thread(lambda: read_all(source), wait_like_qgis)),
        ("3 another thread, as in bench", lambda: in_thread(lambda: read_all(source), wait_like_bench)),
    ]
    for name, work in stages:
        start = time.perf_counter()
        work()
        results[name] = time.perf_counter() - start
    return results


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--rows", type=int, default=1_000_000)
    args = parser.parse_args(argv)
    from qgis.core import Qgis, QgsApplication

    app = QgsApplication.instance()
    if app is None:
        app = QgsApplication([], False)
        app.initQgis()
    print(f"QGIS {Qgis.version()} · Python {sys.version.split()[0]} · {sys.platform} · {args.rows:,} points")
    for name, seconds in measure(args.rows).items():
        print(f"  {name:32s} {seconds:7.2f} s")


if __name__ == "__main__":
    main(sys.argv[1:])
