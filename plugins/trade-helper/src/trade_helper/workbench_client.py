"""Bounded loopback IPC; proxies and redirects never receive service capabilities."""

from __future__ import annotations

import logging
import secrets
import socket

import httpx2
from pydantic import ValidationError

from .workbench_auth import ControlCommand, Handshake, control_signature, identity_signature, same_secret
from .workbench_models import BootstrapGrant, ControlAction, IdentityProof, ServiceRecord, WorkbenchError


_LOG = logging.getLogger(__name__)


def _observe(response: httpx2.Response) -> None:
    # Fixed IPC paths only: no query, body, cookies, or authentication headers.
    _LOG.debug("Workbench IPC %s %s %s", response.request.method, response.request.url.path, response.status_code)


def local_client(record: ServiceRecord) -> httpx2.Client:
    limits = httpx2.Limits(max_connections=50, max_keepalive_connections=20, keepalive_expiry=5.0)
    transport = httpx2.HTTPTransport(http2=True, retries=3, limits=limits, trust_env=False, socket_options=[(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)])
    # Short local readiness budgets differ from Internet calls; never follow redirects.
    return httpx2.Client(base_url=record.origin, transport=transport, timeout=httpx2.Timeout(connect=0.25, read=1.0, write=0.25, pool=0.25), trust_env=False, follow_redirects=False, event_hooks={"response": [_observe]})


def _read_small(response: httpx2.Response) -> bytes:
    if response.status_code != 200:
        raise WorkbenchError("WORKBENCH_RESPONSE_INVALID", "本机服务未接受请求，未发送其他管理操作。")
    if response.headers.get("content-encoding", "identity") != "identity":
        raise WorkbenchError("WORKBENCH_RESPONSE_INVALID", "本机管理响应不支持压缩。")
    content = bytearray()
    for chunk in response.iter_raw(chunk_size=8192):
        content.extend(chunk)
        if len(content) > 8192:
            raise WorkbenchError("WORKBENCH_RESPONSE_INVALID", "本机服务返回内容超出限制。")
    return bytes(content)


def _identity(client: httpx2.Client, record: ServiceRecord) -> Handshake:
    challenge = secrets.token_urlsafe(32)
    with client.stream("GET", "/_identity", headers={"X-Trade-Challenge": challenge}) as response:
        proof = IdentityProof.model_validate_json(_read_small(response))
    expected = identity_signature(record, challenge, proof.server_nonce)
    if proof.instance_id != record.instance_id or proof.pid != record.pid or not same_secret(proof.signature, expected):
        raise WorkbenchError("WORKBENCH_IDENTITY_MISMATCH", "无法确认该端口属于外贸助手，未发送管理操作。")
    return Handshake(challenge, proof.server_nonce)


def service_verified(record: ServiceRecord) -> bool:
    try:
        with local_client(record) as client:
            _identity(client, record)
        return True
    except (httpx2.HTTPError, ValidationError, WorkbenchError):
        return False


def _control(record: ServiceRecord, action: ControlAction) -> bytes:
    try:
        with local_client(record) as client:
            handshake = _identity(client, record)
            command = ControlCommand(action, handshake.client_nonce, handshake.server_nonce)
            headers = {"X-Trade-Control-Nonce": command.server_nonce, "X-Trade-Control-Proof": control_signature(record, command)}
            with client.stream("POST", "/_control/" + action.value, headers=headers, json={}) as response:
                return _read_small(response)
    except (httpx2.HTTPError, ValidationError):
        raise WorkbenchError("WORKBENCH_UNAVAILABLE", "工作台暂时无法通信；未强制结束任何进程。") from None


def prepare_browser(record: ServiceRecord) -> BootstrapGrant:
    try:
        return BootstrapGrant.model_validate_json(_control(record, ControlAction.OPEN))
    except ValidationError:
        raise WorkbenchError("WORKBENCH_RESPONSE_INVALID", "打开工作台的响应无效。") from None


def request_shutdown(record: ServiceRecord) -> None:
    _control(record, ControlAction.STOP)
