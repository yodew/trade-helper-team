"""Office-only endpoints shared by the installer and system status."""

import plistlib
import socket

import pytest

from trade_helper_team import lan
from trade_helper_team.operations import external_login_url

DEVICES = {"10.1.2.3": "en0", "127.0.0.1": "lo0", "172.17.0.1": "docker0"}


@pytest.mark.parametrize(
    ("host", "port", "bind", "expected"),
    [
        ("localhost", "8443", "", None),
        ("127.0.0.1", "8443", "", None),
        ("team.example", "443", "127.0.0.1", None),
        ("example.com/fake", "443", "10.0.0.1", None),
        ("team.example", "18080", "", None),
        ("team.example", "8443", "", None),
        ("192.168.1.2", "8443", "192.168.1.2", "https://192.168.1.2:8443/login"),
        ("192.168.1.2", "8443", "192.168.1.3", None),
        ("team.example", "8443", "192.168.1.2", "https://team.example:8443/login"),
        ("team.example", "443", "10.0.0.1", "https://team.example/login"),
    ],
)
def test_installed_login_url(monkeypatch, host, port, bind, expected) -> None:
    monkeypatch.setenv("TRADE_HELPER_HOST", host)
    monkeypatch.setenv("TRADE_HELPER_HTTPS_PORT", port)
    monkeypatch.setenv("TRADE_HELPER_BIND_IP", bind)
    assert external_login_url() == expected


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "localhost",
        "x.localhost",
        "0.0.0.0",
        "8.8.8.8",
        "169.254.1.1",
        "192.168.1.777",
    ],
)
def test_reject_non_office_address(address):
    with pytest.raises(ValueError):
        lan.select_endpoint(address, "", DEVICES | {address: "en1"})


def test_reuse_installed_lan_and_reject_stale_or_ambiguous_interfaces(
    tmp_path, monkeypatch
):
    assert lan.select_endpoint("", "", DEVICES) == ("10.1.2.3", "10.1.2.3")
    multiple = DEVICES | {"192.168.1.2": "en1"}
    with pytest.raises(ValueError):
        lan.select_endpoint("", "", multiple)
    with pytest.raises(ValueError):
        lan.select_endpoint("10.1.2.3", "192.168.1.2", multiple)
    with pytest.raises(ValueError):
        lan.select_endpoint("", "192.168.1.2", DEVICES)
    assert lan.select_endpoint("", "10.1.2.3", multiple) == ("10.1.2.3", "10.1.2.3")
    (tmp_path / "release-version").write_text("prior")
    with pytest.raises(ValueError):
        lan.installed_endpoint(tmp_path)
    settings = {"TRADE_HELPER_HOST": "team.example", "TRADE_HELPER_BIND_IP": "10.1.2.3"}
    monkeypatch.setattr(lan.sys, "platform", "darwin")
    (tmp_path / "services").mkdir()
    (tmp_path / "services/local.trade-helper-team.web.plist").write_bytes(
        plistlib.dumps({"EnvironmentVariables": settings})
    )
    assert lan.installed_endpoint(tmp_path) == ("team.example", "10.1.2.3")
    monkeypatch.setattr(lan.sys, "platform", "linux")
    (tmp_path / "compose.env").write_text(
        "".join(f"{key}={value}\n" for key, value in settings.items())
    )
    assert lan.installed_endpoint(tmp_path) == ("team.example", "10.1.2.3")


def test_office_dns_must_match_local_binding(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args: [(0, 0, 0, "", ("10.1.2.3", 0))]
    )
    assert lan.select_endpoint("Team.example", "", DEVICES) == (
        "team.example",
        "10.1.2.3",
    )
    with pytest.raises(ValueError):
        lan.select_endpoint("team.example", "10.1.2.4", DEVICES)


def test_mac_proxy_rebinds_at_launch_and_status_tracks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(lan.sys, "platform", "darwin")
    services = tmp_path / "services"
    services.mkdir()
    old = {"TRADE_HELPER_HOST": "10.0.1.42", "TRADE_HELPER_BIND_IP": "10.0.1.42"}
    (services / "local.trade-helper-team.web.plist").write_bytes(
        plistlib.dumps({"EnvironmentVariables": old})
    )
    (services / "Caddyfile.template").write_text("https://__HOST__:8443 {\n bind __BIND_IP__\n}")
    monkeypatch.setenv("TRADE_HELPER_HTTPS_PORT", "8443")
    path = lan.prepare_proxy(tmp_path, DEVICES | {"10.0.1.42": "utun0"})
    monkeypatch.setenv("TRADE_HELPER_PROXY_CONFIG", str(path))
    assert "bind 10.1.2.3" in path.read_text()
    assert external_login_url() == "https://10.1.2.3:8443/login"
    lan.prepare_proxy(tmp_path, {"192.168.2.10": "en0"})
    assert external_login_url() == "https://192.168.2.10:8443/login"
    for devices in ({"172.17.0.1": "docker0"}, DEVICES | {"192.168.1.2": "en1"}):
        with pytest.raises(ValueError):
            lan.prepare_proxy(tmp_path, devices)
    path.write_text("# team-endpoint 0.0.0.0 0.0.0.0\n")
    assert external_login_url() is None


def test_compose_refresh_keeps_configured_dns(tmp_path, monkeypatch):
    monkeypatch.setattr(lan.sys, "platform", "linux")
    env = tmp_path / "compose.env"
    env.write_text("TRADE_HELPER_HOST=10.1.1.1\nTRADE_HELPER_BIND_IP=10.1.1.1\n")
    assert lan.startup_endpoint(tmp_path, DEVICES) == ("10.1.2.3", "10.1.2.3")
    env.write_text("TRADE_HELPER_HOST=team.example\nTRADE_HELPER_BIND_IP=10.1.1.1\n")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [(0, 0, 0, "", ("10.1.2.3", 0))])
    assert lan.startup_endpoint(tmp_path, DEVICES) == ("team.example", "10.1.2.3")
