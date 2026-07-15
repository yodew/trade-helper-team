from __future__ import annotations

import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trade_helper.config import configured_path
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
        self.env = patch.dict(os.environ, {"TRADE_HELPER_HOME": self.temp.name}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_mainland_mirror_environment_is_scoped_and_complete(self) -> None:
        env = INSTALLER.mirror_environment()
        self.assertEqual("https://pypi.tuna.tsinghua.edu.cn/simple", env["PIP_INDEX_URL"])
        self.assertEqual(env["PIP_INDEX_URL"], env["UV_DEFAULT_INDEX"])
        self.assertIn("registry.npmmirror.com", env["UV_PYTHON_INSTALL_MIRROR"])
        self.assertTrue(env["UV_PROJECT_ENVIRONMENT"].endswith("runtime"))

    def test_codex_mcp_registration_uses_stable_runtime(self) -> None:
        with (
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
        with patch.object(INSTALLER.shutil, "which", return_value=None), patch.object(INSTALLER.Path, "is_file", return_value=True):
            self.assertEqual("/Applications/ChatGPT.app/Contents/Resources/codex", INSTALLER._find_codex())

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
