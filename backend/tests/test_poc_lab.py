"""Tests for Learning-Driven Proof of Concept (PoC Lab) Plugin."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.plugins.gateway import PluginGateway
from app.plugins.memory import MemoryPlugin
from app.plugins.poc_lab import (
    PocApprovalRequired,
    PocLabPlugin,
    PocSafetyViolationError,
)
from app.tenant_context import tenant_scope


class PocLabTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.gw = PluginGateway()
        self.mem = MemoryPlugin(database_path=self.tmp_path / "memory.db")
        self.poc = PocLabPlugin(self.gw, database_path=self.tmp_path / "poc_lab.db")
        self.gw.register(self.mem)
        self.gw.register(self.poc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_closed_loop_learning_switches_from_run_poc_to_skip_playbook(self) -> None:
        async def scenario() -> None:
            # 1. Cold domain -> no playbook exists -> recommends isolated Micro-PoC
            d1 = await self.gw.invoke(
                "poc_lab",
                "decide_poc_strategy",
                {
                    "domain": "sqlite_indexing",
                    "task": "SQLite WAL JSON indeksleme ve toplu ekleme hız doğrulaması",
                    "risk_tier": "write_or_external",
                },
            )
            self.assertEqual(d1["strategy"], "run_isolated_micro_poc")
            self.assertTrue(d1["poc_required"])

            # 2. Execute Micro-PoC -> proves hypothesis & promotes Playbook into MemoryPlugin
            poc_res = await self.gw.invoke(
                "poc_lab",
                "run_poc",
                {
                    "approved": True,
                    "domain": "sqlite_indexing",
                    "title": "SQLite WAL JSON İndeksleme",
                    "hypothesis": "SQLite WAL JSON indeksleme ve toplu ekleme hız doğrulaması",
                    "implementation_code": (
                        "import sqlite3\n"
                        "def batch_insert_count(items: list[str]) -> int:\n"
                        "    conn = sqlite3.connect(':memory:')\n"
                        "    conn.execute('CREATE TABLE items(val TEXT)')\n"
                        "    conn.executemany('INSERT INTO items VALUES(?)', [(x,) for x in items])\n"
                        "    cnt = conn.execute('SELECT COUNT(*) FROM items').fetchone()[0]\n"
                        "    conn.close()\n"
                        "    return cnt\n"
                    ),
                    "test_code": "assert batch_insert_count(['a', 'b', 'c']) == 3",
                },
            )
            self.assertTrue(poc_res["proven"])
            self.assertTrue(poc_res["promoted_playbook_id"])
            self.assertTrue(poc_res["sandbox_zero_residue"])

            # 3. Subsequent similar task in same domain -> skips PoC and reuses proven Playbook!
            d2 = await self.gw.invoke(
                "poc_lab",
                "decide_poc_strategy",
                {
                    "domain": "sqlite_indexing",
                    "task": "SQLite WAL JSON indeksleme ve toplu ekleme hız doğrulaması",
                    "risk_tier": "write_or_external",
                },
            )
            self.assertEqual(d2["strategy"], "skip_use_proven_playbook")
            self.assertFalse(d2["poc_required"])
            self.assertIsNotNone(d2["matched_playbook"])

        asyncio.run(scenario())

    def test_failed_poc_records_anti_pattern_and_forces_caution(self) -> None:
        async def scenario() -> None:
            bad_res = await self.gw.invoke(
                "poc_lab",
                "run_poc",
                {
                    "approved": True,
                    "domain": "currency_fx",
                    "title": "Float Kur Yuvarlama",
                    "hypothesis": "IEEE-754 float kur çarpımı kuruş sapması yapmaz",
                    "implementation_code": "def fx(a: float, b: float) -> float:\n    return a + b\n",
                    "test_code": "assert fx(0.1, 0.2) == 0.3",
                },
            )
            self.assertFalse(bad_res["proven"])
            self.assertTrue(bad_res["recorded_anti_pattern_id"])

            decision = await self.gw.invoke(
                "poc_lab",
                "decide_poc_strategy",
                {"domain": "currency_fx", "task": "Kur yuvarlama hesaplayıcısı"},
            )
            self.assertEqual(decision["strategy"], "run_isolated_micro_poc")
            self.assertEqual(len(decision["known_anti_patterns"]), 1)

        asyncio.run(scenario())

    def test_comparative_ab_poc_picks_passing_winner_and_sandbox_strips_secrets(self) -> None:
        async def scenario() -> None:
            with patch.dict(os.environ, {"DEEPPANDA_API_TOKEN": "TOP_SECRET_HOST_TOKEN"}):
                ab = await self.gw.invoke(
                    "poc_lab",
                    "compare_approaches",
                    {
                        "approved": True,
                        "domain": "decimal_margin",
                        "title": "Decimal vs Float Marj",
                        "hypothesis": "Decimal tam kuruş doğruluğu sağlar ve ortam sırlarını sızdırmaz",
                        "test_code": (
                            "import os\n"
                            "assert 'DEEPPANDA_API_TOKEN' not in os.environ\n"
                            "assert add_prices('0.1', '0.2') == '0.30'\n"
                        ),
                        "candidates": [
                            {
                                "label": "broken_float",
                                "implementation_code": (
                                    "def add_prices(a: str, b: str) -> str:\n"
                                    "    return str(float(a) + float(b))\n"
                                ),
                            },
                            {
                                "label": "decimal_winner",
                                "implementation_code": (
                                    "from decimal import Decimal\n"
                                    "def add_prices(a: str, b: str) -> str:\n"
                                    "    return str((Decimal(a) + Decimal(b)).quantize(Decimal('0.01')))\n"
                                ),
                            },
                        ],
                    },
                )
            self.assertTrue(ab["proven"])
            self.assertEqual(ab["winner"]["label"], "decimal_winner")
            self.assertTrue(ab["promoted_playbook_id"])

        asyncio.run(scenario())

    def test_static_safety_gate_and_multi_tenant_isolation(self) -> None:
        async def scenario() -> None:
            with self.assertRaises(PocApprovalRequired):
                await self.gw.invoke(
                    "poc_lab",
                    "run_poc",
                    {"implementation_code": "x = 1", "test_code": "assert x == 1"},
                )

            for dangerous in (
                "import socket\ns = socket.socket()",
                "import subprocess\nsubprocess.run(['whoami'])",
                "eval('1+1')",
            ):
                with self.assertRaises(PocSafetyViolationError):
                    await self.gw.invoke(
                        "poc_lab",
                        "run_poc",
                        {"approved": True, "implementation_code": dangerous, "test_code": ""},
                    )

            with tenant_scope("alice", role="admin"):
                p_a = await self.gw.invoke(
                    "poc_lab",
                    "run_poc",
                    {
                        "approved": True,
                        "domain": "tenant_iso",
                        "title": "Alice Private PoC",
                        "implementation_code": "val = 42",
                        "test_code": "assert val == 42",
                    },
                )
            with tenant_scope("bob", role="admin"):
                bob_pocs = await self.gw.invoke("poc_lab", "list_pocs", {})
                bob_ids = [x["poc_id"] for x in bob_pocs["pocs"]]
                self.assertNotIn(p_a["poc_id"], bob_ids)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
