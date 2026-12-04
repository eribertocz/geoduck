# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure domain core.

Rules (ADR-0010): this package only imports the standard library. It does not know Qt, QGIS, DuckDB or
PyArrow, so it is tested in milliseconds and without native dependencies.
"""
