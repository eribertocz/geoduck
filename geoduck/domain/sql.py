# SPDX-License-Identifier: GPL-2.0-or-later
"""Execution model of user SQL (G2; spec/specs/sql-editor-spec.md §2–§4, ADR-0004).

Pure: no DuckDB. The engine splits the script with the official parser and returns these records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from geoduck.domain.errors import ErrorCode
from geoduck.domain.i18n import tr
from geoduck.domain.transaction import TransactionState

#: Preview: a fixed 20 rows, without a selector: it is only a preview; «Load» and
#: «Export» use the whole query. The engine also accepts the sizes of `PREVIEW_LIMITS`,
#: which bound the caller's memory (sql-editor-spec §4).
DEFAULT_PREVIEW_LIMIT = 20
PREVIEW_LIMITS = (20, 50, 100, 200, 1000)  # 100: the page of the query tab (G9)

#: DuckDB statement types that only read. They are the only ones that can be repeated to load the whole
#: result into QGIS (GD-SQL-006); all others change, or can change, structure, data or state.
_READ_TYPES = frozenset({"SELECT"})
_PLAN_TYPES = frozenset({"EXPLAIN"})


class OutputKind(str, Enum):
    """sql-editor-spec §3."""

    STATUS = "STATUS"
    TABULAR = "TABULAR"
    MUTATION_ROWS = "MUTATION_ROWS"
    PLAN = "PLAN"


class StatementStatus(str, Enum):
    OK = "OK"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    #: Not run because an earlier statement failed or was cancelled (sql-editor-spec §2).
    SKIPPED = "SKIPPED"


class RunScope(str, Enum):
    """GD-SQL-004: what runs."""

    CURRENT = "CURRENT"
    SELECTION = "SELECTION"
    ALL = "ALL"


@dataclass(frozen=True)
class SqlStatement:
    """A statement as DuckDB's parser delimits it, with its range in the editor text."""

    index: int
    #: Type given by DuckDB's parser (`SELECT`, `INSERT`, `CREATE`, `TRANSACTION`, …); never the first
    #: word of the text (a `WITH` can come before an `INSERT`).
    type: str
    text: str
    #: Offsets in characters within the whole editor text: [start, end).
    start: int
    end: int

    @property
    def is_read(self) -> bool:
        return self.type in _READ_TYPES

    @property
    def is_plan(self) -> bool:
        return self.type in _PLAN_TYPES

    @property
    def replayable(self) -> bool:
        """GD-SQL-006: only a read can run again to load its whole result. Never DDL, DML (with or without
        `RETURNING`), `ATTACH`/`DETACH`, transactions or configuration."""
        return self.is_read

    @property
    def may_change_state(self) -> bool:
        """Decision of 2026-11-01: any statement that is not a read or a plan can change structure, data or
        session state (conservative invalidation of previews)."""
        return not (self.is_read or self.is_plan)


@dataclass(frozen=True)
class Preview:
    """Bounded preview: never the whole result (sql-editor-spec §4)."""

    columns: tuple[str, ...]
    types: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    #: There were more rows than the limit; they are not counted (no automatic `COUNT(*)`).
    truncated: bool
    limit: int


@dataclass(frozen=True)
class StatementResult:
    statement: SqlStatement
    status: StatementStatus
    output: OutputKind | None = None
    duration_ms: float = 0.0
    message: str = ""
    preview: Preview | None = None
    error_code: ErrorCode | None = None
    #: Position of the error in the editor text (characters), if DuckDB gives it (F-39).
    error_offset: int | None = None
    #: DuckDB's error class (`BinderException`…) and its full message, for the card (#145).
    error_kind: str = ""
    error_detail: str = ""
    #: Transaction state checked after the statement (decision of 2026-11-01).
    transaction: TransactionState | None = None
    #: Database in use when it ran (G7): «Load into QGIS» repeats the query in this database, even if
    #: another cell changed the database in use afterwards. Only for results with a preview.
    database: str | None = None


@dataclass(frozen=True)
class ScriptRun:
    run_id: int
    scope: RunScope
    results: tuple[StatementResult, ...]
    #: Syntax error that prevented running anything (F-38).
    parse_error: str = ""
    parse_error_offset: int | None = None
    #: Full message of the syntax error (the card, #145).
    parse_error_detail: str = ""
    #: Database in use at the end (G7: the cell's, or the one set by a `USE` written in it); `None` if it
    #: could not be read.
    current_database: str | None = None

    @property
    def failed(self) -> bool:
        return bool(self.parse_error) or any(
            r.status in (StatementStatus.FAILED, StatementStatus.CANCELLED) for r in self.results
        )

    @property
    def last_transaction(self) -> TransactionState | None:
        known = [r.transaction for r in self.results if r.transaction is not None]
        return known[-1] if known else None


def statement_at(statements: tuple[SqlStatement, ...], offset: int) -> SqlStatement | None:
    """«Current» statement for the cursor: the one containing it; if it is between two, the earlier one."""
    chosen = None
    for st in statements:
        if st.start <= offset:
            chosen = st
        if st.start <= offset < st.end:
            return st
    return chosen or (statements[0] if statements else None)


_LINE = re.compile(r"^LINE (\d+): (.*)$")


def error_offset_in(text: str, message: str) -> int | None:
    """Offset in `text` that DuckDB points to with `LINE n:` and `^` (F-39), or `None` if it cannot be
    determined safely (for example, if DuckDB cut the line with «...»)."""
    lines = message.splitlines()
    for i, line in enumerate(lines[:-1]):
        m = _LINE.match(line)
        if not m:
            continue
        caret = lines[i + 1]
        column = caret.find("^") - (len(line) - len(m.group(2)))
        snippet = m.group(2)
        if column < 0 or snippet.startswith("..."):
            return None
        text_lines = text.split("\n")
        number = int(m.group(1)) - 1
        if number >= len(text_lines) or not text_lines[number].startswith(snippet.rstrip(".")[:column]):
            return None
        return sum(len(t) + 1 for t in text_lines[:number]) + column
    return None


_QUOTED_IN_MESSAGE = re.compile(r'"((?:[^"]|"")+)"')
_TOKEN_AT = re.compile(r'"(?:[^"]|"")*"?|\'(?:[^\']|\'\')*\'?|[\w$]+|\S')


def error_token(text: str, offset: int | None, message: str) -> str:
    """The word of the error in `text` (#139): «near «zona»». First the one DuckDB names in quotes in its
    message («at or near "zona"», «column "kwhh"»), if it is right at `offset`; otherwise the token starting
    at `offset` (an identifier, a quoted string or a symbol). Empty if there is no place."""
    if offset is None or not 0 <= offset < len(text):
        return ""
    first = message.split("\n", 1)[0]
    for quoted in _QUOTED_IN_MESSAGE.findall(first):
        word = str(quoted).replace('""', '"')
        if word and text.startswith(word, offset):
            return word
    match = _TOKEN_AT.match(text, offset)
    return str(match.group(0)) if match else ""


# -- result titles -------------------------------------------------------------------------

_TITLE_MAX = 28
_COMMENT = re.compile(r"^\s*--\s*(.+?)\s*$")
_IDENT = r'(?:"(?:[^"]|"")+"|[A-Za-z_À-￿][\w$À-￿]*)'
_QUALIFIED = rf"({_IDENT}(?:\s*\.\s*{_IDENT})*)"
_FROM = re.compile(rf"\bFROM\s+{_QUALIFIED}", re.IGNORECASE)
_DML_TARGET = re.compile(
    rf"\b(INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM)\s+{_QUALIFIED}", re.IGNORECASE
)
_ONLY_COUNT = re.compile(
    r"^\s*(?:WITH\b.*?\)\s*)?SELECT\s+COUNT\s*\(\s*\*?\s*\)(?:\s+(?:AS\s+)?\w+)?\s+FROM\b", re.I | re.S
)
_SINGLE_ALIAS = re.compile(r"^\s*SELECT\s+[^,]+?\s+AS\s+(" + _IDENT + r")\s*;?\s*$", re.I | re.S)
_STRINGS = re.compile(r"'(?:[^']|'')*'|\$\$.*?\$\$", re.S)
_COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def explicit_title(editor_text: str, statement: SqlStatement) -> str | None:
    """Explicit name: a `-- …` comment on the line right before the statement code (without a blank line
    between them). In 1.5.x that comment is part of the statement text (F-35); in 2.0 it stays before it:
    it is looked up in the editor text."""
    offset = statement.start
    for line in statement.text.split("\n"):
        if line.strip() and not _COMMENT.match(line):
            offset += len(line) - len(line.lstrip())
            break
        offset += len(line) + 1
    line_start = editor_text.rfind("\n", 0, offset) + 1
    if editor_text[line_start:offset].strip():
        return None  # code before it on the same line: the comment above is not about this statement
    above_end = line_start - 1
    if above_end < 0:
        return None
    above = editor_text[editor_text.rfind("\n", 0, above_end) + 1 : above_end]
    match = _COMMENT.match(above)
    return _short(match.group(1)) if match else None


def automatic_title(statement: SqlStatement) -> str:
    """Readable name deduced from the SQL, without running anything: «Productos», «Total productos», «Plan
    ventas»…"""
    sql = _COMMENTS.sub(" ", _STRINGS.sub("''", statement.text)).strip()
    if statement.type in {"INSERT", "UPDATE", "DELETE"}:
        target = _DML_TARGET.search(sql)
        verb = {"INSERT": tr("Inserted into"), "UPDATE": tr("Updated in"), "DELETE": tr("Deleted from")}[
            statement.type
        ]
        return _short(f"{verb} {_humanize(target.group(2), lower=True)}" if target else verb)
    if statement.is_plan:
        source = _FROM.search(sql)
        plan = tr("Plan")
        return _short(f"{plan} {_humanize(source.group(1), lower=True)}" if source else plan)
    if not statement.is_read:
        return _short(_command_title(statement.type, sql))  # CREATE … AS SELECT … FROM x does not read x
    source = _FROM.search(sql)
    if source:
        name = _humanize(source.group(1))
        total = tr("Total")
        return _short(f"{total} {name[:1].lower() + name[1:]}" if _ONLY_COUNT.match(sql) else name)
    alias = _SINGLE_ALIAS.match(sql)
    if alias:
        return _short(_humanize(alias.group(1)))
    return tr("Result")


_DDL_OBJECT = re.compile(
    r"^\s*(CREATE|DROP|ALTER)\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?"
    r"(?:TABLE|VIEW|SCHEMA|MACRO|FUNCTION|SEQUENCE|INDEX|TYPE|SECRET)?\s*"
    rf"(?:IF\s+(?:NOT\s+)?EXISTS\s+)?{_QUALIFIED}",
    re.IGNORECASE,
)
_ATTACH_ALIAS = re.compile(rf"\bAS\s+{_QUALIFIED}", re.IGNORECASE)
_DETACH_NAME = re.compile(rf"^\s*DETACH\s+(?:DATABASE\s+)?(?:IF\s+EXISTS\s+)?{_QUALIFIED}", re.IGNORECASE)
_FIRST_WORDS = re.compile(r"^\s*(\w+(?:\s+\w+)?)")


def _command_title(kind: str, sql: str) -> str:
    """Statements without a data result: verb and object («Crear productos», «Adjuntar comercial»)."""
    verbs = {"CREATE": tr("Create"), "DROP": tr("Drop"), "ALTER": tr("Alter")}
    ddl = _DDL_OBJECT.match(sql)
    if ddl and kind in {"CREATE", "DROP", "ALTER"}:
        return f"{verbs[ddl.group(1).upper()]} {_humanize(ddl.group(2), lower=True)}"
    if kind == "ATTACH":
        alias = _ATTACH_ALIAS.search(sql)
        attach = tr("Attach")
        return f"{attach} {_humanize(alias.group(1), lower=True)}" if alias else attach
    if kind == "DETACH":
        name = _DETACH_NAME.match(sql)
        detach = tr("Detach")
        return f"{detach} {_humanize(name.group(1), lower=True)}" if name else detach
    if kind in {"TRANSACTION", "SET", "PRAGMA", "VARIABLE_SET"}:
        words = _FIRST_WORDS.match(sql)
        return words.group(1).upper() if words else kind
    return kind.capitalize()


def result_title(editor_text: str, statement: SqlStatement) -> str:
    return explicit_title(editor_text, statement) or automatic_title(statement)


def _humanize(qualified: str, *, lower: bool = False) -> str:
    last = re.split(r"\s*\.\s*(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", qualified)[-1]
    if last.startswith('"'):
        return last[1:-1].replace('""', '"')  # quoted identifier: kept as it is
    words = last.replace("_", " ").strip()
    if lower:
        return words.lower()
    return words[:1].upper() + words[1:].lower()


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _TITLE_MAX else text[: _TITLE_MAX - 1].rstrip() + "…"


_COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
_DETACH_TARGET = re.compile(
    r'^\s*DETACH\s+(?:DATABASE\s+)?(?:IF\s+EXISTS\s+)?(?:"(?P<quoted>(?:[^"]|"")+)"|(?P<bare>[^\s;"]+))',
    re.IGNORECASE,
)


def detach_target(statement: SqlStatement) -> str | None:
    """Database detached by a real `DETACH` statement (DuckDB parser type), or None if it is not one.

    It is decided by the statement type, never by the text: a `DETACH` inside a string or a comment does
    not count (qgis-bridge-spec §5.5). If the name cannot be read, it returns "" (unknown).
    """
    if statement.type != "DETACH":
        return None
    match = _DETACH_TARGET.match(_COMMENTS.sub(" ", statement.text))
    if match is None:
        return ""
    if match["quoted"] is not None:
        return match["quoted"].replace('""', '"')
    return str(match["bare"])
