from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from trade_helper.cli import healthcheck_result
from trade_helper.config import configured_path, ensure_workspace
from trade_helper.database import CustomerDatabase
from trade_helper.smtp_setup import PROVIDERS, configure_email


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("trade_helper_installer", ROOT / "scripts" / "install.py")
assert SPEC and SPEC.loader
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class SetupTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {
            "HOME": self.temp.name,
            "TRADE_HELPER_HOME": self.temp.name,
            "CODEX_HOME": str(Path(self.temp.name) / ".codex"),
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        isolated_configs = {
            client: (Path(self.temp.name) / client / "skills", Path(self.temp.name) / client / "config.json")
            for client in INSTALLER.CLIENT_CONFIGS
        }
        configs = patch.dict(INSTALLER.CLIENT_CONFIGS, isolated_configs, clear=True)
        configs.start()
        self.addCleanup(configs.stop)

    def test_mainland_mirror_environment_is_scoped_and_complete(self) -> None:
        env = INSTALLER.mirror_environment()
        self.assertEqual("https://pypi.tuna.tsinghua.edu.cn/simple", env["PIP_INDEX_URL"])
        self.assertEqual(env["PIP_INDEX_URL"], env["UV_DEFAULT_INDEX"])
        self.assertIn("registry.npmmirror.com", env["UV_PYTHON_INSTALL_MIRROR"])
        self.assertTrue(env["UV_PROJECT_ENVIRONMENT"].endswith("runtime"))

    def test_runtime_install_is_not_editable(self) -> None:
        with patch.object(INSTALLER.subprocess, "check_call") as check_call:
            INSTALLER.run_setup("uv", dry_run=False)
        sync_command = check_call.call_args_list[0].args[0]
        self.assertIn("--no-editable", sync_command)
        for call in check_call.call_args_list[1:]:
            self.assertIn("--no-sync", call.args[0])

    def test_skill_install_copies_files_to_a_stable_location(self) -> None:
        source_root = Path(self.temp.name) / "download" / "trade-helper"
        source_skill = source_root / "skills" / "example-skill"
        source_skill.mkdir(parents=True)
        (source_skill / "SKILL.md").write_text("# Stable skill\n", encoding="utf-8")
        installed_skills = Path(self.temp.name) / "client" / "skills"

        with patch.object(INSTALLER, "PLUGIN_ROOT", source_root):
            INSTALLER._install_skills(installed_skills, dry_run=False)

        installed = installed_skills / "example-skill"
        self.assertFalse(installed.is_symlink())
        shutil.rmtree(source_root)
        self.assertEqual("# Stable skill\n", (installed / "SKILL.md").read_text(encoding="utf-8"))

    def test_codex_mcp_registration_uses_stable_runtime(self) -> None:
        with (
            patch.object(INSTALLER, "read_codex_registration", return_value=None),
            patch.object(INSTALLER.subprocess, "run") as run,
            patch.object(INSTALLER.subprocess, "check_call") as check_call,
        ):
            INSTALLER._install_codex_mcp("/Applications/ChatGPT.app/Contents/Resources/codex", dry_run=False)
        run.assert_called_once()
        command = check_call.call_args.args[0]
        self.assertEqual("mcp", command[1])
        self.assertEqual("add", command[2])
        self.assertEqual("trade-helper", command[3])
        self.assertTrue(Path(command[-3]).is_absolute())
        self.assertIn("runtime", command[-3])
        self.assertEqual(["-m", "trade_helper.mcp_server"], command[-2:])

    def test_codex_finder_supports_desktop_bundled_binary(self) -> None:
        with (
            patch.object(INSTALLER.shutil, "which", return_value=None),
            patch.object(INSTALLER.Path, "is_file", return_value=True),
            patch.object(INSTALLER.os, "access", return_value=True),
        ):
            self.assertEqual("/Applications/ChatGPT.app/Contents/Resources/codex", INSTALLER._find_codex())

    def test_codex_plugin_detection_uses_json_output(self) -> None:
        payload = {"installed": [{"name": "trade-helper", "installed": True, "enabled": True}]}
        result = INSTALLER.subprocess.CompletedProcess([], 0, stdout=json.dumps(payload), stderr="")
        with patch.object(INSTALLER.subprocess, "run", return_value=result):
            self.assertTrue(INSTALLER._codex_plugin_installed("codex"))

    def test_codex_plugin_detection_rejects_disabled_plugin(self) -> None:
        payload = {"installed": [{"name": "trade-helper", "installed": True, "enabled": False}]}
        result = INSTALLER.subprocess.CompletedProcess([], 0, stdout=json.dumps(payload), stderr="")
        with patch.object(INSTALLER.subprocess, "run", return_value=result):
            self.assertFalse(INSTALLER._codex_plugin_installed("codex"))

    def test_codex_cache_install_reuses_existing_plugin_without_marketplace(self) -> None:
        cached_root = Path(self.temp.name) / "cache" / "trade-helper" / "1.0.0"
        cached_root.mkdir(parents=True)
        with (
            patch.object(INSTALLER, "PLUGIN_ROOT", cached_root),
            patch.object(INSTALLER, "_find_codex", return_value="codex"),
            patch.object(INSTALLER, "_codex_plugin_installed", return_value=True),
            patch.object(INSTALLER, "_install_codex_mcp") as install_mcp,
        ):
            INSTALLER.install_client("codex", dry_run=True)
        install_mcp.assert_called_once_with("codex", dry_run=True)

    def test_codex_cache_install_rejects_uninstalled_plugin(self) -> None:
        cached_root = Path(self.temp.name) / "cache" / "trade-helper" / "1.0.0"
        cached_root.mkdir(parents=True)
        with (
            patch.object(INSTALLER, "PLUGIN_ROOT", cached_root),
            patch.object(INSTALLER, "_find_codex", return_value="codex"),
            patch.object(INSTALLER, "_codex_plugin_installed", return_value=False),
            self.assertRaisesRegex(INSTALLER.InstallFailure, "完整发布包"),
        ):
            INSTALLER.install_client("codex", dry_run=True)

    def install_args(self, **overrides: object) -> Namespace:
        values = {
            "client": ["qwen"],
            "all": False,
            "install_missing": True,
            "dry_run": False,
            "configure_email": False,
            "json": True,
        }
        values.update(overrides)
        return Namespace(**values)

    def test_install_json_dry_run_uses_stdout_only_for_final_payload(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "install.py"), "--client", "qwen", "--dry-run", "--json"],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "TRADE_HELPER_HOME": self.temp.name},
        )
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual("planned", payload["status"])
        self.assertEqual(["qwen"], payload["clients"])
        self.assertEqual("planned", payload["runtime"]["status"])
        self.assertEqual("run_install", payload["next_action"])
        self.assertIn("系统：", result.stderr)
        self.assertEqual(1, len(result.stdout.strip().splitlines()))

    def test_install_json_success_has_fixed_schema(self) -> None:
        verification = {"checks": {"mcp_start": True}, "tool_count": 14, "resource_count": 3}
        with (
            patch.object(INSTALLER, "staged_runtime", return_value=nullcontext()),
            patch.object(INSTALLER, "ensure_uv", return_value="uv"),
            patch.object(INSTALLER, "run_setup"),
            patch.object(INSTALLER, "install_client"),
            patch.object(INSTALLER, "_run_full_verification", return_value=verification),
            patch.object(INSTALLER, "_verify_client_registration"),
            patch.object(INSTALLER, "_print_verification_report"),
            patch.object(INSTALLER, "_smtp_configured", return_value=True),
        ):
            payload = INSTALLER._execute_install(self.install_args())
        self.assertEqual("needs_restart", payload["status"])
        self.assertEqual("passed", payload["verification"]["status"])
        self.assertEqual(14, payload["verification"]["tool_count"])
        self.assertEqual("registered", payload["registration"]["qwen"]["status"])
        self.assertEqual(
            {"status", "version", "clients", "runtime", "registration", "verification", "warnings", "errors", "next_action"},
            set(payload),
        )

    def test_install_json_missing_clients_has_stable_error_code(self) -> None:
        with patch.object(INSTALLER, "detected_clients", return_value=[]):
            with self.assertRaises(INSTALLER.InstallFailure) as raised:
                INSTALLER._execute_install(self.install_args(client=None))
        payload = INSTALLER._failure_result(raised.exception)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("NO_SUPPORTED_CLIENTS", payload["errors"][0]["code"])
        self.assertEqual("client_detection", payload["errors"][0]["stage"])

    def test_install_json_missing_clients_is_a_single_nonzero_payload(self) -> None:
        launcher = (
            "import sys; sys.path.insert(0, " + repr(str(ROOT / "scripts")) + "); "
            "import install; install._find_codex = lambda: None; install.main(['--json'])"
        )
        result = subprocess.run(
            [sys.executable, "-c", launcher],
            check=False,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "HOME": self.temp.name,
                "PATH": "",
                "TRADE_HELPER_HOME": str(Path(self.temp.name) / "trade-helper"),
            },
        )
        self.assertNotEqual(0, result.returncode)
        payload = json.loads(result.stdout)
        self.assertEqual("NO_SUPPORTED_CLIENTS", payload["errors"][0]["code"])
        self.assertEqual(1, len(result.stdout.strip().splitlines()))

    def test_install_json_invalid_arguments_have_stable_error_code(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "install.py"), "--client", "unknown", "--json"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(2, result.returncode)
        self.assertEqual("INVALID_ARGUMENTS", json.loads(result.stdout)["errors"][0]["code"])

    def test_install_json_missing_marketplace_has_stable_error_code(self) -> None:
        cached_root = Path(self.temp.name) / "cache" / "trade-helper" / "1.0.0"
        cached_root.mkdir(parents=True)
        with (
            patch.object(INSTALLER, "staged_runtime", return_value=nullcontext()),
            patch.object(INSTALLER, "PLUGIN_ROOT", cached_root),
            patch.object(INSTALLER, "plugin_version", return_value="0.3.2"),
            patch.object(INSTALLER, "ensure_uv", return_value="uv"),
            patch.object(INSTALLER, "run_setup"),
            patch.object(INSTALLER, "_find_codex", return_value="codex"),
            patch.object(INSTALLER, "_codex_plugin_installed", return_value=False),
        ):
            with self.assertRaises(INSTALLER.InstallFailure) as raised:
                INSTALLER._execute_install(self.install_args(client=["codex"]))
            payload = INSTALLER._failure_result(raised.exception, ["codex"])
        self.assertEqual("CODEX_PLUGIN_SOURCE_UNAVAILABLE", payload["errors"][0]["code"])

    def test_install_json_verification_failure_has_stable_error_code(self) -> None:
        failure = INSTALLER.InstallFailure("INSTALL_VERIFICATION_FAILED", "验收失败", "verification")
        with (
            patch.object(INSTALLER, "ensure_uv", return_value="uv"),
            patch.object(INSTALLER, "run_setup"),
            patch.object(INSTALLER, "install_client"),
            patch.object(INSTALLER, "_run_full_verification", side_effect=failure),
        ):
            with self.assertRaises(INSTALLER.InstallFailure) as raised:
                INSTALLER._execute_install(self.install_args())
        payload = INSTALLER._failure_result(raised.exception, ["qwen"])
        self.assertEqual("INSTALL_VERIFICATION_FAILED", payload["errors"][0]["code"])
        self.assertEqual("verification", payload["errors"][0]["stage"])

    def test_machine_results_do_not_expose_secrets_or_customer_data(self) -> None:
        payload = INSTALLER._failure_result(
            RuntimeError("smtp-password-value confirmation_token customer@example.test")
        )
        serialized = json.dumps(payload).lower()
        for forbidden in ("smtp-password-value", "confirmation_token", "customer@example.test"):
            self.assertNotIn(forbidden, serialized)

    def test_healthcheck_json_schema_and_email_setup_status(self) -> None:
        ensure_workspace()
        CustomerDatabase().initialize()
        payload = healthcheck_result()
        self.assertEqual("needs_email_setup", payload["status"])
        self.assertEqual("configure_email", payload["next_action"])
        self.assertEqual("passed", payload["verification"]["status"])
        self.assertIn("EMAIL_NOT_CONFIGURED", {item["code"] for item in payload["warnings"]})
        self.assertEqual(
            {"status", "version", "clients", "runtime", "registration", "verification", "warnings", "errors", "next_action"},
            set(payload),
        )

    def test_healthcheck_failure_has_stable_error_code(self) -> None:
        config_path = Path(self.temp.name) / "config" / "trade-helper.json"
        config_path.parent.mkdir()
        config_path.write_text("invalid json", encoding="utf-8")
        payload = healthcheck_result()
        self.assertEqual("failed", payload["status"])
        self.assertEqual("WORKSPACE_CONFIG_INVALID", payload["errors"][0]["code"])
        self.assertEqual("repair", payload["next_action"])

    def test_healthcheck_json_stdout_is_single_payload(self) -> None:
        ensure_workspace()
        CustomerDatabase().initialize()
        result = subprocess.run(
            [sys.executable, "-m", "trade_helper.cli", "healthcheck", "--json"],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "TRADE_HELPER_HOME": self.temp.name, "PYTHONPATH": str(ROOT / "src")},
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("needs_email_setup", json.loads(result.stdout)["status"])
        self.assertEqual(1, len(result.stdout.strip().splitlines()))

    def test_json_client_mcp_uses_stable_managed_runtime(self) -> None:
        config_path = Path(self.temp.name) / "client.json"
        INSTALLER._install_mcp(config_path, dry_run=False)
        entry = json.loads(config_path.read_text(encoding="utf-8"))["mcpServers"]["trade-helper"]
        self.assertEqual(["-m", "trade_helper.mcp_server"], entry["args"])
        self.assertIn("runtime", entry["command"])
        self.assertNotIn("cwd", entry)

    def test_json_client_registration_is_verified(self) -> None:
        config_path = Path(self.temp.name) / "client.json"
        INSTALLER._install_mcp(config_path, dry_run=False)
        INSTALLER._install_skills(Path(self.temp.name) / "skills", dry_run=False)
        with patch.dict(INSTALLER.CLIENT_CONFIGS, {"qwen": (Path(self.temp.name) / "skills", config_path)}):
            INSTALLER._verify_client_registration("qwen")

    def test_codex_desktop_reports_cards_and_cli_markdown(self) -> None:
        with patch.object(INSTALLER, "_codex_desktop_installed", return_value=True):
            messages = INSTALLER.ui_capability_messages("codex")
        self.assertEqual("卡片就绪", messages[0][0])
        self.assertIn("客户列表、客户详情和邮件预览卡片", messages[0][1])
        self.assertEqual("Markdown 保底", messages[1][0])

    def test_non_ui_client_reports_markdown_fallback(self) -> None:
        messages = INSTALLER.ui_capability_messages("qwen")
        self.assertEqual("Markdown 保底", messages[0][0])
        self.assertIn("完整 Markdown", messages[0][1])

    def test_email_wizard_uses_provider_defaults_and_private_permissions(self) -> None:
        answers = iter(["1", "sales@example.com", "", "Amy", "", "Example Ltd", "否"])
        with patch("trade_helper.smtp_setup.test_smtp_connection") as test_connection:
            payload = configure_email(
                input_fn=lambda _: next(answers),
                password_fn=lambda _: "app-password",
            )
        self.assertEqual(PROVIDERS["1"].host, payload["host"])
        test_connection.assert_called_once()
        path = configured_path("smtp_config")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual("app-password", saved["password"])
        if os.name == "posix":
            self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))

    def test_email_wizard_rejects_normal_empty_secret(self) -> None:
        answers = iter(["1", "sales@example.com", "", "Amy", "", "Example Ltd"])
        with self.assertRaisesRegex(ValueError, "授权码不能为空"):
            configure_email(
                input_fn=lambda _: next(answers),
                password_fn=lambda _: "",
                test_connection=False,
            )

    def test_email_wizard_sends_test_only_after_confirmation(self) -> None:
        answers = iter(["2", "sales@example.com", "", "Amy", "", "Example Ltd", "是", ""])
        with (
            patch("trade_helper.smtp_setup.test_smtp_connection"),
            patch("trade_helper.smtp_setup.send_test_email") as send_test,
        ):
            configure_email(
                input_fn=lambda _: next(answers),
                password_fn=lambda _: "app-password",
            )
        send_test.assert_called_once()
        self.assertEqual("sales@example.com", send_test.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
