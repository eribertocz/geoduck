# Licensing of GeoDuck and its dependencies

GeoDuck is licensed under `GPL-2.0-or-later`. This document records the check of what that implies. It is not
legal advice.

## 1. QGIS ecosystem requirements

- The official plugin repository requires a license «compatible with GPLv2 or later», a `README` and a
  `LICENSE`, public source code, and a package that **contains no binaries** and is no larger than **20 MB**
  ([plugins.qgis.org/publish](https://plugins.qgis.org/publish/)).
- QGIS is licensed «GPL version 2 or greater» and expects plugins to follow that license and publish their
  source code ([QGIS blog, 2016](https://blog.qgis.org/2016/05/29/licensing-requirements-for-qgis-)).

`GPL-2.0-or-later` meets both requirements.

## 2. Dependency licenses (checked in the metadata of the installed packages)

| Component | How GeoDuck uses it | Verified license | Compatibility with GPL-2.0-or-later |
|---|---|---|---|
| QGIS / PyQGIS | Host; GeoDuck imports it | GPL-2.0-or-later (QGIS project) | Same family |
| PyQt5 / PyQt6 | Through `qgis.PyQt` | GPL v3 (`PyQt5 5.15.11` metadata: «GPL v3») | Compatible **only** because GeoDuck is «or later»: the combined work can be distributed under GPLv3 |
| QScintilla (via `QgsCodeEditorSQL`) | SQL editor | GPL v3 | Same as PyQt |
| `duckdb` (Python) | Runtime dependency | MIT (classifier `License :: OSI Approved :: MIT License`) | Compatible |
| `pyarrow` | Runtime dependency | Apache-2.0 (`License-Expression: Apache-2.0`) | Compatible with GPLv3, **not** with GPLv2-only; again it needs «or later» |
| NumPy (shipped with QGIS) | Indirect | BSD-3-Clause | Compatible |
| User guide (`geoduck/guide/`, #150) | Built with MkDocs Material; includes its styles and scripts | MIT (MkDocs: BSD-2-Clause, build only; Material: MIT) | Compatible |
| Lucide icons 1.83 (`geoduck/ui/pro/icons.py`) | Interface icons (SVG paths in the code) | ISC (`geoduck/ui/pro/lucide.LICENSE.txt`) | Compatible |
| `iframe-worker` 1.0.4 (`docs/guide/assets/iframe-worker.js`) | Serverless search of the guide (`file://`) | MIT (`iframe-worker.LICENSE.txt` next to the file) | Compatible |
| DuckDB `spatial` extension | Installed from DuckDB on the user's machine | MIT; links GEOS (LGPL-2.1), PROJ (MIT), GDAL (MIT) | GeoDuck does not redistribute it |

## 3. Implications

1. **Use `GPL-2.0-or-later`, never `GPL-2.0-only`.** With «only», the combination with PyArrow (Apache-2.0)
   and with PyQt (GPLv3) could not be redistributed.
2. **SPDX header** in every source file: `# SPDX-License-Identifier: GPL-2.0-or-later`.
3. **No binaries** of DuckDB, PyArrow or extensions inside the plugin ZIP (official repository rule and
   20 MB limit). If another distribution channel that includes wheels is ever approved, it must carry the
   license notices of each wheel (in particular Apache Arrow's `NOTICE`) and of the libraries those wheels
   bundle.
4. **Plugin metadata:** `metadata.txt` links the repository, the issue tracker and the home page, and
   declares the external dependencies in the `about` field.
5. External contributions are accepted under the same license (inbound = outbound).
