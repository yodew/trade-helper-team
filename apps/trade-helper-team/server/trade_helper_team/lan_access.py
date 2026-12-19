"""Admin-confirmed changes to the installed macOS HTTPS listener."""

import fcntl
import os
import subprocess
import time
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import lan


class LanStatus(BaseModel):
    bound_ip: str | None = None
    current_ip: str | None = None
    interface: str | None = None
    proposed_url: str | None = None
    notice: str | None = None


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_ip: str = Field(min_length=7, max_length=15)
    bound_ip: str | None = Field(max_length=15)


def configured_root() -> Path | None:
    path = os.environ.get("TRADE_HELPER_PROXY_CONFIG")
    if path and os.environ.get("TRADE_HELPER_HTTPS_PORT") == "8443":
        return Path(path).parent.parent
    return None


def network_status() -> LanStatus | None:
    root = configured_root()
    if root is None:
        return None
    state = LanStatus()
    try:
        old = lan.proxy_endpoint(root / "services/Caddyfile")
        if lan.valid_endpoint(*old):
            state.bound_ip = old[1]
        devices = lan.interfaces()
        host, ip = lan.startup_endpoint(root, devices)
        state.current_ip = ip
        state.interface = devices[ip]
        state.proposed_url = f"https://{host}:8443/login"
        if not (root / "services/caddy.sock").is_socket():
            state.notice = "代理控制连接不可用，请检查本机 Caddy 服务。"
    except (ValueError, OSError, subprocess.SubprocessError):
        state.notice = "无法确定唯一的办公网地址，请检查网络连接、网卡或内网域名。"
    return state


def reload_proxy(root: Path, content: str) -> None:
    subprocess.run(
        ["/opt/homebrew/bin/caddy", "reload", "--address", lan.admin_socket(root),
         "--adapter", "caddyfile", "--config", "-"],
        input=content, text=True, check=True, timeout=5, capture_output=True,
    )


def verify_https(root: Path, endpoint: tuple[str, str]) -> None:
    """Pin both the actual interface and the original installation's CA."""
    host, ip = endpoint
    ca = root / "caddy/caddy/pki/authorities/local/root.crt"
    for path in ("api/v1/health/live", "login"):
        for attempt in range(3):
            check = subprocess.run(
                ["/usr/bin/curl", "-q", "-sS", "--noproxy", "*", "--max-time", "2",
                 "--cacert", str(ca), "--resolve", f"{host}:8443:{ip}",
                 "--output", "/dev/null", "--write-out", "%{http_code}", f"https://{host}:8443/{path}"],
                text=True, capture_output=True, timeout=3,
            )
            if check.returncode == 0 and check.stdout == "200":
                break
            if attempt == 2:
                raise OSError("HTTPS check failed")
            time.sleep(0.3)


def refresh_access(request: RefreshRequest) -> LanStatus:
    root = configured_root()
    if root is None:
        raise HTTPException(409, "Managed proxy unavailable")
    try:
        with (root / "services/refresh.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = network_status()
            if (not state or state.notice or state.bound_ip != request.bound_ip
                    or state.current_ip != request.current_ip):
                raise HTTPException(409, "Network changed")
            endpoint = lan.startup_endpoint(root, lan.interfaces())
            if endpoint[1] != request.current_ip:
                raise HTTPException(409, "Network changed")
            previous = (root / "services/Caddyfile").read_text()
            config = lan.proxy_config(root, endpoint)
            if config == previous:
                verify_https(root, endpoint)
                return state
            try:
                reload_proxy(root, config)
                verify_https(root, endpoint)
                if lan.startup_endpoint(root, lan.interfaces()) != endpoint:
                    raise ValueError("Network changed")
                lan.publish_config(root, config)
            except (OSError, ValueError, subprocess.SubprocessError):
                # The old IP may no longer exist. In that case keep the local
                # maintenance site available without advertising a broken LAN URL.
                fallback = previous if state.bound_ip in lan.interfaces() else lan.proxy_config(root, None)
                reload_proxy(root, fallback)
                lan.publish_config(root, fallback)
                raise
            state.bound_ip = endpoint[1]
            return state
    except BlockingIOError:
        raise HTTPException(409, "Refresh in progress") from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(503, "Cannot verify LAN endpoint") from None
