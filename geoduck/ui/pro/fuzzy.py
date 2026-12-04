# SPDX-License-Identifier: GPL-2.0-or-later
"""Ctrl+K and sidebar fuzzy search (workspace-pro-spec §6; AT-WSP-006).

The search letters must appear **in order** in the text, ignoring accents and case («cnsm» finds
«Consumidores», «nino» finds «Niño»). It scores higher what starts the same, consecutive letters and word
starts. Without Qt: it is tested on its own and answers in milliseconds with thousands of objects.
"""

from __future__ import annotations

import heapq
import re
import unicodedata
from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")

_SEPARATORS = frozenset(" _-./·:")
#: Loose letters in order: the span they take is at most 3 times the query («lec» does not find «Send
#: QGIS layers to DuckDB», where the «c» is 13 letters after the «l»).
MAX_SPREAD = 3


def fold(text: str) -> str:
    """Lowercase and without accents («Año» → «ano»); keeps the length of the base letters."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def score(query: str, text: str) -> int | None:
    """Score of `text` for `query` (both already folded with `fold`), or `None` if it does not match.

    Higher is better: the text equal to the query, then the one starting with it, then the one containing it;
    if only loose letters match in order, consecutive ones and word starts add up.
    """
    if not query:
        return 0
    if text == query:
        return 10_000
    if text.startswith(query):
        return 5_000 - len(text)
    found = text.find(query)
    if found >= 0:
        boundary = text[found - 1] in _SEPARATORS
        return 3_000 + (500 if boundary else 0) - found - len(text)
    best: int | None = None
    begin = text.find(query[0])
    while begin >= 0:  # each occurrence of the first letter can start the match
        value = _in_order(query, text, begin)
        if value is not None and (best is None or value > best):
            best = value
        begin = text.find(query[0], begin + 1)
    return best


def in_order_pattern(query: str) -> re.Pattern[str]:
    """The letters of `query` in order, at any distance, as a regular expression (searched in C)."""
    return re.compile(".*?".join(re.escape(ch) for ch in query), re.DOTALL)


def in_order(query: str, text: str) -> bool:
    """The letters of `query` appear in order in `text`, at any distance: what matches a longer query always
    meets this with the shorter one (`score` also limits the distance)."""
    position = 0
    for ch in query:
        position = text.find(ch, position)
        if position < 0:
            return False
        position += 1
    return True


def _in_order(query: str, text: str, begin: int) -> int | None:
    """Score of `query`'s letters in order in `text` from `begin`, or `None`."""
    limit = begin + MAX_SPREAD * len(query)  # letters too far apart: not what was searched
    total = 0
    position = begin
    previous = begin - 2
    for ch in query:
        index = text.find(ch, position, limit)
        if index < 0:
            return None
        if index == previous + 1:
            total += 15
        if index == 0 or text[index - 1] in _SEPARATORS:
            total += 10
        total -= index - position
        previous = index
        position = index + 1
    return 1_000 + total - begin - len(text)


def rank(query: str, items: Iterable[T], text: Callable[[T], str], limit: int = 50) -> list[T]:
    """The `items` that match `query`, best to worst (stable on ties), up to `limit`.

    `text(item)` must return the **already folded** text (`fold`), so it is not folded on every key.
    """
    folded = fold(query.strip())
    scored = (
        (-value, order, item)
        for order, item in enumerate(items)
        if (value := score(folded, text(item))) is not None
    )
    # only the best `limit`: without sorting (or keeping) thousands of matches on every key
    best = heapq.nsmallest(limit, scored, key=lambda entry: (entry[0], entry[1]))
    return [item for _, _, item in best]
