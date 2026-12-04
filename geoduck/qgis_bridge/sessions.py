# SPDX-License-Identifier: GPL-2.0-or-later
"""Sessions Connected layers can talk to (qgis-bridge-spec §5).

The `geoduck` provider never opens connections: it looks up its session's engine here by an identifier
that travels in the layer URI. If the session no longer exists or its database is not open (or it is
another file), the layer becomes «unavailable» in QGIS (#183).
"""

from __future__ import annotations

import contextlib
import threading
import uuid
from collections.abc import Callable, Iterator
from typing import Any

_lock = threading.Lock()
_engines: dict[str, Any] = {}
#: The active GeoDuck session: used by layers of databases attached from a file, which outlive the
#: session (and the project) and become available again when the database is attached again (§5.5).
_current: Any = None
#: Databases open in each session: lowercase alias → file path (None in memory). Without an entry, the
#: session has not reported its catalog yet.
_bases: dict[int, dict[str, str | None]] = {}
#: Tables and views deleted from the explorer (`database.schema.name` quoted, lowercase): their Connected
#: layers stay unavailable until they exist again.
_dropped: dict[int, set[str]] = {}
#: Opens a database a layer needs while QGIS reads a project (#183): (alias, file) → opened.
_resolver: Callable[[str, str], bool] | None = None
_quiet = threading.local()


def set_current(engine: Any) -> None:
    global _current  # noqa: PLW0603 - a single register per process, like QGIS's provider registry
    with _lock:
        _current = engine


def current() -> Any | None:
    with _lock:
        return _current


def register(engine: Any) -> str:
    """Stable identifier of `engine` (the same if it was already registered)."""
    with _lock:
        for key, value in _engines.items():
            if value is engine:
                return key
        key = uuid.uuid4().hex
        _engines[key] = engine
        return key


def get(session_id: str) -> Any | None:
    with _lock:
        return _engines.get(session_id)


def forget(engine: Any) -> None:
    with _lock:
        for key in [k for k, v in _engines.items() if v is engine]:
            del _engines[key]
        _bases.pop(id(engine), None)
        _dropped.pop(id(engine), None)


def set_databases(engine: Any, bases: dict[str, str | None]) -> None:
    """The databases open in `engine` (alias → path or None), to know whether a Connected layer can read."""
    with _lock:
        _bases[id(engine)] = {alias.lower(): path for alias, path in bases.items()}


def mark_dropped(engine: Any, source: str) -> None:
    with _lock:
        _dropped.setdefault(id(engine), set()).add(source.lower())


def keep_dropped(engine: Any, present: set[str]) -> None:
    """What was deleted and exists again (another table with the same name) no longer counts as deleted."""
    with _lock:
        gone = _dropped.get(id(engine))
        if gone:
            gone.difference_update(present)


def dropped(engine: Any) -> set[str]:
    with _lock:
        return set(_dropped.get(id(engine), ()))


def set_resolver(resolver: Callable[[str, str], bool] | None) -> None:
    global _resolver  # noqa: PLW0603
    with _lock:
        _resolver = resolver


def resolve(alias: str, path: str) -> bool:
    """Asks to open `path` as `alias` for a layer being created; never when reloading a layer."""
    with _lock:
        resolver = _resolver
    if resolver is None or getattr(_quiet, "on", False):
        return False
    return resolver(alias, path)


@contextlib.contextmanager
def without_resolving() -> Iterator[None]:
    """Layers reloaded here do not open databases: they stay as fits what is open."""
    previous = getattr(_quiet, "on", False)
    _quiet.on = True
    try:
        yield
    finally:
        _quiet.on = previous


def databases(engine: Any) -> dict[str, str | None] | None:
    """The databases open in `engine`, or None if not known yet."""
    with _lock:
        known = _bases.get(id(engine))
        return dict(known) if known is not None else None


def clear() -> None:
    global _current  # noqa: PLW0603
    with _lock:
        _engines.clear()
        _bases.clear()
        _dropped.clear()
        _current = None
