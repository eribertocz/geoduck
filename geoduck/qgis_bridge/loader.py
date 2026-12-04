# SPDX-License-Identifier: GPL-2.0-or-later
"""Layer loader: implementation of the application's `LayerLoader` port (ADR-0012).

Chooses the mode and creates the matching load. The composition root (`plugin.py`) instantiates it; the
application and the UI only know the port.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from qgis.core import QgsDataProvider, QgsProject

from geoduck.domain.errors import ErrorCode, GeoDuckError
from geoduck.domain.i18n import tr
from geoduck.domain.load import LoadMode, LoadReport, LoadRequest
from geoduck.domain.sql_text import qualified_name
from geoduck.qgis_bridge import sessions
from geoduck.qgis_bridge.connected import ConnectedLoad
from geoduck.qgis_bridge.editing import EditSession, is_editable_layer
from geoduck.qgis_bridge.memory import MemoryLoad
from geoduck.qgis_bridge.multi import MultiLoad
from geoduck.qgis_bridge.provider import IN_MEMORY, KEY, decode_uri, encode_uri, register_provider
from geoduck.qgis_bridge.snapshot import SnapshotLoad, unavailable_reason
from geoduck.qgis_bridge.vsimem import VsimemRegistry


class BridgeLoader:
    def __init__(self, project: QgsProject | None = None) -> None:
        self._project = project
        self.vsimem = VsimemRegistry(project)
        register_provider()
        #: Connected layers created in this QGIS session (life cycle: E7).
        self.connected: list[str] = []
        #: Set by the composition root: tells the application that a save changed data.
        self.on_data_changed: Callable[[], None] | None = None
        #: Atomic save of each editable Connected layer of the project (§5.4), by layer id.
        self.edits: dict[str, EditSession] = {}
        self._project_ref = project or QgsProject.instance()
        self._project_ref.layersAdded.connect(self._on_layers_added)
        self._project_ref.layersWillBeRemoved.connect(self._on_layers_removed)

    def availability(self) -> dict[LoadMode, str | None]:
        """Mode → reason why it is not available (None = available)."""
        return {
            LoadMode.MEMORY: None,
            LoadMode.SNAPSHOT: unavailable_reason(),
            LoadMode.CONNECTED: None,
        }

    def shutdown(self) -> None:
        """Unloading GeoDuck: stops following `/vsimem` without freeing files of layers still present.
        Connected layers become unavailable (their session no longer exists)."""
        self.vsimem.disconnect()
        for signal, slot in (
            (self._project_ref.layersAdded, self._on_layers_added),
            (self._project_ref.layersWillBeRemoved, self._on_layers_removed),
        ):
            with contextlib.suppress(TypeError, RuntimeError):
                signal.disconnect(slot)
        for edit in self.edits.values():
            edit.detach()
        self.edits.clear()
        sessions.clear()
        self.refresh_availability()

    def unsaved_layers(self, database: str | None = None) -> list[str]:
        """Editable Connected layers with unsaved changes, of `database` or of any database."""
        out = []
        for edit in self.edits.values():
            layer = edit.layer
            if not (layer.isEditable() and layer.isModified()):
                continue
            db = edit.provider.database
            if database is None or (db is not None and db.lower() == database.lower()):
                out.append(layer.name())
        return out

    def unsaved_by_database(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for edit in self.edits.values():
            layer = edit.layer
            if layer.isEditable() and layer.isModified():
                out.setdefault((edit.provider.database or "").lower(), []).append(layer.name())
        return out

    def layers_reading(self, database: str) -> list[str]:
        """Connected layers that read from `database`: their source database or the one where the query ran
        (`usedb`). Closing that database would leave them without data (#168)."""
        wanted = database.lower()
        out = []
        for layer_id in self.connected:
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if provider is None:
                continue
            bases = {(getattr(provider, attr, None) or "").lower() for attr in ("database", "use_database")}
            if wanted in bases:
                out.append(layer.name())
        return out

    def session_changed(self, engine: Any | None) -> None:
        """New or closed session (§5.5): layers of attached databases use the active one; the others only
        their own, which ceases to exist when it closes."""
        previous = sessions.current()
        if previous is not None and previous is not engine:
            sessions.forget(previous)
        sessions.set_current(engine)
        if engine is not None:
            sessions.set_databases(engine, {})  # until its catalog arrives
        self.refresh_availability()
        self.repaint_connected()

    def database_saved(self, alias: str, path: str) -> None:
        """The in-memory database `alias` is now the file `path`: its layers remember it and, like any layer
        of a file, outlive the session."""
        wanted = alias.lower()
        for layer_id in list(self.connected):
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if provider is None or not hasattr(provider, "bases"):
                continue
            if wanted not in {b.lower() for b in provider.bases()}:
                continue
            params = decode_uri(layer.source())
            params["file"] = path
            if params.get("source"):
                params["scope"] = "attached"
            edit = self.edits.pop(layer.id(), None)
            if edit is not None:
                edit.detach()
            with sessions.without_resolving():
                layer.setDataSource(encode_uri(params), layer.name(), KEY, QgsDataProvider.ProviderOptions())
            if layer.isValid() and is_editable_layer(layer):
                self.edits[layer.id()] = EditSession(layer, self._saved)

    def catalog_changed(self, bases: dict[str, str | None] | None, objects: set[str] | None = None) -> None:
        """The databases open in the active session (alias → path or None) and their tables and views
        (`database.schema.name` quoted, lowercase): each Connected layer becomes available or unavailable
        depending on whether it can read its database (#183) and its table."""
        engine = sessions.current()
        if engine is not None and bases is not None:
            sessions.set_databases(engine, bases)
        if engine is not None and objects is not None:
            sessions.keep_dropped(engine, objects)
        self.refresh_availability()

    def object_dropped(self, source: tuple[str, str, str]) -> None:
        """The table or view `source` was deleted: its Connected layers become unavailable."""
        engine = sessions.current()
        if engine is None:
            return
        sessions.mark_dropped(engine, qualified_name(source))
        self.refresh_availability()

    def layers_reading_object(self, source: tuple[str, str, str]) -> list[str]:
        """Connected layers loaded from the table or view `source` (not those of a query: its SQL can name it
        in many ways)."""
        wanted = qualified_name(source).lower()
        out = []
        for layer_id in self.connected:
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if provider is not None and (getattr(provider, "source", None) or "").lower() == wanted:
                out.append(layer.name())
        return out

    def unsaved_layers_of(self, source: tuple[str, str, str]) -> list[str]:
        """Editable Connected layers of `source` with unsaved changes."""
        wanted = qualified_name(source).lower()
        return [
            edit.layer.name()
            for edit in self.edits.values()
            if edit.layer.isEditable()
            and edit.layer.isModified()
            and (getattr(edit.provider, "source", None) or "").lower() == wanted
        ]

    def refresh_availability(self) -> tuple[list[str], list[str]]:
        """Reloads the Connected layers whose state changed. Returns (those that became unavailable, those
        that came back), by name."""
        lost: list[str] = []
        back: list[str] = []
        for layer_id in list(self.connected):
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if provider is None or not hasattr(provider, "unavailable_reason"):
                continue
            readable = provider.unavailable_reason() is None
            if readable == layer.isValid():
                continue
            self._reload(layer)
            (back if layer.isValid() else lost).append(layer.name())
        return lost, back

    def _reload(self, layer: Any) -> None:
        """Creates the provider again with the same URI: QGIS marks the layer valid or unavailable."""
        edit = self.edits.pop(layer.id(), None)
        if edit is not None:
            edit.detach()
        with sessions.without_resolving():
            layer.setDataSource(layer.source(), layer.name(), KEY, QgsDataProvider.ProviderOptions())
        if layer.isValid() and is_editable_layer(layer):
            self.edits[layer.id()] = EditSession(layer, self._saved)
        layer.triggerRepaint()

    def in_memory(self) -> dict[str, list[str]]:
        """Connected layers that read an in-memory database, by database: a saved project will not be able to
        reopen them (#183)."""
        out: dict[str, list[str]] = {}
        for layer_id in self.connected:
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if layer is None or provider is None or not layer.isValid():
                continue
            if getattr(provider, "file", None) != IN_MEMORY:
                continue
            for base in provider.bases():
                out.setdefault(base, []).append(layer.name())
        return out

    def to_reopen(self) -> dict[tuple[str, str], list[Any]]:
        """Unavailable layers whose database is a file: (alias, path) → layers (for «Open the database…»)."""
        out: dict[tuple[str, str], list[Any]] = {}
        for layer_id in self.connected:
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if layer is None or layer.isValid() or provider is None:
                continue
            file = getattr(provider, "file", None)
            if file and file != IN_MEMORY and provider.database:
                out.setdefault((provider.database, file), []).append(layer)
        return out

    def unavailable(self) -> dict[str, list[str]]:
        """Unavailable Connected layers, grouped by the database they read."""
        out: dict[str, list[str]] = {}
        for layer_id in self.connected:
            layer = self._project_ref.mapLayer(layer_id)
            provider = layer.dataProvider() if layer is not None else None
            if layer is None or layer.isValid() or provider is None or not hasattr(provider, "bases"):
                continue
            for base in provider.bases() or [""]:
                out.setdefault(base, []).append(layer.name())
        return out

    def repaint_connected(self) -> None:
        """Something could change the session data: Connected layers are redrawn."""
        for layer_id in list(self.connected):
            layer = self._project_ref.mapLayer(layer_id)
            if layer is not None:
                layer.triggerRepaint()

    def _saved(self) -> None:
        if self.on_data_changed is not None:
            self.on_data_changed()

    def _on_layers_added(self, layers: list[Any]) -> None:
        for layer in layers:
            if getattr(layer, "providerType", lambda: "")() == KEY and layer.id() not in self.connected:
                self.connected.append(layer.id())  # also those of a project being reopened
            if is_editable_layer(layer) and layer.id() not in self.edits:
                self.edits[layer.id()] = EditSession(layer, self._saved)

    def _on_layers_removed(self, ids: list[str]) -> None:
        for layer_id in ids:
            edit = self.edits.pop(layer_id, None)
            if edit is not None:
                edit.detach()
            if layer_id in self.connected:
                self.connected.remove(layer_id)

    def start(
        self,
        engine: Any,
        request: LoadRequest,
        *,
        on_progress: Callable[[int], None],
        on_done: Callable[[LoadReport | BaseException], None],
    ) -> Any:
        reason = self.availability().get(request.mode)
        if reason is not None:
            raise GeoDuckError(reason, code=ErrorCode.INVALID_ARGUMENT)
        if request.reproject_to and request.mode is LoadMode.CONNECTED:
            raise GeoDuckError(
                tr("The Connected layer is not reprojected: QGIS does it on the fly (spatial-spec §4)"),
                code=ErrorCode.INVALID_ARGUMENT,
            )
        requests = request.split()

        def factory(req: LoadRequest, project: Any, progress: Callable[[int], None], done: Any) -> Any:
            return self._task(engine, req, project, progress, done)

        task: Any
        if len(requests) == 1:
            task = factory(requests[0], self._project, on_progress, on_done)
        else:  # one layer per geometry column, published together (spatial-spec §7)
            task = MultiLoad(
                requests,
                factory,
                on_progress=on_progress,
                on_done=on_done,
                project=self._project,
                registry=self.vsimem,
            )
        task.start()
        return task

    def _task(
        self,
        engine: Any,
        request: LoadRequest,
        project: Any,
        on_progress: Callable[[int], None],
        on_done: Callable[[LoadReport | BaseException], None],
    ) -> Any:
        if request.mode is LoadMode.MEMORY:
            return MemoryLoad(engine, request, on_progress=on_progress, on_done=on_done, project=project)
        if request.mode is LoadMode.SNAPSHOT:
            return SnapshotLoad(
                engine,
                request,
                on_progress=on_progress,
                on_done=on_done,
                registry=self.vsimem,
                project=project,
            )
        return ConnectedLoad(engine, request, on_progress=on_progress, on_done=on_done, project=project)
