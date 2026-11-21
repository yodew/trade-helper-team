"""Managed dependency provisioning, isolated from registration and CLI presentation."""

from __future__ import annotations

import os
import re
import shutil
import site
import subprocess
import sys
from pathlib import Path

from install_errors import InstallFailure
from install_runtime import managed_home, reusing_runtime, runtime_directory, runtime_python

PIP_INDEXES = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)
UV_PYTHON_MIRROR = "https://registry.npmmirror.com/-/binary/python-build-standalone"


def _runtime_fail(code: str, message: str, stage: str) -> None:
    raise InstallFailure(code, message, stage)


def require_python() -> None:
    if sys.version_info < (3, 8):
        _runtime_fail("PYTHON_UNSUPPORTED", "安装器需要 Python 3.8 或更高版本。", "runtime")


def _uv_candidates() -> list[str | None]:
    base = Path(site.getuserbase())
    return [
        os.getenv("TRADE_HELPER_MANAGED_UV"),
        str(managed_home() / "tools/uv/0.13.1" / ("uv.exe" if os.name == "nt" else "uv")),
        shutil.which("uv"),
        str(base / "bin" / "uv"),
        str(base / "Scripts" / "uv.exe"),
        str(Path.home() / ".local" / "bin" / "uv"),
    ]


def _compatible_uv(path: str) -> bool:
    try:
        result = subprocess.run([path, "--version"], capture_output=True, text=True, check=False, timeout=5)
        match = re.match(r"uv (0)\.(13)\.(\d+)(?:\s|$)", result.stdout)
        return result.returncode == 0 and match is not None and int(match.group(3)) >= 1
    except (OSError, subprocess.TimeoutExpired):
        return False


def _find_uv() -> str | None:
    return next((item for item in _uv_candidates() if item and Path(item).is_file() and _compatible_uv(item)), None)


def mirror_environment(index: str = PIP_INDEXES[0]) -> dict[str, str]:
    env = dict(os.environ)
    root = managed_home()
    env.pop("UV_NO_MANAGED_PYTHON", None)
    env.pop("UV_PYTHON_DOWNLOADS_JSON_URL", None)
    env.update({
        "PIP_INDEX_URL": index,
        "UV_DEFAULT_INDEX": index,
        "UV_INDEX_URL": index,
        "UV_PYTHON_INSTALL_MIRROR": UV_PYTHON_MIRROR,
        "UV_PROJECT_ENVIRONMENT": str(runtime_directory()),
        "UV_PYTHON_INSTALL_DIR": str(root / "tools/python"),
        "UV_PYTHON_BIN_DIR": str(root / "tools/bin"),
        "UV_CACHE_DIR": str(root / "cache/uv"),
        "UV_MANAGED_PYTHON": "true",
        "UV_PYTHON": "3.12",
    })
    if index == PIP_INDEXES[-1]:
        env.pop("UV_PYTHON_INSTALL_MIRROR", None)
    return env


def runtime_python_path() -> Path:
    return runtime_python(runtime_directory())


def ensure_uv(install_missing: bool, dry_run: bool) -> str:
    uv = _find_uv()
    if uv:
        print(f"[正常] 已找到 uv：{uv}")
        return uv
    if dry_run:
        print("[计划] 校验并安装受管 uv 0.13.1；不会修改系统或用户 site-packages。")
        return "uv"
    if not install_missing:
        _runtime_fail("UV_REQUIRED", "未找到已验证兼容的 uv 0.13.x。增加 --install-missing 后将安装私有 uv 版本。", "runtime")
    scripts = Path(__file__).resolve().parent
    if os.name == "nt":
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell is None:
            _runtime_fail("BOOTSTRAP_SHELL_REQUIRED", "未找到 PowerShell，无法启动受管依赖引导。", "runtime")
        command = [shell, "-NoProfile", "-NonInteractive", "-File", str(scripts / "bootstrap-uv.ps1")]
    else:
        command = ["/bin/sh", str(scripts / "bootstrap-uv.sh")]
    result = subprocess.run(command, capture_output=False, stdout=subprocess.PIPE, text=True, check=False)
    candidate = result.stdout.strip()
    if result.returncode == 0 and candidate and Path(candidate).is_file() and _compatible_uv(candidate):
        return candidate
    _runtime_fail("UV_INSTALL_FAILED", "受管 uv 引导或校验失败，未修改系统环境。", "runtime")


def run_setup(uv: str, dry_run: bool, plugin_root: Path) -> None:
    sync = [uv, "sync", "--frozen", "--no-dev", "--no-editable", "--project", str(plugin_root)]
    if dry_run:
        print("[计划] " + " ".join(sync))
    elif not reusing_runtime():
        errors: list[str] = []
        for index in PIP_INDEXES:
            print(f"正在使用依赖源：{index}")
            try:
                subprocess.check_call(sync, env=mirror_environment(index))
                break
            except subprocess.CalledProcessError as exc:
                errors.append(f"{index}: {exc}")
        else:
            _runtime_fail("RUNTIME_DEPENDENCY_INSTALL_FAILED", "Python 依赖安装失败，已尝试全部配置源。", "runtime")
    for command in (
        [uv, "run", "--no-sync", "--no-dev", "--project", str(plugin_root), "trade-helper", "setup"],
        [uv, "run", "--no-sync", "--no-dev", "--project", str(plugin_root), "trade-helper", "healthcheck"],
    ):
        if dry_run:
            print("[计划] " + " ".join(command))
        else:
            try:
                subprocess.check_call(command, env=mirror_environment())
            except subprocess.CalledProcessError as exc:
                raise InstallFailure("RUNTIME_SETUP_FAILED", "本地运行环境初始化或健康检查失败。", "runtime") from exc
