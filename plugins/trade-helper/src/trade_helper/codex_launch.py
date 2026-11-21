"""Dedicated Codex homes, bounded version probing and read-only launch policy."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import anyio

from .codex_models import CodexError
from .config import workspace_dir

PROFILE: Final = "trade_helper"
ENV_NAMES: Final = ("PATH", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL")


@dataclass(frozen=True, slots=True)
class AssistantPaths:
    root: Path

    @classmethod
    def current(cls, database: Path) -> AssistantPaths:
        identity = hashlib.sha256(str(database.resolve()).encode()).hexdigest()[:24]
        return cls(workspace_dir() / "assistant" / identity)

    @property
    def cwd(self) -> Path:
        return self.root / "workspace"

    @property
    def codex_home(self) -> Path:
        return self.root / "codex-home"

    def prepare(self) -> None:
        for path in (self.root, self.cwd, self.codex_home, self.root / "process-home"):
            if path.is_symlink():
                raise CodexError("CODEX_PATH_INVALID", "助手目录是符号链接，未启动或覆盖已有资料。")
            path.mkdir(parents=True, exist_ok=True, mode=0o700)

    def environment(self) -> dict[str, str]:
        result = {key: os.environ[key] for key in ENV_NAMES if key in os.environ}
        result.update(CODEX_HOME=str(self.codex_home), HOME=str(self.root / "process-home"), USERPROFILE=str(self.root / "process-home"))
        return result


@dataclass(frozen=True, slots=True)
class CodexLaunch:
    prefix: tuple[str, ...]
    paths: AssistantPaths

    @classmethod
    def discover(cls, paths: AssistantPaths) -> CodexLaunch:
        selected = os.getenv("TRADE_HELPER_CODEX") or shutil.which("codex")
        return cls((selected,) if selected else (), paths)

    @property
    def installed(self) -> bool:
        return bool(self.prefix) and Path(self.prefix[0]).is_file()

    def arguments(self) -> tuple[str, ...]:
        filesystem = '{":root"="deny",":minimal"="read",":workspace_roots"={"."="read"},' + json.dumps(str(self.paths.codex_home), ensure_ascii=False) + '="deny"}'
        overrides = ("default_permissions=" + json.dumps(PROFILE), f"permissions.{PROFILE}.filesystem=" + filesystem, f"permissions.{PROFILE}.network.enabled=false", "mcp_servers={}", 'cli_auth_credentials_store="file"', 'web_search="disabled"', "agents.enabled=false")
        args = [*self.prefix, "app-server", "--listen", "stdio://", "--strict-config"]
        for feature in ("shell_tool", "apps", "hooks", "remote_plugin", "multi_agent", "browser_use", "browser_use_external", "in_app_browser", "computer_use", "plugins", "code_mode_host", "code_mode_host_grpc", "shell_snapshot"):
            args.extend(("--disable", feature))
        for setting in overrides:
            args.extend(("-c", setting))
        return tuple(args)

    async def version(self) -> str:
        if not self.installed:
            raise CodexError("CODEX_NOT_INSTALLED", "未找到 Codex，客户与跟进功能仍可使用。")
        self.paths.prepare()
        try:
            with anyio.fail_after(5):
                result = await anyio.run_process((*self.prefix, "--version"), env=self.paths.environment(), cwd=self.paths.cwd, stderr=subprocess.DEVNULL, check=False)
        except (OSError, TimeoutError):
            raise CodexError("CODEX_UNAVAILABLE", "无法启动 Codex，请检查本机安装。") from None
        match = re.fullmatch(rb"codex-cli (0\.169\.\d+(?:[-.][A-Za-z0-9.]+)?)\s*", result.stdout)
        if result.returncode or len(result.stdout) > 200 or match is None:
            raise CodexError("CODEX_INCOMPATIBLE", "当前 Codex 版本尚未通过适配，请使用已验证的 0.169 系列。")
        return match.group(1).decode("ascii")
