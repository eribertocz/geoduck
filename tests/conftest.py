# SPDX-License-Identifier: GPL-2.0-or-later
import os
import sys
from pathlib import Path

# #193: GeoDuck loads `spatial` when each session starts (~250 ms). Tests run without it except those that
# ask for it (`GEODUCK_SPATIAL=1` or `SessionWorker(spatial=True)`): there are thousands of sessions and most
# of them measure DuckDB's core path.
os.environ.setdefault("GEODUCK_SPATIAL", "0")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def spanish_catalog() -> dict[str, str]:
    """Translations from the Spanish catalog (`geoduck/i18n/geoduck_es.ts`), without Qt."""
    from geoduck.domain.i18n import load_catalog

    return load_catalog(ROOT / "geoduck" / "i18n" / "geoduck_es.ts")


# Tests see GeoDuck in English, the language of the texts in the code. The GD-I18N-001 tests
# (`tests/unit/test_i18n.py`, `tests/qgis/test_i18n_ui.py`) check the Spanish catalog separately.
from geoduck.domain.i18n import set_language  # noqa: E402

set_language("en")
