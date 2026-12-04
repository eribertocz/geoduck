# ADR-0016 — Workspace Pro: a new interface with Qt Widgets and its own design system

**Status:** Proposed (direction approved, 2026-11-05) · **Phase:** G9 · `v0.10.0a1` ·
**Contract:** workspace-pro-spec
**Related:** ADR-0010 (packages), ADR-0011 (coexistence), ADR-0012 (loads), ADR-0013 (two presentations),
ADR-0014 (`.sql` files).

## Context
A modern, minimalist and professional database administration interface was requested, with design freedom
comparable to a web application, and **new** (not a fix of the G5–G8 one). Building it with Svelte +
TypeScript + Tailwind inside Qt WebEngine, with QML/Qt Quick and with Qt Widgets was evaluated (analysis of
2026-11-05).

Checked facts:
- **Qt WebEngine is not guaranteed in QGIS:** it is not in the QGIS 3.x `.msi` installer for Windows; in
  OSGeo4W 3.x it is an optional package; in QGIS 4.0 with OSGeo4W the Python module was reported missing
  (QGIS #65398, March 2026); the macOS package does not include it (QGIS PR #67624, closed without merging in
  October 2026); it is missing in QGIS 3.34, 3.44 and 4.2 from conda-forge (those of GeoDuck's CI, verified
  2026-11-05).
- Installing it on GeoDuck's behalf is forbidden (ADR-0011: no silent `pip`), and asking the user to do it
  contradicts an easy installation.
- Qt Quick (QML) is in the three CI environments; Qt Widgets, always.

## Decision
- The new interface is built with **Qt Widgets** (`qgis.PyQt`) and **its own design system**: tokens (colors,
  typography, spacing, radii, shadows) in one place, light and dark themes, generated styles applied only to
  GeoDuck, and hand-drawn components where Qt looks dated.
- **No web engine** and **no QML as the base**. QML only if a specific piece justifies it, after a spike on
  Windows and an ADR.
- New package `geoduck/ui/pro/`; the current interface is retired when the new one covers everything
  (workspace-pro-spec §12). Engine, application and QGIS bridge do not change.
- `QgsCodeEditorSQL`, the map canvas and dragging from the QGIS layers panel are kept.

## Rejected alternatives
- **Svelte + Qt WebEngine + QWebChannel:** maximum visual freedom, but it fails on compatibility and
  installation (above); the CI could not test the interface; a separate Chromium process (around
  100–300 MB); data travels as JSON through QWebChannel; the SQL editor, the map and layer dragging would be
  left out.
- **QML/Qt Quick as the base:** available, but with differences between Qt 5 and Qt 6, risks with graphics
  drivers on Windows and worse integration with the QGIS editor and dialogs.
- **Fixing the current interface:** rejected: the interface must be new.

## Consequences
- Pro: it works in every QGIS 3.34+ and 4.x installation, without new dependencies; the CI keeps testing the
  interface on Qt 5 and Qt 6; full integration with QGIS.
- Pro: the visual quality depends on the design system and the own components, not on the engine.
- Con: more custom drawing work (grid, tabs, chips, palette) than with HTML/CSS.
- If QGIS comes to ship Qt WebEngine in all its installations, it can be reconsidered with a new ADR.
