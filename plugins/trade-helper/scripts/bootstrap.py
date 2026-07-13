#!/usr/bin/env python3
"""Bootstrap Trade Helper dependencies with explicit user approval."""

from __future__ import annotations

import argparse
import shutil
import site
import subprocess
import sys
from pathlib import Path

from install import PIP_INDEXES, mirror_environment


def install_uv() -> None:
    errors: list[str] = []
    for index in PIP_INDEXES:
        command = [sys.executable, "-m", "pip", "install"]
        if sys.prefix == sys.base_prefix:
            command.append("--user")
        command.extend(["--index-url", index, "uv"])
        try:
            subprocess.check_call(command, env=mirror_environment(index))
            return
        except subprocess.CalledProcessError as exc:
            errors.append(f"{index}: {exc}")
    raise SystemExit("uv 安装失败，已尝试清华、阿里云和官方源。\n" + "\n".join(errors))


def main() -> None:
    parser = argparse.ArgumentParser(description="检查并安装外贸助手运行依赖。")
    parser.add_argument("--install-missing", action="store_true", help="允许安装缺失依赖")
    args = parser.parse_args()

    missing: list[str] = []
    if shutil.which("uv") is None and not any(
        path.is_file()
        for path in (
            Path(site.getuserbase()) / "bin" / "uv",
            Path(site.getuserbase()) / "Scripts" / "uv.exe",
        )
    ):
        missing.append("uv")

    if not missing:
        print("运行依赖已准备完成。")
        return

    print("缺少依赖：" + ", ".join(missing))
    if not args.install_missing:
        print("尚未修改系统。确认后请增加 --install-missing 重新运行。")
        print("安装计划：通过清华、阿里云或官方 PyPI 安装 uv")
        return

    if "uv" in missing:
        install_uv()
    print("运行依赖安装完成。")


if __name__ == "__main__":
    main()
