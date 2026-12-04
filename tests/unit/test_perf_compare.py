# SPDX-License-Identifier: GPL-2.0-or-later
"""`tools/perf/compare.py` (#176): a regression is more than 20 % **and** more than 50 ms, on the same
machine."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _compare():
    spec = importlib.util.spec_from_file_location("perf_compare", ROOT / "tools" / "perf" / "compare.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["perf_compare"] = module
    spec.loader.exec_module(module)
    return module


def run(folder: Path, **medians: float) -> str:
    folder.mkdir(parents=True)
    measurements = {name: {"median_ms": ms} for name, ms in medians.items()}
    (folder / "bench-x.json").write_text(json.dumps({"measurements": measurements}), encoding="utf-8")
    return str(folder)


def test_only_slower_by_more_than_20_percent_and_50_ms_is_a_regression(tmp_path):
    compare = _compare()
    base = [
        run(tmp_path / "b1", slow=1000, fast=10, same=300),
        run(tmp_path / "b2", slow=1100, fast=12, same=320),
    ]
    head = [
        run(tmp_path / "h1", slow=1400, fast=30, same=330),
        run(tmp_path / "h2", slow=1500, fast=31, same=340),
    ]
    assert compare.main(["--base", *base, "--head", *head]) == 1
    _, regressions = compare.compare(compare.read(base), compare.read(head))
    assert regressions == ["slow"]  # «fast» triples, but it is 20 ms: noise


def test_the_same_numbers_pass(tmp_path):
    compare = _compare()
    base = run(tmp_path / "b", query=500)
    head = run(tmp_path / "h", query=540)
    assert compare.main(["--base", base, "--head", head, "--out", str(tmp_path / "c.md")]) == 0
    assert "No regressions." in (tmp_path / "c.md").read_text(encoding="utf-8")
