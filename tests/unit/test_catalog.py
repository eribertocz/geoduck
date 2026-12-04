# SPDX-License-Identifier: GPL-2.0-or-later
"""Catalog model (G1 step 2, GD-CAT-001): snapshot invariants, without DuckDB."""

import pytest

from geoduck.domain.catalog import AccessMode, AttachedDatabase, CatalogSnapshot, catalog_key

RW, RO = AccessMode.READ_WRITE, AccessMode.READ_ONLY


def db(name, path=None, access=RW):
    return AttachedDatabase(name, path, access, "duckdb")


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Sales", "sales", True),
        ("Año", "año", True),  # A is folded; ñ does not change
        ("Año", "AÑO", False),  # Ñ is not folded in DuckDB
        ("Straße", "STRASSE", False),
        ("memory", "memory", True),
    ],
)
def test_catalog_key_follows_duckdb_ascii_folding(a, b, same):
    assert (catalog_key(a) == catalog_key(b)) is same


def test_snapshot_with_root_and_attached():
    snap = CatalogSnapshot((db("memory"), db("Sales", "/d/v.duckdb", RO)), root="memory", default="memory")
    assert snap.root_database.in_memory and snap.root_database.access is RW
    assert [d.name for d in snap.attached] == ["Sales"]
    assert snap.get("SALES").access is RO and snap.get("sales").path == "/d/v.duckdb"
    assert snap.get("other") is None
    assert snap.is_root("MEMORY") and not snap.is_root("Sales")


def test_default_and_root_take_the_listed_spelling():
    """After `USE sales`, DuckDB reports the spelling written, not the database's."""
    snap = CatalogSnapshot((db("memory"), db("Sales", "/d/v.duckdb")), root="MEMORY", default="sales")
    assert snap.default == "Sales" and snap.root == "memory"
    assert snap.default_database.path == "/d/v.duckdb"


def test_repeated_names_are_rejected():
    with pytest.raises(ValueError, match="Repeated"):
        CatalogSnapshot((db("memory"), db("Sales"), db("SALES")), root="memory", default="memory")


def test_non_ascii_variants_are_distinct_databases():
    snap = CatalogSnapshot((db("memory"), db("Año"), db("AÑO")), root="memory", default="AÑO")
    assert snap.default == "AÑO" and len(snap.attached) == 2


@pytest.mark.parametrize(("root", "default"), [("root", "memory"), ("memory", "ghost")])
def test_root_and_default_must_be_listed(root, default):
    with pytest.raises(ValueError, match="is not among"):
        CatalogSnapshot((db("memory"),), root=root, default=default)


def test_snapshot_is_immutable():
    snap = CatalogSnapshot((db("memory"),), root="memory", default="memory")
    with pytest.raises(AttributeError):
        snap.default = "other"


# -- schemas, tables and views (G1 step 8, GD-CAT-001) --------------------------------------------

from geoduck.domain.catalog import CatalogObject, ObjectKind  # noqa: E402

T, V = ObjectKind.TABLE, ObjectKind.VIEW


def test_objects_are_grouped_by_database_and_schema():
    snap = CatalogSnapshot(
        (db("memory"), db("Sales", "/d/v.duckdb", RO)),
        root="memory",
        default="memory",
        schemas=(("memory", "main"), ("Sales", "main"), ("Sales", "sales")),
        objects=(
            CatalogObject("Sales", "sales", "t", T),
            CatalogObject("Sales", "sales", "v", V),
            CatalogObject("memory", "main", "r", T),
            CatalogObject("temp", "main", "tmp", T, temporary=True),
        ),
    )
    assert snap.schemas_of("SALES") == ("main", "sales")
    assert [o.name for o in snap.objects_in("sales", "sales")] == ["t", "v"]
    assert snap.objects_in("Sales", "main") == ()
    assert [o.name for o in snap.temporaries] == ["tmp"]


@pytest.mark.parametrize(
    ("schemas", "objects"),
    [
        ((("other", "main"),), ()),  # schema of an unlisted database
        ((("memory", "main"),), (CatalogObject("memory", "nothing", "x", T),)),  # unlisted schema
        (
            (("memory", "main"),),
            (CatalogObject("memory", "main", "x", T, temporary=True),),
        ),  # temp outside temp
    ],
)
def test_incoherent_objects_are_rejected(schemas, objects):
    with pytest.raises(ValueError):
        CatalogSnapshot((db("memory"),), root="memory", default="memory", schemas=schemas, objects=objects)
