"""Validate the office HTTPS endpoint before stopping any production service.

The installer runs this module with the host's Python 3, before app dependencies exist.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import socket
import subprocess
import sys
import tempfile
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

OFFICE_RANGES = tuple(
    IPv4Network(prefix) for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def office_ip(value: str) -> bool:
    try:
        address = IPv4Address(value)
    except ValueError:
        return False
    return any(address in network for network in OFFICE_RANGES)


def valid_hostname(host: str) -> bool:
    return (
        len(host) <= 253
        and host != "localhost"
        and not host.endswith(".localhost")
        and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        )
    )


def valid_endpoint(host: str, bind_ip: str) -> bool:
    """IP literals must match the listener. DNS resolution is checked at install time."""
    if not office_ip(bind_ip):
        return False
    if re.fullmatch(r"[0-9.]+", host):
        return host == bind_ip
    return valid_hostname(host)


def interfaces() -> dict[str, str]:
    """Return local IPv4 addresses and interface names, without making connections."""
    if sys.platform == "darwin":
        output = subprocess.check_output(["/sbin/ifconfig", "-a"], text=True, timeout=3)
        devices = {}
        device = ""
        for line in output.splitlines():
            if line and not line[0].isspace():
                device = line.partition(":")[0]
            elif line.strip().startswith("inet "):
                devices[line.split()[1]] = device
        return devices
    links = json.loads(
        subprocess.check_output(["ip", "-j", "-4", "addr", "show", "up"])
    )
    return {
        addr["local"]: link["ifname"] for link in links for addr in link["addr_info"]
    }


def office_interface(name: str) -> bool:
    return bool(re.fullmatch(r"(?:en|eth|wl|bond)[a-zA-Z0-9_.-]+", name))


def select_endpoint(
    host: str, bind_ip: str, devices: dict[str, str]
) -> tuple[str, str]:
    host = host.lower().removesuffix(".")
    if host and re.fullmatch(r"[0-9.]+", host):
        bind_ip = bind_ip or host
    elif host:
        if not valid_hostname(host):
            raise ValueError("团队主机名无效，不能使用 localhost 或回环地址。")
        records = {
            item[4][0] for item in socket.getaddrinfo(host, None, socket.AF_INET)
        }
        if len(records) != 1 or (bind_ip and bind_ip not in records):
            raise ValueError("团队主机名必须解析到唯一的办公内网监听地址。")
        bind_ip = records.pop()
    elif not bind_ip:
        candidates = [
            address
            for address, name in devices.items()
            if office_ip(address) and office_interface(name)
        ]
        if len(candidates) != 1:
            raise ValueError("无法唯一确定办公网卡，请显式设置 TRADE_HELPER_BIND_IP。")
        bind_ip = candidates[0]
    host = host or bind_ip
    if not valid_endpoint(host, bind_ip) or not office_interface(devices.get(bind_ip, "")):
        raise ValueError(
            "请使用本机已分配的办公内网 IPv4 地址，核对 TRADE_HELPER_HOST 和 TRADE_HELPER_BIND_IP。"
        )
    return host, bind_ip


def installed_endpoint(root: Path) -> tuple[str, str]:
    """Read the previous binding without trusting a request Host header."""
    web = root / "services/local.trade-helper-team.web.plist"
    compose = root / "compose.env"
    if sys.platform == "darwin" and web.is_file():
        values = plistlib.loads(web.read_bytes())["EnvironmentVariables"]
    elif sys.platform != "darwin" and compose.is_file():
        values = dict(
            line.split("=", 1)
            for line in compose.read_text().splitlines()
            if line.startswith(("TRADE_HELPER_HOST=", "TRADE_HELPER_BIND_IP="))
        )
    else:
        values = {}
    host = values.get("TRADE_HELPER_HOST", "")
    bind_ip = values.get("TRADE_HELPER_BIND_IP", "")
    if (root / "release-version").exists() and not (host or bind_ip):
        raise ValueError("原实例未登记办公网地址，请指定 TRADE_HELPER_BIND_IP。")
    return host, bind_ip


def startup_endpoint(root: Path, devices: dict[str, str]) -> tuple[str, str]:
    """Keep a configured DNS name, but replace a DHCP address no longer assigned."""
    host, address = installed_endpoint(root)
    if host and not re.fullmatch(r"[0-9.]+", host):
        return select_endpoint(host, "", devices)
    if office_ip(address) and office_interface(devices.get(address, "")):
        return select_endpoint(host, address, devices)
    return select_endpoint("", "", devices)


def admin_socket(root: Path) -> str:
    return "unix/" + str(root / "services/caddy.sock")


def proxy_config(root: Path, endpoint: tuple[str, str] | None) -> str:
    """Use only the installed template. A fallback can keep localhost alone."""
    template = (root / "services/Caddyfile.template").read_text()
    template = template.replace("__ADMIN_SOCKET__", json.dumps(admin_socket(root) + "|0600", ensure_ascii=False))
    if endpoint is None:
        start = template.index("https://__HOST__:")
        end = template.index("https://localhost:", start)
        return "# team-endpoint - -\n" + (template[:start] + template[end:]).replace("__HOST__", "localhost")
    host, address = endpoint
    if not valid_endpoint(host, address):
        raise ValueError("局域网地址无效")
    return f"# team-endpoint {host} {address}\n" + template.replace("__HOST__", host).replace("__BIND_IP__", address)


def publish_config(root: Path, content: str) -> Path:
    target = root / "services/Caddyfile"
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, target)
    return target


def prepare_proxy(root: Path, devices: dict[str, str]) -> Path:
    """Render one atomic configuration for both launchd's Caddy and system status."""
    return publish_config(root, proxy_config(root, startup_endpoint(root, devices)))


def proxy_endpoint(path: Path) -> tuple[str, str]:
    with path.open() as config:
        line = config.readline(512).split()
    if len(line) != 4 or line[:2] != ["#", "team-endpoint"]:
        raise ValueError("未找到当前监听地址")
    return line[2], line[3]


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--proxy":
            config = prepare_proxy(Path(sys.argv[2]), interfaces())
            caddy = "/opt/homebrew/bin/caddy"
            os.execl(caddy, caddy, "run", "--config", str(config))
        name = os.environ.get("TRADE_HELPER_HOST", "")
        address = os.environ.get("TRADE_HELPER_BIND_IP", "")
        if name or address:
            print(*select_endpoint(name, address, interfaces()))
        else:
            print(*startup_endpoint(Path(sys.argv[1]), interfaces()))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"办公内网配置检查失败。{error}")
