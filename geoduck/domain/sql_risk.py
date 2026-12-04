# SPDX-License-Identifier: GPL-2.0-or-later
"""Notices before running editor SQL (security.md §2 and §3; G11, `avisos-sql` mockup).

It is only UX, not a security policy: the statement type comes from DuckDB's parser; within that type the
text is checked, without comments or literals, to see whether a `WHERE` is missing or where an extension
comes from.
- Deletes or changes data with no way back: `DROP` of a table, view or schema; `TRUNCATE`; `DELETE` or
  `UPDATE` without `WHERE`.
- An extension that is not official DuckDB: `INSTALL … FROM <repository>` other than `core`, or
  `INSTALL` / `LOAD` of a file or an address.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from geoduck.domain.sql import SqlStatement


class RiskKind(str, Enum):
    DROP = "drop"
    TRUNCATE = "truncate"
    DELETE_ALL = "delete_all"
    UPDATE_ALL = "update_all"
    EXTENSION = "extension"

    @property
    def destructive(self) -> bool:
        return self is not RiskKind.EXTENSION


@dataclass(frozen=True)
class SqlRisk:
    kind: RiskKind
    #: The statement as the user wrote it.
    statement: str
    #: The affected table, view or schema, or the name (or path) of the extension.
    target: str


#: Official DuckDB repositories (`INSTALL x FROM core` is the same as `INSTALL x`).
OFFICIAL_REPOSITORIES = frozenset({"core", "core_nightly"})

_IDENT = r'(?:"(?:[^"]|"")*"|[\w$]+)(?:\s*\.\s*(?:"(?:[^"]|"")*"|[\w$]+))*'
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
_STRING = re.compile(r"'(?:[^']|'')*'")


def _code(text: str) -> tuple[str, list[str]]:
    """The text without comments and with each literal replaced by `'?'`; and the literals, in order."""
    literals: list[str] = []

    def keep(match: re.Match[str]) -> str:
        literals.append(match.group(0)[1:-1].replace("''", "'"))
        return "'?'"

    return _STRING.sub(keep, _COMMENT.sub(" ", text)), literals


def _name(code: str, after: str) -> str:
    found = re.search(after + r"\s+(?:IF\s+EXISTS\s+)?(" + _IDENT + ")", code, re.IGNORECASE)
    return re.sub(r"\s*\.\s*", ".", found.group(1)) if found else ""


def risk_of(statement: SqlStatement) -> SqlRisk | None:
    """The notice the statement calls for, or None if it runs without asking."""
    code, literals = _code(statement.text)
    check = {"DROP": _drop_risk, "DELETE": _delete_risk, "UPDATE": _update_risk}.get(statement.type.upper())
    if check is not None:
        return check(statement.text, code)
    if statement.type.upper() == "LOAD":
        return _extension_risk(statement.text, code, literals)
    return None


def _has_where(code: str) -> bool:
    return re.search(r"\bWHERE\b", code, re.IGNORECASE) is not None


def _drop_risk(text: str, code: str) -> SqlRisk | None:
    match = re.match(r"\s*DROP\s+(TABLE|VIEW|SCHEMA)\b", code, re.IGNORECASE)
    return SqlRisk(RiskKind.DROP, text, _name(code, r"\b" + match.group(1))) if match else None


def _delete_risk(text: str, code: str) -> SqlRisk | None:
    if code.lstrip().upper().startswith("TRUNCATE"):
        return SqlRisk(RiskKind.TRUNCATE, text, _name(code, r"\bTRUNCATE(?:\s+TABLE)?"))
    return None if _has_where(code) else SqlRisk(RiskKind.DELETE_ALL, text, _name(code, r"\bDELETE\s+FROM"))


def _update_risk(text: str, code: str) -> SqlRisk | None:
    return None if _has_where(code) else SqlRisk(RiskKind.UPDATE_ALL, text, _name(code, r"\bUPDATE"))


def _extension_risk(text: str, code: str, literals: list[str]) -> SqlRisk | None:
    install = re.match(
        r"\s*(?:FORCE\s+)?INSTALL\s+('\?'|" + _IDENT + r")(?:\s+FROM\s+('\?'|[\w$]+))?", code, re.I
    )
    if install is not None:
        target = literals[0] if install.group(1) == "'?'" and literals else install.group(1).strip('"')
        source = install.group(2)
        if install.group(1) == "'?'":  # a file or an address
            return SqlRisk(RiskKind.EXTENSION, text, target)
        if source is None or source.lower() in OFFICIAL_REPOSITORIES:
            return None
        return SqlRisk(RiskKind.EXTENSION, text, target)
    load = re.match(r"\s*LOAD\s+'\?'", code, re.IGNORECASE)
    if load is not None and literals:  # load from a file
        return SqlRisk(RiskKind.EXTENSION, text, literals[0])
    return None


def extension_name(target: str) -> str:
    """The name with which «do not ask again about …» is remembered: without folder or file extension."""
    base = re.split(r"[\\/]", target)[-1]
    return base.split(".")[0].lower() or target.lower()
