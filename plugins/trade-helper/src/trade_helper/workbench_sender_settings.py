"""Private sender configuration edits; never connect to SMTP or return its secret."""

from __future__ import annotations

import os
from email.errors import HeaderParseError
from email.headerregistry import Address

from pydantic import JsonValue, ValidationError
from typing_extensions import assert_never

from .configuration_files import read_configuration, write_configuration
from .email_smtp import parse_smtp_settings, resolve_smtp_environment
from .email_values import EmailPlanError
from .maintenance_models import MaintenanceError
from .runtime_activity import runtime_activity_lock
from .workbench_settings import SettingsService
from .workbench_settings_models import SenderChange, SenderView


def sender_view(service: SettingsService) -> SenderView:
    snapshot = read_configuration(service.smtp_path)
    revision = service.revision(service.smtp_path, snapshot)
    environment = any(name.startswith("SMTP_") and bool(value) for name, value in os.environ.items())
    try:
        resolved = resolve_smtp_environment(snapshot.values)
        try:
            parse_smtp_settings(resolved)
            configured = True
        except EmailPlanError:
            configured = False
        transport = "ssl" if resolved.get("use_ssl", False) else "starttls" if resolved.get("use_tls", True) else "plain"
        public = {key: resolved[key] for key in ("host", "port", "username", "from_email", "from_name", "reply_to", "sender_company") if key in resolved}
        return SenderView.model_validate({**public, "configured": configured, "revision": revision, "transport": transport, "has_password": bool(resolved.get("password")), "environment_available": environment})
    except (EmailPlanError, ValidationError):
        return SenderView(configured=False, revision=revision, has_password=bool(snapshot.values.get("password")), environment_available=environment)


def save_sender(service: SettingsService, change: SenderChange) -> SenderView:
    """Preserve unknown keys, blank-secret meaning and active-delivery exclusion."""
    try:
        with runtime_activity_lock():
            snapshot = read_configuration(service.smtp_path)
            service.require_revision(service.smtp_path, snapshot, change.expected_revision)
            values = {**snapshot.values, **change.model_dump(mode="json", exclude={"password", "expected_revision", "transport"})}
            if change.password.get_secret_value():
                values["password"] = change.password.get_secret_value()
            match change.transport:
                case "ssl":
                    values.update(use_ssl=True, use_tls=False)
                case "starttls":
                    values.update(use_ssl=False, use_tls=True)
                case "plain":
                    values.update(use_ssl=False, use_tls=False)
                case unexpected:
                    assert_never(unexpected)
            typed = dict[str, JsonValue](values)
            settings = parse_smtp_settings(resolve_smtp_environment(typed))
            try:
                addresses = [Address(addr_spec=settings.from_email)]
                if settings.reply_to:
                    addresses.append(Address(addr_spec=settings.reply_to))
                if any(not address.domain for address in addresses) or any("\r" in value or "\n" in value for value in (settings.from_name, settings.username)):
                    raise MaintenanceError("SMTP_INPUT_INVALID", "发件地址或名称格式不正确，请检查输入。")
            except (ValueError, HeaderParseError):
                raise MaintenanceError("SMTP_INPUT_INVALID", "发件地址格式不正确，请填写单个完整邮箱。") from None
            write_configuration(service.smtp_path, typed, snapshot)
    except EmailPlanError:
        raise MaintenanceError("SMTP_INPUT_INVALID", "邮箱设置不完整或无效，请检查服务器、端口、加密方式与授权码。") from None
    return sender_view(service)
