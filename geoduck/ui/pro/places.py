# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro places: tables, views and queries the user opens, with their recents, favorites and open
tabs (workspace-pro-spec §3, §8; GD-WSP-007; AT-WSP-008).

They are remembered between QGIS restarts by storing **only names** (database, schema, object; `.sql`
path), never data or SQL. Without Qt: the store is any object with `value(key, default)` and
`setValue(key, value)` (`QgsSettings` in GeoDuck, a dictionary in the tests). A corrupt value is ignored.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from geoduck.domain.catalog import CatalogSnapshot, ObjectKind, catalog_key
from geoduck.domain.i18n import tr

TABLE = "table"
VIEW = "view"
QUERY = "query"
#: The «History» tab (E6): what ran in the session; not remembered between restarts.
HISTORY = "history"
KINDS = (TABLE, VIEW, QUERY)

#: Maximum recents (§8).
MAX_RECENTS = 10
PREFIX = "geoduck/pro/"


class Store(Protocol):
    def value(self, key: str, defaultValue: Any = ...) -> Any: ...  # noqa: N803 - QgsSettings signature

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802


@dataclass(frozen=True)
class Place:
    """A table or view (`database`, `schema`, `name`) or a query (`name` and, when saved, `path`)."""

    kind: str
    name: str
    database: str = ""
    schema: str = ""
    path: str = ""

    @property
    def is_query(self) -> bool:
        return self.kind == QUERY

    @property
    def key(self) -> tuple[str, ...]:
        """Identity: the same table even if the database spelling changes (DuckDB rule)."""
        if self.is_query:
            return (QUERY, self.path or self.name)
        if self.kind == HISTORY:
            return (HISTORY,)
        return ("object", catalog_key(self.database), self.schema, self.name)

    @property
    def location(self) -> str:
        """Where it is, to show in grey: «db» or «db.ventas»; for a query, «SQL»."""
        if self.is_query:
            return "SQL"
        if self.kind == HISTORY:
            return ""
        return self.database if self.schema in ("", "main") else f"{self.database}.{self.schema}"

    @property
    def remembered(self) -> bool:
        """Can be remembered between restarts: an object, or a query saved to a file."""
        if self.kind == HISTORY:
            return False
        return not self.is_query or bool(self.path)

    def to_json(self) -> dict[str, str]:
        if self.is_query:
            return {"kind": QUERY, "name": self.name, "path": self.path}
        return {"kind": self.kind, "database": self.database, "schema": self.schema, "name": self.name}

    @classmethod
    def from_json(cls, data: object) -> Place | None:
        if not isinstance(data, dict):
            return None
        kind = data.get("kind")
        fields = {k: data.get(k, "") for k in ("name", "database", "schema", "path")}
        if kind not in KINDS or not all(isinstance(v, str) for v in fields.values()) or not fields["name"]:
            return None
        if kind == QUERY:
            return cls(QUERY, fields["name"], path=fields["path"]) if fields["path"] else None
        if not fields["database"] or not fields["schema"]:
            return None
        return cls(kind, fields["name"], fields["database"], fields["schema"])


def icon_name(place: Place) -> str:
    """A place's icon (from `icons.PATHS`)."""
    return {TABLE: "table", VIEW: "view", HISTORY: "history"}.get(place.kind, "sql")


def place_of(database: str, schema: str, name: str, kind: ObjectKind) -> Place:
    return Place(VIEW if kind is ObjectKind.VIEW else TABLE, name, database, schema)


def missing_reason(place: Place, catalog: CatalogSnapshot | None) -> str | None:
    """Why a remembered place cannot be opened now (shown dimmed with this reason), or `None`."""
    if place.is_query or place.kind == HISTORY:
        if place.path and not Path(place.path).is_file():
            return tr("The file no longer exists")
        return None
    if catalog is None:
        return tr("GeoDuck is not started")
    if catalog.get(place.database) is None:
        return tr("The database «{}» is not open").format(place.database)
    key = catalog_key(place.database)
    for obj in catalog.objects:
        if catalog_key(obj.database) == key and obj.schema == place.schema and obj.name == place.name:
            return None
    return tr("It is no longer in the database")


def _read(store: Store, name: str) -> list[Place]:
    text = store.value(PREFIX + name, "")
    if not isinstance(text, str) or not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    places: list[Place] = []
    seen: set[tuple[str, ...]] = set()
    for entry in data:
        place = Place.from_json(entry)
        if place is not None and place.key not in seen:
            seen.add(place.key)
            places.append(place)
    return places


def _write(store: Store, name: str, places: list[Place]) -> None:
    store.setValue(PREFIX + name, json.dumps([p.to_json() for p in places], ensure_ascii=False))


class Places:
    """Recents (at most 10, the latest first) and favorites, read on creation and saved on every change."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self.recents: list[Place] = _read(store, "recents")[:MAX_RECENTS]
        self.favorites: list[Place] = _read(store, "favorites")

    def touch(self, place: Place) -> None:
        """`place` was just opened: it moves to the top of the recents."""
        if not place.remembered:
            return
        self.recents = [place] + [p for p in self.recents if p.key != place.key]
        del self.recents[MAX_RECENTS:]
        _write(self._store, "recents", self.recents)

    def is_favorite(self, place: Place) -> bool:
        return any(p.key == place.key for p in self.favorites)

    def toggle_favorite(self, place: Place) -> bool:
        """Marks or unmarks `place` as a favorite; returns whether it ended up marked."""
        if self.is_favorite(place):
            self.favorites = [p for p in self.favorites if p.key != place.key]
            marked = False
        elif place.remembered:
            self.favorites.append(place)
            marked = True
        else:
            return False
        _write(self._store, "favorites", self.favorites)
        return marked

    def rename_query(self, old: Place, new: Place) -> None:
        """A query was saved under another name or path: recents and favorites follow it."""
        for name in ("recents", "favorites"):
            places = [new if p.key == old.key else p for p in getattr(self, name)]
            setattr(self, name, places)
            _write(self._store, name, places)


def read_tabs(store: Store) -> tuple[list[Place], int]:
    """Tabs open in the previous session (only those that can be remembered) and the active one."""
    tabs = _read(store, "tabs")
    try:
        current = int(store.value(PREFIX + "tab", 0))
    except (TypeError, ValueError):
        current = 0
    return tabs, current if 0 <= current < len(tabs) else 0


def save_tabs(store: Store, tabs: list[Place], current: int) -> None:
    kept = [p for p in tabs if p.remembered]
    active = tabs[current] if 0 <= current < len(tabs) else None
    _write(store, "tabs", kept)
    index = next((i for i, p in enumerate(kept) if active is not None and p.key == active.key), 0)
    store.setValue(PREFIX + "tab", index)


#: Recent file databases (GD-CFG-001; mockup `recientes`): the latest, most recent first.
MAX_RECENT_DATABASES = 5
RECENT_DATABASES_KEY = PREFIX + "recent_databases"


@dataclass(frozen=True)
class RecentDatabase:
    """Only the alias, path and mode of a file database; never data."""

    alias: str
    path: str
    access: str


def _same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def read_recent_databases(store: Store) -> list[RecentDatabase]:
    """The stored recents; a damaged value is ignored."""
    try:
        items = json.loads(str(store.value(RECENT_DATABASES_KEY, "[]") or "[]"))
        found = [
            RecentDatabase(str(i["alias"]), str(i["path"]), str(i.get("access", "READ_WRITE")))
            for i in items
            if isinstance(i, dict) and i.get("alias") and i.get("path")
        ]
    except (TypeError, ValueError, KeyError):
        return []
    return found[:MAX_RECENT_DATABASES]


def remember_database(store: Store, alias: str, path: str, access: str) -> list[RecentDatabase]:
    """A file database just opened moves to the first place."""
    recent = [RecentDatabase(alias, path, access)] + [
        r for r in read_recent_databases(store) if not _same_file(r.path, path)
    ]
    recent = recent[:MAX_RECENT_DATABASES]
    store.setValue(RECENT_DATABASES_KEY, json.dumps([r.__dict__ for r in recent], ensure_ascii=False))
    return recent


def clear_recent_databases(store: Store) -> None:
    store.setValue(RECENT_DATABASES_KEY, "[]")
