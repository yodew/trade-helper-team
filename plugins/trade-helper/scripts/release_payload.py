"""Explicit release allowlist, version consistency, and private-content checks."""

from __future__ import annotations

import ast
import json
import re

from release_workbench import STATIC_ROOT, validate_workbench
from dataclasses import dataclass
from pathlib import Path


PLUGIN = Path("plugins/trade-helper")
ROOT_FILES = (
    "AGENTS.md", "INSTALL-AGENT.md", "README.md", "CLAUDE.md", "QWEN.md",
    "install-from-github.sh", "install-from-github.ps1", ".agents/plugins/marketplace.json",
    ".github/copilot-instructions.md", ".cursor/rules/trade-helper-install.mdc",
)
PLUGIN_FILES = (
    ".codex-plugin/plugin.json", ".claude-plugin/plugin.json", ".mcp.json",
    "qwen-extension.json", "kimi.plugin.json", "pyproject.toml", "uv.lock",
    "install.command", "install.ps1", "assets/trade-helper-icon.png", "assets/trade-helper-logo.png",
    "AGENTS.md", "README.zh-CN.md", "USAGE.zh-CN.md", "ROADMAP.zh-CN.md", "INSTALL-RECOVERY.zh-CN.md",
    "DATA-COMPATIBILITY.zh-CN.md", "WORKBENCH.zh-CN.md", "ASSISTANT.zh-CN.md",
    "src/trade_helper/__init__.py", "src/trade_helper/cli.py", "src/trade_helper/mcp_server.py",
    "src/trade_helper/workbench_static/index.html",
    "scripts/install.py", "scripts/run_mcp.py", "scripts/setup.py",
    "scripts/bootstrap-assets.tsv", "scripts/bootstrap-uv.sh", "scripts/bootstrap-run.sh",
    "scripts/bootstrap-uv.ps1", "scripts/bootstrap-run.ps1",
)
PRIVATE_PARTS = {"data", "config", "outbox", "logs", "backups", "__pycache__", "node_modules", ".venv"}
SOURCE_SUFFIXES = {".py", ".md", ".yaml", ".yml"}
STATIC_SUFFIXES = {".html", ".js", ".css", ".svg", ".png", ".woff2", ".json"}
SENSITIVE_PATTERNS = (
    re.compile(rb"sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}"),
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"/(?:Users|home)/[^/\s\"']+/"),
    re.compile(rb"/private/" rb"var/folders/"),
)


class ReleaseInputError(ValueError):
    """The source tree is unsuitable for publication."""


@dataclass(frozen=True, slots=True)
class PayloadFile:
    path: str
    content: bytes
    executable: bool


def release_version(payload: tuple[PayloadFile, ...]) -> str:
    contents = {item.path: item.content.decode("utf-8") for item in payload if item.path.endswith((".json", ".toml", ".py", ".lock"))}
    manifests = (".codex-plugin/plugin.json", ".claude-plugin/plugin.json", "qwen-extension.json", "kimi.plugin.json")
    versions: set[str] = set()
    for name in manifests:
        manifest = json.loads(contents[(PLUGIN / name).as_posix()])
        if not isinstance(manifest, dict) or manifest.get("name") != "trade-helper" or not isinstance(manifest.get("version"), str):
            raise ReleaseInputError(f"插件清单身份或版本无效：{name}")
        versions.add(manifest["version"].split("+", 1)[0])
    project = contents[(PLUGIN / "pyproject.toml").as_posix()]
    match = re.search(r'^version\s*=\s*"([^"\n]+)"', project, re.MULTILINE)
    if match is None:
        raise ReleaseInputError("Python 包版本缺失。")
    versions.add(match.group(1))
    runtime_version: str | None = None
    for statement in ast.parse(contents[(PLUGIN / "src/trade_helper/__init__.py").as_posix()]).body:
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__" for target in statement.targets):
            value = ast.literal_eval(statement.value)
            if not isinstance(value, str):
                raise ReleaseInputError("运行时版本必须是字符串。")
            runtime_version = value
    if runtime_version is None:
        raise ReleaseInputError("运行时版本缺失。")
    versions.add(runtime_version)
    lock = contents[(PLUGIN / "uv.lock").as_posix()]
    lock_version = re.search(r'\[\[package\]\]\s+name = "trade-helper"\s+version = "([^"\n]+)"', lock)
    if lock_version is None:
        raise ReleaseInputError("锁文件缺少 Trade Helper 版本。")
    versions.add(lock_version.group(1))
    if len(versions) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", next(iter(versions))):
        raise ReleaseInputError("客户端清单、Python 包与锁文件版本不一致。")
    return versions.pop()


def _source_paths(root: Path) -> set[Path]:
    plugin = root / PLUGIN
    paths = {root / name for name in ROOT_FILES} | {plugin / name for name in PLUGIN_FILES}
    for folder in ("src", "scripts", "skills", "docs"):
        base = plugin / folder
        for path in base.rglob("*"):
            relative = path.relative_to(base)
            if PRIVATE_PARTS.intersection(relative.parts):
                continue
            if path.is_symlink():
                raise ReleaseInputError(f"禁止发布符号链接：{path.relative_to(root)}")
            static = folder == "src" and bool({"static", "workbench_static"}.intersection(relative.parts))
            suffixes = STATIC_SUFFIXES | SOURCE_SUFFIXES if static else SOURCE_SUFFIXES
            if path.is_file() and path.suffix in suffixes:
                paths.add(path)
    return paths


def collect_payload(root: Path) -> tuple[PayloadFile, ...]:
    payload: list[PayloadFile] = []
    for path in sorted(_source_paths(root)):
        relative = path.relative_to(root).as_posix()
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent != root.parent):
            raise ReleaseInputError(f"禁止发布符号链接：{relative}")
        if not path.is_file():
            raise ReleaseInputError(f"缺少发布必需文件：{relative}")
        content = path.read_bytes()
        if path.suffix not in {".png", ".woff2"} and any(pattern.search(content) for pattern in SENSITIVE_PATTERNS):
            raise ReleaseInputError(f"检测到敏感内容或本机路径：{relative}")
        payload.append(PayloadFile(relative, content, bool(path.stat().st_mode & 0o111)))
    result = tuple(payload)
    entry = next(item.content for item in result if item.path == STATIC_ROOT + "index.html")
    validate_workbench(entry, frozenset(item.path for item in result))
    return result
