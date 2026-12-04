# SPDX-License-Identifier: GPL-2.0-or-later
"""DetachDatabase against real DuckDB (G1 steps 4 and 5, GD-SES-004, AT-SES-004). Matrix 1.5.0 / 1.5.x / 2.x.

Effective: the database disappears from the catalog and committed data stays in the file.
Locking: after the DETACH, an independent process opens the file read-write.
Integrity: a failed DETACH leaves the database attached and the default one as it was; it never jumps
ahead of a running read.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

import duckdb
import pytest

from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
from geoduck.domain.errors import (
    ActiveResultError,
    DetachError,
    ErrorCode,
    GeoDuckError,
    OperationCancelledError,
    SessionClosedError,
    SessionInvalidatedError,
)
from geoduck.domain.transaction import TransactionState
from geoduck.engine import detach as engine_detach
from geoduck.engine.compat import EngineCapabilities
from geoduck.engine.detach import detach_database
from geoduck.engine.worker import SessionWorker

pytestmark = pytest.mark.engine

TIMEOUT = 30
RO, RW = AccessMode.READ_ONLY, AccessMode.READ_WRITE


@pytest.fixture
def worker():
    w = SessionWorker()
    w.start().result(TIMEOUT)
    yield w
    w.close().result(TIMEOUT)


@pytest.fixture
def db_file(tmp_path):
    path = tmp_path / "data of Año's.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE t AS SELECT range AS x FROM range(1000)")
    con.close()
    return str(path)


def attach(worker, path, access, alias="b"):
    return worker.attach(AttachRequest(path, access, OpenAction.OPEN_EXISTING, alias)).result(TIMEOUT)


def run(worker, sql):
    return worker.submit(lambda h, t: h.execute(sql)).future.result(TIMEOUT)


def catalog(worker):
    return worker.read_catalog().result(TIMEOUT)


def other_process(path, script):
    """Runs `script` with an RW connection `c` to the file in an independent process."""
    code = f"import duckdb;c=duckdb.connect({path!r});{script};c.close()"
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=TIMEOUT, check=False
    )
    return done.returncode, done.stdout.strip(), done.stderr


# -- effective, and the lock is released ---------------------------------------------------------


@pytest.mark.parametrize("access", [RO, RW])
def test_detach_removes_the_database_and_releases_the_lock(worker, db_file, access):
    attach(worker, db_file, access)
    assert other_process(db_file, "pass")[0] != 0  # locked while it is attached
    result = worker.detach("b").result(TIMEOUT)
    assert result.database.name == "b" and result.database.path == db_file
    assert result.catalog.get("b") is None and catalog(worker).get("b") is None
    rc, out, err = other_process(db_file, "print(c.execute('SELECT count(*) FROM t').fetchone()[0])")
    assert rc == 0, err
    assert out == "1000"


def test_committed_writes_are_in_the_file_after_detach(worker, db_file):
    attach(worker, db_file, RW)
    run(worker, "INSERT INTO b.t SELECT range FROM range(1000, 1500)")
    worker.detach("b").result(TIMEOUT)
    assert not os.path.exists(db_file + ".wal")  # the DETACH made a checkpoint (F-27)
    rc, out, err = other_process(db_file, "print(c.execute('SELECT count(*) FROM t').fetchone()[0])")
    assert rc == 0, err
    assert out == "1500"


def test_lock_release_allows_reattach_and_external_write(worker, db_file):
    attach(worker, db_file, RW)
    worker.detach("b").result(TIMEOUT)
    assert other_process(db_file, "c.execute('INSERT INTO t VALUES (-1)')")[0] == 0
    attach(worker, db_file, RO)
    assert run(worker, "SELECT count(*) FROM b.t").rows == ((1001,),)


def test_alias_lookup_follows_duckdb_rule(worker, db_file):
    attach(worker, db_file, RO, alias="Sales")
    assert worker.detach("SALES").result(TIMEOUT).database.name == "Sales"


# -- active database, the startup one and the last one (#168) -------------------------------------------


def test_the_active_database_is_never_detached_nor_switched_in_silence(worker, db_file):
    """#168: the active database (DuckDB's default) is not closed; another must be activated first."""
    attach(worker, db_file, RO)
    run(worker, "USE b")
    with pytest.raises(DetachError) as info:
        worker.detach("b").result(TIMEOUT)
    assert info.value.code is ErrorCode.DEFAULT_CATALOG and info.value.detail == "active_catalog"
    snap = catalog(worker)
    assert snap.get("b") is not None and snap.default == "b"  # no hidden change


def test_the_starting_memory_database_can_be_detached_when_another_is_active(worker, db_file):
    """#168: the startup database closes if it is not the active one and another remains."""
    attach(worker, db_file, RO)
    root = catalog(worker).root
    worker.activate("b").result(TIMEOUT)
    result = worker.detach(root).result(TIMEOUT)
    assert result.catalog.get(root) is None and [d.name for d in result.catalog.databases] == ["b"]
    assert catalog(worker).root == "b"  # the reference moves to the active one
    assert run(worker, "SELECT count(*) FROM t").rows == ((1000,),)


def test_the_last_database_cannot_be_detached(worker, db_file):
    attach(worker, db_file, RO)
    root = catalog(worker).root
    worker.activate("b").result(TIMEOUT)
    worker.detach(root).result(TIMEOUT)
    with pytest.raises(DetachError) as info:
        worker.detach("b").result(TIMEOUT)
    assert info.value.code is ErrorCode.DEFAULT_CATALOG  # it is the active one and the last


def test_a_failed_detach_keeps_the_database(worker, db_file, monkeypatch):
    attach(worker, db_file, RO)

    def fail(handle, sql):
        raise duckdb.BinderException("Binder Error: simulated")

    monkeypatch.setattr(engine_detach, "_execute_detach", fail)
    with pytest.raises(DetachError) as info:
        worker.detach("b").result(TIMEOUT)
    assert info.value.code is ErrorCode.DETACH_FAILED
    assert catalog(worker).get("b") is not None


def test_a_new_database_in_memory_with_its_alias(worker):
    """#168: «New in-memory database…» with an alias (by default «memory»; if it exists, «memory_2»)."""
    proposed = catalog(worker).next_alias()
    assert proposed == "memory_2"  # the startup one is already called «memory»
    request = AttachRequest(path="", access=RW, action=OpenAction.IN_MEMORY, alias="draft")
    result = worker.attach(request).result(TIMEOUT)
    assert result.database.name == "draft" and result.database.in_memory


def test_detaching_an_unknown_alias_fails_without_touching_duckdb(worker):
    with pytest.raises(DetachError) as info:
        worker.detach("nothing").result(TIMEOUT)
    assert info.value.code is ErrorCode.DETACH_FAILED and info.value.detail == "not_attached"


# -- readers and serial order ---------------------------------------------------------------------


def test_detach_inside_an_open_reader_is_rejected_before_duckdb(worker, db_file):
    """F-26: in 1.5.x, DuckDB would accept the DETACH and the reader would give 0 rows without an error."""
    attach(worker, db_file, RO)
    root = catalog(worker).root

    def op(h, t):
        with h.arrow_batches("SELECT * FROM b.t", batch_size=100):
            return detach_database(h, "b", root)

    with pytest.raises(ActiveResultError):
        worker.submit(op).future.result(TIMEOUT)
    assert catalog(worker).get("b") is not None


def test_detach_waits_for_a_read_in_progress(worker, db_file):
    """session-spec §6: the DETACH does not jump ahead of releasing the reader."""
    attach(worker, db_file, RO)
    gate = threading.Event()
    rows = []

    def read(h, token):
        def consume(batch):
            rows.append(batch.num_rows)
            gate.wait(TIMEOUT)

        return h.read_arrow("SELECT * FROM b.t", batch_size=100, on_batch=consume, token=token)

    reading = worker.submit(read)
    detaching = worker.detach("b")
    assert not detaching.done()
    gate.set()
    summary = reading.future.result(TIMEOUT)
    assert summary.completed and summary.rows == 1000
    assert detaching.result(TIMEOUT).catalog.get("b") is None


# -- transactions and fatal errors ----------------------------------------------------------------


@pytest.mark.parametrize("work", [False, True])
def test_detach_is_blocked_by_an_open_transaction_in_every_version(worker, db_file, work):
    """Mandatory rule (ruling of 2026-11-01). Without it, 1.5.0 would detach with pending changes
    (F-28), and 1.5.6/2.0 would reject the DETACH leaving the transaction aborted (F-29)."""
    attach(worker, db_file, RW)
    run(worker, "BEGIN")
    if work:
        run(worker, "INSERT INTO b.t VALUES (-1)")
    with pytest.raises(DetachError) as info:
        worker.detach("b").result(TIMEOUT)
    assert info.value.code is ErrorCode.DETACH_FAILED and info.value.detail == "open_transaction: ACTIVE"
    assert info.value.transaction is TransactionState.ACTIVE  # the DETACH never reached DuckDB: no abort
    run(worker, "COMMIT" if work else "ROLLBACK")
    expected = 1001 if work else 1000
    assert run(worker, "SELECT count(*) FROM b.t").rows == ((expected,),)
    worker.detach("b").result(TIMEOUT)  # without a transaction, it detaches


@pytest.mark.skipif(
    not EngineCapabilities.for_version(duckdb.__version__).interrupt_verified,
    reason="the transaction is aborted by interrupt(), not verified in this version (ADR-0007)",
)
def test_detach_is_blocked_by_an_aborted_transaction(worker, db_file):
    attach(worker, db_file, RW)
    run(worker, "BEGIN")
    run(worker, "INSERT INTO b.t VALUES (-1)")
    long_query = worker.submit(
        lambda h, t: h.execute("SELECT count(*) FROM range(5000000000) t(a) WHERE a % 7 = 3")
    )
    _wait_running(long_query)
    worker.cancel(long_query.op_id)  # an interrupt inside the transaction aborts it (F-32)
    with pytest.raises(OperationCancelledError):
        long_query.future.result(TIMEOUT)
    with pytest.raises(DetachError) as info:
        worker.detach("b").result(TIMEOUT)
    assert info.value.detail == "open_transaction: ABORTED"
    assert info.value.transaction is TransactionState.ABORTED
    run(worker, "ROLLBACK")
    assert run(worker, "SELECT count(*) FROM b.t").rows == ((1000,),)  # the INSERT was not committed


def _wait_running(handle, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if handle.future.running():
            time.sleep(0.3)
            return
        time.sleep(0.01)
    raise AssertionError("the operation did not start")


def test_fatal_error_during_detach_invalidates_the_session(db_file, monkeypatch):
    def fatal(handle, sql):
        raise duckdb.FatalException("FATAL Error: simulated")

    monkeypatch.setattr(engine_detach, "_execute_detach", fatal)
    w = SessionWorker()
    w.start().result(TIMEOUT)
    attach(w, db_file, RO)
    with pytest.raises(SessionInvalidatedError):
        w.detach("b").result(TIMEOUT)
    assert w.invalidation().result(TIMEOUT) is not None


def test_detach_after_close_fails_without_touching_duckdb(db_file):
    w = SessionWorker()
    w.start().result(TIMEOUT)
    w.close().result(TIMEOUT)
    with pytest.raises(SessionClosedError) as info:
        w.detach("b").result(TIMEOUT)
    assert info.value.code is ErrorCode.SESSION_CLOSED


def test_detach_invalidates_future_reads_of_that_alias(worker, db_file):
    """session-spec §6: «DETACH in the UI invalidates future reads of that alias»; no reconnection."""
    attach(worker, db_file, RO)
    assert run(worker, "SELECT count(*) FROM b.t").rows == ((1000,),)
    worker.detach("b").result(TIMEOUT)
    for sql in ("SELECT count(*) FROM b.t", "SELECT count(*) FROM b.main.t"):
        with pytest.raises(GeoDuckError) as info:
            run(worker, sql)
        assert info.value.code is ErrorCode.ENGINE_ERROR
    assert catalog(worker).get("b") is None  # still detached: nothing attached it again
