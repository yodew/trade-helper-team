from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_mcp.py"
SPEC = importlib.util.spec_from_file_location("trade_helper_run_mcp", SCRIPT)
assert SPEC and SPEC.loader
run_mcp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run_mcp)


class RunMcpTestCase(unittest.TestCase):
    def test_launcher_uses_current_plugin_source_not_stale_editable_install(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp)
            python = runtime / "bin" / "python3"
            python.parent.mkdir(parents=True)
            python.touch()
            with patch.dict("os.environ", {"TRADE_HELPER_UV_ENVIRONMENT": str(runtime), "TRADE_HELPER_HOME": str(runtime / "isolated-home")}, clear=False):
                with patch.object(run_mcp.os, "execv") as execv:
                    run_mcp.main()
                args = execv.call_args.args
                self.assertEqual(str(python), args[0])
                self.assertEqual([str(python), "-m", "trade_helper.mcp_server"], args[1])
                self.assertTrue(run_mcp.os.environ["PYTHONPATH"].endswith("plugins/trade-helper/src"))


if __name__ == "__main__":
    unittest.main()
