# SPDX-License-Identifier: GPL-2.0-or-later
"""Transaction tracking, COMMIT, ROLLBACK and safe recovery against real DuckDB (G1 step 6,
GD-SES-005, AT-SES-005; ADR-0007 items 5 and 6). Matrix 1.5.0 / 1.5.x / 2.x.

In G1 GeoDuck does not run user SQL; the tests open transactions with SQL straight on the worker, as the
G2 editor will.
"""

from __future__ import annotations

import time

import duckdb
import pytest

from geoduck.domain.errors import ErrorCode, GeoDuckError, OperationCancelledError, TransactionError
from geoduck.domain.transaction import TransactionState as T
from geoduck.engine.compat import EngineCapabilities
from geoduck.engine.worker import SessionWorker

pytestmark = pytest.mark.engine

TIMEOUT = 30
LONG_QUERY = "SELECT count(*) FROM range(5000000000) t(a) WHERE a % 7 = 3"
needs_verified_interrupt = pytest.mark.skipif(
    not EngineCapabilities.for_version(duckdb.__version__).interrupt_verified,
    reason=f"interrupt() no verified for DuckDB {duckdb.__version__} (ADR-0007)",
)


@pytest.fixture
def worker():
    w = SessionWorker()
    w.start().result(TIMEOUT)
    yield w
    w.close().result(TIMEOUT)


def run(worker, sql):
    return worker.submit(lambda h, t: h.execute(sql)).future.result(TIMEOUT)


def state(worker):
    return worker.transaction_state().result(TIMEOUT)


def count(worker, table):
    return run(worker, f"SELECT count(*) FROM {table}").rows[0][0]


def tables(worker):
    return {r[0] for r in run(worker, "SELECT table_name FROM duckdb_tables()").rows}


def abort(worker):
    """Leaves the transaction aborted in every version: an interrupt inside it (F-32)."""
    long_query = worker.submit(lambda h, t: h.execute(LONG_QUERY))
    deadline = time.monotonic() + 5
    while not long_query.future.running() and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.3)
    worker.cancel(long_query.op_id)
    with pytest.raises(OperationCancelledError) as info:
        long_query.future.result(TIMEOUT)
    return info.value


# -- tracking -------------------------------------------------------------------------------------


def test_probe_follows_the_real_state_without_changing_it(worker):
    assert state(worker) is T.NONE
    run(worker, "BEGIN")
    assert state(worker) is T.ACTIVE
    run(worker, "CREATE TABLE x AS SELECT 1 AS a")
    assert state(worker) is T.ACTIVE  # checking neither aborts nor closes the transaction (F-30)
    run(worker, "COMMIT")
    assert state(worker) is T.NONE and "x" in tables(worker)


@needs_verified_interrupt
def test_cancel_inside_a_transaction_is_reported_as_aborted_not_invalidated(worker):
    """ADR-0007 items 5 and 6. Before, the SELECT 1 check failed with the transaction aborted and the
    session was invalidated for no reason."""
    run(worker, "BEGIN")
    run(worker, "CREATE TABLE x AS SELECT 1 AS a")
    cancelled = abort(worker)
    assert cancelled.transaction is T.ABORTED
    assert not worker.invalidation().done()  # the connection answers: no invalidation
    assert state(worker) is T.ABORTED


def test_error_carries_the_transaction_state(worker):
    run(worker, "BEGIN")
    with pytest.raises(GeoDuckError) as info:
        run(worker, "SELECT * FROM no_exists")
    # 2.0 aborts the transaction with a catalog error; 1.5.x does not (F-33)
    expected = T.ABORTED if duckdb.__version__.startswith("2.") else T.ACTIVE
    assert info.value.transaction is expected


@needs_verified_interrupt
def test_statements_in_an_aborted_transaction_are_transaction_aborted(worker):
    run(worker, "BEGIN")
    abort(worker)
    with pytest.raises(GeoDuckError) as info:
        run(worker, "SELECT 1")
    assert info.value.code is ErrorCode.TRANSACTION_ABORTED


# -- COMMIT ---------------------------------------------------------------------------------------


def test_commit_persists_and_returns_to_autocommit(worker):
    run(worker, "BEGIN")
    run(worker, "CREATE TABLE x AS SELECT range AS a FROM range(5)")
    assert worker.commit().result(TIMEOUT) is T.NONE
    assert count(worker, "x") == 5 and state(worker) is T.NONE


def test_commit_without_transaction_is_rejected(worker):
    with pytest.raises(TransactionError) as info:
        worker.commit().result(TIMEOUT)
    assert info.value.code is ErrorCode.INVALID_ARGUMENT


@needs_verified_interrupt
def test_commit_of_an_aborted_transaction_is_never_sent(worker):
    """F-07: DuckDB would answer OK to the COMMIT and roll back silently. GeoDuck rejects it first."""
    run(worker, "BEGIN")
    run(worker, "CREATE TABLE x AS SELECT 1 AS a")
    abort(worker)
    with pytest.raises(TransactionError) as info:
        worker.commit().result(TIMEOUT)
    assert info.value.code is ErrorCode.TRANSACTION_ABORTED
    assert state(worker) is T.ABORTED  # still aborted: the user decides to roll back
    assert worker.rollback().result(TIMEOUT) is T.NONE
    assert "x" not in tables(worker)


# -- ROLLBACK ------------------------------------------------------------------------------------


def test_rollback_discards_changes(worker):
    run(worker, "CREATE TABLE x AS SELECT 1 AS a")
    run(worker, "BEGIN")
    run(worker, "INSERT INTO x VALUES (2)")
    run(worker, "CREATE TEMP TABLE tmp AS SELECT 1 AS a")
    assert worker.rollback().result(TIMEOUT) is T.NONE
    assert count(worker, "x") == 1 and "tmp" not in tables(worker)


@needs_verified_interrupt
def test_rollback_recovers_an_aborted_transaction(worker):
    run(worker, "BEGIN")
    abort(worker)
    assert worker.rollback().result(TIMEOUT) is T.NONE
    assert run(worker, "SELECT 42").rows == ((42,),)  # the connection is usable again


def test_rollback_without_transaction_is_rejected(worker):
    with pytest.raises(TransactionError) as info:
        worker.rollback().result(TIMEOUT)
    assert info.value.code is ErrorCode.INVALID_ARGUMENT


# -- session consistency (GD-SES-005) -------------------------------------------------------------


def test_use_temporaries_and_settings_persist_across_operations(worker, tmp_path):
    path = str(tmp_path / "x.duckdb")
    duckdb.connect(path).close()
    run(worker, f"ATTACH '{path}' AS x")
    run(worker, "USE x")
    run(worker, "CREATE TEMP TABLE t AS SELECT 1 AS a")
    run(worker, "SET threads = 1")
    assert run(worker, "SELECT current_database()").rows == (("x",),)
    assert count(worker, "t") == 1
    assert run(worker, "SELECT current_setting('threads')").rows == ((1,),)
    run(worker, "USE memory")
    run(worker, "DETACH x")


def test_a_new_session_starts_clean():
    first = SessionWorker()
    first.start().result(TIMEOUT)
    run(first, "CREATE TEMP TABLE t AS SELECT 1 AS a")
    run(first, "BEGIN")
    first.close().result(TIMEOUT)
    second = SessionWorker()
    second.start().result(TIMEOUT)
    try:
        assert state(second) is T.NONE and "t" not in tables(second)
    finally:
        second.close().result(TIMEOUT)


# -- regression: the check matches an independent truth -------------------------------------------

_SCENARIOS = {
    "start": [],
    "BEGIN": ["BEGIN"],
    "BEGIN with write": ["BEGIN", "INSERT INTO x VALUES (1)"],
    "BEGIN y COMMIT": ["BEGIN", "INSERT INTO x VALUES (1)", "COMMIT"],
    "BEGIN y ROLLBACK": ["BEGIN", "INSERT INTO x VALUES (1)", "ROLLBACK"],
    "error en autocommit": ["!SELECT * FROM no_exists"],
    "constraint in autocommit": ["!INSERT INTO u VALUES (1)"],
    "catalog error in transaction": ["BEGIN", "!SELECT * FROM no_exists"],
    "constraint in transaction": ["BEGIN", "!INSERT INTO u VALUES (1)"],
    "error y ROLLBACK": ["BEGIN", "!INSERT INTO u VALUES (1)", "ROLLBACK"],
    "error y COMMIT direct": ["BEGIN", "!INSERT INTO u VALUES (1)", "COMMIT"],
    "cancellation in autocommit": ["@cancel"],
    "cancellation in transaction": ["BEGIN", "@cancel"],
    "cancellation and ROLLBACK": ["BEGIN", "@cancel", "ROLLBACK"],
    "cancellation and direct COMMIT": ["BEGIN", "@cancel", "COMMIT"],
    "COMMIT without transaction": ["!COMMIT"],
    "ROLLBACK without transaction": ["!ROLLBACK"],
    "BEGIN anidado": ["BEGIN", "!BEGIN"],
    "transaction after another": ["BEGIN", "COMMIT", "BEGIN"],
}


def _truth(worker):
    """Real state without txid_current(): a statement fails if it is aborted; ROLLBACK fails if there is no
    transaction. It is destructive, so it is applied after the check."""
    try:
        run(worker, "SELECT 1")
    except GeoDuckError as exc:
        assert exc.code is ErrorCode.TRANSACTION_ABORTED
        return T.ABORTED
    try:
        run(worker, "ROLLBACK")
    except GeoDuckError as exc:
        assert "no transaction is active" in exc.message
        return T.NONE
    return T.ACTIVE


@pytest.mark.parametrize("steps", list(_SCENARIOS.values()), ids=list(_SCENARIOS))
def test_probe_has_no_false_positives_or_negatives(steps):
    """Review of #43: after COMMIT, ROLLBACK, errors and cancellations, in 1.5.0, 1.5.6 and 2.0.0, the
    check always matches the truth, is stable and neither changes the state nor invalidates the session."""
    if "@cancel" in steps and not EngineCapabilities.for_version(duckdb.__version__).interrupt_verified:
        pytest.skip("interrupt() not verified in this version (ADR-0007)")
    w = SessionWorker()
    w.start().result(TIMEOUT)
    try:
        run(w, "CREATE TABLE x (a INT)")
        run(w, "CREATE TABLE u (a INT PRIMARY KEY)")
        run(w, "INSERT INTO u VALUES (1)")
        for step in steps:
            if step == "@cancel":
                abort(w)
            elif step.startswith("!"):
                with pytest.raises(GeoDuckError):
                    run(w, step[1:])
            else:
                run(w, step)
        probes = [state(w) for _ in range(3)]
        assert not w.invalidation().done()
        assert probes == [_truth(w)] * 3
    finally:
        w.close().result(TIMEOUT)


# -- closing: roll back what is pending, never commit (decision of 2026-11-01) ---------------------


def _spy_statements(monkeypatch):
    from geoduck.engine.worker import ConnectionHandle

    sent: list[str] = []
    original = ConnectionHandle.execute

    def execute(self, sql, parameters=None, *, max_rows=200):
        sent.append(sql.strip().upper())
        return original(self, sql, parameters, max_rows=max_rows)

    monkeypatch.setattr(ConnectionHandle, "execute", execute)
    return sent


@pytest.mark.parametrize("aborted", [False, True])
def test_close_rolls_back_a_pending_transaction_and_never_commits(tmp_path, monkeypatch, aborted, caplog):
    if aborted and not EngineCapabilities.for_version(duckdb.__version__).interrupt_verified:
        pytest.skip("interrupt() not verified in this version (ADR-0007)")
    path = str(tmp_path / "x.duckdb")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    con.close()
    sent = _spy_statements(monkeypatch)
    w = SessionWorker()
    w.start().result(TIMEOUT)
    run(w, f"ATTACH '{path}' AS d")
    run(w, "BEGIN")
    run(w, "INSERT INTO d.t VALUES (2)")
    if aborted:
        abort(w)
    with caplog.at_level("WARNING", logger="geoduck.engine"):
        w.close().result(TIMEOUT)
    assert "ROLLBACK" in sent and "COMMIT" not in sent
    assert "A pending transaction was rolled back" in caplog.text
    check = duckdb.connect(path, read_only=True)
    assert check.execute("SELECT a FROM t").fetchall() == [(1,)]
    check.close()


def test_close_without_transaction_sends_no_rollback(monkeypatch):
    sent = _spy_statements(monkeypatch)
    w = SessionWorker()
    w.start().result(TIMEOUT)
    run(w, "CREATE TABLE t AS SELECT 1 AS a")
    w.close().result(TIMEOUT)
    assert "ROLLBACK" not in sent and "COMMIT" not in sent
