from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("trade_helper_install_verifier", ROOT / "scripts" / "verify_install.py")
assert SPEC and SPEC.loader
VERIFIER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFIER)


class InstallVerificationTestCase(unittest.TestCase):
    def test_full_mcp_card_and_markdown_verification(self) -> None:
        result = VERIFIER.verify_installation()
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(14, result["tool_count"])
        self.assertEqual(3, result["resource_count"])
        self.assertTrue(all(result["checks"].values()))

    def test_markdown_check_covers_customer_and_email_content(self) -> None:
        ok, errors = VERIFIER._markdown_fallback_check()
        self.assertTrue(ok, errors)


if __name__ == "__main__":
    unittest.main()
