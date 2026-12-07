# SPDX-License-Identifier: GPL-2.0-or-later
"""Model of the session catalog: attached databases (GD-CAT-001, G1 basis).

Source of truth: DuckDB (`duckdb_databases()` and `current_database()`), never a register of its own
(session-spec §2: «the database register is reconciled with `duckdb_databases()`»). A snapshot is
immutable and consistent: either it is obtained complete and valid, or it does not exist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from geoduck.domain.bridge_types import is_geometry_type
from geoduck.domain.errors import InvalidArgumentError
from geoduck.domain.i18n import tr

#: DuckDB compares catalog names folding **only** ASCII letters: «Año» and «año» clash,
#: «Año» and «AÑO» do not (verified with DuckDB 1.5.0 and 2.0.0). Exactly that rule is reproduced.
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def catalog_key(name: str) -> str:
    """Comparison key of catalog names, with the same rule as DuckDB."""
    return name.translate(_ASCII_LOWER)


#: Names DuckDB reserves for its internal catalogs (verified with DuckDB 1.5.0 and 2.0.0).
RESERVED_CATALOG_NAMES = frozenset({"system", "temp"})
#: Internal catalog where DuckDB keeps the temporary tables and views of the session.
TEMP_CATALOG = "temp"


class ObjectKind(str, Enum):
    TABLE = "TABLE"
    VIEW = "VIEW"


@dataclass(frozen=True)
class CatalogObject:
    """Table or view visible in the session (GD-CAT-001). Temporary ones are in the `temp` catalog."""

    database: str
    schema: str
    name: str
    kind: ObjectKind
    temporary: bool = False


@dataclass(frozen=True)
class DropFacts:
    """What the «Delete table/view» dialog shows: rows (`None` for a view) and columns."""

    rows: int | None
    columns: int


@dataclass(frozen=True)
class ColumnInfo:
    """Column of a table or view (GD-CAT-002), as `duckdb_columns()` reports it."""

    name: str
    #: Exact DuckDB type (`DECIMAL(10,2)`, `GEOMETRY('EPSG:4326')`, `STRUCT(a INTEGER)`…).
    data_type: str
    #: `None` if DuckDB does not report it.
    nullable: bool | None
    #: Part of the primary key (`duckdb_constraints()`; #147: the key in the explorer).
    primary_key: bool = False

    @property
    def is_geometry(self) -> bool:
        """By the type, never by the name."""
        return is_geometry_type(self.data_type)


@dataclass(frozen=True)
class SpatialIndex:
    """An R-tree spatial index (#154) on a geometry column, as `duckdb_indexes()` reports it."""

    database: str
    schema: str
    table: str
    column: str
    name: str


class AccessMode(str, Enum):
    READ_ONLY = "READ_ONLY"
    READ_WRITE = "READ_WRITE"


class OpenAction(str, Enum):
    """How a database is attached (session-spec §2): two ways to reach a file (one is never created
    implicitly) and a new in-memory database (#168)."""

    #: The file must exist; otherwise `DB_NOT_FOUND` and nothing is created.
    OPEN_EXISTING = "OPEN_EXISTING"
    #: The file must not exist; an existing one is never overwritten or reused. RW only.
    CREATE_NEW = "CREATE_NEW"
    #: A new in-memory database (`ATTACH ':memory:' AS alias`), without a file. RW only (#168).
    IN_MEMORY = "IN_MEMORY"


#: Path of an in-memory database for `ATTACH`.
MEMORY_PATH = ":memory:"
#: Alias proposed for a new in-memory database (#168); if it exists, «memory_2», «memory_3»…
MEMORY_ALIAS = "memory"


@dataclass(frozen=True)
class AttachedDatabase:
    """A database visible in the session (the internal `system` and `temp` are not included)."""

    name: str
    #: File path; `None` for an in-memory database (the `:memory:` root included).
    path: str | None
    access: AccessMode
    #: Storage type reported by DuckDB (e.g. `duckdb`).
    storage: str

    @property
    def in_memory(self) -> bool:
        return self.path is None

    @property
    def key(self) -> str:
        return catalog_key(self.name)


@dataclass(frozen=True)
class CatalogSnapshot:
    """State of the catalog at one instant. Validates its invariants when built.

    - names are unique by DuckDB's rule (`catalog_key`);
    - the root and default catalogs are among the listed databases;
    - `root` and `default` are kept with the spelling DuckDB lists (after `USE ab`, DuckDB reports `ab`
      even if the database is called `Ab`).
    """

    databases: tuple[AttachedDatabase, ...]
    root: str
    default: str
    #: Schemas `(database, schema)` of the listed databases.
    schemas: tuple[tuple[str, str], ...] = ()
    #: Tables and views of those databases, plus the temporary ones (`database == "temp"`).
    objects: tuple[CatalogObject, ...] = ()
    #: R-tree spatial indexes of those tables (#154).
    spatial_indexes: tuple[SpatialIndex, ...] = ()

    def __post_init__(self) -> None:
        index: dict[str, AttachedDatabase] = {}
        for db in self.databases:
            if db.key in index:
                raise ValueError(
                    tr("Repeated catalog name: {0!r} and {1!r}").format(db.name, index[db.key].name)
                )
            index[db.key] = db
        for role in ("root", "default"):
            listed = index.get(catalog_key(getattr(self, role)))
            if listed is None:
                raise ValueError(
                    tr("The {0} catalog {1!r} is not among the databases").format(role, getattr(self, role))
                )
            object.__setattr__(self, role, listed.name)
        known_schemas = set()
        for database, schema in self.schemas:
            if catalog_key(database) not in index:
                raise ValueError(
                    tr("Schema {0!r} belongs to an unlisted database: {1!r}").format(schema, database)
                )
            known_schemas.add((catalog_key(database), schema))
        for obj in self.objects:
            if obj.temporary:
                if catalog_key(obj.database) != TEMP_CATALOG:
                    raise ValueError(tr("Temporary object outside the temp catalog: {0!r}").format(obj.name))
            elif (catalog_key(obj.database), obj.schema) not in known_schemas:
                raise ValueError(tr("Object {0!r} belongs to an unlisted schema").format(obj.name))

    def get(self, name: str) -> AttachedDatabase | None:
        key = catalog_key(name)
        return next((db for db in self.databases if db.key == key), None)

    def is_root(self, name: str) -> bool:
        return catalog_key(name) == catalog_key(self.root)

    @property
    def root_database(self) -> AttachedDatabase:
        db = self.get(self.root)
        if db is None:
            raise RuntimeError("db is not set")
        return db

    @property
    def default_database(self) -> AttachedDatabase:
        db = self.get(self.default)
        if db is None:
            raise RuntimeError("db is not set")
        return db

    @property
    def attached(self) -> tuple[AttachedDatabase, ...]:
        """Databases attached by the user: all but the root."""
        return tuple(db for db in self.databases if not self.is_root(db.name))

    def next_alias(self, wanted: str = MEMORY_ALIAS) -> str:
        """`wanted` if free; otherwise «wanted_2», «wanted_3»… (#168: a new in-memory database)."""
        alias, n = wanted, 2
        while self.get(alias) is not None or catalog_key(alias) in RESERVED_CATALOG_NAMES:
            alias, n = f"{wanted}_{n}", n + 1
        return alias

    def schemas_of(self, database: str) -> tuple[str, ...]:
        key = catalog_key(database)
        return tuple(schema for db, schema in self.schemas if catalog_key(db) == key)

    def objects_in(self, database: str, schema: str) -> tuple[CatalogObject, ...]:
        key = catalog_key(database)
        return tuple(
            o
            for o in self.objects
            if not o.temporary and catalog_key(o.database) == key and o.schema == schema
        )

    def spatial_index(self, database: str, schema: str, table: str, column: str) -> SpatialIndex | None:
        """The spatial index of that column, if it has one (names compared as DuckDB does)."""
        wanted = tuple(catalog_key(n) for n in (database, schema, table, column))
        return next(
            (
                i
                for i in self.spatial_indexes
                if tuple(catalog_key(n) for n in (i.database, i.schema, i.table, i.column)) == wanted
            ),
            None,
        )

    @property
    def temporaries(self) -> tuple[CatalogObject, ...]:
        return tuple(o for o in self.objects if o.temporary)


@dataclass(frozen=True)
class AttachRequest:
    """Request to «Open existing» or «Create new». Validated when built."""

    path: str
    access: AccessMode
    action: OpenAction
    #: Catalog alias. If missing, the file name without extension is used, as DuckDB does.
    alias: str | None = None
    #: #183: if the alias is an empty in-memory database (the one a new session starts with), the file
    #: replaces it. Used when opening the databases of a project.
    replace_empty_memory: bool = False

    def __post_init__(self) -> None:
        if self.action is OpenAction.IN_MEMORY:
            if self.alias is None:
                raise InvalidArgumentError(tr("Enter an alias for the database"))
            if self.access is not AccessMode.READ_WRITE:
                raise InvalidArgumentError(tr("A database in memory is always read-write"))
        elif not self.path.strip() or "\x00" in self.path:
            raise InvalidArgumentError(tr("Enter the file path"))
        if self.action is OpenAction.CREATE_NEW and self.access is not AccessMode.READ_WRITE:
            raise InvalidArgumentError(tr("«Create new» only allows read-write"))
        alias = self.effective_alias
        if not alias.strip() or "\x00" in alias:
            raise InvalidArgumentError(tr("Enter an alias for the database"))

    @property
    def effective_alias(self) -> str:
        if self.alias is not None:
            return self.alias
        name = re.split(r"[\\/]", self.path.rstrip("\\/"))[-1]
        stem, dot, _ext = name.rpartition(".")
        return stem if dot and stem else name


@dataclass(frozen=True)
class AttachResult:
    """Database just attached and the catalog read in the same serial operation."""

    database: AttachedDatabase
    catalog: CatalogSnapshot


@dataclass(frozen=True)
class DetachResult:
    """Database detached and the catalog read afterwards, in the same serial operation."""

    database: AttachedDatabase
    catalog: CatalogSnapshot
