"""Client business-directory overrides cannot bypass the installed runtime gate."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from trade_helper.runtime_activity import activity_root


@pytest.mark.parametrize("layout", ["generation", "legacy"])
def test_managed_interpreter_owns_activity_gate_despite_business_home_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str) -> None:
    owner = tmp_path / "installation"
    runtime = owner / "runtimes" / ("a" * 32) / "runtime" if layout == "generation" else owner / "runtime"
    runtime.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(runtime))
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "different-business-home"))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(tmp_path / "external-config.json"))

    root = activity_root()

    assert root == owner.resolve()
