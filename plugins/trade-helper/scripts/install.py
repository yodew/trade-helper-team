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


class InstallFailure(RuntimeError):
    """Installation failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str, stage: str = "install") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage


class InstallerArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InstallFailure("INVALID_ARGUMENTS", f"安装参数错误：{message}", "arguments")


def _fail(code: str, message: str, stage: str = "install") -> None:
    raise InstallFailure(code, message, stage)


def plugin_version() -> str:
    try:
        manifest = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        return str(manifest["version"]).split("+", 1)[0]
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return "unknown"


def _base_result(clients: list[str] | None = None) -> dict[str, Any]:
    return {
        "status": "failed",
        "version": plugin_version(),
        "clients": clients or [],
        "runtime": {"status": "not_checked"},
        "registration": {},
        "verification": {"status": "not_run", "checks": {}},
        "warnings": [],
        "errors": [],
        "next_action": "retry",
    }


def _failure_result(exc: BaseException, clients: list[str] | None = None) -> dict[str, Any]:
    result = _base_result(clients)
    if isinstance(exc, InstallFailure):
        code, message, stage = exc.code, exc.message, exc.stage
    elif isinstance(exc, subprocess.CalledProcessError):
        code, message, stage = "INSTALL_COMMAND_FAILED", "安装子进程执行失败。", "subprocess"
    else:
        code, message, stage = "INSTALL_UNEXPECTED_ERROR", "安装发生未预期错误，请查看标准错误日志。", "install"
    result["errors"] = [{"code": code, "message": message, "stage": stage}]
    return result


def require_python() -> None:
    if sys.version_info < (3, 8):
        _fail("PYTHON_UNSUPPORTED", "安装器需要 Python 3.8 或更高版本。", "runtime")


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
        _fail("UV_REQUIRED", "未找到 uv。请重新运行并增加 --install-missing，允许安装缺失依赖。", "runtime")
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
    _fail("UV_INSTALL_FAILED", "uv 安装失败，已依次尝试清华、阿里云和官方源。", "runtime")


def run_setup(uv: str, dry_run: bool) -> None:
    sync = [uv, "sync", "--frozen", "--no-dev", "--no-editable", "--project", str(PLUGIN_ROOT)]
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
            _fail("RUNTIME_DEPENDENCY_INSTALL_FAILED", "Python 依赖安装失败，已尝试全部配置源。", "runtime")
    for command in (
        [uv, "run", "--no-sync", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "setup"],
        [uv, "run", "--no-sync", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "healthcheck"],
    ):
        if dry_run:
            print("[计划] " + " ".join(command))
        else:
            try:
                subprocess.check_call(command, env=mirror_environment())
            except subprocess.CalledProcessError as exc:
                raise InstallFailure("RUNTIME_SETUP_FAILED", "本地运行环境初始化或健康检查失败。", "runtime") from exc


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        _fail("CLIENT_CONFIG_INVALID", f"配置文件格式错误，应为 JSON 对象：{path}", "registration")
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
        if target.exists() or target.is_symlink():
            backup = target.with_name(target.name + ".trade-helper-backup")
            if backup.exists():
                shutil.rmtree(backup) if backup.is_dir() else backup.unlink()
            target.rename(backup)
        # Keep installed Skills usable after the downloaded/extracted plugin folder is removed.
        shutil.copytree(source, target)


def _install_mcp(config_path: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"[计划] 写入 MCP 配置 {config_path}")
        return
    config = _load_json(config_path)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        _fail("CLIENT_MCP_CONFIG_INVALID", f"mcpServers 配置格式错误：{config_path}", "registration")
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


def _codex_plugin_installed(command: str) -> bool:
    """Return whether Codex has an installed and enabled Trade Helper plugin."""
    result = subprocess.run(
        [command, "plugin", "list", "--json"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False
    installed = payload.get("installed", []) if isinstance(payload, dict) else []
    return any(
        isinstance(item, dict)
        and item.get("name") == "trade-helper"
        and item.get("installed") is True
        and item.get("enabled") is True
        for item in installed
    )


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
    if not command:
        _fail("CODEX_NOT_FOUND", "未找到 Codex 客户端，无法完成 Codex 插件注册。", "registration")
    marketplace_root = PLUGIN_ROOT.parents[1]
    marketplace_file = marketplace_root / ".agents" / "plugins" / "marketplace.json"
    if marketplace_file.is_file():
        commands = (
            [command, "plugin", "marketplace", "add", str(marketplace_root)],
            [command, "plugin", "add", "trade-helper@trade-helper-local"],
        )
        if dry_run:
            for args in commands:
                print("[计划] " + " ".join(args))
        else:
            # Adding an already configured local marketplace may fail; installation can still proceed.
            subprocess.run(commands[0], check=False)
            subprocess.check_call(commands[1])
    elif _codex_plugin_installed(command):
        print("[正常] Codex 已安装 Trade Helper 插件，将继续初始化本地运行环境。")
    else:
        _fail(
            "CODEX_PLUGIN_SOURCE_UNAVAILABLE",
            "当前目录不包含插件 marketplace，Codex 中也未安装或启用 Trade Helper。"
            "请从完整发布包运行安装器。",
            "registration",
        )
    _install_codex_mcp(command, dry_run=dry_run)
    print(f"[{'计划' if dry_run else '完成'}] {'将配置' if dry_run else '已配置'} Codex")


def _verify_client_registration(client: str) -> None:
    if client == "codex":
        command = _find_codex()
        if not command:
            _fail("CODEX_NOT_FOUND", "Codex 注册验收失败：未找到 Codex 客户端。", "registration")
        if not _codex_plugin_installed(command):
            _fail("CODEX_PLUGIN_NOT_READY", "Codex 注册验收失败：Trade Helper 插件未安装或未启用。", "registration")
        result = subprocess.run(
            [command, "mcp", "get", "trade-helper"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            _fail("CODEX_MCP_NOT_REGISTERED", "Codex 注册验收失败：客户端未找到 trade-helper MCP。", "registration")
        return
    config_path = CLIENT_CONFIGS[client][1]
    config = _load_json(config_path)
    servers = config.get("mcpServers")
    entry = servers.get("trade-helper") if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        _fail("CLIENT_MCP_NOT_REGISTERED", f"{client} 注册验收失败：配置中缺少 trade-helper MCP。", "registration")
    if entry.get("command") != str(runtime_python_path()) or entry.get("args") != ["-m", "trade_helper.mcp_server"]:
        _fail("CLIENT_MCP_RUNTIME_MISMATCH", f"{client} 注册验收失败：trade-helper MCP 未使用已验收的本地运行环境。", "registration")


def _run_full_verification(dry_run: bool) -> dict[str, Any]:
    command = [str(runtime_python_path()), str(PLUGIN_ROOT / "scripts" / "verify_install.py"), "--json"]
    if dry_run:
        print("[计划] " + " ".join(command))
        return {}
    if not runtime_python_path().is_file():
        _fail("RUNTIME_NOT_FOUND", "安装验收失败：未找到外贸助手本地运行环境。", "verification")
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, env=mirror_environment())
    except OSError as exc:
        raise InstallFailure("INSTALL_VERIFICATION_START_FAILED", f"安装验收无法启动：{exc}", "verification") from exc
    try:
        output_lines = [line for line in result.stdout.splitlines() if line.strip()]
        payload = json.loads(output_lines[-1])
    except (IndexError, json.JSONDecodeError):
        raise InstallFailure("INSTALL_VERIFICATION_INVALID_OUTPUT", "安装验收未返回有效结果，请重新运行安装器。", "verification") from None
    if result.returncode != 0 or not payload.get("ok"):
        details = "\n".join(f"- {item}" for item in payload.get("errors") or ["未知验收错误"])
        _fail("INSTALL_VERIFICATION_FAILED", "外贸助手安装验收失败：\n" + details, "verification")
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


def _smtp_configured() -> bool:
    home = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    config_file = Path(os.getenv("TRADE_HELPER_CONFIG", str(home / "config" / "trade-helper.json"))).expanduser()
    smtp_path = home / "config" / "smtp.json"
    try:
        if config_file.is_file():
            config = json.loads(config_file.read_text(encoding="utf-8"))
            if isinstance(config, dict) and config.get("smtp_config"):
                smtp_path = Path(str(config["smtp_config"])).expanduser()
    except (OSError, json.JSONDecodeError):
        return False
    return smtp_path.is_file()


def _execute_install(args: argparse.Namespace) -> dict[str, Any]:
    require_python()
    clients = list(dict.fromkeys(CLIENTS if args.all else (args.client or detected_clients())))
    if not clients:
        _fail(
            "NO_SUPPORTED_CLIENTS",
            "没有检测到支持的客户端。请使用 --client codex 等参数明确指定。",
            "client_detection",
        )

    result = _base_result(clients)
    print(f"系统：{platform.system()} {platform.machine()}")
    print("客户端：" + "、".join(clients))
    print("依赖下载：优先使用清华源，失败后尝试阿里云源和官方源。")
    uv = ensure_uv(args.install_missing, args.dry_run)
    run_setup(uv, args.dry_run)
    result["runtime"] = {
        "status": "planned" if args.dry_run else "ready",
        "python": str(runtime_python_path()),
    }

    for client in clients:
        install_client(client, args.dry_run)
        result["registration"][client] = {
            "status": "planned" if args.dry_run else "registered",
            "restart_required": not args.dry_run,
        }

    verification = _run_full_verification(args.dry_run)
    if args.dry_run:
        result["status"] = "planned"
        result["verification"] = {"status": "planned", "checks": {}}
        result["next_action"] = "run_install"
        print("\n安装计划检查完成；尚未修改或安装任何内容。")
        return result

    for client in clients:
        _verify_client_registration(client)
    _print_verification_report(verification, clients)
    result["verification"] = {
        "status": "passed",
        "checks": verification.get("checks", {}),
        "tool_count": verification.get("tool_count", 0),
        "resource_count": verification.get("resource_count", 0),
    }

    if args.configure_email:
        try:
            subprocess.check_call(
                [uv, "run", "--no-sync", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "configure", "email"],
                env=mirror_environment(),
            )
        except subprocess.CalledProcessError as exc:
            raise InstallFailure("EMAIL_SETUP_FAILED", "发件邮箱配置未完成。", "email_setup") from exc

    if _smtp_configured():
        result["status"] = "needs_restart"
        result["next_action"] = "restart_client"
    else:
        result["status"] = "needs_email_setup"
        result["warnings"].append({
            "code": "EMAIL_NOT_CONFIGURED",
            "message": "核心功能已安装；发送邮件前仍需配置邮箱授权码。",
        })
        result["next_action"] = "configure_email"
    print("\n外贸助手安装完成。请重启对应客户端，然后直接查询客户、寻找潜客或生成邮件预览。")
    return result


def _run_json(args: argparse.Namespace) -> int:
    """Run installation with all human and child-process logs redirected to stderr."""
    saved_stdout = os.dup(sys.stdout.fileno())
    sys.stdout.flush()
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    try:
        try:
            result = _execute_install(args)
            exit_code = 0
        except BaseException as exc:
            if isinstance(exc, KeyboardInterrupt):
                result = _failure_result(InstallFailure("INSTALL_CANCELLED", "安装已取消。", "install"), args.client)
            else:
                result = _failure_result(exc, args.client)
            exit_code = 1
    finally:
        sys.stdout.flush()
        os.dup2(saved_stdout, sys.stdout.fileno())
        os.close(saved_stdout)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = InstallerArgumentParser(description="外贸助手一键安装器（中国大陆镜像优先）")
    parser.add_argument("--client", choices=CLIENTS, action="append", help="指定客户端；省略时自动检测")
    parser.add_argument("--all", action="store_true", help="配置全部五个客户端")
    parser.add_argument("--install-missing", action="store_true", help="允许安装 uv 和 Python 运行环境")
    parser.add_argument("--dry-run", action="store_true", help="只显示安装计划")
    parser.add_argument("--configure-email", action="store_true", help="安装后启动邮箱配置向导")
    parser.add_argument("--json", action="store_true", help="标准输出只返回机器可读的最终结果")
    return parser


def main(argv: list[str] | None = None) -> None:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    json_requested = "--json" in raw_args
    try:
        args = build_parser().parse_args(raw_args)
    except InstallFailure as exc:
        if json_requested:
            print(json.dumps(_failure_result(exc), ensure_ascii=False, separators=(",", ":")))
            raise SystemExit(2) from exc
        raise SystemExit(exc.message) from exc
    if args.json:
        raise SystemExit(_run_json(args))
    try:
        _execute_install(args)
    except InstallFailure as exc:
        raise SystemExit(exc.message) from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit("安装子进程执行失败，请保留上方错误信息后重试。") from exc


if __name__ == "__main__":
    main()
