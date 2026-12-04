# SPDX-License-Identifier: GPL-2.0-or-later
"""Checks the ZIP with the same scanners as plugins.qgis.org (G11 · block 6): Bandit, detect-secrets,
Flake8 and the file analysis. Fails on a **critical** finding (those that block the version there);
warnings are only counted.

Critical rules: https://plugins.qgis.org/docs/security-scanning/rules (checked on 2026-11-29).

Usage: python tools/check_plugin.py dist/geoduck-<version>.zip
Requires: pip install bandit detect-secrets flake8
"""

from __future__ import annotations

import collections
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BANDIT_CRITICAL = {
    "B102", "B103", "B105", "B106", "B107", "B111", "B201", "B202", "B301", "B302", "B304", "B305",
    "B306", "B307", "B312", "B321", "B323", "B401", "B402", "B412", "B413", "B501", "B502", "B503",
    "B505", "B506", "B507", "B601", "B602", "B604", "B605", "B609", "B610", "B611", "B612", "B613",
    "B615", "B701",
}  # fmt: skip
SECRETS_WARNING = {"Base64 High Entropy String", "Hex High Entropy String", "Secret Keyword"}
SECRETS_INFO = {"Public IP (ipv4)"}
FLAKE8_CRITICAL = "E901,E902,E999,F821,F823,F831"
BINARY_SUFFIXES = {".pyc", ".pyo", ".so", ".dll", ".pyd", ".dylib", ".exe", ".whl", ".bin"}
SUSPICIOUS_SUFFIXES = {".exe", ".bat", ".cmd", ".ps1", ".sh", ".vbs", ".scr", ".msi", ".jar"}


def tool(name: str) -> str:
    found = shutil.which(name, path=str(Path(sys.executable).parent)) or shutil.which(name)
    if found is None:
        raise SystemExit(f"Missing {name}: pip install bandit detect-secrets flake8")
    return found


def run(args: list[str], cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False).stdout


def bandit(root: Path) -> tuple[list[str], collections.Counter[str]]:
    report = json.loads(run([tool("bandit"), "-r", "geoduck", "-f", "json", "-q"], root) or "{}")
    results = report.get("results", [])
    critical = [
        f"Bandit {r['test_id']} {r['filename']}:{r['line_number']}"
        for r in results
        if r["test_id"] in BANDIT_CRITICAL
    ]
    return critical, collections.Counter(r["test_id"] for r in results if r["test_id"] not in BANDIT_CRITICAL)


def secrets(root: Path) -> tuple[list[str], collections.Counter[str]]:
    report = json.loads(run([tool("detect-secrets"), "scan", "geoduck", "--all-files"], root) or "{}")
    critical, others = [], collections.Counter()
    for path, found in report.get("results", {}).items():
        for item in found:
            if item["type"] in SECRETS_WARNING | SECRETS_INFO:
                others[item["type"]] += 1
            else:
                critical.append(f"detect-secrets {item['type']} {path}:{item['line_number']}")
    return critical, others


def flake8(root: Path) -> list[str]:
    out = run([tool("flake8"), f"--select={FLAKE8_CRITICAL}", "geoduck"], root)
    return [f"Flake8 {line}" for line in out.splitlines() if line.strip()]


def files(root: Path) -> tuple[list[str], collections.Counter[str]]:
    critical, others = [], collections.Counter()
    for path in sorted((root / "geoduck").rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_dir():
            continue
        if path.suffix.lower() in SUSPICIOUS_SUFFIXES:
            critical.append(f"FILE_SUSPICIOUS {rel}")
        if path.suffix.lower() in BINARY_SUFFIXES:
            others["FILE_BINARY"] += 1
        if path.stat().st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
            others["FILE_EXECUTABLE"] += 1
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            others["FILE_HIDDEN"] += 1
    return critical, others


def check(zip_path: Path) -> int:
    with tempfile.TemporaryDirectory(prefix="geoduck-check-") as folder:
        root = Path(folder)
        with zipfile.ZipFile(zip_path) as zf:
            tops = {name.split("/")[0] for name in zf.namelist()}
            if tops != {"geoduck"}:
                print(f"The ZIP must have a single root folder «geoduck/»: {sorted(tops)}")
                return 1
            zf.extractall(root)
            for info in zf.infolist():  # the ZIP's permissions, as on the server
                mode = (info.external_attr >> 16) & 0o777
                if mode and not info.is_dir():
                    (root / info.filename).chmod(mode)
        critical: list[str] = []
        warnings: collections.Counter[str] = collections.Counter()
        for found, counted in (bandit(root), secrets(root), files(root)):
            critical += found
            warnings.update(counted)
        critical += flake8(root)
    print(f"plugins.qgis.org review of {zip_path.name}")
    for line in critical:
        print(f"  CRITICAL  {line}")
    for name, count in sorted(warnings.items()):
        print(f"  warning  {name}: {count}")
    print("BLOCKED: there are critical findings" if critical else "PASS: no critical findings")
    return 1 if critical else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(check(Path(sys.argv[1])))
