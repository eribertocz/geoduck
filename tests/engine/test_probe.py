# SPDX-License-Identifier: GPL-2.0-or-later
import pytest

from geoduck.engine.probe import probe_spatial

pytestmark = pytest.mark.engine


def test_probe_never_installs_and_reports_secure_defaults():
    probe = probe_spatial()
    assert probe.allow_unsigned_extensions is False
    if not probe.installed:
        assert probe.loaded is False
    # a second probe gives the same result: nothing was installed as a side effect
    assert probe_spatial().installed == probe.installed
