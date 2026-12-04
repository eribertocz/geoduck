# SPDX-License-Identifier: GPL-2.0-or-later
"""«Open existing» and «Create new» against real DuckDB (G1 step 3, GD-SES-002, AT-SES-002).

Integrity: a file is never created implicitly, never overwritten, and the catalog does not change if the
operation fails. Locking: a file locked by another process gives `DB_LOCKED`, and the lock the session
takes prevents opening it from another process while it is attached.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading

import duckdb
import pytest

from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
from geoduck.domain.errors import AttachError, ErrorCode, InvalidArgumentError
from geoduck.engine import attach as engine_attach
from geoduck.engine.worker import SessionWorker

pytestmark = pytest.mark.engine

TIMEOUT = 30
RO, RW = AccessMode.READ_ONLY, AccessMode.READ_WRITE
OPEN, CREATE = OpenAction.OPEN_EXISTING, OpenAction.CREATE_NEW


@pytest.fixture
def worker():
    w = SessionWorker()
    w.start().result(TIMEOUT)
    yield w
    w.close().result(TIMEOUT)


@pytest.fixture
def existing(tmp_path):
    """Existing database with data, at a difficult path (spaces, quote, ñ)."""
    path = tmp_path / "data of Año's.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE t AS SELECT range AS x FROM range(10)")
    con.close()
    return str(path)


def digest(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def attach(worker, path, access, action, alias=None):
    return worker.attach(AttachRequest(path, access, action, alias)).result(TIMEOUT)


def attach_error(worker, path, access, action, alias=None):
    with pytest.raises(AttachError) as info:
        attach(worker, path, access, action, alias)
    return info.value


def names(worker):
    return [d.name for d in worker.read_catalog().result(TIMEOUT).attached]


def count_rows(worker, alias):
    sql = f'SELECT count(*) FROM "{alias}".t'
    return worker.submit(lambda h, t: h.execute(sql).rows[0][0]).future.result(TIMEOUT)


def hold_lock(path):
    """Another process opens the file read-write and keeps it locked."""
    code = f"import duckdb,sys;c=duckdb.connect({path!r});print('ok',flush=True);sys.stdin.read()"
    proc = subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert proc.stdout.readline().strip() == "ok"
    return proc


def other_process_can_open(path):
    code = f"import duckdb;duckdb.connect({path!r}).close()"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=TIMEOUT, check=False)
    return done.returncode == 0


# -- Open existing ----------------------------------------------------------------------------------


@pytest.mark.parametrize("access", [RO, RW])
def test_open_existing_attaches_with_requested_access(worker, existing, access):
    before = digest(existing) if access is RO else None
    result = attach(worker, existing, access, OPEN)
    assert result.database.name == "data of Año's"  # default alias: name without extension
    assert result.database.path == existing and result.database.access is access
    assert result.catalog.get("data of Año's") == result.database
    assert count_rows(worker, "data of Año's") == 10
    if access is RO:
        with pytest.raises(Exception, match="read-only"):
            worker.submit(lambda h, t: h.execute('CREATE TABLE "data of Año\'s".u(x INT)')).future.result(
                TIMEOUT
            )
        assert digest(existing) == before


@pytest.mark.parametrize("access", [RO, RW])
def test_open_existing_never_creates_a_missing_file(worker, tmp_path, access):
    """F-18: DuckDB would create the file in RW; GeoDuck prevents it."""
    missing = str(tmp_path / "no_exists.duckdb")
    error = attach_error(worker, missing, access, OPEN)
    assert error.code is ErrorCode.DB_NOT_FOUND
    assert not os.path.exists(missing) and not os.path.exists(missing + ".wal")
    assert names(worker) == []


def test_open_existing_rejects_a_file_replaced_during_attach(worker, existing, monkeypatch):
    """If the file is deleted between the check and the ATTACH, DuckDB would create another: detected."""
    original = engine_attach._execute_attach

    def replace_then_attach(handle, sql):
        os.remove(existing)
        original(handle, sql)

    monkeypatch.setattr(engine_attach, "_execute_attach", replace_then_attach)
    error = attach_error(worker, existing, RW, OPEN)
    assert error.code is ErrorCode.DB_NOT_FOUND and error.detail == "file_replaced_during_attach"
    assert names(worker) == []


def test_open_existing_on_a_non_duckdb_file_leaves_it_untouched(worker, tmp_path):
    other = tmp_path / "notes.duckdb"
    other.write_text("no es a base" * 50)
    before = digest(str(other))
    error = attach_error(worker, str(other), RW, OPEN)
    assert error.code is ErrorCode.ENGINE_ERROR and "not a valid DuckDB database file" in error.message
    assert digest(str(other)) == before and names(worker) == []


def test_open_existing_directory_is_not_a_file(worker, tmp_path):
    assert attach_error(worker, str(tmp_path), RO, OPEN).code is ErrorCode.DB_NOT_FOUND


# -- Create new -------------------------------------------------------------------------------------


def test_create_new_creates_a_valid_empty_database(worker, tmp_path):
    path = str(tmp_path / "new base.duckdb")
    result = attach(worker, path, RW, CREATE, alias="New")
    assert os.path.isfile(path)
    assert result.database.name == "New" and result.database.access is RW and result.database.path == path
    worker.submit(lambda h, t: h.execute('CREATE TABLE "New".t AS SELECT 1 AS x')).future.result(TIMEOUT)
    assert count_rows(worker, "New") == 1


def test_create_new_never_overwrites(worker, existing):
    before = digest(existing)
    with pytest.raises(InvalidArgumentError, match="never overwrites it"):
        attach(worker, existing, RW, CREATE)
    assert digest(existing) == before and names(worker) == []


def test_create_new_refuses_a_stale_wal(worker, tmp_path):
    path = str(tmp_path / "x.duckdb")
    with open(path + ".wal", "wb") as fh:
        fh.write(b"\0" * 16)
    with pytest.raises(InvalidArgumentError, match=r"\.wal"):
        attach(worker, path, RW, CREATE)
    assert not os.path.exists(path)


def test_create_new_never_creates_directories(worker, tmp_path):
    path = str(tmp_path / "no" / "exists" / "x.duckdb")
    assert attach_error(worker, path, RW, CREATE).code is ErrorCode.DB_NOT_FOUND
    assert not os.path.exists(tmp_path / "no")


def test_create_new_read_only_is_rejected_before_the_engine(tmp_path):
    with pytest.raises(InvalidArgumentError):
        AttachRequest(str(tmp_path / "x.duckdb"), RO, CREATE)


# -- alias -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("alias", ["Sales", "SALES", "sales"])
def test_alias_conflict_follows_duckdb_rule(worker, existing, tmp_path, alias):
    attach(worker, existing, RO, OPEN, alias="Sales")
    path = str(tmp_path / "other.duckdb")
    error = attach_error(worker, path, RW, CREATE, alias=alias)
    assert error.code is ErrorCode.DB_ALIAS_CONFLICT
    assert not os.path.exists(path)  # rejected before reaching DuckDB


@pytest.mark.parametrize("alias", ["system", "TEMP"])
def test_reserved_aliases_are_rejected(worker, existing, alias):
    assert attach_error(worker, existing, RO, OPEN, alias=alias).code is ErrorCode.DB_ALIAS_CONFLICT


def test_root_name_is_taken(worker, existing):
    root = worker.read_catalog().result(TIMEOUT).root
    assert attach_error(worker, existing, RO, OPEN, alias=root.upper()).code is ErrorCode.DB_ALIAS_CONFLICT


def test_same_file_twice_in_read_write_is_a_conflict(worker, existing):
    attach(worker, existing, RW, OPEN, alias="a")
    assert attach_error(worker, existing, RW, OPEN, alias="b").code is ErrorCode.DB_ALIAS_CONFLICT
    assert names(worker) == ["a"]


def test_alias_with_quotes_and_semicolon_is_a_plain_identifier(worker, existing):
    alias = 'x"; DROP TABLE t; --'
    attach(worker, existing, RW, OPEN, alias=alias)
    assert names(worker) == [alias] and count_rows(worker, alias.replace('"', '""')) == 10


# -- locks between processes ----------------------------------------------------------------------


@pytest.mark.parametrize("access", [RO, RW])
def test_file_locked_by_another_process_is_db_locked(worker, existing, access):
    proc = hold_lock(existing)
    try:
        error = attach_error(worker, existing, access, OPEN)
        assert error.code is ErrorCode.DB_LOCKED
        assert existing not in error.detail  # the technical detail does not include the user's path
        assert names(worker) == []
    finally:
        proc.communicate("", timeout=TIMEOUT)
    attach(worker, existing, access, OPEN)  # once the lock is released, the same request works


def test_read_write_attach_holds_the_lock_until_the_session_closes(existing):
    w = SessionWorker()
    w.start().result(TIMEOUT)
    attach(w, existing, RW, OPEN)
    assert not other_process_can_open(existing)
    w.close().result(TIMEOUT)
    assert other_process_can_open(existing)


# -- concurrency -----------------------------------------------------------------------------------


def test_concurrent_creates_with_the_same_alias_only_one_wins(worker, tmp_path):
    results, errors = [], []

    def client(n):
        try:
            results.append(attach(worker, str(tmp_path / f"c{n}.duckdb"), RW, CREATE, alias="common"))
        except AttachError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=client, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(TIMEOUT)
    assert len(results) == 1 and len(errors) == 5
    assert all(e.code is ErrorCode.DB_ALIAS_CONFLICT for e in errors)
    created = sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".duckdb")
    assert created == [os.path.basename(results[0].database.path)]  # no extra file


# -- regression: a fatal error during ATTACH invalidates the session -----------------------------


def _fatal(*_args):
    raise duckdb.FatalException("FATAL Error: simulated")


@pytest.mark.parametrize("step", ["attach", "detach_after_rejection"])
def test_fatal_error_during_attach_invalidates_the_session(existing, monkeypatch, step):
    """Regression: it used to be classified as AttachError(ENGINE_ERROR) and the session returned to READY."""
    from geoduck.domain.errors import SessionInvalidatedError
    from geoduck.engine.worker import ConnectionHandle

    if step == "attach":
        monkeypatch.setattr(engine_attach, "_execute_attach", _fatal)
    else:  # the ATTACH works, the identity check fails and the DETACH gives a fatal error
        identities = iter([(1, 1, 1, 1), (2, 2, 2, 2)])
        monkeypatch.setattr(engine_attach, "_identity", lambda path: next(identities))
        original = ConnectionHandle.execute

        def execute(self, sql, parameters=None, *, max_rows=200):
            if sql.startswith("DETACH"):
                _fatal()
            return original(self, sql, parameters, max_rows=max_rows)

        monkeypatch.setattr(ConnectionHandle, "execute", execute)
    w = SessionWorker()
    w.start().result(TIMEOUT)
    with pytest.raises(SessionInvalidatedError):
        attach(w, existing, RW, OPEN)
    cause = w.invalidation().result(TIMEOUT)
    assert cause is not None and "simulated" in cause.detail
    with pytest.raises(SessionInvalidatedError):
        w.submit(lambda h, t: None)
