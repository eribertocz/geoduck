# SPDX-License-Identifier: GPL-2.0-or-later
"""The statement «Run» runs (workspace-pro-spec §5).

The editor marks it **before** running and exactly what is marked runs. It is computed here, in Python and
without DuckDB, for two reasons: the interface needs it on every cursor move (without going through the
worker), and DuckDB's parser assigns the spaces between statements differently in 1.5 and 2.0 (in 1.5 the
gap goes with the next one; in 2.0, with the previous one), so the cursor on a blank line picked a different
statement depending on the version. The `;` are looked for outside comments and strings (`blank_code`).
"""

from __future__ import annotations

from geoduck.domain.completion import blank_code


def statement_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each statement of `text`, without the spaces or comments around it; the end includes
    its `;`. Empty stretches (only spaces, comments or stray `;`) do not count."""
    code = _without_identifiers(blank_code(text)[0])
    spans: list[tuple[int, int]] = []
    start = 0
    for end in [i + 1 for i, ch in enumerate(code) if ch == ";"] + [len(code)]:
        piece = code[start:end]
        body = piece.rstrip(";").strip()
        if body:
            first = start + (len(piece) - len(piece.lstrip()))
            last = start + len(piece.rstrip())
            spans.append((first, last))
        start = end
    return spans


def _without_identifiers(code: str) -> str:
    """`blank_code` keeps quoted identifiers (`"c;d"`): here they are covered too."""
    out = list(code)
    i = code.find('"')
    while i >= 0:
        end = i + 1
        while True:
            end = code.find('"', end)
            if end < 0 or not code.startswith('""', end):
                break
            end += 2
        end = len(code) if end < 0 else end + 1
        for j in range(i + 1, end - 1):
            if out[j] != "\n":
                out[j] = " "
        i = code.find('"', end)
    return "".join(out)


def current_span(text: str, cursor: int) -> tuple[int, int] | None:
    """The statement at the cursor: the one containing it (also right after its `;`); between two, the earlier
    one; before the first, the first. `None` if there is none."""
    spans = statement_spans(text)
    if not spans:
        return None
    chosen = spans[0]
    for first, last in spans:
        if first <= cursor:
            chosen = (first, last)
        if first <= cursor <= last:
            return first, last
    return chosen
