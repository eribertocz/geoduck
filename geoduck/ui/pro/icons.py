# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace Pro icons: Lucide's, outline, monochrome (workspace-pro-spec §10).

Each icon is SVG in a 24×24 box with `currentColor`; `icon(name, color)` paints it in the requested colour
(the theme's text colour, usually). No files or compiled resources.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from qgis.PyQt.QtCore import QByteArray, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer

#: Icon stroke: Lucide's, a bit thinner (subtle components).
STROKE = 1.75

#: Name → SVG body (inside an `<svg viewBox="0 0 24 24">` with stroke `STROKE`). From Lucide 1.83
#: (https://lucide.dev, ISC: `lucide.LICENSE.txt` next to this file), except `filter-off`, `stop` and the
#: geometries, drawn here with the same rules.
PATHS: dict[str, str] = {
    "arrow-down": '<path d="M12 5v14" /><path d="m19 12-7 7-7-7" />',
    "arrow-up": '<path d="m5 12 7-7 7 7" /><path d="M12 19V5" />',
    "bolt": '<path d="M15.914 4a1.5 1.5 0 00-2.474-1.561l-9 9A1.5 1.5 0 005.5 14h4.002a.5.5 0'
    " 01.471.666L8.086 20a1.5 1.5 0 002.475 1.56l9-9A1.5 1.5 0 0018.5 10h-3.997a.5.5 0"
    ' 01-.472-.667z" />',
    "check": '<path d="M20 6 9 17l-5-5" />',
    "chevron-down": '<path d="m6 9 6 6 6-6" />',
    "chevron-left": '<path d="m15 18-6-6 6-6" />',
    "chevron-right": '<path d="m9 18 6-6-6-6" />',
    "chevron-up": '<path d="m18 15-6-6-6 6" />',
    "close": '<path d="M18 6 6 18" /><path d="m6 6 12 12" />',
    "code": '<path d="m16 18 6-6-6-6" /><path d="m8 6-6 6 6 6" />',
    "copy": '<rect width="14" height="14" x="8" y="8" rx="2" ry="2" />'
    '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />',
    "database": '<ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M3 5V19A9 3 0 0 0 21 19V5" />'
    '<path d="M3 12A9 3 0 0 0 21 12" />',
    "dock": '<rect width="18" height="18" x="3" y="3" rx="2" /><path d="M15 3v18" />',
    "export": '<path d="M12 3v12" /><path d="m17 8-5-5-5 5" />'
    '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />',
    "file": '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4'
    ' 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z" /><path d="M14 2v5a1 1 0 0 0 1 1h5" />',
    "filter": '<path d="M10 20a1 1 0 0 0 .553.895l2 1A1 1 0 0 0 14 21v-7a2 2 0 0 1 .517-1.341L21.74'
    ' 4.67A1 1 0 0 0 21 3H3a1 1 0 0 0-.742 1.67l7.225 7.989A2 2 0 0 1 10 14z" />',
    "filter-off": '<path d="M10 20a1 1 0 0 0 .553.895l2 1A1 1 0 0 0 14 21v-7a2 2 0 0 1 .517-1.341L21.74'
    ' 4.67A1 1 0 0 0 21 3H3a1 1 0 0 0-.742 1.67l7.225 7.989A2 2 0 0 1 10 14z" />'
    '<path d="m2 2 20 20"/>',
    "geometry": '<path d="M5 6.5 14.5 3.5 20.5 11 15.5 20.5 4.5 17z"/>',
    "geometry-line": '<path d="M3.5 18.5 9 9.5l5.5 5 6-9.5"/><circle cx="3.5" cy="18.5" r="1.4"/>'
    '<circle cx="20.5" cy="5" r="1.4"/>',
    "geometry-point": '<circle cx="12" cy="12" r="3.5"/>'
    '<circle cx="12" cy="12" r="8.5" stroke-dasharray="2 3"/>',
    "geometry-polygon": '<path d="M5 6.5 14.5 3.5 20.5 11 15.5 20.5 4.5 17z"/>',
    "globe": '<circle cx="12" cy="12" r="10" />'
    '<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" /><path d="M2 12h20" />',
    "help": '<circle cx="12" cy="12" r="10" /><path d="M9 9.5a3 2.5 0 016 0c0 2-2 2-3 3.5" />'
    '<path d="M12 17h.01" />',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5" />'
    '<path d="M12 7v5l4 2" />',
    "info": '<circle cx="12" cy="12" r="10" /><path d="M12 16v-4" /><path d="M12 8h.01" />',
    "key": '<path d="M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1'
    " 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1"
    ' 0-4-4z" /><circle cx="16.5" cy="7.5" r=".5" fill="currentColor" />',
    "layers": '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0'
    ' 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z" />'
    '<path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12" />'
    '<path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17" />',
    "map": '<path d="M14.106 5.553a2 2 0 0 0 1.788 0l3.659-1.83A1 1 0 0 1 21 4.619v12.764a1 1 0 0'
    " 1-.553.894l-4.553 2.277a2 2 0 0 1-1.788 0l-4.212-2.106a2 2 0 0 0-1.788 0l-3.659 1.83A1"
    ' 1 0 0 1 3 19.381V6.618a1 1 0 0 1 .553-.894l4.553-2.277a2 2 0 0 1 1.788 0z" />'
    '<path d="M15 5.764v15" /><path d="M9 3.236v15" />',
    "memory": '<path d="M12 12v-2" /><path d="M12 18v-2" /><path d="M16 12v-2" /><path d="M16 18v-2" />'
    '<path d="M2 11h1.5" /><path d="M20 18v-2" /><path d="M20.5 11H22" />'
    '<path d="M4 18v-2" /><path d="M8 12v-2" /><path d="M8 18v-2" />'
    '<rect x="2" y="6" width="20" height="10" rx="2" />',
    "more": '<circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" />',
    "more-vertical": '<circle cx="12" cy="12" r="1" /><circle cx="12" cy="5" r="1" />'
    '<circle cx="12" cy="19" r="1" />',
    "pin": '<path d="M12 17v5" />'
    '<path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1'
    " 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0"
    ' 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" />',
    "play": '<path fill="currentColor" d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003'
    ' 3.458l-12 7A2 2 0 0 1 5 19z" />',
    "plus": '<path d="M5 12h14" /><path d="M12 5v14" />',
    "qgis-layers": '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0'
    ' .83.18 2 2 0 0 0 .83-.18l8.58-3.9a1 1 0 0 0 0-1.831z" /><path d="M16 17h6" />'
    '<path d="M19 14v6" /><path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 .825.178" />'
    '<path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l2.116-.962" />',
    "refresh": '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" /><path d="M21 3v5h-5" />'
    '<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" /><path d="M8 16H3v5" />',
    "restart": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5" />',
    "search": '<path d="m21 21-4.34-4.34" /><circle cx="11" cy="11" r="8" />',
    "sidebar": '<rect width="18" height="18" x="3" y="3" rx="2" /><path d="M9 3v18" />',
    "sort": '<path d="m21 16-4 4-4-4" /><path d="M17 20V4" /><path d="m3 8 4-4 4 4" /><path d="M7 4v16" />',
    "sql": '<path d="m18 16 4-4-4-4" /><path d="m6 8-4 4 4 4" /><path d="m14.5 4-5 16" />',
    "star": '<path fill="currentColor" d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0'
    " 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611"
    " 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396"
    " 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0"
    ' 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z" />',
    "star-outline": '<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595'
    " 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882"
    " 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0"
    " 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1"
    ' .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z" />',
    "stop": '<rect width="12" height="12" x="6" y="6" rx="1.5" fill="currentColor"/>',
    "table": '<path d="M3 9h18" /><path d="M9 3v18" /><rect x="3" y="3" width="18" height="18" rx="2" />',
    "trash": '<path d="M10 11v6" /><path d="M14 11v6" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />'
    '<path d="M3 6h18" /><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />',
    "type-bool": '<circle cx="9" cy="12" r="3" /><rect width="20" height="14" x="2" y="5" rx="7" />',
    "type-date": '<path d="M8 2v3" /><path d="M16 2v3" />'
    '<rect x="3" y="3" width="18" height="18" rx="2" /><path d="M3 9h18" />',
    "type-number": '<line x1="4" x2="20" y1="9" y2="9" /><line x1="4" x2="20" y1="15" y2="15" />'
    '<line x1="10" x2="8" y1="3" y2="21" /><line x1="16" x2="14" y1="3" y2="21" />',
    "type-other": '<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5c0 1.1.9 2 2 2h1" />'
    '<path d="M16 21h1a2 2 0 0 0 2-2v-5c0-1.1.9-2 2-2a2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1" />',
    "type-text": '<path d="M12 4v16" /><path d="M4 7V5a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v2" />'
    '<path d="M9 20h6" />',
    "type-time": '<path d="M16 2v3" /><path d="M17 15.5v1.7l1 .625" />'
    '<path d="M21 8.936V5a2 2 0 00-2-2H5a2 2 0 00-2 2v14a2 2 0 002 2h3.935" />'
    '<path d="M3 9h9.873" /><path d="M8 2v3" /><circle cx="17" cy="17" r="5" />',
    "view": '<path d="M15 3v18" /><rect width="18" height="18" x="3" y="3" rx="2" />'
    '<path d="M21 9H3" /><path d="M21 15H3" />',
    "warning": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />'
    '<path d="M12 9v4" /><path d="M12 17h.01" />',
    "window": '<rect x="2" y="4" width="20" height="16" rx="2" /><path d="M10 4v4" />'
    '<path d="M2 8h20" /><path d="M6 4v4" />',
}


def svg(name: str, color: str) -> bytes:
    body = PATHS[name]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{STROKE}" stroke-linecap="round" stroke-linejoin="round" '
        f'color="{color}">{body.replace("currentColor", color)}</svg>'
    ).encode()


def pixmap(name: str, color: str, size: int = 16, scale: float = 2.0) -> QPixmap:
    """The icon painted at `size` logical px (sharp on high-density screens). Painted once per name, colour
    and size: the explorer asks for the same icon for each of its objects."""
    key = (name, color, size, scale)
    cached = _PIXMAPS.get(key)
    if cached is None:
        cached = _PIXMAPS[key] = _paint(name, color, size, scale)
    return cached


#: Icons already painted (QPixmap is implicitly shared: copying it is cheap and safe).
_PIXMAPS: dict[tuple[str, str, int, float], QPixmap] = {}


def _paint(name: str, color: str, size: int, scale: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg(name, color)))
    pix = QPixmap(QSize(round(size * scale), round(size * scale)))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pix.setDevicePixelRatio(scale)
    return pix


def file(name: str, color: str, size: int = 12) -> str:
    """The icon as a PNG in the temporary folder, for stylesheets (`image: url(...)`), which do not accept
    inline SVG. Written once per name, colour and size; `remove_files` deletes it when GeoDuck unloads."""
    folder = _files_folder()
    folder.mkdir(parents=True, exist_ok=True)
    # With the drawing's fingerprint: an icon that changes version does not reuse the old PNG
    digest = hashlib.sha1(svg(name, color), usedforsecurity=False).hexdigest()[:8]
    path = folder / f"{name}-{color.lstrip('#')}-{size}-{digest}.png"
    if not path.exists():
        pixmap(name, color, size).save(str(path), "PNG")
    return path.as_posix()


def icon(name: str, color: str, size: int = 16) -> QIcon:
    key = (name, color, size, 2.0)
    cached = _ICONS.get(key)
    if cached is None:
        cached = _ICONS[key] = QIcon(pixmap(name, color, size))
    return cached


#: QIcon is also implicitly shared: the explorer uses the same one for thousands of objects.
_ICONS: dict[tuple[str, str, int, float], QIcon] = {}


def toggle(name: str, off: str, on: str, size: int = 16) -> QIcon:
    """A checkable button icon: dim grey when off, teal when on (#144: teal ◫ = open)."""
    result = QIcon()
    result.addPixmap(pixmap(name, off, size), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, on, size), QIcon.Mode.Normal, QIcon.State.On)
    return result


def _files_folder() -> Path:
    """`<temp>/geoduck/icons-<process>`: two open QGIS neither share nor delete each other's icons."""
    return Path(tempfile.gettempdir()) / "geoduck" / f"icons-{os.getpid()}"


def remove_files() -> None:
    """When GeoDuck unloads (QGIS closes or the plugin is uninstalled): nothing of it stays in the temp
    folder."""
    folder = _files_folder()
    shutil.rmtree(folder, ignore_errors=True)
    with contextlib.suppress(OSError):  # `<temp>/geoduck`, if no other session uses it
        folder.parent.rmdir()
