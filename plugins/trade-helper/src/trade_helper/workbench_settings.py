"""Workbench preferences and read-only status, independent of customer schema."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from pathlib import Path

from pydantic import JsonValue, TypeAdapter, ValidationError

from . import __version__
from .config import load_config, workspace_dir
from .configuration_files import ConfigurationSnapshot, read_configuration, write_configuration
from .database_schema import DatabaseCompatibilityError, inspect_database
from .maintenance_models import MaintenanceError
from .workbench_models import ServiceRecord
from .workbench_settings_models import PreferenceChange, Preferences, SettingsStatus, Theme


@dataclass(frozen=True, slots=True)
class SettingsService:
    record: ServiceRecord
    timezone_name: str
    smtp_path: Path
    backups_dir: Path
    preferences_path: Path

    @classmethod
    def current(cls, record: ServiceRecord, timezone_name: str) -> SettingsService:
        config = load_config()
        return cls(record, timezone_name, Path(str(config["smtp_config"])).expanduser().resolve(), Path(str(config["backups_dir"])).expanduser().resolve(), workspace_dir() / "config/workbench.json")

    def revision(self, path: Path, snapshot: ConfigurationSnapshot) -> str:
        binding = b"settings:" + str(path).encode() + b":" + (b"missing" if snapshot.raw is None else hashlib.sha256(snapshot.raw).digest())
        return hmac.new(self.record.secret.get_secret_value().encode(), binding, hashlib.sha256).hexdigest()

    def require_revision(self, path: Path, snapshot: ConfigurationSnapshot, expected: str) -> None:
        if not hmac.compare_digest(self.revision(path, snapshot), expected):
            raise MaintenanceError("CONFIGURATION_CONFLICT", "配置已变化，请重新加载后再保存。")


def preferences(service: SettingsService) -> Preferences:
    snapshot = read_configuration(service.preferences_path)
    try:
        if snapshot.values.get("version", 1) != 1:
            raise MaintenanceError("PREFERENCES_VERSION_UNSUPPORTED", "工作台偏好来自不支持的版本，已保留原文件。")
        theme = TypeAdapter(Theme).validate_python(snapshot.values.get("theme", "light"))
    except ValidationError:
        raise MaintenanceError("PREFERENCES_INVALID", "工作台主题设置无法识别，已保留原文件。") from None
    return Preferences(theme=theme, revision=service.revision(service.preferences_path, snapshot))


def save_preferences(service: SettingsService, change: PreferenceChange) -> Preferences:
    preferences(service)  # Refuse malformed/future preferences before writing.
    snapshot = read_configuration(service.preferences_path)
    service.require_revision(service.preferences_path, snapshot, change.expected_revision)
    values: dict[str, JsonValue] = {**snapshot.values, "version": 1, "theme": change.theme}
    write_configuration(service.preferences_path, values, snapshot)
    return preferences(service)


def settings_status(service: SettingsService) -> SettingsStatus:
    state = "ready"
    message = "客户库兼容性检查通过。"
    try:
        inspect_database(service.record.customer_db)
    except DatabaseCompatibilityError as exc:
        state = "missing" if exc.code == "DATABASE_MISSING" else "needs_attention"
        message = str(exc)
    return SettingsStatus(version=__version__, service_url=service.record.origin, customer_db=str(service.record.customer_db), backups_dir=str(service.backups_dir), business_timezone=service.timezone_name, database_status=state, database_message=message)
