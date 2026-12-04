# SPDX-License-Identifier: GPL-2.0-or-later
"""Bridge to QGIS: the three load modes of ADR-0012.

Boundaries (ADR-0010): it can import `domain`, `pyarrow`, `qgis` and `osgeo`; never `duckdb`, `engine`,
`app` or `ui`. It talks to the session only through the engine object it gets from the composition root.
"""
