# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading a repeatable query to load it into QGIS (qgis-bridge-spec §2, ADR-0012).

Common source of the three modes: describes the query, normalizes it according to §7
(`geoduck.domain.bridge_types`) and reads it with `to_arrow_reader` in batches. It runs inside a worker
operation; the batches go out through `on_batch` on the worker thread (backpressure is the consumer's job,
e.g. `BatchChannel`). It is never used with DDL, DML or `RETURNING`: the caller guarantees that
(sql-editor-spec §5).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from geoduck.domain.bridge_types import LoadPlan, build_load_plan, strip_terminator
from geoduck.domain.operations import ReadSummary

if TYPE_CHECKING:
    from geoduck.engine.worker import CancelToken, ConnectionHandle

#: Initial batch (F-44: the batch size barely changes the total).
DEFAULT_BATCH = 8192
_MAX_COLUMNS = 100_000


@dataclass(frozen=True)
class LoadOutcome:
    plan: LoadPlan
    summary: ReadSummary


def describe_query(handle: ConnectionHandle, sql: str) -> list[tuple[str, str]]:
    """Columns and types of a query without running it (`DESCRIBE` only binds it)."""
    body = strip_terminator(sql)
    out = handle.execute(f"DESCRIBE SELECT * FROM (\n{body}\n) AS __geoduck_q", max_rows=_MAX_COLUMNS)  # nosec B608
    return [(str(r[0]), str(r[1])) for r in out.rows]


def prepare_load(
    handle: ConnectionHandle,
    sql: str,
    geometry: str | None = None,
    *,
    pick_first: bool = False,
    formats: Mapping[str, Any] | None = None,
) -> LoadPlan:
    return build_load_plan(
        sql, describe_query(handle, sql), geometry=geometry, pick_first=pick_first, formats=formats
    )


def load_query(
    handle: ConnectionHandle,
    token: CancelToken,
    sql: str,
    *,
    geometry: str | None,
    formats: Mapping[str, Any] | None = None,
    batch_size: int,
    on_plan: Callable[[LoadPlan], None],
    on_batch: Callable[[Any], None],
) -> LoadOutcome:
    """Describes, normalizes and reads in batches. `on_plan` comes before the first batch, on this thread."""
    plan = prepare_load(handle, sql, geometry, formats=formats)
    token.raise_if_cancelled()
    on_plan(plan)
    summary = handle.read_arrow(plan.sql, batch_size=batch_size, on_batch=on_batch, token=token)
    return LoadOutcome(plan, summary)
