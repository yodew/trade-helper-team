#!/usr/bin/env python3
"""Compatibility wrapper for the Trade Helper customer CLI."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from trade_helper.cli import main


if __name__ == "__main__":
    main(["customer", *sys.argv[1:]])
