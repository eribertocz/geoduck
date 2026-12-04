# SPDX-License-Identifier: GPL-2.0-or-later
"""Comparison of `X.Y.Z` versions without external dependencies (`packaging` is not guaranteed in QGIS)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from geoduck.domain.i18n import tr

_VERSION_RE = re.compile(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?(.*)$")


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int = 0
    #: Pre-release or build suffix (`rc1`, `.dev12`); `at_least` treats it as earlier than the release.
    is_prerelease: bool = False

    @classmethod
    def parse(cls, text: str) -> Version:
        match = _VERSION_RE.match(text)
        if match is None:
            raise ValueError(tr("Unrecognized version: {0!r}").format(text))
        major, minor, patch, rest = match.groups()
        return cls(int(major), int(minor), int(patch or 0), bool(rest.strip()))

    def release(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def at_least(self, major: int, minor: int, patch: int = 0) -> bool:
        """Compares the release version; a pre-release of X.Y.Z does not satisfy `>= X.Y.Z`."""
        if self.release() == (major, minor, patch):
            return not self.is_prerelease
        return self.release() > (major, minor, patch)

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def release_stage(version: str) -> str:
    """Stage shown next to the package version, derived from it (PEP 440): `0.1.0a1` → «Alpha».

    So the interface never contradicts the real version.
    """
    tail = version.lower().split("+", 1)[0]
    for marker, stage in (("rc", "RC"), ("b", "Beta"), ("a", "Alpha")):
        core, sep, rest = tail.partition(marker)
        if sep and rest[:1].isdigit() and core[-1:].isdigit():
            return stage
    return ""
