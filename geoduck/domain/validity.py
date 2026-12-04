# SPDX-License-Identifier: GPL-2.0-or-later
"""Validity and repair of geometries (spatial-spec §9).

Distinct states, counted separately: `NULL`, empty, unreadable (WKB/WKT of a marked column that could not
be read), invalid (readable but topologically invalid according to GEOS) and valid. Pure module.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from geoduck.domain.i18n import tr

#: GEOS reasons shown (the first ones); the rest are counted.
MAX_REASONS = 10


@dataclass(frozen=True)
class GeometryDiagnosis:
    layer_id: str
    layer_name: str
    examined: int = 0
    valid: int = 0
    invalid: int = 0
    empty: int = 0
    null: int = 0
    unreadable: int = 0
    invalid_fids: tuple[int, ...] = field(default=())
    unreadable_fids: tuple[int, ...] = field(default=())
    #: (FID, GEOS reason) of the first invalid ones.
    reasons: tuple[tuple[int, str], ...] = field(default=())

    @property
    def selected(self) -> tuple[int, ...]:
        """Features selected in the layer: invalid and unreadable ones."""
        return self.invalid_fids + self.unreadable_fids

    def lines(self) -> list[str]:
        out = [
            tr("Examined: {0}").format(self.examined),
            tr("Valid: {0}").format(self.valid),
            tr("Invalid: {0}").format(self.invalid),
            tr("Empty: {0}").format(self.empty),
            tr("No geometry (NULL): {0}").format(self.null),
            tr("Unreadable: {0}").format(self.unreadable),
        ]
        if self.reasons:
            out.append(tr("Reasons (first invalid ones):"))
            out.extend(tr("  · feature {0}: {1}").format(fid, reason) for fid, reason in self.reasons)
        return out


@dataclass(frozen=True)
class RepairReport:
    """Result of «Repair in a copy…». The original layer and the source do not change."""

    source_name: str
    repaired: int = 0
    changed_type: int = 0
    changed_dimension: int = 0
    changed_parts: int = 0
    #: Features that could not be repaired: they are left without geometry in the copy.
    failed_fids: tuple[int, ...] = field(default=())
    layers: tuple[str, ...] = field(default=())
    warnings: tuple[str, ...] = field(default=())

    def message(self) -> str:
        names = ", ".join(f"«{n}»" for n in self.layers)
        parts = [
            tr("Repaired copy {0}: {1} geometries repaired").format(names, self.repaired),
            tr("{0} changed type").format(self.changed_type),
            tr("{0} changed dimension").format(self.changed_dimension),
            tr("{0} changed number of parts").format(self.changed_parts),
        ]
        text = "; ".join(parts) + tr(". The original layer does not change.")
        if self.failed_fids:
            ids = ", ".join(str(f) for f in self.failed_fids[:MAX_REASONS])
            more = "…" if len(self.failed_fids) > MAX_REASONS else ""
            text += tr(" {0} could not be repaired (left without geometry): {1}{2}.").format(
                len(self.failed_fids), ids, more
            )
        if self.warnings:
            text += " " + "; ".join(self.warnings) + "."
        return text
