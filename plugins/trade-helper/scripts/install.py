#!/usr/bin/env python3
"""Trade Helper one-command installer with mainland-China mirror support."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import site
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ("codex", "claude", "qwen", "kimi", "cursor")
PIP_INDEXES = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)
UV_PYTHON_MIRROR = "https://registry.npmmirror.com/-/binary/python-build-standalone"
CLIENT_CONFIGS = {
    "claude": (Path.home() / ".claude" / "skills", Path.home() / ".claude.json"),
    "qwen": (Path.home() / ".qwen" / "skills", Path.home() / ".qwen" / "settings.json"),
    "kimi": (Path.home() / ".kimi" / "skills", Path.home() / ".kimi" / "mcp.json"),
    "cursor": (Path.home() / ".cursor" / "skills", Path.home() / ".cursor" / "mcp.json"),
}


def require_python() -> None:
    if sys.version_info < (3, 8):
        raise SystemExit("安装器需要 Python 3.8 或更高版本。")


def _uv_candidates() -> list[str | None]:
    base = Path(site.getuserbase())
    return [
        shutil.which("uv"),
        str(base / "bin" / "uv"),
        str(base / "Scripts" / "uv.exe"),
        str(Path.home() / ".local" / "bin" / "uv"),
    ]


def _find_uv() -> str | None:
    return next((item for item in _uv_candidates() if item and Path(item).is_file()), None)


def mirror_environment(index: str = PIP_INDEXES[0]) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "PIP_INDEX_URL": index,
        "UV_DEFAULT_INDEX": index,
        "UV_INDEX_URL": index,
        "UV_PYTHON_INSTALL_MIRROR": UV_PYTHON_MIRROR,
        "UV_PROJECT_ENVIRONMENT": str(Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser() / "runtime"),
    })
    return env


def runtime_python_path() -> Path:
    runtime = Path(mirror_environment()["UV_PROJECT_ENVIRONMENT"])
    return next((candidate for candidate in (
        runtime / "bin" / "python3",
        runtime / "bin" / "python",
        runtime / "Scripts" / "python.exe",
    ) if candidate.is_file()), runtime / "bin" / "python3")


def ensure_uv(install_missing: bool, dry_run: bool) -> str:
    uv = _find_uv()
    if uv:
        print(f"[正常] 已找到 uv：{uv}")
        return uv
    if dry_run:
        print(f"[计划] 通过清华 PyPI 镜像安装 uv：{PIP_INDEXES[0]}")
        return "uv"
    if not install_missing:
        raise SystemExit("未找到 uv。请重新运行并增加 --install-missing，允许安装缺失依赖。")
    errors: list[str] = []
    for index in PIP_INDEXES:
        command = [sys.executable, "-m", "pip", "install"]
        if sys.prefix == sys.base_prefix:
            command.append("--user")
        command.extend(["--index-url", index, "uv"])
        print(f"正在通过 {index} 安装 uv……")
        try:
            subprocess.check_call(command, env=mirror_environment(index))
        except subprocess.CalledProcessError as exc:
            errors.append(f"{index}: {exc}")
            continue
        uv = _find_uv()
        if uv:
            return uv
    raise SystemExit("uv 安装失败，已依次尝试清华、阿里云和官方源。\n" + "\n".join(errors))


def run_setup(uv: str, dry_run: bool) -> None:
    sync = [uv, "sync", "--frozen", "--no-dev", "--project", str(PLUGIN_ROOT)]
    if dry_run:
        print("[计划] " + " ".join(sync))
    else:
        errors: list[str] = []
        for index in PIP_INDEXES:
            print(f"正在使用依赖源：{index}")
            try:
                subprocess.check_call(sync, env=mirror_environment(index))
                break
            except subprocess.CalledProcessError as exc:
                errors.append(f"{index}: {exc}")
        else:
            raise SystemExit("Python 依赖安装失败，已尝试全部配置源。\n" + "\n".join(errors))
    for command in (
        [uv, "run", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "setup"],
        [uv, "run", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "healthcheck"],
    ):
        if dry_run:
            print("[计划] " + " ".join(command))
        else:
            subprocess.check_call(command, env=mirror_environment())


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise SystemExit(f"配置文件格式错误，应为 JSON 对象：{path}")
    return value


def _backup(path: Path) -> None:
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        backup = path.with_name(f"{path.name}.trade-helper-backup-{stamp}")
        shutil.copy2(path, backup)
        print(f"[备份] {backup}")


def _install_skills(skills_root: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[计划] 安装 Skills 到 {skills_root}")
        return
    skills_root.mkdir(parents=True, exist_ok=True)
    for source in (PLUGIN_ROOT / "skills").iterdir():
        if not source.is_dir() or not (source / "SKILL.md").exists():
            continue
        target = skills_root / source.name
        if target.is_symlink() and target.resolve() == source.resolve():
            continue
        if target.exists() or target.is_symlink():
            backup = target.with_name(target.name + ".trade-helper-backup")
            if backup.exists():
                shutil.rmtree(backup) if backup.is_dir() else backup.unlink()
            target.rename(backup)
        try:
            target.symlink_to(source, target_is_directory=True)
        except OSError:
            shutil.copytree(source, target)


def _install_mcp(config_path: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[计划] 写入 MCP 配置 {config_path}")
        return
    config = _load_json(config_path)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise SystemExit(f"mcpServers 配置格式错误：{config_path}")
    servers["trade-helper"] = {
        "command": str(runtime_python_path()),
        "args": ["-m", "trade_helper.mcp_server"],
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    _backup(config_path)
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def detected_clients() -> list[str]:
    paths = {
        "codex": Path.home() / ".codex",
        "claude": Path.home() / ".claude",
        "qwen": Path.home() / ".qwen",
        "kimi": Path.home() / ".kimi",
        "cursor": Path.home() / ".cursor",
    }
    return [name for name, path in paths.items() if shutil.which(name) or path.exists()]


def _find_codex() -> str | None:
    candidates = [
        shutil.which("codex"),
        str(Path("/Applications/ChatGPT.app/Contents/Resources/codex")),
        str(Path.home() / ".local" / "bin" / "codex"),
    ]
    return next((item for item in candidates if item and Path(item).is_file()), None)


def _install_codex_mcp(command: str, dry_run: bool) -> None:
    """Register MCP explicitly because plugin skills may load before plugin MCP discovery."""
    runtime_python = runtime_python_path()
    remove = [command, "mcp", "remove", "trade-helper"]
    add = [command, "mcp", "add", "trade-helper", "--", str(runtime_python), "-m", "trade_helper.mcp_server"]
    if dry_run:
        print("[计划] " + " ".join(remove))
        print("[计划] " + " ".join(add))
        return
    subprocess.run(remove, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.check_call(add)


def install_client(client: str, dry_run: bool) -> None:
    if client in CLIENT_CONFIGS:
        skills, mcp = CLIENT_CONFIGS[client]
        _install_skills(skills, dry_run)
        _install_mcp(mcp, dry_run)
        print(f"[{'计划' if dry_run else '完成'}] {'将配置' if dry_run else '已配置'} {client}")
        return
    # Codex uses its native plugin and marketplace model; invoke the CLI when available.
    command = _find_codex()
    marketplace_root = PLUGIN_ROOT.parents[1]
    marketplace_file = marketplace_root / ".agents" / "plugins" / "marketplace.json"
    if command and marketplace_file.is_file():
        commands = (
            [command, "plugin", "marketplace", "add", str(marketplace_root)],
            [command, "plugin", "add", "trade-helper@trade-helper-local"],
        )
        if dry_run:
            for args in commands:
                print("[计划] " + " ".join(args))
            _install_codex_mcp(command, dry_run=True)
        else:
            # Adding an already configured local marketplace may fail; installation can still proceed.
            subprocess.run(commands[0], check=False)
            subprocess.check_call(commands[1])
            _install_codex_mcp(command, dry_run=False)
        print(f"[{'计划' if dry_run else '完成'}] {'将配置' if dry_run else '已配置'} Codex")
    else:
        raise SystemExit("未找到 Codex 客户端或插件 marketplace，无法完成 Codex 插件注册。")


def _verify_client_registration(client: str) -> None:
    if client == "codex":
        command = _find_codex()
        if not command:
            raise SystemExit("Codex 注册验收失败：未找到 Codex 客户端。")
        result = subprocess.run(
            [command, "mcp", "get", "trade-helper"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise SystemExit("Codex 注册验收失败：客户端未找到 trade-helper MCP。")
        return
    config_path = CLIENT_CONFIGS[client][1]
    config = _load_json(config_path)
    servers = config.get("mcpServers")
    entry = servers.get("trade-helper") if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        raise SystemExit(f"{client} 注册验收失败：配置中缺少 trade-helper MCP。")
    if entry.get("command") != str(runtime_python_path()) or entry.get("args") != ["-m", "trade_helper.mcp_server"]:
        raise SystemExit(f"{client} 注册验收失败：trade-helper MCP 未使用已验收的本地运行环境。")


def _run_full_verification(dry_run: bool) -> dict[str, Any]:
    command = [str(runtime_python_path()), str(PLUGIN_ROOT / "scripts" / "verify_install.py"), "--json"]
    if dry_run:
        print("[计划] " + " ".join(command))
        return {}
    if not runtime_python_path().is_file():
        raise SystemExit("安装验收失败：未找到外贸助手本地运行环境。")
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, env=mirror_environment())
    except OSError as exc:
        raise SystemExit(f"安装验收无法启动：{exc}") from exc
    try:
        output_lines = [line for line in result.stdout.splitlines() if line.strip()]
        payload = json.loads(output_lines[-1])
    except (IndexError, json.JSONDecodeError):
        raise SystemExit("安装验收未返回有效结果，请重新运行安装器。") from None
    if result.returncode != 0 or not payload.get("ok"):
        details = "\n".join(f"- {item}" for item in payload.get("errors") or ["未知验收错误"])
        raise SystemExit("外贸助手安装验收失败：\n" + details)
    return payload


def _codex_desktop_installed() -> bool:
    candidates = [Path("/Applications/ChatGPT.app/Contents/Resources/codex")]
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        candidates.extend([
            Path(local_app_data) / "OpenAI" / "ChatGPT" / "ChatGPT.exe",
            Path(local_app_data) / "Programs" / "ChatGPT" / "ChatGPT.exe",
        ])
    return any(path.is_file() for path in candidates)


def ui_capability_messages(client: str) -> list[tuple[str, str]]:
    if client == "codex" and _codex_desktop_installed():
        return [
            ("卡片就绪", "Codex Desktop：客户列表、客户详情和邮件预览卡片已通过资源验收，重启后生效。"),
            ("Markdown 保底", "Codex CLI：不显示交互卡片时，自动显示完整客户列表、客户资料和邮件预览。"),
        ]
    labels = {
        "codex": "Codex",
        "claude": "Claude Code",
        "qwen": "Qwen Code",
        "kimi": "Kimi Code CLI",
        "cursor": "Cursor",
    }
    return [("Markdown 保底", f"{labels[client]}：未验证 MCP Apps 卡片渲染，自动显示完整 Markdown 内容，核心功能不受影响。")]


def _print_verification_report(payload: dict[str, Any], clients: list[str]) -> None:
    print("\n安装验收")
    labels = {
        "runtime": "本地独立运行环境",
        "mcp_start": "MCP 启动与通信",
        "tools": f"全部 MCP 工具（{payload.get('tool_count', 0)} 个）",
        "customer_card_resource": "客户卡片资源",
        "customer_list_resource": "客户列表卡片资源",
        "email_preview_resource": "邮件预览卡片资源",
        "tool_card_bindings": "工具与卡片绑定",
        "lead_skill": "潜在客户发现 Skill 及证据规范",
        "lead_ranking": "潜在客户去重与多维评分",
        "lead_contact_enrichment": "逐客户邮箱与联系方式补全",
        "markdown_fallback": "客户列表、客户资料与邮件预览 Markdown 降级",
    }
    for key, label in labels.items():
        print(f"[正常] {label}" if payload.get("checks", {}).get(key) else f"[失败] {label}")
    for client in clients:
        print(f"[正常] {client} 客户端注册")
    print("\n显示兼容性")
    for client in clients:
        for status, message in ui_capability_messages(client):
            print(f"[{status}] {message}")


def main() -> None:
    parser = argparse.ArgumentParser(description="外贸助手一键安装器（中国大陆镜像优先）")
    parser.add_argument("--client", choices=CLIENTS, action="append", help="指定客户端；省略时自动检测")
    parser.add_argument("--all", action="store_true", help="配置全部五个客户端")
    parser.add_argument("--install-missing", action="store_true", help="允许安装 uv 和 Python 运行环境")
    parser.add_argument("--dry-run", action="store_true", help="只显示安装计划")
    parser.add_argument("--configure-email", action="store_true", help="安装后启动邮箱配置向导")
    args = parser.parse_args()
    require_python()
    clients = list(dict.fromkeys(CLIENTS if args.all else (args.client or detected_clients())))
    if not clients:
        raise SystemExit("没有检测到支持的客户端。请使用 --client codex 等参数明确指定。")
    print(f"系统：{platform.system()} {platform.machine()}")
    print("客户端：" + "、".join(clients))
    print("依赖下载：优先使用清华源，失败后尝试阿里云源和官方源。")
    uv = ensure_uv(args.install_missing, args.dry_run)
    run_setup(uv, args.dry_run)
    for client in clients:
        install_client(client, args.dry_run)
    verification = _run_full_verification(args.dry_run)
    if not args.dry_run:
        for client in clients:
            _verify_client_registration(client)
        _print_verification_report(verification, clients)
    if args.configure_email and not args.dry_run:
        subprocess.check_call(
            [uv, "run", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "configure", "email"],
            env=mirror_environment(),
        )
    if args.dry_run:
        print("\n安装计划检查完成；尚未修改或安装任何内容。")
    else:
        print("\n外贸助手安装完成。请重启对应客户端，然后直接查询客户、寻找潜客或生成邮件预览。")


if __name__ == "__main__":
    main()
