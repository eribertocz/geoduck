# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt implementation of the `Dispatcher` port: runs functions on the main thread."""

from __future__ import annotations

from collections.abc import Callable

from qgis.PyQt.QtCore import QObject, pyqtSignal, pyqtSlot


class QtDispatcher(QObject):
    """Forwards calls to the object's thread (the main one) through a queued signal.

    Emitting a signal from another thread to a `QObject` of the main thread makes Qt deliver it queued in the
    main event loop. So no worker completion touches the UI or QGIS outside the main thread
    (spec/docs/architecture.md §5).
    """

    _invoke = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._closed = False
        self._invoke.connect(self._run)

    def post(self, fn: Callable[[], None]) -> None:
        if not self._closed:
            self._invoke.emit(fn)

    def close(self) -> None:
        """Stops accepting calls (plugin unload)."""
        self._closed = True

    @pyqtSlot(object)
    def _run(self, fn: Callable[[], None]) -> None:
        if not self._closed:
            fn()
