# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/perf/send_stages.py (G11 · block 2) measures the three ways with a small layer."""

from __future__ import annotations

import pytest

from tools.perf.send_stages import layer, measure, read_all

pytestmark = pytest.mark.qgis


def test_the_three_ways_read_every_feature(qgis_app):
    from qgis.core import QgsVectorLayerFeatureSource

    assert read_all(QgsVectorLayerFeatureSource(layer(500))) == 500
    results = measure(500)
    assert len(results) == 3 and all(seconds >= 0 for seconds in results.values())
