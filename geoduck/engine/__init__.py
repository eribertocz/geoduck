# SPDX-License-Identifier: GPL-2.0-or-later
"""DuckDB adapter. The only package that imports `duckdb` (ADR-0010).

The connection belongs exclusively to the `SessionWorker` thread (ADR-0006).
"""
