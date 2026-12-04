# SPDX-License-Identifier: GPL-2.0-or-later
"""Interface language (G6 · E4, GD-I18N-001, issue #68; ui-ux-spec §5).

The language is QGIS's: with QGIS in Spanish `geoduck/i18n/geoduck_es.ts` is used; in any other language,
the English texts in the code. GeoDuck has no language option of its own and does not change QGIS's. It
does not install a `QTranslator` (F-106, F-107): it translates with a dictionary, also from the engine
thread.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from qgis.core import QgsApplication

from geoduck.domain.i18n import (
    CONTEXT,
    N_,
    get_language,
    get_translator,
    load_catalog,
    set_language,
    set_translator,
    tr,
)

__all__ = ["CONTEXT", "N_", "install", "language", "tr", "uninstall"]

#: Languages with a catalog, besides the code's English.
TRANSLATIONS = ("es",)
FOLDER = Path(__file__).resolve().parent.parent / "i18n"

#: Text translator in place before `install` (restored when GeoDuck unloads).
_previous: list[tuple[Callable[[str], str] | None, str]] = []


def language() -> str:
    """QGIS language (`es`, `en`, …): QGIS's «Language» option, or the system's."""
    locale = QgsApplication.locale() or "en"
    return locale.replace("-", "_").split("_")[0].lower()


def install() -> str:
    """Translates GeoDuck into the QGIS language if there is a catalog; returns the language used. Called when
    the plugin loads, before importing the interface (module texts are translated on import)."""
    _previous.append((get_translator(), get_language()))
    lang = language()
    path = FOLDER / f"geoduck_{lang}.ts"
    if lang in TRANSLATIONS and path.is_file():
        catalog = load_catalog(path)
        set_translator(lambda text: catalog.get(text, text))
        set_language(lang)
        return lang
    set_translator(None)
    set_language(lang)  # no catalog: English texts; numbers, as in English
    return "en"


def uninstall() -> None:
    """When GeoDuck unloads, the previous translator comes back."""
    if _previous:
        translator, lang = _previous.pop()
        set_translator(translator)
        set_language(lang)
