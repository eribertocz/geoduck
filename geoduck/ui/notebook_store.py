# SPDX-License-Identifier: GPL-2.0-or-later
"""Notebooks on disk (G7; ADR-0014).

- **`.sql` file** the user chooses («Save notebook…» / «Open notebook…»). Format:
  `geoduck.domain.notebook_file`. A notebook with a file autosaves to it after every change.
- **Recovery copy**, on by default and optional: all notebooks, after every change, in the QGIS profile
  folder (`geoduck/recuperacion/<session>/`). Each open QGIS uses its own folder, with a `QLockFile`; a clean
  close deletes it. If an ownerless folder remains when GeoDuck opens (QGIS crashed), recovering its
  notebooks is offered. Only the SQL and each cell's database: never results.

Every write is atomic (temporary file and rename): a power cut never leaves a half-written file.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import uuid
from pathlib import Path

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QLockFile

from geoduck.domain.notebook import Notebook
from geoduck.domain.notebook_file import dumps, loads

#: For the tests: another folder instead of the QGIS profile's.
RECOVERY_ENV = "GEODUCK_RECOVERY_DIR"
_INDEX = "cuadernos.json"
#: File-less queries kept on a clean close (GD-CFG-001); they come back on open.
_KEPT = "guardadas"
_LOCK = "sesion.lock"


def write_text(path: Path, text: str) -> None:
    """Atomic UTF-8 write (temporary file next to the target and rename)."""
    partial = path.with_name(f".{path.name}.geoduck-{uuid.uuid4().hex[:8]}.tmp")
    try:
        partial.write_text(text, encoding="utf-8", newline="\n")
        os.replace(partial, path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def save_notebook(notebook: Notebook, path: str) -> None:
    write_text(Path(path), dumps(notebook))


def open_notebook(path: str) -> Notebook:
    """The notebook of a `.sql` (with or without cell markers); its name is the file's."""
    target = Path(path)
    notebook = loads(target.read_text(encoding="utf-8-sig"), target.stem)
    notebook.path = str(target)
    return notebook


def recovery_root() -> Path:
    custom = os.environ.get(RECOVERY_ENV)
    if custom:
        return Path(custom)
    return Path(QgsApplication.qgisSettingsDirPath()) / "geoduck" / "recuperacion"


class RecoveryStore:
    """Recovery copy of the notebooks of this QGIS session."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root if root is not None else recovery_root()
        self.folder: Path | None = None
        self._lock: QLockFile | None = None

    def _own(self) -> Path:
        if self.folder is None:
            self.folder = self.root / uuid.uuid4().hex[:12]
            self.folder.mkdir(parents=True, exist_ok=True)
            self._lock = QLockFile(str(self.folder / _LOCK))
            self._lock.setStaleLockTime(0)  # only counts if the owning process is still alive
            self._lock.tryLock(0)
        return self.folder

    def save(self, notebooks: list[Notebook]) -> None:
        folder = self._own()
        index = []
        for number, notebook in enumerate(notebooks, start=1):
            name = f"{number}.sql"
            write_text(folder / name, dumps(notebook))
            index.append({"archivo": name, "nombre": notebook.name, "ruta": notebook.path})
        for old in folder.glob("*.sql"):
            if old.name not in {item["archivo"] for item in index}:
                old.unlink(missing_ok=True)
        write_text(folder / _INDEX, json.dumps(index, ensure_ascii=False, indent=1))

    def stop(self) -> None:
        """Normal close (or copy turned off): this session's copy is deleted."""
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None

    def keep(self, notebooks: list[Notebook]) -> None:
        """On a clean close: file-less queries stay in `guardadas/` until the next start."""
        kept = self.root / _KEPT
        shutil.rmtree(kept, ignore_errors=True)
        if not notebooks:
            return
        kept.mkdir(parents=True, exist_ok=True)
        index = []
        for number, notebook in enumerate(notebooks, start=1):
            name = f"{number}.sql"
            write_text(kept / name, dumps(notebook))
            index.append({"archivo": name, "nombre": notebook.name, "ruta": None})
        write_text(kept / _INDEX, json.dumps(index, ensure_ascii=False, indent=1))

    def take_kept(self) -> list[Notebook]:
        """The queries kept on close; deleted once read."""
        kept = self.root / _KEPT
        if not (kept / _INDEX).is_file():
            return []
        try:
            return self.read(kept)
        except (OSError, ValueError):
            return []
        finally:
            shutil.rmtree(kept, ignore_errors=True)

    def orphans(self) -> list[Path]:
        """Copies of sessions that did not close cleanly: their QGIS no longer exists (their lock is free)."""
        if not self.root.is_dir():
            return []
        found = []
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir() or folder == self.folder or folder.name == _KEPT:
                continue
            if not (folder / _INDEX).is_file():
                continue
            lock = QLockFile(str(folder / _LOCK))
            lock.setStaleLockTime(0)
            if lock.tryLock(0):  # nobody holds it: QGIS closed without deleting it
                lock.unlock()
                found.append(folder)
        return found

    @staticmethod
    def read(folder: Path) -> list[Notebook]:
        notebooks = []
        for item in json.loads((folder / _INDEX).read_text(encoding="utf-8")):
            with contextlib.suppress(OSError, ValueError, KeyError):
                notebook = loads((folder / item["archivo"]).read_text(encoding="utf-8"), item["nombre"])
                notebook.path = item.get("ruta") or None
                notebooks.append(notebook)
        return notebooks

    @staticmethod
    def discard(folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)
