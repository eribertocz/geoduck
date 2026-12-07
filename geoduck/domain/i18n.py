# SPDX-License-Identifier: GPL-2.0-or-later
"""Translation of GeoDuck's texts (G6 · E4, GD-I18N-001, issue #68; ui-ux-spec §5).

The texts in the code are in English; Spanish is in the Qt Linguist catalog `geoduck/i18n/geoduck_es.ts`.
GeoDuck reads it with the standard library (`load_catalog`) and translates with a dictionary, without
calling Qt: so it translates the same way from the engine thread, where calling Qt is not safe (F-107).
The interface chooses the catalog at start (`geoduck.ui.i18n.install`), before importing the rest of the
interface. Without a catalog, texts come out in English, never empty. This module does not depend on Qt
(ADR-0010).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Callable
from pathlib import Path

#: Context of the texts in the Qt catalog.
CONTEXT = "GeoDuck"

_translate: Callable[[str], str] | None = None


def set_translator(translate: Callable[[str], str] | None) -> None:
    """Installs the function that translates a text (`None`: no translation, in English)."""
    global _translate  # noqa: PLW0603 - a single translator for the whole plugin
    _translate = translate


def get_translator() -> Callable[[str], str] | None:
    return _translate


def tr(text: str) -> str:
    """The text in the QGIS language; if there is no translation, the text in English."""
    if _translate is None:
        return text
    return _translate(text) or text


def load_catalog(path: Path) -> dict[str, str]:
    """English text → translation, from a Qt Linguist `.ts` (unfinished ones are not used)."""
    catalog: dict[str, str] = {}
    for message in ET.parse(path).getroot().iter("message"):  # nosec B314
        translation = message.find("translation")
        if (
            translation is None
            or translation.get("type") in ("unfinished", "obsolete")
            or not translation.text
        ):
            continue
        catalog[message.findtext("source") or ""] = translation.text
    return catalog


#: Language of numbers (#149): «1 000 000 · 3,4» in Spanish, «1,000,000 · 3.4» in English.
_language = "en"


def set_language(language: str) -> None:
    """The QGIS language in use (`es`, `en`…): decides how numbers are written."""
    global _language  # noqa: PLW0603 - a single language for the whole plugin
    _language = language or "en"


def get_language() -> str:
    return _language


def number(value: int) -> str:
    """An integer with a thousands separator: «1 000 000» (Spanish) or «1,000,000» (English)."""
    text = f"{value:,}"
    return text.replace(",", " ") if _language == "es" else text


def decimal(value: float, digits: int = 1) -> str:
    """A decimal: «3,4» (Spanish) or «3.4» (English), with a thousands separator if needed."""
    text = f"{value:,.{digits}f}"
    if _language == "es":
        return text.replace(",", " ").replace(".", ",")
    return text


def rows(count: int) -> str:
    """«1 row», «1 000 000 rows» (#149: never «1 rows»)."""
    return tr("1 row") if count == 1 else tr("{0} rows").format(number(count))


def N_(text: str) -> str:  # noqa: N802 - gettext/Qt convention to mark without translating yet
    """Marks a text for the catalog without translating it here (constants translated when used)."""
    return text
