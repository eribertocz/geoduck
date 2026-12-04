# SPDX-License-Identifier: GPL-2.0-or-later
"""Compares two benchmark runs (`bench.py`) made on the same machine (#176; performance-spec §7).

    python tools/perf/compare.py --base <folder(s)> --head <folder(s)> [--out comparison.md]

Each folder has a `bench-*.json`. With several per side (alternating rounds: base, new, base, new…), each
operation uses the median of its medians. There is a **regression** if the new one is more than 20 % slower
than the base **and** at least 50 ms slower: below that, the difference is machine noise (CI runners vary
30–180 % between runs; that is why it compares within the same job, never against stored numbers from
another machine). Exits with 1 if there is any regression.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

#: Slower than the base by more than this fraction…
TOLERANCE = 0.20
#: …and by more than these milliseconds.
FLOOR_MS = 50.0


def read(folders: list[str]) -> dict[str, float]:
    """Operation → median of the medians of all rounds."""
    samples: dict[str, list[float]] = {}
    for folder in folders:
        for path in sorted(Path(folder).glob("bench-*.json")):
            for name, values in json.loads(path.read_text(encoding="utf-8"))["measurements"].items():
                samples.setdefault(name, []).append(float(values["median_ms"]))
    return {name: statistics.median(values) for name, values in samples.items()}


def compare(base: dict[str, float], head: dict[str, float]) -> tuple[list[str], list[str]]:
    """The table rows and the operations with a regression."""
    rows = ["| Operation | Base | New | Change | |", "|---|---|---|---|---|"]
    regressions: list[str] = []
    for name, before in base.items():
        if name not in head:
            continue
        after = head[name]
        change = (after - before) / before if before else 0.0
        slower = change > TOLERANCE and after - before > FLOOR_MS
        if slower:
            regressions.append(name)
        mark = "⚠ regression" if slower else ""
        rows.append(f"| {name} | {before:,.0f} ms | {after:,.0f} ms | {change:+.0%} | {mark} |")
    return rows, regressions


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", nargs="+", required=True)
    parser.add_argument("--head", nargs="+", required=True)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    base, head = read(args.base), read(args.head)
    if not base or not head:
        print("Measurements missing: did bench.py run?")
        return 1
    rows, regressions = compare(base, head)
    text = "\n".join(
        [
            f"Regression: more than {TOLERANCE:.0%} and more than {FLOOR_MS:.0f} ms over the base,"
            " on the same machine.",
            "",
            *rows,
            "",
            f"**{len(regressions)} regresiones**: " + ", ".join(regressions)
            if regressions
            else "No regressions.",
        ]
    )
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 1 if regressions else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
