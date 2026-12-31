from __future__ import annotations

from dataclasses import replace

import pytest

import irecon.api.app as api


@pytest.fixture(autouse=True)
def _allow_test_sources_under_tmp(tmp_path, monkeypatch):
    """Use the test tmp dir as the transfer root when tests leave it unset.

    Explicit monkeypatches inside a test still replace this wrapper, keeping
    tests that exercise a different root independent.
    """
    original = api.load_config

    def load_config():
        config = original()
        if config.transfer_root == r"E:\userdata":
            return replace(config, transfer_root=str(tmp_path))
        return config

    monkeypatch.setattr(api, "load_config", load_config)
