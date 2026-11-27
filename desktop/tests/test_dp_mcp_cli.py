from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from graphify.cli import main as graphify_cli_main
from tools.dp_mcp_cli import _parse_kv_pairs
from tools.dp_mcp_cli import main as dp_cli_main


class DpMcpCliTests(unittest.TestCase):
    def test_list_json_reports_all_nine_mcp_and_agent_clis(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = dp_cli_main(["list", "--json"])
        self.assertEqual(rc, 0)
        items = json.loads(buf.getvalue())
        commands = {row["cli_command"] for row in items}
        for expected in (
            "rea",
            "chrome-devtools",
            "graphify",
            "gh",
            "docker-mcp",
            "playwright",
            "kaggle / kaggle-mcp",
            "fs",
            "think",
            "cline",
            "gemini",
        ):
            self.assertIn(expected, commands)

    def test_kv_parser_handles_primitives_and_json(self) -> None:
        parsed = _parse_kv_pairs(["limit=5", "active=true", 'tags=["a","b"]', "query=deeppanda"])
        self.assertEqual(parsed, {"limit": 5, "active": True, "tags": ["a", "b"], "query": "deeppanda"})

    def test_graphify_cli_status_and_search(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = graphify_cli_main(["status"])
        self.assertEqual(rc, 0)
        status = json.loads(buf.getvalue())
        self.assertGreater(status["nodes"], 100)
        self.assertGreater(status["edges"], 100)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = graphify_cli_main(["search", "SettingsPage", "--limit", "5"])
        self.assertEqual(rc2, 0)
        search_res = json.loads(buf2.getvalue())
        self.assertGreaterEqual(search_res["count"], 1)
