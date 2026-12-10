# SPDX-License-Identifier: GPL-2.0-or-later
"""Builds the installable plugin ZIP reproducibly and validates it.

Rules (plugins.qgis.org/publish and docs/licensing.md): root folder `geoduck/`, valid `metadata.txt`,
`LICENSE` included, no binaries or hidden/generated files, and size < 20 MB.

Usage: python tools/build_zip.py [--out dist] [--no-guide]

The user guide (#150) goes inside: first, `python tools/build_guide.py`. `--no-guide` only for tests that
check another part of the ZIP.
"""

from __future__ import annotations

import argparse
import configparser
import hashlib
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "geoduck"
MAX_BYTES = 20 * 1024 * 1024
REQUIRED = (
    "name",
    "qgisMinimumVersion",
    "description",
    "about",
    "version",
    "author",
    "email",
    "repository",
    "tracker",
    "homepage",
)
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".so", ".dll", ".pyd", ".dylib", ".exe", ".whl", ".zip"}
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # fixed timestamp: same content → same ZIP


def read_version() -> str:
    text = (PKG / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "([^"]+)"', text, re.M)
    if not match:
        raise SystemExit("__version__ not found in geoduck/__init__.py")
    return match.group(1)


def validate_metadata(version: str) -> list[str]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(PKG / "metadata.txt", encoding="utf-8")
    general = parser["general"]
    errors = [f"metadata.txt: missing «{key}»" for key in REQUIRED if not general.get(key, "").strip()]
    if general.get("version") != version:
        errors.append(f"metadata.txt version={general.get('version')} ≠ __version__={version}")
    if not re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?", version):
        errors.append(f"Version {version} is not X.Y.Z or a pre-release X.Y.Z(a|b|rc)N (PEP 440)")
    stable = re.fullmatch(r"\d+\.\d+\.\d+", version) is not None
    if stable == (general.get("experimental", "").strip().lower() == "true"):
        errors.append(
            "metadata.txt: experimental must be False for a stable version and True for a pre-release"
        )
    # plugins.qgis.org: QGIS 4 support comes from qgisMaximumVersion; supportsQt6 is deprecated.
    if general.get("qgisMaximumVersion", "") < "4.99":
        errors.append("metadata.txt: qgisMaximumVersion must be 4.99 or higher (QGIS 4)")
    if "supportsQt6" in general:
        errors.append("metadata.txt: supportsQt6 is deprecated; remove it")
    if not (PKG / general.get("icon", "")).is_file():
        errors.append("metadata.txt: the declared icon does not exist")
    return errors


def collect_files() -> list[Path]:
    files = []
    for path in sorted(PKG.rglob("*")):
        rel = path.relative_to(PKG)
        if path.is_dir() or any(part.startswith((".", "__pycache__")) for part in rel.parts):
            continue
        files.append(path)
    return files


def build(out_dir: Path, *, guide: bool = True) -> Path:
    version = read_version()
    errors = validate_metadata(version)
    # #150: the user guide goes inside the plugin (it opens offline)
    errors += [
        f"Missing the {lang} guide: python tools/build_guide.py"
        for lang in ("en",)
        if guide and not (PKG / "guide" / lang / "index.html").is_file()
    ]
    files = collect_files()
    errors += [
        f"Binary or generated file not allowed: {f.relative_to(ROOT)}"
        for f in files
        if f.suffix.lower() in FORBIDDEN_SUFFIXES
    ]
    if errors:
        raise SystemExit("\n".join(errors))
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"geoduck-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in [*files, ROOT / "LICENSE"]:
            arcname = "geoduck/" + (path.name if path.parent == ROOT else path.relative_to(PKG).as_posix())
            info = zipfile.ZipInfo(arcname, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    size = target.stat().st_size
    if size > MAX_BYTES:
        raise SystemExit(f"The ZIP weighs {size} bytes (> 20 MB)")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out_dir / f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    print(f"{target} ({size} bytes) sha256={digest}")
    return target


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--no-guide", action="store_true", help="without requiring the guide (tests only)")
    args = parser.parse_args(argv)
    build(Path(args.out), guide=not args.no_guide)


if __name__ == "__main__":
    main(sys.argv[1:])
