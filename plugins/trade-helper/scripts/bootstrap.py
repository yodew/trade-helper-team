#!/usr/bin/env python3
"""Bootstrap Trade Helper dependencies with explicit user approval."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys


def install_uv() -> None:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "uv"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Check and optionally install Trade Helper runtime dependencies.")
    parser.add_argument("--install-missing", action="store_true", help="Install missing dependencies after explicit user approval.")
    args = parser.parse_args()

    missing: list[str] = []
    if shutil.which("uv") is None:
        missing.append("uv")

    if not missing:
        print("All bootstrap dependencies are available.")
        return

    print("Missing dependencies: " + ", ".join(missing))
    if not args.install_missing:
        print("No changes made. Re-run with --install-missing after user confirmation.")
        print("Install plan: python -m pip install uv")
        return

    if "uv" in missing:
        install_uv()
    print("Bootstrap dependency installation completed.")


if __name__ == "__main__":
    main()
