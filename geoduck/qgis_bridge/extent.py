# SPDX-License-Identifier: GPL-2.0-or-later
"""Geometry extent of a Connected layer (qgis-bridge-spec §5), on the worker.

- With `spatial` loaded (only if the user activated it, ADR-0011): `ST_Extent_Agg`, exact and fast.
- Without it, for a whole table: `stats(geom)` of the column (instant). Careful: those are the column
  statistics, not the query's: with a `WHERE` they give the extent of the **whole** table (verified in
  DuckDB 1.5.0 and 2.0.0). That is why, for filtered data (Layer → Filter…), a pass over the geometry of the
  filtered rows.
"""

from __future__ import annotations

import math
import re
from typing import Any

from qgis.core import QgsGeometry

Box = tuple[float, float, float, float]
_STATS_AXIS = re.compile(r"(?P<axis>[XY]): \[(?P<lo>[^,\]]+), (?P<hi>[^\]]+)\]")


def extent_from_stats(value: Any) -> Box | None:
    """Extent from `stats(geom)`: a dict in DuckDB 2.x, text in 1.5."""
    try:
        if isinstance(value, dict):
            e = value.get("extent") or {}
            box = (float(e["x_min"]), float(e["y_min"]), float(e["x_max"]), float(e["y_max"]))
        else:
            axes = {m["axis"]: (float(m["lo"]), float(m["hi"])) for m in _STATS_AXIS.finditer(str(value))}
            box = (axes["X"][0], axes["Y"][0], axes["X"][1], axes["Y"][1])
    except (KeyError, TypeError, ValueError):
        return None
    finite = all(math.isfinite(v) for v in box)
    return box if finite and box[0] <= box[2] and box[1] <= box[3] else None


def scan_extent(handle: Any, token: Any, sql: str) -> Box | None:
    """Exact extent by going over the geometry (first column of `sql`) once; ignores null and empty ones."""
    xmin = ymin = math.inf
    xmax = ymax = -math.inf
    with handle.arrow_batches(sql, batch_size=65_536) as reader:
        for batch in reader:
            token.raise_if_cancelled()
            for wkb in batch.column(0).to_pylist():
                if wkb is None:
                    continue
                g = QgsGeometry()
                g.fromWkb(wkb)
                if g.isNull() or g.isEmpty():
                    continue
                box = g.boundingBox()
                xmin, ymin = min(xmin, box.xMinimum()), min(ymin, box.yMinimum())
                xmax, ymax = max(xmax, box.xMaximum()), max(ymax, box.yMaximum())
    finite = all(math.isfinite(v) for v in (xmin, ymin, xmax, ymax))
    return (xmin, ymin, xmax, ymax) if finite else None


def spatial_loaded(handle: Any) -> bool:
    out = handle.execute(
        "SELECT loaded FROM duckdb_extensions() WHERE extension_name = 'spatial'", max_rows=1
    )
    return bool(out.rows and out.rows[0][0])


def filtered_extent(handle: Any, token: Any, base: str, column: str) -> Box | None:
    """Exact extent of the geometry column `column` (already quoted) of the rows of `base`."""
    if spatial_loaded(handle):
        box = handle.execute(
            f"SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM "  # nosec B608
            f"(SELECT ST_Extent_Agg({column}) AS e FROM (\n{base}\n) AS __geoduck_e)",
            max_rows=1,
        ).rows[0]
        return tuple(float(v) for v in box) if None not in box else None  # type: ignore[return-value]
    return scan_extent(handle, token, f"SELECT {column} FROM (\n{base}\n) AS __geoduck_e")  # nosec B608
