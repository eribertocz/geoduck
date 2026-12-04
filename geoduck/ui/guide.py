# SPDX-License-Identifier: GPL-2.0-or-later
"""The user guide (#150; mockup `150`): it ships inside the plugin and opens in the browser, also offline,
in English.

`tools/build_guide.py` builds it into `geoduck/guide/en/<page>.html` from `docs/guide/en/`.
"""

from __future__ import annotations

from pathlib import Path

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices

FOLDER = Path(__file__).resolve().parent.parent / "guide"

#: The pages GeoDuck opens.
START = "index"
SHORTCUTS = "shortcuts"
WHATS_NEW = "whats-new"
REPORT = "report-a-problem"
ERRORS = "errors"
EXPLORE_TABLE = "explore-table"
SQL_EDITOR = "sql-editor"
PERFORMANCE = "performance"

#: Engine error class → section of «Frequent errors» (the card carries «More information»).
ERROR_SECTIONS = {
    "Catalog Error": "not-found",
    "Binder Error": "not-found",
    "Parser Error": "syntax",
    "Syntax Error": "syntax",
    "Conversion Error": "conversion",
    "IO Error": "files",
    "Out of Memory Error": "memory",
    "Constraint Error": "constraint",
    "TransactionContext Error": "transaction",
}


def guide_language() -> str:
    return "en"


def page_path(page: str, lang: str | None = None) -> Path:
    return FOLDER / (lang or guide_language()) / f"{page}.html"


def available() -> bool:
    """Whether this installation has the guide (the ZIP always; a development copy, once built)."""
    return page_path(START).is_file()


def page_url(page: str, section: str = "") -> QUrl | None:
    """The address of a page (and its section), or None if the guide is missing."""
    path = page_path(page)
    if not path.is_file():
        return None
    url = QUrl.fromLocalFile(str(path))
    if section:
        url.setFragment(section)
    return url


def open_page(page: str = START, section: str = "") -> bool:
    """Opens the page in the system browser. False if the guide is not in this installation."""
    url = page_url(page, section)
    return url is not None and QDesktopServices.openUrl(url)
