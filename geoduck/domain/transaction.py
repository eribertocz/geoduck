# SPDX-License-Identifier: GPL-2.0-or-later
"""Transaction state of the session (G1 step 6, GD-SES-005; ADR-0007 items 5 and 6)."""

from __future__ import annotations

from enum import Enum


class TransactionState(str, Enum):
    #: Autocommit mode: there is no explicit transaction.
    NONE = "NONE"
    #: Explicit transaction open and usable.
    ACTIVE = "ACTIVE"
    #: Aborted transaction: only `ROLLBACK` is accepted. A `COMMIT` would roll back without notice (F-07).
    ABORTED = "ABORTED"

    @property
    def is_open(self) -> bool:
        return self is not TransactionState.NONE


class CloseChoice(str, Enum):
    """User's decision when closing with an open transaction (session-spec §2, CloseSession)."""

    COMMIT = "COMMIT"
    ROLLBACK = "ROLLBACK"
    #: Cancel closing: the session stays open and the transaction is not changed.
    CANCEL = "CANCEL"
