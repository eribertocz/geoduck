# SPDX-License-Identifier: GPL-2.0-or-later
"""Capability matrix by DuckDB version.

The only place where decisions depend on the DuckDB version. Each capability cites its G0 finding. No
branches are added without a reproducible test (spec/docs/technology.md, GD-COMP-DB-001).
"""

from __future__ import annotations

from dataclasses import dataclass

from geoduck.domain.versions import Version

#: Approved functional minimum (spec/docs/technology.md): 1.5.4 since 2026-11-15 (before, 1.5.0).
#: Below it, a bounding-box filter skips rows when reopening a large file database (#154).
MINIMUM = (1, 5, 4)
#: Recommended in the 1.5 branch (decision D5): last verified 1.5.x; it includes the F-04 fix (1.5.4).
RECOMMENDED = (1, 5, 6)

#: Versions in which `interrupt()` from another thread was verified with the regression suite
#: (F-09, `tests/engine/test_cancellation.py`). Widening this set requires passing those tests
#: on the new version (ADR-0007). Key: (major, minor, patch).
INTERRUPT_VERIFIED: frozenset[tuple[int, int, int]] = frozenset(
    {
        (1, 5, 4),
        (1, 5, 5),
        (1, 5, 6),
        (2, 0, 0),
    }
)


@dataclass(frozen=True)
class EngineCapabilities:
    version: Version
    #: >= 1.5.4
    supported: bool
    #: >= 1.5.6 (D5)
    recommended: bool
    #: `interrupt()` from another thread verified for this exact version (ADR-0007).
    interrupt_verified: bool
    #: The engine itself rejects concurrent use and statements with an open result
    #: (2.0+: `ResourceInUseException`). 1.5.x does NOT (F-01, F-02); GeoDuck always protects.
    engine_guards_open_result: bool
    #: `ATTACH ? AS x` with a parameter (2.0+; F-06). GeoDuck does not use it: it quotes literals.
    attach_accepts_parameters: bool
    #: `con.complete()` exists to finish an open DB-API result without reading it (2.0+).
    has_complete: bool

    @classmethod
    def for_version(cls, text: str) -> EngineCapabilities:
        v = Version.parse(text)
        is_2x = v.at_least(2, 0, 0)
        return cls(
            version=v,
            supported=v.at_least(*MINIMUM),
            recommended=v.at_least(*RECOMMENDED),
            interrupt_verified=(not v.is_prerelease) and v.release() in INTERRUPT_VERIFIED,
            engine_guards_open_result=is_2x,
            attach_accepts_parameters=is_2x,
            has_complete=is_2x,
        )


def is_interrupt_error(exc: BaseException) -> bool:
    """Recognizes an engine interruption.

    In `execute()` it arrives as `duckdb.InterruptException`; inside an Arrow reader it arrives as
    `OSError` with the text «INTERRUPT Error» (F-09). It is compared by class name so as not to depend on
    each version's exception hierarchy.
    """
    if type(exc).__name__ == "InterruptException":
        return True
    return isinstance(exc, OSError) and "INTERRUPT Error" in str(exc)
