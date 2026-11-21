"""SMTP configuration parsing without leaking authentication inputs in errors."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

from pydantic import JsonValue, TypeAdapter, ValidationError

from .config import configured_path
from .email_models import SMTPSettings
from .email_values import EmailPlanError


def load_smtp_config(path: Path | None = None) -> dict[str, JsonValue]:
    selected = path or configured_path("smtp_config")
    config: dict[str, JsonValue] = {}
    try:
        if selected.exists():
            config = TypeAdapter(dict[str, JsonValue]).validate_json(selected.read_bytes())
    except (OSError, ValidationError):
        raise EmailPlanError("SMTP configuration is invalid. Repair the email settings before sending.") from None
    return resolve_smtp_environment(config)


def resolve_smtp_environment(source: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Apply the same environment fallback to stored and newly edited settings."""
    config = dict(source)
    mapping = {
        "host": "SMTP_HOST", "port": "SMTP_PORT", "username": "SMTP_USERNAME", "password": "SMTP_PASSWORD",
        "from_email": "SMTP_FROM_EMAIL", "from_name": "SMTP_FROM_NAME", "reply_to": "SMTP_REPLY_TO", "sender_company": "SMTP_SENDER_COMPANY",
    }
    for name, variable in mapping.items():
        if not config.get(name) and os.getenv(variable):
            config[name] = os.environ[variable]
    for name, variable in {"use_tls": "SMTP_USE_TLS", "use_ssl": "SMTP_USE_SSL"}.items():
        if name not in config and os.getenv(variable):
            config[name] = os.environ[variable].casefold() in {"1", "true", "yes", "on"}
    port = config.get("port")
    if port:
        if not isinstance(port, (str, int)) or isinstance(port, bool):
            raise EmailPlanError("SMTP port is invalid.")
        try:
            config["port"] = int(port)
        except ValueError:
            raise EmailPlanError("SMTP port is invalid.") from None
    return config


def load_smtp_settings(path: Path | None = None) -> SMTPSettings:
    return parse_smtp_settings(load_smtp_config(path))


def parse_smtp_settings(source: Mapping[str, JsonValue]) -> SMTPSettings:
    """Parse one resolved snapshot without logging authentication values."""
    try:
        values = dict(source)
        for name in ("from_name", "reply_to", "username", "password"):
            if values.get(name) is None:
                values.pop(name, None)
        if "use_tls" not in values and TypeAdapter(bool).validate_python(values.get("use_ssl", False)):
            values["use_tls"] = False
        settings = SMTPSettings.model_validate(values)
    except ValidationError:
        raise EmailPlanError("SMTP settings are incomplete or invalid. Complete email setup before sending.") from None
    if settings.use_ssl and settings.use_tls:
        raise EmailPlanError("Choose either SMTP SSL or STARTTLS, not both.")
    if settings.username and not settings.password.get_secret_value():
        raise EmailPlanError("SMTP password is required when username is configured.")
    return settings
