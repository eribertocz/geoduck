# SPDX-License-Identifier: GPL-2.0-or-later
"""GeoDuck: a DuckDB session inside QGIS, delivering results as layers."""

from __future__ import annotations

from typing import Any

__version__ = "0.13.0a2"


def classFactory(iface: Any) -> Any:  # noqa: N802 - name required by QGIS
    """QGIS entry point. Imports Qt and QGIS only here, so the core can be imported without them."""
    from geoduck.ui.i18n import install  # noqa: PLC0415

    install()  # before importing the interface: its texts are translated when imported (G6 · E4)
    from geoduck.plugin import GeoDuckPlugin  # noqa: PLC0415

    return GeoDuckPlugin(iface)
