from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def workspace_dir() -> Path:
    return Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser().resolve()


def config_path() -> Path:
    default = workspace_dir() / "config" / "trade-helper.json"
    return Path(os.getenv("TRADE_HELPER_CONFIG", str(default))).expanduser().resolve()


def default_config() -> dict[str, Any]:
    root = workspace_dir()
    return {
        "workspace_dir": str(root),
        "customer_db": str(root / "data" / "customers.sqlite"),
        "outbox_dir": str(root / "outbox"),
        "smtp_config": str(root / "config" / "smtp.json"),
        "logs_dir": str(root / "logs"),
        "backups_dir": str(root / "backups"),
        "default_language": "en",
        "business_timezone": "Asia/Shanghai",
        "send_requires_preview": True,
        "record_send_events": True,
        "max_batch_recipients": 50,
        "max_attachment_bytes": 20 * 1024 * 1024,
        "max_attachment_files": 200,
        "send_delay_seconds": 1.0,
        "plan_expiry_hours": 24,
        "schema_version": 2,
    }


def load_config() -> dict[str, Any]:
    config = default_config()
    path = config_path()
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"Config must contain a JSON object: {path}")
        config.update(loaded)
    return config


def configured_path(key: str) -> Path:
    return Path(str(load_config()[key])).expanduser().resolve()


def ensure_workspace() -> dict[str, Any]:
    config = load_config()
    for key in ("workspace_dir", "outbox_dir", "logs_dir", "backups_dir"):
        Path(str(config[key])).expanduser().mkdir(parents=True, exist_ok=True)
    for key in ("customer_db", "smtp_config"):
        Path(str(config[key])).expanduser().parent.mkdir(parents=True, exist_ok=True)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        _restrict_private_file(path)
    return config


def _restrict_private_file(path: Path) -> None:
    """Limit private configuration access where POSIX permissions are available."""
    try:
        path.chmod(0o600)
    except OSError:
        pass


def write_smtp_config(payload: dict[str, Any]) -> Path:
    config = ensure_workspace()
    path = Path(str(config["smtp_config"])).expanduser()
    from pydantic import JsonValue, TypeAdapter
    from .configuration_files import read_configuration, write_configuration
    from .runtime_activity import runtime_activity_lock

    with runtime_activity_lock():
        original = read_configuration(path)
        changes = TypeAdapter(dict[str, JsonValue]).validate_python(payload)
        write_configuration(path, {**original.values, **changes}, original)
    return path


def write_smtp_template(overwrite: bool = False) -> Path:
    config = ensure_workspace()
    path = Path(str(config["smtp_config"])).with_name("smtp.example.json")
    if path.exists() and not overwrite:
        return path
    payload = {
        "host": "smtp.example.com",
        "port": 587,
        "username": "sender@example.com",
        "password": "app-password",
        "from_email": "sender@example.com",
        "from_name": "Your Name",
        "reply_to": "sender@example.com",
        "use_tls": True,
        "use_ssl": False,
        "sender_company": "Your Company",
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
