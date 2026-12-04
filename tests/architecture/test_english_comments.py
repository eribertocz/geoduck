# SPDX-License-Identifier: GPL-2.0-or-later
"""Comments and docstrings are in English (G12): the code is read by people from anywhere.

Texts shown to the user are not checked here: they are translated with the `.ts` catalog. Quoted names
(«…», `…`, "…", '…') are left out, so a comment can still name a Spanish label or value.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("geoduck", "tests", "tools")
#: Frequent Spanish words that are not English words: two in one text mark it as Spanish.
WORDS = re.compile(
    r"\b(que|los|las|del|para|una|con|cuando|porque|también|está|están|según|aquí|pero|nunca|siempre|desde"
    r"|hasta|sobre|entre|cada|donde|sus|como)\b",
    re.IGNORECASE,
)
#: A word with an accent or ñ (a lone «ñ» is an example character, not Spanish text).
ACCENTED = re.compile(r"\w*[áéíóúñ¿¡]\w*", re.IGNORECASE)
QUOTED = re.compile(r"«[^»]*»|`[^`]*`|\"[^\"]*\"|'[^']*'")


def _texts(path: Path) -> Iterator[tuple[int, str]]:
    source = path.read_text(encoding="utf-8")
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            yield token.start[0], token.string
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            docstring = ast.get_docstring(node, clean=False)
            if docstring:
                yield node.body[0].lineno, docstring


def _looks_spanish(text: str) -> bool:
    plain = QUOTED.sub("", text)
    accented = [word for word in ACCENTED.findall(plain) if len(word) > 1]
    return bool(accented) or len(WORDS.findall(plain)) >= 2


def test_comments_and_docstrings_are_in_english():
    found = [
        f"{path.relative_to(ROOT)}:{line}"
        for folder in FOLDERS
        for path in sorted((ROOT / folder).rglob("*.py"))
        if path != Path(__file__).resolve()
        for line, text in _texts(path)
        if _looks_spanish(text)
    ]
    assert found == []


def test_the_check_recognizes_spanish():
    assert _looks_spanish("# la capa se lee desde el archivo para que QGIS la muestre")
    assert _looks_spanish("Devuelve la extensión de la capa.")
    assert not _looks_spanish("# the layer «Add rows» is read from the file")
    assert not _looks_spanish("# Ñ is not folded in DuckDB")
