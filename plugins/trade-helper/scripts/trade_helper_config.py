#!/usr/bin/env python3
"""Shared configuration helpers for Trade Helper plugin scripts."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORKSPACE = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
DEFAULT_CONFIG_PATH = DEFAULT_WORKSPACE / "config" / "trade-helper.json"


def default_config() -> dict[str, Any]:
    workspace = DEFAULT_WORKSPACE
    return {
        "workspace_dir": str(workspace),
        "customer_db": str(workspace / "data" / "customers.sqlite"),
        "outbox_dir": str(workspace / "outbox"),
        "smtp_config": str(workspace / "config" / "smtp.json"),
        "logs_dir": str(workspace / "logs"),
        "backups_dir": str(workspace / "backups"),
        "default_language": "en",
        "send_requires_preview": True,
        "record_send_events": True,
        "schema_version": 1,
    }


def config_path() -> Path:
    return Path(os.getenv("TRADE_HELPER_CONFIG", str(DEFAULT_CONFIG_PATH))).expanduser()


def load_config() -> dict[str, Any]:
    config = default_config()
    path = config_path()
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        config.update(loaded)
    return config


def path_from_config(key: str) -> Path:
    value = load_config()[key]
    return Path(value).expanduser()


def ensure_workspace() -> dict[str, Any]:
    config = load_config()
    for key in ["workspace_dir", "customer_db", "outbox_dir", "smtp_config", "logs_dir", "backups_dir"]:
        path = Path(config[key]).expanduser()
        if key in {"customer_db", "smtp_config"}:
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path.mkdir(parents=True, exist_ok=True)
    cfg_path = config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if not cfg_path.exists():
        cfg_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return config


def write_smtp_template(overwrite: bool = False) -> Path:
    config = ensure_workspace()
    template_path = Path(config["smtp_config"]).expanduser().with_name("smtp.example.json")
    if template_path.exists() and not overwrite:
        return template_path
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
    template_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return template_path
