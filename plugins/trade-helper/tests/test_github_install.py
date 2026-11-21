from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = PLUGIN_ROOT.parents[1]
SHELL_INSTALLER = REPOSITORY_ROOT / "install-from-github.sh"
POWERSHELL_INSTALLER = REPOSITORY_ROOT / "install-from-github.ps1"


class GitHubInstallTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="trade-helper-github-install-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.origin = self.root / "origin"
        self.source = self.root / "managed-source"
        self.home = self.root / "home"
        self.record = self.root / "installer-record.json"
        self.home.mkdir()
        self.origin.mkdir()
        self._git("init", "-b", "main", cwd=self.origin)
        self._git("config", "user.name", "Trade Helper Test", cwd=self.origin)
        self._git("config", "user.email", "test@example.invalid", cwd=self.origin)
        self._write_fake_installer("first")
        self._commit("initial fixture")

    def _git(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        git = shutil.which("git")
        if not git:
            self.skipTest("git is unavailable")
        return subprocess.run(
            [git, *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )

    def _write_fake_installer(self, marker: str) -> None:
        installer = self.origin / "plugins" / "trade-helper" / "scripts" / "install.py"
        installer.parent.mkdir(parents=True, exist_ok=True)
        (installer.parent / "bootstrap-run.sh").write_text('#!/bin/sh\nexec "$FAKE_PYTHON" "$(dirname "$0")/install.py" "$@"\n', encoding="utf-8")
        installer.write_text(
            "from __future__ import annotations\n"
            "import json, os, sys\n"
            "from pathlib import Path\n"
            f"payload = {{'marker': {marker!r}, 'args': sys.argv[1:]}}\n"
            "Path(os.environ['FAKE_INSTALL_RECORD']).write_text(json.dumps(payload), encoding='utf-8')\n"
            "print(json.dumps({'status': 'planned'}))\n",
            encoding="utf-8",
        )

    def _commit(self, message: str) -> None:
        self._git("add", ".", cwd=self.origin)
        self._git("commit", "-m", message, cwd=self.origin)

    def _run(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SHELL_INSTALLER), "--client", "qwen", "--json", "--dry-run"],
            check=False,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "HOME": str(self.home),
                "TRADE_HELPER_REPO_URL": str(self.origin),
                "TRADE_HELPER_REF": "main",
                "TRADE_HELPER_SOURCE_DIR": str(self.source),
                "FAKE_INSTALL_RECORD": str(self.record),
                "FAKE_PYTHON": sys.executable,
            },
        )

    def test_shell_installer_clones_updates_and_forwards_arguments(self) -> None:
        first = self._run()
        self.assertEqual(0, first.returncode, first.stderr)
        first_record = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual("first", first_record["marker"])
        self.assertEqual(
            ["--install-missing", "--client", "qwen", "--json", "--dry-run"],
            first_record["args"],
        )
        self.assertEqual(str(self.origin), self._git("-C", str(self.source), "remote", "get-url", "origin").stdout.strip())

        self._write_fake_installer("second")
        self._commit("updated fixture")
        second = self._run()
        self.assertEqual(0, second.returncode, second.stderr)
        second_record = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual("second", second_record["marker"])
        self.assertEqual(first_record["args"], second_record["args"])

    def test_shell_installer_refuses_a_different_existing_origin(self) -> None:
        first = self._run()
        self.assertEqual(0, first.returncode, first.stderr)
        other = self.root / "other-origin"
        other.mkdir()
        self._git("init", "-b", "main", cwd=other)
        result = subprocess.run(
            [str(SHELL_INSTALLER), "--dry-run"],
            check=False,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "HOME": str(self.home),
                "TRADE_HELPER_REPO_URL": str(other),
                "TRADE_HELPER_SOURCE_DIR": str(self.source),
            },
        )
        self.assertEqual(11, result.returncode)
        self.assertIn("已关联其他仓库", result.stderr)

    def test_shell_installer_preserves_local_modifications(self) -> None:
        first = self._run()
        self.assertEqual(0, first.returncode, first.stderr)
        local_file = self.source / "local-note.txt"
        local_file.write_text("preserve me", encoding="utf-8")

        result = self._run()

        self.assertEqual(15, result.returncode)
        self.assertIn("包含本地修改", result.stderr)
        self.assertEqual("preserve me", local_file.read_text(encoding="utf-8"))

    def test_install_entrypoints_and_documented_urls_are_present(self) -> None:
        self.assertTrue(stat.S_IMODE(SHELL_INSTALLER.stat().st_mode) & stat.S_IXUSR)
        shell = SHELL_INSTALLER.read_text(encoding="utf-8")
        powershell = POWERSHELL_INSTALLER.read_text(encoding="utf-8")
        readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")
        url = "https://github.com/yodew/trade-helper.git"
        raw_base = "https://raw.githubusercontent.com/yodew/trade-helper/main/"
        raw_protocol = "https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md"
        self.assertIn(url, shell)
        self.assertIn(url, powershell)
        self.assertIn(raw_base + "install-from-github.sh", readme)
        self.assertIn(raw_base + "install-from-github.ps1", readme)
        self.assertIn(raw_protocol, readme)
        self.assertIn("fetch --depth 1 origin", shell)
        self.assertIn("checkout --detach FETCH_HEAD", shell)
        self.assertIn("status --porcelain", shell)

    def test_repository_url_is_a_complete_agent_install_entrypoint(self) -> None:
        protocol = (REPOSITORY_ROOT / "INSTALL-AGENT.md").read_text(encoding="utf-8")
        agents = (REPOSITORY_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        claude = (REPOSITORY_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        qwen = (REPOSITORY_ROOT / "QWEN.md").read_text(encoding="utf-8")
        cursor = (REPOSITORY_ROOT / ".cursor" / "rules" / "trade-helper-install.mdc").read_text(encoding="utf-8")
        copilot = (REPOSITORY_ROOT / ".github" / "copilot-instructions.md").read_text(encoding="utf-8")
        readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")

        required_protocol_text = (
            "https://github.com/yodew/trade-helper",
            "https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md",
            "Retrieve and read this entire file",
            "~/.trade-helper/source",
            "plugins/trade-helper/AGENTS.md",
            "skills/trade-helper-setup/SKILL.md",
            "python3 scripts/install.py --client CLIENT --install-missing --json",
            "verification.status",
            "errors[].code",
            "needs_restart",
            "needs_email_setup",
            "Never send a real email",
        )
        for text in required_protocol_text:
            self.assertIn(text, protocol)
        self.assertIn("INSTALL-AGENT.md", agents)
        self.assertIn("INSTALL-AGENT.md", claude)
        self.assertIn("INSTALL-AGENT.md", qwen)
        self.assertIn("INSTALL-AGENT.md", cursor)
        self.assertIn("INSTALL-AGENT.md", copilot)
        self.assertIn("请按照以下文档安装并配置 Trade Helper", readme)
        self.assertIn("把安装文档发给 Agent（首选）", readme)
        self.assertIn("普通用户不需要执行 Git、Python、uv 或 MCP 配置命令", readme)

    def test_shell_installer_has_valid_syntax(self) -> None:
        shell = shutil.which("sh")
        if not shell:
            self.skipTest("sh is unavailable")
        result = subprocess.run([shell, "-n", str(SHELL_INSTALLER)], check=False, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
