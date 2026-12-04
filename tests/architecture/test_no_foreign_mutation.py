# SPDX-License-Identifier: GPL-2.0-or-later
"""ADR-0011 rule: GeoDuck never silently modifies packages, import paths or settings of other plugins.

Static analysis (AST) of the whole `geoduck/` plugin package. Forbidden:

- using `sys.path`, `sys.modules`, `sys.meta_path` or `sys.path_hooks` (changing which `duckdb` QGIS gets);
- `site.addsitedir` and `importlib.reload`;
- installing or running processes: `subprocess`, `pip`, `ensurepip`, `os.system`, `os.spawn*`, `os.exec*`;
- changing environment variables of the QGIS process: assigning or deleting in `os.environ`, `os.putenv`,
  `os.unsetenv`, `os.environ.update/pop/setdefault/clear`;
- loading, unloading or managing other plugins: `qgis.utils.loadPlugin/startPlugin/unloadPlugin/
  reloadPlugin/updateAvailablePlugins` and the `pyplugin_installer` installer.

Development tools (`tools/`) and tests are not part of the plugin and are not analysed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2] / "geoduck"

FORBIDDEN_MODULES = {"subprocess", "pip", "ensurepip", "pyplugin_installer"}
FORBIDDEN_SYS_ATTRS = {"path", "modules", "meta_path", "path_hooks"}
FORBIDDEN_CALLS = {
    ("site", "addsitedir"),
    ("importlib", "reload"),
    ("os", "system"),
    ("os", "putenv"),
    ("os", "unsetenv"),
    ("os", "popen"),
}
FORBIDDEN_OS_PREFIXES = ("spawn", "exec")
FORBIDDEN_QGIS_UTILS = {"loadPlugin", "startPlugin", "unloadPlugin", "reloadPlugin", "updateAvailablePlugins"}
ENVIRON_MUTATORS = {"update", "pop", "setdefault", "clear", "popitem"}


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _check_import(node: ast.AST) -> list[str]:
    problems: list[str] = []
    if isinstance(node, ast.Import):
        problems += [f"imports {a.name}" for a in node.names if a.name.split(".")[0] in FORBIDDEN_MODULES]
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        names = {a.name for a in node.names}
        if module.split(".")[0] in FORBIDDEN_MODULES:
            problems.append(f"imports {module}")
        if module == "qgis.utils":
            problems += [f"imports qgis.utils.{n}" for n in sorted(names & FORBIDDEN_QGIS_UTILS)]
        if module == "sys":
            problems += [f"imports sys.{n}" for n in sorted(names & FORBIDDEN_SYS_ATTRS)]
    return problems


def _check_attribute(node: ast.AST) -> list[str]:
    if not isinstance(node, ast.Attribute):
        return []
    dotted = _dotted(node)
    head, _, attr = dotted.rpartition(".")
    forbidden = (head == "sys" and attr in FORBIDDEN_SYS_ATTRS) or (
        dotted.startswith("qgis.utils.") and attr in FORBIDDEN_QGIS_UTILS
    )
    return [f"usa {dotted}"] if forbidden else []


def _check_call(node: ast.AST) -> list[str]:
    if not isinstance(node, ast.Call):
        return []
    dotted = _dotted(node.func)
    head, _, attr = dotted.rpartition(".")
    if (head, attr) in FORBIDDEN_CALLS or (head == "os" and attr.startswith(FORBIDDEN_OS_PREFIXES)):
        return [f"calls a {dotted}"]
    if head == "os.environ" and attr in ENVIRON_MUTATORS:
        return [f"modifies os.environ with {attr}()"]
    return []


def _check_environ_write(node: ast.AST) -> list[str]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        targets = node.targets
    elif isinstance(node, ast.AugAssign):
        targets = [node.target]
    else:
        return []
    hits = [t for t in targets if isinstance(t, ast.Subscript) and _dotted(t.value) == "os.environ"]
    return ["modifies os.environ[...]"] if hits else []


CHECKS = (_check_import, _check_attribute, _check_call, _check_environ_write)


def violations_in(source: str, filename: str = "<mem>") -> list[str]:
    tree = ast.parse(source, filename=filename)
    return [
        f"{filename}:{getattr(node, 'lineno', '?')} {problem}"
        for node in ast.walk(tree)
        for check in CHECKS
        for problem in check(node)
    ]


PLUGIN_FILES = sorted(PKG.rglob("*.py"))


@pytest.mark.parametrize("path", PLUGIN_FILES, ids=lambda p: str(p.relative_to(PKG.parent)))
def test_plugin_module_does_not_touch_foreign_state(path):
    assert violations_in(path.read_text(encoding="utf-8"), str(path.relative_to(PKG.parent))) == []


@pytest.mark.parametrize(
    "snippet",
    [
        "import sys\nsys.path.insert(0, 'x')",
        "import sys\nsys.modules['duckdb'] = None",
        "import sys\nsys.modules.pop('duckdb')",
        "from sys import path\npath.append('x')",
        "import subprocess\nsubprocess.run(['pip', 'install', 'duckdb'])",
        "from pip._internal import main",
        "import os\nos.system('pip install duckdb')",
        "import os\nos.environ['PYTHONPATH'] = 'x'",
        "import os\nos.environ.update({'A': 'b'})",
        "import os\ndel os.environ['PYTHONNOUSERSITE']",
        "import os\nos.putenv('A', 'b')",
        "import os\nos.execv('x', [])",
        "import site\nsite.addsitedir('x')",
        "import importlib, duckdb\nimportlib.reload(duckdb)",
        "from qgis.utils import unloadPlugin\nunloadPlugin('qduckdb')",
        "import qgis.utils\nqgis.utils.reloadPlugin('qduckdb')",
        "import pyplugin_installer",
    ],
)
def test_rule_detects_each_forbidden_pattern(snippet):
    """The rule is not a test that never fails: every forbidden pattern is detected."""
    assert violations_in(snippet)


@pytest.mark.parametrize(
    "snippet",
    [
        "import sys\nprint(sys.version_info, sys.executable)",
        "import os\nvalue = os.environ.get('HOME')",
        "import importlib\nm = importlib.import_module('duckdb')",
        "import site\nu = site.getusersitepackages()",
        "from qgis.utils import iface",
    ],
)
def test_rule_allows_read_only_inspection(snippet):
    """Diagnostics may read the environment; changing it is what is forbidden."""
    assert violations_in(snippet) == []
