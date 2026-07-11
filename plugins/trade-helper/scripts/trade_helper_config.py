#!/usr/bin/env python3
"""Backward-compatible imports for the packaged configuration module."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trade_helper.config import (  # noqa: E402,F401
    config_path,
    configured_path,
    default_config,
    ensure_workspace,
    load_config,
    write_smtp_template,
)


def path_from_config(key: str) -> Path:
    return configured_path(key)
