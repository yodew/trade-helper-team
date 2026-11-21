#!/usr/bin/env python3
"""Legacy Python bootstrap delegates to the checksum-verified managed uv path."""

from __future__ import annotations

import argparse

from install_environment import _find_uv, ensure_uv
from install_errors import InstallFailure


def install_uv() -> None:
    ensure_uv(install_missing=True, dry_run=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="检查并安装外贸助手受管运行依赖。")
    parser.add_argument("--install-missing", action="store_true", help="允许安装缺失依赖")
    args = parser.parse_args()
    if _find_uv() is not None:
        print("运行依赖已准备完成。")
        return
    if not args.install_missing:
        print("缺少兼容的 uv；尚未修改系统。增加 --install-missing 后将校验并安装到插件受管目录。")
        return
    try:
        install_uv()
    except InstallFailure as exc:
        raise SystemExit(exc.message) from exc
    print("受管运行依赖安装完成。")


if __name__ == "__main__":
    main()
