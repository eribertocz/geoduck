# SPDX-License-Identifier: GPL-2.0-or-later
"""Builds the user guide (#150), in English, inside the plugin.

    python tools/build_guide.py [--check]

Source: `docs/guide/en/*.md` and `docs/guide/assets/`.
Output: `geoduck/guide/<language>/<page>.html`, which GeoDuck opens in the browser, also offline (MkDocs
Material with `offline`: serverless search and no web fonts). `--strict`: a broken link or anchor, or a
missing image, stops the build. `--check` only checks the source (without MkDocs).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "guide"
OUT = ROOT / "geoduck" / "guide"
LANGUAGES = ("en",)

#: The pages, in order, with their menu title: (section, [(page, title)]).
NAV: list[tuple[str | None, list[tuple[str, str]]]] = [
    (None, [("index", "Start here"), ("concepts", "Concepts")]),
    (
        "How to…",
        [
            ("open-database", "Open, create and close databases"),
            ("explore-table", "Explore a table"),
            ("load-into-qgis", "Load into QGIS"),
            ("send-layers", "Send QGIS layers"),
            ("import-files", "Import files"),
            ("export", "Export"),
            ("spatial-index", "Spatial index"),
        ],
    ),
    (
        None,
        [
            ("sql-editor", "SQL editor"),
            ("shortcuts", "Keyboard shortcuts"),
        ],
    ),
    (
        None,
        [
            ("errors", "Common errors"),
            ("performance", "Performance"),
            ("faq", "FAQ"),
            ("whats-new", "What's new"),
            ("report-a-problem", "Report a problem"),
        ],
    ),
]

SITE = {"en": "GeoDuck guide"}


def pages() -> list[str]:
    return [page for _, items in NAV for page, _ in items]


def check_source() -> list[str]:
    """The guide has every page of the menu (and only those) and every image cited exists."""
    errors: list[str] = []
    wanted = set(pages())
    for lang in LANGUAGES:
        folder = SOURCE / lang
        found = {p.stem for p in folder.glob("*.md")}
        errors += [f"{lang}: missing {p}.md" for p in sorted(wanted - found)]
        errors += [f"{lang}: {p}.md is not in the menu" for p in sorted(found - wanted)]
        for md in sorted(folder.glob("*.md")):
            text = md.read_text(encoding="utf-8")
            for image in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text):
                if not (folder / image).is_file():
                    errors.append(f"{lang}/{md.name}: missing image {image}")
    return errors


def config(lang: str, docs: Path, site: Path) -> str:
    nav: list[str] = []
    for section, items in NAV:
        entries = [f"{'    ' if section else '  '}- {title}: {page}.md" for page, title in items]
        if section:
            nav.append(f"  - {section}:")
        nav += entries
    return "\n".join(
        [
            f"site_name: {SITE[lang]}",
            f"docs_dir: {docs}",
            f"site_dir: {site}",
            "use_directory_urls: false",
            "strict: true",
            "validation:",
            "  links:",
            "    not_found: warn",
            "    anchors: warn",
            "theme:",
            "  name: material",
            f"  language: {lang}",
            "  font: false",
            "  logo: assets/logo.svg",
            "  favicon: assets/logo.svg",
            "  features: [navigation.sections, navigation.footer, search.highlight, content.code.copy]",
            "  palette:",
            "    - media: '(prefers-color-scheme: light)'",
            "      scheme: default",
            "      toggle: {icon: material/weather-night, name: Dark}",
            "    - media: '(prefers-color-scheme: dark)'",
            "      scheme: slate",
            "      toggle: {icon: material/weather-sunny, name: Light}",
            "extra_css: [assets/geoduck.css]",
            "markdown_extensions: [admonition, attr_list, tables, toc, pymdownx.superfences]",
            "plugins: [search, offline]",
            "nav:",
            *nav,
            "",
        ]
    )


#: The serverless search loads this script from the web; the guide carries its own copy (MIT, `assets/`).
_SHIM = "https://unpkg.com/iframe-worker/shim"


def _offline(site: Path) -> None:
    """Nothing from the web: the search script is local; whatever does not work without a server goes."""
    for page in site.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        if _SHIM in text:
            depth = len(page.relative_to(site).parts) - 1
            page.write_text(text.replace(_SHIM, "../" * depth + "assets/iframe-worker.js"), encoding="utf-8")
    for junk in [*site.rglob("*.map"), site / "sitemap.xml", site / "sitemap.xml.gz"]:
        junk.unlink(missing_ok=True)
    left = [p for p in site.rglob("*.html") if "https://unpkg.com" in p.read_text(encoding="utf-8")]
    if left:
        raise SystemExit(f"The guide still loads scripts from the web: {left[0]}")


def build() -> None:
    for lang in LANGUAGES:
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            shutil.copytree(SOURCE / lang, docs)
            shutil.copytree(SOURCE / "assets", docs / "assets")
            site = OUT / lang
            if site.exists():
                shutil.rmtree(site)
            cfg = Path(tmp) / "mkdocs.yml"
            cfg.write_text(config(lang, docs, site), encoding="utf-8")
            env = {**os.environ, "NO_MKDOCS_2_WARNING": "1"}
            subprocess.run(
                [sys.executable, "-m", "mkdocs", "build", "-q", "-f", str(cfg)], check=True, env=env
            )
            _offline(site)
        print(f"{lang}: {site.relative_to(ROOT)} ({sum(1 for _ in site.rglob('*.html'))} HTML pages)")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="only check the source")
    args = parser.parse_args(argv)
    errors = check_source()
    if errors:
        raise SystemExit("\n".join(errors))
    if not args.check:
        build()


if __name__ == "__main__":
    main(sys.argv[1:])
