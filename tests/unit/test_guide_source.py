# SPDX-License-Identifier: GPL-2.0-or-later
"""The user guide (#150): every page is in the menu, every image exists, and the pages and sections
GeoDuck opens exist."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _build_guide():
    spec = importlib.util.spec_from_file_location("build_guide", ROOT / "tools" / "build_guide.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_guide"] = module
    spec.loader.exec_module(module)
    return module


def test_the_guide_source_is_complete():
    assert _build_guide().check_source() == []


def test_every_page_and_error_section_geoduck_opens_exists():
    pages = set(_build_guide().pages())
    text = (ROOT / "geoduck" / "ui" / "guide.py").read_text(encoding="utf-8")
    opened = set(re.findall(r'^[A-Z_]+ = "([a-z-]+)"$', text, re.M))
    assert opened <= pages, opened - pages
    errors = (ROOT / "docs" / "guide" / "en" / "errors.md").read_text(encoding="utf-8")
    anchors = set(re.findall(r"\{#([a-z0-9-]+)\}", errors))
    sections = set(re.findall(r'": "([a-z-]+)",$', text, re.M)) | {"spatial"}
    assert sections <= anchors, sections - anchors
