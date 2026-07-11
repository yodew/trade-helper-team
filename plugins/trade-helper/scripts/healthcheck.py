#!/usr/bin/env python3
"""Compatibility entry point for Trade Helper healthcheck."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trade_helper.cli import main as cli_main


def main() -> None:
    cli_main(["healthcheck"])


if __name__ == "__main__":
    main()
