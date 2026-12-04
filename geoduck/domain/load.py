# SPDX-License-Identifier: GPL-2.0-or-later
"""Request and result of a load into QGIS (qgis-bridge-spec §1, ADR-0012)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum

from geoduck.domain.i18n import tr


class LoadMode(str, Enum):
    """The three modes of ADR-0012. The value is stable (the last one chosen is remembered)."""

    MEMORY = "memory"  # «In-memory copy»
    SNAPSHOT = "snapshot"  # «Fast copy» (GeoPackage in /vsimem)
    CONNECTED = "connected"  # «Connected to DuckDB»


@dataclass(frozen=True)
class LoadRequest:
    """What to load. `sql` is a repeatable read query; never DDL, DML or `RETURNING`."""

    sql: str
    mode: LoadMode
    layer_name: str
    geometry: str | None = None
    #: CRS chosen by the user when the data's is unknown (`authid` or WKT); "" = no CRS.
    crs_override: str | None = None
    #: Explorer table or view `(database, schema, name)`; None for an editor result. Connected mode
    #: uses it for the key and editability (qgis-bridge-spec §5.1).
    source: tuple[str, str, str] | None = None
    #: Type of the explorer source: "table" or "view" (to say so in messages).
    source_kind: str | None = None
    #: Database where a cell result was run (G7): the query is repeated there, without changing the
    #: database in use. None: the database in use (or an explorer table, with its qualified name).
    database: str | None = None
    #: Several geometries: one layer per column (spatial-spec §7). Empty or a single one = only `geometry`.
    geometries: tuple[str, ...] = ()
    #: `BLOB`/`VARCHAR` columns marked as geometry: ((name, "wkb" | "wkt"), …) (spatial-spec §2.2).
    formats: tuple[tuple[str, str], ...] = ()
    #: CRS chosen per column when its data's is unknown: ((column, authid or WKT or ""), …).
    crs_overrides: tuple[tuple[str, str], ...] = ()
    #: «Reproject to…» (Memory and Snapshot only): target CRS (authid or WKT); None = no reprojection.
    reproject_to: str | None = None
    #: Copies: several geometry families → one layer per family (True) or an error (False) (spatial-spec §6).
    split_families: bool = True
    #: Connected: «Split by type» → one layer per family with its filter in DuckDB (spatial-spec §6).
    separate_types: bool = False
    #: Family of a split Connected layer («Point», «LineString», «Polygon», «GeometryCollection»).
    family: str | None = None
    #: #172: the expected rows (the total the grid already showed), to know beforehand whether a Copy
    #: fits in memory; None if unknown (then it is measured while copying).
    expected_rows: int | None = None

    @property
    def format_map(self) -> dict[str, str]:
        return dict(self.formats)

    def split(self) -> list[LoadRequest]:
        """One request per layer. With several geometries, `<name> · <column>` each."""
        columns = self.geometries or ((self.geometry,) if self.geometry is not None else ())
        overrides = dict(self.crs_overrides)
        if len(columns) <= 1:
            column = columns[0] if columns else None
            crs = overrides.get(column, self.crs_override) if column is not None else self.crs_override
            return [replace(self, geometry=column, geometries=(), crs_override=crs)]
        return [
            replace(
                self,
                geometry=column,
                geometries=(),
                layer_name=f"{self.layer_name} · {column}",
                crs_override=overrides.get(column, self.crs_override),
            )
            for column in columns
        ]


@dataclass(frozen=True)
class LoadReport:
    """Load finished and published in the project."""

    layer_id: str
    layer_name: str
    mode: LoadMode
    rows: int
    warnings: tuple[str, ...] = field(default=())
    #: Where the layer comes from, e.g. «table db.main.consumidores» or «SQL query».
    origin: str = ""
    #: Layer access: «read and write», «read only (…)» or «copy independent of DuckDB».
    access: str = ""
    #: All layers published together by this load, (id, name); empty = only `layer_id`.
    layers: tuple[tuple[str, str], ...] = ()
    #: `rows` is per layer (one per geometry column) and not the total (one per family).
    rows_each: bool = False


_KINDS = {"table": tr("table"), "view": tr("view")}
COPY_ACCESS = tr("independent copy of the database")


def describe_origin(request: LoadRequest, kind: str | None = None) -> str:
    """Source of a load in messages: «table db.main.t», «view db.main.v» or «SQL query»."""
    if request.source is None:
        return tr("SQL query")
    label = _KINDS.get(kind or request.source_kind or "", "")
    return f"{label} {'.'.join(request.source)}".strip()
