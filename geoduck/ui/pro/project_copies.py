# SPDX-License-Identifier: GPL-2.0-or-later
"""«Save the copies next to the project» (workspace-pro-spec §7; GD-WSP-006; AT-WSP-007).

When the project is saved, if it has GeoDuck «Copy» layers (which live in memory and do not survive reopening
it, spike E0b), a notice offers in one click **«Save the copies next to the project»**: a GeoPackage next to
the `.qgz`; each layer switches to reading it and the project is saved again. With «No, thanks» it does not
ask again about those layers in this QGIS session. When opening a project with copies that were not saved,
it says which and why they are empty or unavailable: never broken without an explanation.

`qgis_bridge.copies` handles the layers and the GeoPackage (ADR-0010: the interface does not import it); the
plugin passes it as `bridge`, with `copies`, `is_copy`, `save_copies` and `target_for`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from geoduck.ui.i18n import tr
from geoduck.ui.pro import icons, style
from geoduck.ui.pro.widgets import button, label

#: (layers, target file) → save (True) or not (False).
Ask = Callable[[list[QgsVectorLayer], Path, QWidget], bool]


class SaveCopiesDialog(QDialog):
    """The approved mockup (E4): «2 layers are «Copy»», what happens and one click to save them."""

    def __init__(self, layers: list[QgsVectorLayer], target: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        colors = style.apply(self)
        self.setWindowTitle(tr("GeoDuck"))
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(10)
        top = QHBoxLayout()
        glyph = QLabel()
        glyph.setPixmap(icons.pixmap("info", colors.accent, 22))
        top.addWidget(glyph, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(6)
        title = (
            tr("1 layer is a «Copy»") if len(layers) == 1 else tr("{} layers are «Copy»").format(len(layers))
        )
        texts.addWidget(label(title, "title"))
        body = label(
            tr(
                "They live in memory and are not saved with the project: when you reopen it they will not be "
                "there. Save them in a file next to the project and they will always open."
            ),
            "muted",
        )
        body.setWordWrap(True)
        texts.addWidget(body)
        names = ", ".join(layer.name() for layer in layers)
        files = label(f"{names} → {target.name}", "faint")
        files.setWordWrap(True)
        texts.addWidget(files)
        top.addLayout(texts, 1)
        box.addLayout(top)
        row = QHBoxLayout()
        row.addStretch(1)
        self.no_button = button(tr("No, thanks"))
        self.no_button.clicked.connect(self.reject)
        self.save_button = button(tr("Save the copies next to the project"), "primary")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        row.addWidget(self.no_button)
        row.addWidget(self.save_button)
        box.addLayout(row)
        self.setFixedWidth(540)

    @staticmethod
    def ask(layers: list[QgsVectorLayer], target: Path, parent: QWidget) -> bool:
        return SaveCopiesDialog(layers, target, parent).exec() == QDialog.DialogCode.Accepted


class ProjectCopies(QObject):
    """Listens to the project save and open. Never touches layers that are not GeoDuck «Copy» layers."""

    def __init__(
        self,
        parent: QWidget,
        notify: Callable[[str], None],
        bridge: Any,
        ask: Ask | None = None,
        project: QgsProject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._parent = parent
        self._notify = notify
        self._ask = ask or SaveCopiesDialog.ask
        self._project = project or QgsProject.instance()
        self._declined: set[str] = set()
        self._saving = False
        self._project.projectSaved.connect(self._after_save)
        self._project.readProject.connect(self._read)

    def _after_save(self) -> None:
        """Asked when QGIS finished saving: within its save it cannot save again."""
        if not self._saving:
            QTimer.singleShot(0, self._saved)

    def _saved(self) -> None:
        target = self._bridge.target_for(self._project)
        layers = [layer for layer in self._bridge.copies(self._project) if layer.id() not in self._declined]
        if target is None or not layers:
            return
        if not self._ask(layers, target, self._parent):
            self._declined.update(layer.id() for layer in layers)
            self._notify(tr("The copies stay in memory: they will not be there when you reopen the project."))
            return
        saved, errors = self._bridge.save_copies(self._project, layers)
        self._saving = True  # the second save, ours, does not ask again
        try:
            self._project.write()
        finally:
            self._saving = False
        if errors:
            self._notify(tr("Some copies could not be saved: ") + "; ".join(errors))
        else:
            self._notify(tr("Copies saved in {}").format(saved.name))

    def _read(self, *_args: Any) -> None:
        QTimer.singleShot(0, self._explain_lost)  # once the layers are in the project

    def _explain_lost(self) -> None:
        """Copies of a project saved without them: empty (memory) or unavailable (`/vsimem`)."""
        lost = [layer.name() for layer in self._project.mapLayers().values() if self._bridge.is_copy(layer)]
        if lost:
            self._notify(
                tr(
                    "{} were «Copy» layers not saved with the project: they are empty. Load them again."
                ).format(", ".join(f"«{name}»" for name in lost))
            )

    def detach(self) -> None:
        for signal, slot in (
            (self._project.projectSaved, self._after_save),
            (self._project.readProject, self._read),
        ):
            with contextlib.suppress(TypeError, RuntimeError):
                signal.disconnect(slot)
