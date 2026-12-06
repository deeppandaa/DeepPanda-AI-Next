from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.plugins.binary_analysis import BinaryAnalysisPlugin
from app.plugins.ktransformers_bridge import (
    KTransformersApprovalRequired,
    KTransformersPlugin,
)


class KTransformersAndCleanRoomUpgradeTests(unittest.TestCase):
    def test_ktransformers_hardware_plan_prefix_cache_and_chat_bridge(self) -> None:
        def mock_kt(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "qwen3-30b-a3b"}]})
            if request.url.path.endswith("/chat/completions"):
                return httpx.Response(
                    200,
                    json={
                        "model": "qwen3-30b-a3b",
                        "choices": [{"message": {"content": "KT_HYBRID_MOE_OK"}}],
                        "usage": {"prompt_tokens": 512, "completion_tokens": 16},
                    },
                )
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            kt = KTransformersPlugin(
                database_path=Path(tmp) / "kt_cache.db",
                base_url="http://kt.local:10002/v1",
                transport=httpx.MockTransport(mock_kt),
            )
            st = asyncio.run(kt.invoke("status", {}))
            self.assertTrue(st["server_online"])
            self.assertIn("qwen3-30b-a3b", st["loaded_models"])

            plan = asyncio.run(
                kt.invoke(
                    "hardware_plan",
                    {
                        "model_profile": "qwen3-30b-a3b",
                        "vram_gb": 8.0,
                        "ram_gb": 63.7,
                        "cpu_threads": 20,
                        "monthly_million_tokens": 10.0,
                    },
                )
            )
            self.assertFalse(plan["fits_pure_vram"])
            self.assertTrue(plan["fits_ktransformers_hybrid"])
            self.assertGreater(plan["performance_comparison"]["speedup_multiplier"], 3.0)
            self.assertEqual(plan["cost_profit_analysis"]["estimated_monthly_net_savings_usd"], 75.0)

            bench = asyncio.run(kt.invoke("prefix_cache_benchmark", {"turns": 5}))
            self.assertEqual(bench["cache_hits"], 4)
            self.assertEqual(bench["tiers_verified"], ["MISS_STORED", "L2_DISK_SQLITE", "L1_RAM"])
            self.assertGreater(bench["total_prompt_tokens_reused"], 1000)

            with self.assertRaises(KTransformersApprovalRequired):
                asyncio.run(kt.invoke("chat", {"message": "hello"}))

            c1 = asyncio.run(
                kt.invoke(
                    "chat",
                    {
                        "approved": True,
                        "model": "qwen3-30b-a3b",
                        "system_prompt": "Shared architecture context " * 20,
                        "message": "Analyze MoE split",
                    },
                )
            )
            self.assertEqual(c1["message"]["content"], "KT_HYBRID_MOE_OK")
            self.assertEqual(c1["prefix_cache"]["tier"], "MISS_STORED")

            c2 = asyncio.run(
                kt.invoke(
                    "chat",
                    {
                        "approved": True,
                        "model": "qwen3-30b-a3b",
                        "system_prompt": "Shared architecture context " * 20,
                        "messages": [
                            {"role": "user", "content": "Analyze MoE split"},
                            {"role": "assistant", "content": "KT_HYBRID_MOE_OK"},
                        ],
                        "message": "Follow-up question",
                    },
                )
            )
            self.assertEqual(c2["message"]["content"], "KT_HYBRID_MOE_OK")

    def test_clean_room_similar_app_benchmark_hardening_and_three_variants(self) -> None:
        plugin = BinaryAnalysisPlugin()
        mock_meta = {
            "format": "PE",
            "subsystem": "WINDOWS_CUI",
            "dll_characteristics": [],  # missing ASLR/DEP/CFG!
            "sections": [
                {"name": ".text", "virtual_size": 8192, "file_size": 8192, "entropy": 6.1, "executable": True, "writable": False},
                {"name": ".upx1", "virtual_size": 16384, "file_size": 16384, "entropy": 7.85, "executable": True, "writable": True},
            ],
            "imports": [
                {"name": "WS2_32.dll", "symbols": ["connect", "send"]},
                {"name": "KERNEL32.dll", "symbols": ["WinExec", "CreateProcessW"]},
                {"name": "CRYPT32.dll", "symbols": ["CryptBinaryToStringW"]},
            ],
            "static_analysis": {
                "strings": [
                    {"offset": "0x10", "encoding": "ascii", "value": "http://legacy-insecure.example.com/feed"},
                    {"offset": "0x40", "encoding": "ascii", "value": "--sync"},
                    {"offset": "0x60", "encoding": "ascii", "value": "--verbose"},
                ]
            },
        }

        bench = asyncio.run(
            plugin.invoke(
                "benchmark_similar",
                {"approved": True, "filename": "legacy_sync.exe", "metadata": mock_meta},
            )
        )
        self.assertEqual(bench["status"], "benchmarked")
        audit = bench["hardening_audit"]
        self.assertLess(audit["original_hardening_score"], 50)
        self.assertEqual(audit["clean_room_target_score"], 96)
        self.assertGreaterEqual(len(bench["similar_apps_benchmark"]["matched_archetypes"]), 2)
        self.assertEqual(len(bench["architecture_options"]), 3)

        spec_res = asyncio.run(
            plugin.invoke("reengineer_spec", {"approved": True, "filename": "legacy_sync.exe", "metadata": mock_meta})
        )
        base_spec = spec_res["spec"]

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AI_DATA_DIR": tmp}):
            for variant in ("cli_hardened", "desktop_studio", "service_api"):
                spec_copy = {**base_spec, "target_name": f"sync_{variant}"}
                cloned = asyncio.run(
                    plugin.invoke("clone_software", {"approved": True, "spec": spec_copy, "variant": variant})
                )
                self.assertEqual(cloned["variant"], variant)
                proj_dir = Path(cloned["path"])
                self.assertTrue((proj_dir / "core.py").is_file())
                self.assertTrue((proj_dir / "hardening_manifest.json").is_file())
                proc = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", str(proj_dir), "-p", "test_*.py"],
                    cwd=str(proj_dir),
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=f"{variant} tests failed:\n{proc.stderr}")

    def test_qt_chat_welcome_shortcuts_render_without_html_backtick_scramble(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from desktop.config import Settings
        from desktop.context import AppContext
        from desktop.page_chat import ChatPage

        _app = QApplication.instance() or QApplication([])
        page = ChatPage(AppContext(Settings(include_vscode_mcp=False)))
        page._render()
        plain = page.transcript.toPlainText()
        normalized_plain = " ".join(plain.split())
        self.assertNotIn("Ctrl+OCtrl+Shift+O", plain)
        self.assertIn("Ctrl+O Dosya ekle", normalized_plain)
        self.assertIn("Ctrl+Shift+O Klasör ekle", normalized_plain)
        page.deleteLater()
