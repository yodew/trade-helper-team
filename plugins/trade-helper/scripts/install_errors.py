"""Stable bootstrap failure contracts shared by lifecycle commands."""

from __future__ import annotations

import argparse


class InstallFailure(RuntimeError):
    def __init__(self, code: str, message: str, stage: str = "install") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage


class InstallerArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InstallFailure("INVALID_ARGUMENTS", f"安装参数错误：{message}", "arguments")
