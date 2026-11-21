#!/usr/bin/env python3
"""Minimal uv substitute that creates a self-contained test runtime."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def project_from(args: list[str]) -> Path:
    return Path(args[args.index("--project") + 1]).resolve()


def runtime_dir() -> Path:
    return Path(os.environ["UV_PROJECT_ENVIRONMENT"]).resolve()


def runtime_python() -> Path:
    return runtime_dir() / ("Scripts/python.exe" if os.name == "nt" else "bin/python3")


def install_project(project: Path) -> None:
    runtime = runtime_dir()
    package_target = runtime / "site-packages" / "trade_helper"
    package_target.parent.mkdir(parents=True, exist_ok=True)
    if package_target.exists():
        shutil.rmtree(package_target)
    shutil.copytree(project / "src" / "trade_helper", package_target)
    python = runtime_python()
    python.parent.mkdir(parents=True, exist_ok=True)
    launcher = f'''#!{os.environ['FAKE_PYTHON']}
import os
import sys
site = {str(package_target.parent)!r}
os.environ["PYTHONPATH"] = site + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
os.execv({os.environ["FAKE_PYTHON"]!r}, [{os.environ["FAKE_PYTHON"]!r}, *sys.argv[1:]])
'''
    python.write_text(launcher, encoding="utf-8")
    python.chmod(0o755)


def main() -> None:
    args = [argument for argument in sys.argv[1:] if argument not in {"--no-config", "--no-cache"}]
    if args == ["--version"]:
        print("uv 0.13.1 (isolated test runtime)")
        return
    if args[:2] == ["python", "install"]:
        return
    if args[:2] == ["python", "find"]:
        print(os.environ["FAKE_PYTHON"])
        return
    if args and args[0] == "sync":
        install_project(project_from(args))
        return
    if args and args[0] == "run":
        project = project_from(args)
        if not runtime_python().is_file():
            install_project(project)
        command_index = args.index("trade-helper")
        command = [str(runtime_python()), "-m", "trade_helper.cli", *args[command_index + 1:]]
        raise SystemExit(subprocess.run(command, check=False, env=os.environ).returncode)
    print("unsupported fake uv command: " + " ".join(args), file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()
