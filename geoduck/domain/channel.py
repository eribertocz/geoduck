# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded producer → consumer channel for the batches of a load (qgis-bridge-spec §6).

The producer (worker thread) delivers batches with backpressure: at most `capacity` in flight. Neither
side can stay blocked forever:

- if the consumer gives up (cancellation, error, discarded layer), `put` raises `ConsumerGoneError` and
  the engine read stops (F-60);
- if the producer finishes or fails, `finish`/`fail` wake the consumer up.

Standard library only: `engine` (producer) and `qgis_bridge` (consumer) use it without importing each
other.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import Any, Generic, TypeVar

T = TypeVar("T")

_POLL = 0.05


class ConsumerGoneError(Exception):
    """The consumer left the channel; the producer must stop reading."""


class _End:
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error


class BatchChannel(Generic[T]):
    def __init__(self, capacity: int = 2) -> None:
        if capacity < 1:
            raise ValueError("capacity must be ≥ 1")
        self._q: queue.Queue[Any] = queue.Queue(maxsize=capacity)
        self._abandoned = threading.Event()
        self._finished = False

    # -- producer --------------------------------------------------------------------------------

    def put(self, item: T, *, stop: Callable[[], bool] = lambda: False) -> None:
        """Delivers a batch; waits while the channel is full. `stop()` cuts the wait short (cancellation)."""
        while True:
            if self._abandoned.is_set() or stop():
                raise ConsumerGoneError
            try:
                self._q.put(item, timeout=_POLL)
                return
            except queue.Full:
                continue

    def finish(self) -> None:
        self._end(_End())

    def fail(self, error: BaseException) -> None:
        self._end(_End(error))

    def _end(self, marker: _End) -> None:
        if self._finished:
            return
        self._finished = True
        while not self._abandoned.is_set():
            try:
                self._q.put(marker, timeout=_POLL)
                return
            except queue.Full:
                continue

    # -- consumer --------------------------------------------------------------------------------

    def get(self, timeout: float | None = None) -> tuple[bool, T | None]:
        """`(True, batch)`, `(False, None)` at the end, or `queue.Empty` if `timeout` expires.

        If the producer failed, re-raises its error.
        """
        item = self._q.get(timeout=timeout)
        if isinstance(item, _End):
            if item.error is not None:
                raise item.error
            return False, None
        return True, item

    def abandon(self) -> None:
        """The consumer stops reading: the producer gets `ConsumerGoneError` on its next `put`."""
        self._abandoned.set()
        while True:  # emptied so the producer does not wait for room
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    @property
    def abandoned(self) -> bool:
        return self._abandoned.is_set()
