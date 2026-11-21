"""Owner bootstrap and separate cookie/header capabilities for loopback sessions."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from pydantic import SecretStr

from .workbench_models import BootstrapGrant, ControlAction, IdentityProof, ServiceRecord, WorkbenchError


def same_secret(actual: str, expected: str) -> bool:
    return secrets.compare_digest(actual.encode("utf-8"), expected.encode("utf-8"))


@dataclass(frozen=True, slots=True)
class Handshake:
    client_nonce: str
    server_nonce: str


@dataclass(frozen=True, slots=True)
class ControlCommand:
    action: ControlAction
    client_nonce: str
    server_nonce: str


@dataclass(frozen=True, slots=True)
class ControlAuthorization:
    action: ControlAction
    server_nonce: str
    signature: str


@dataclass(frozen=True, slots=True)
class PendingControl:
    client_nonce: str
    expires_at: float


def _record_binding(record: ServiceRecord) -> str:
    return json.dumps(record.model_dump(mode="json", exclude={"secret"}), sort_keys=True, separators=(",", ":"))


def identity_signature(record: ServiceRecord, client_nonce: str, server_nonce: str) -> str:
    message = f"identity:{_record_binding(record)}:{client_nonce}:{server_nonce}".encode()
    return hmac.new(record.secret.get_secret_value().encode(), message, hashlib.sha256).hexdigest()


def control_signature(record: ServiceRecord, command: ControlCommand) -> str:
    message = f"control:{_record_binding(record)}:{command.action.value}:{command.client_nonce}:{command.server_nonce}".encode()
    return hmac.new(record.secret.get_secret_value().encode(), message, hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class BrowserGrant:
    cookie: SecretStr
    header: SecretStr


class SessionRegistry:
    """Mutable capability registry, confined to the single ASGI worker's event loop."""

    def __init__(self, record: ServiceRecord) -> None:
        self.record = record
        self.cookie_name = "trade_helper_" + record.instance_id[:12]
        self._cookie = secrets.token_urlsafe(32)
        self._header = secrets.token_urlsafe(32)
        self._expires = time.monotonic() + 8 * 60 * 60
        self._bootstrap: dict[str, float] = {}
        self._control: dict[str, PendingControl] = {}

    def proof(self, challenge: str) -> IdentityProof:
        if len(challenge) != 43 or not challenge.isascii():
            raise WorkbenchError("INVALID_CHALLENGE", "服务身份请求无效。")
        now = time.monotonic()
        self._control = {key: pending for key, pending in self._control.items() if pending.expires_at > now}
        if len(self._control) >= 32:
            self._control.pop(next(iter(self._control)))
        nonce = secrets.token_urlsafe(32)
        self._control[nonce] = PendingControl(challenge, now + 15)
        return IdentityProof(instance_id=self.record.instance_id, pid=self.record.pid, server_nonce=nonce, signature=identity_signature(self.record, challenge, nonce))

    def authorize_control(self, authorization: ControlAuthorization, origin: str | None) -> None:
        pending = self._control.get(authorization.server_nonce)
        if origin is not None or pending is None or pending.expires_at <= time.monotonic():
            raise WorkbenchError("CONTROL_UNAUTHORIZED", "无法确认本机管理请求。")
        command = ControlCommand(authorization.action, pending.client_nonce, authorization.server_nonce)
        if not same_secret(authorization.signature, control_signature(self.record, command)):
            raise WorkbenchError("CONTROL_UNAUTHORIZED", "无法确认本机管理请求。")
        del self._control[authorization.server_nonce]

    def issue_bootstrap(self) -> BootstrapGrant:
        now = time.monotonic()
        self._bootstrap = {key: expiry for key, expiry in self._bootstrap.items() if expiry > now}
        if len(self._bootstrap) >= 8:
            self._bootstrap.pop(next(iter(self._bootstrap)))
        nonce = secrets.token_urlsafe(32)
        self._bootstrap[nonce] = now + 90
        return BootstrapGrant(nonce=SecretStr(nonce))

    def consume_bootstrap(self, nonce: str) -> BrowserGrant:
        # Pop before issuing capabilities: a repeated form cannot establish another session.
        expiry = self._bootstrap.pop(nonce, 0.0)
        now = time.monotonic()
        if expiry <= now:
            raise WorkbenchError("BOOTSTRAP_EXPIRED", "打开凭证已过期，请通过插件重新打开工作台。")
        if self._expires <= now:
            self._cookie = secrets.token_urlsafe(32)
            self._header = secrets.token_urlsafe(32)
            self._expires = now + 8 * 60 * 60
        return BrowserGrant(SecretStr(self._cookie), SecretStr(self._header))

    def authorize_browser(self, cookie: str, header: str) -> None:
        if time.monotonic() >= self._expires:
            raise WorkbenchError("SESSION_EXPIRED", "会话已过期，请通过插件重新打开工作台。")
        if not same_secret(cookie, self._cookie) or not same_secret(header, self._header):
            raise WorkbenchError("SESSION_REQUIRED", "请通过插件打开工作台以建立本机会话。")
