# SPDX-License-Identifier: GPL-2.0-or-later
"""Results of engine operations, independent of DuckDB."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ReadOutcome(str, Enum):
    """Why a batched read ended."""

    EXHAUSTED = "EXHAUSTED"  # the reader was exhausted normally: the only condition of a complete read
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class ReadSummary:
    """Summary of an Arrow read. `completed` is True only if the reader was exhausted (ADR-0006 §5)."""

    rows: int
    batches: int
    outcome: ReadOutcome
    error: str = ""

    @property
    def completed(self) -> bool:
        return self.outcome is ReadOutcome.EXHAUSTED


@dataclass(frozen=True)
class StatementOutcome:
    """Bounded result of a statement: columns and at most `max_rows` rows."""

    columns: tuple[str, ...] = ()
    rows: tuple[tuple[object, ...], ...] = field(default_factory=tuple)
    truncated: bool = False
    #: DuckDB type of each column, as text (e.g. `INTEGER`).
    types: tuple[str, ...] = ()


@dataclass(frozen=True)
class EngineInfo:
    """Engine data once the session has started."""

    duckdb_version: str
    database: str
    interrupt_enabled: bool
    #: Name of the root catalog as DuckDB reports it when connecting (`current_database()`).
    #: It is not assumed to be called `memory` (session-spec §2, DetachDatabase).
    root_catalog: str
    #: #172: the session's own temporary folder (DuckDB uses disk when memory is not enough) and its limit.
    temp_directory: str = ""
    temp_limit: int = 0
    #: #193: `spatial` was loaded at start; otherwise, DuckDB's message (e.g. no internet).
    spatial: bool = False
    spatial_error: str = ""
