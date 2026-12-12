from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.llm import (
    AnthropicClaudeLLMProvider,
    DeepPandaLLMSettings,
    LLMComparator,
    LLMRequest,
    OllamaQwenLLMProvider,
    OpenAIGPTLLMProvider,
)
from app.plugins.binary_analysis import BinaryAnalysisPlugin
from app.plugins.cloud_providers import CloudProvidersPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.multi_agent import MultiAgentPlugin
from app.plugins.ollama import OllamaPlugin
from app.plugins.shopify import ShopifyPlugin
from app.plugins.venture_factory import VentureFactoryPlugin


class JointHybridCouncilTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.temp_dir = Path(self.temporary.name).resolve()
        self.env_patch = patch.dict(
            os.environ,
            {
                "AI_DATA_DIR": str(self.temp_dir / "data"),
                "ANTHROPIC_API_KEY": "sk-ant-test-not-real-1234567890",
                "OPENAI_API_KEY": "sk-proj-test-not-real-1234567890",
                "GEMINI_API_KEY": "AIzaSyTestNotRealKey1234567890",
            },
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    async def test_anthropic_native_messages_and_fixed_default_models(self) -> None:
        captured: list[httpx.Request] = []

        def mock_cloud(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            host = request.url.host
            if host == "api.anthropic.com":
                self.assertEqual(request.url.path, "/v1/messages")
                self.assertEqual(request.headers.get("x-api-key"), "sk-ant-test-not-real-1234567890")
                self.assertEqual(request.headers.get("anthropic-version"), "2023-06-01")
                self.assertNotIn("authorization", {k.lower() for k in request.headers})
                body = json.loads(request.content)
                self.assertEqual(body["model"], "claude-sonnet-4-6")
                return httpx.Response(
                    200,
                    json={
                        "model": "claude-sonnet-4-6",
                        "stop_reason": "end_turn",
                        "content": [{"type": "text", "text": "CLAUDE_NATIVE_OK"}],
                    },
                )
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [{"message": {"content": f"OK:{body['model']}"}, "finish_reason": "stop"}],
                },
            )

        cloud = CloudProvidersPlugin(
            self.temp_dir / "providers.json",
            transport=httpx.MockTransport(mock_cloud),
        )
        catalog = await cloud.invoke("catalog", {})
        by_id = {p["id"]: p for p in catalog["providers"]}
        self.assertEqual(by_id["openai"]["model"], "gpt-4.1")
        self.assertEqual(by_id["anthropic"]["model"], "claude-sonnet-4-6")
        self.assertEqual(by_id["gemini"]["model"], "gemini-3.5-flash")
        self.assertEqual(by_id["xai"]["model"], "grok-3")

        claude_res = await cloud.invoke(
            "chat",
            {"provider": "anthropic", "system_prompt": "Be concise.", "message": "Ping"},
        )
        self.assertEqual(claude_res["message"]["content"], "CLAUDE_NATIVE_OK")
        self.assertEqual(claude_res["done_reason"], "stop")

        gpt_res = await cloud.invoke("chat", {"provider": "openai", "message": "Ping"})
        self.assertEqual(gpt_res["message"]["content"], "OK:gpt-4.1")

    async def test_joint_hybrid_council_collaborates_across_claude_gpt_gemini_and_local_ollama(self) -> None:
        def mock_cloud(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            if host == "generativelanguage.googleapis.com":
                return httpx.Response(
                    200,
                    json={
                        "model": "gemini-2.5-flash",
                        "choices": [{"message": {"content": "Plan: add(a, b) ve test_add üret."}, "finish_reason": "stop"}],
                    },
                )
            if host == "api.anthropic.com":
                body = json.loads(request.content)
                is_synth = "nihai çalışır kodu" in body.get("system", "")
                text = (
                    "Nihai Doğrulanmış Çözüm:\n"
                    "```python\ndef add(a: int, b: int) -> int:\n    return a + b\n```\n\n"
                    "```python\nimport unittest\nimport app\n\n"
                    "class TestAdd(unittest.TestCase):\n"
                    "    def test_sum(self) -> None:\n"
                    "        self.assertEqual(app.add(19, 23), 42)\n\n"
                    "if __name__ == '__main__':\n    unittest.main()\n```"
                    if is_synth
                    else "Mimari & Çapraz Denetim: Tip anotasyonları tam, güvenlik açığı yok."
                )
                return httpx.Response(
                    200,
                    json={"model": "claude-sonnet-4-6", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]},
                )
            if host == "api.openai.com":
                code_draft = (
                    "GPT Kod Taslağı:\n```python\ndef add(a: int, b: int) -> int:\n    return a + b\n```"
                )
                return httpx.Response(
                    200,
                    json={
                        "model": "gpt-4.1",
                        "choices": [{"message": {"content": code_draft}, "finish_reason": "stop"}],
                    },
                )
            return httpx.Response(500, json={"error": "unexpected"})

        class FakeOllama:
            manifest = OllamaPlugin.manifest

            async def invoke(self, action: str, payload: dict[str, object]) -> dict[str, object]:
                if action == "models":
                    return {"models": [{"name": "qwen2.5-coder:7b"}]}
                return {
                    "model": str(payload.get("model", "qwen2.5-coder:7b")),
                    "done": True,
                    "done_reason": "stop",
                    "message": {"content": "Yerel onay."},
                }

        gateway = PluginGateway()
        gateway.register(CloudProvidersPlugin(self.temp_dir / "cloud.json", transport=httpx.MockTransport(mock_cloud)))
        gateway.register(FakeOllama())  # type: ignore[arg-type]
        multi = MultiAgentPlugin(gateway)
        gateway.register(multi)

        status = await multi.invoke("hybrid_status", {})
        self.assertEqual(status["status"], "ready")
        self.assertTrue(status["multi_provider_active"])
        roles = status["role_assignments"]
        self.assertEqual(roles["planner"]["provider"], "gemini")
        self.assertEqual(roles["architect"]["provider"], "anthropic")
        self.assertEqual(roles["developer"]["provider"], "openai")
        self.assertNotEqual(roles["reviewer"]["provider"], roles["developer"]["provider"])

        run_res = await multi.invoke(
            "hybrid_run",
            {
                "approved": True,
                "request": "İki tam sayıyı toplayan güvenli Python modülü ve unittest yaz.",
                "save_project": "hybrid_adder",
            },
        )
        self.assertEqual(run_res["status"], "completed")
        self.assertTrue(run_res["syntax_verified"])
        self.assertGreaterEqual(run_res["code_blocks_checked"], 2)
        self.assertEqual(set(run_res["providers_used"]), {"anthropic", "gemini", "openai"})
        self.assertTrue(run_res["saved_project"]["tests_passed"])

    async def test_multi_provider_judge_supports_claude_and_gpt(self) -> None:
        with patch.dict(
            os.environ,
            {
                "ENABLE_JUDGE_MODE": "true",
                "JUDGE_PROVIDER": "anthropic",
                "ANTHROPIC_API_KEY": "sk-ant-judge-secret",
            },
        ):
            settings = DeepPandaLLMSettings.from_env()
            self.assertEqual(settings.judge_provider, "anthropic")
            self.assertTrue(settings.judge_configured())

        def mock_cloud(request: httpx.Request) -> httpx.Response:
            if request.url.host == "api.anthropic.com":
                return httpx.Response(
                    200,
                    json={
                        "model": "claude-sonnet-4-6",
                        "stop_reason": "end_turn",
                        "content": [{
                            "type": "text",
                            "text": '{"approved":true,"summary":"Claude verified","risks":[],"alternative":"","confidence":94}',
                        }],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4.1",
                    "choices": [{"message": {"content": "Candidate GPT implementation"}, "finish_reason": "stop"}],
                },
            )

        cloud = CloudProvidersPlugin(self.temp_dir / "judge_cloud.json", transport=httpx.MockTransport(mock_cloud))
        comparator = LLMComparator(
            OpenAIGPTLLMProvider(cloud),
            AnthropicClaudeLLMProvider(cloud),
        )
        comp = await comparator.compare(LLMRequest(message="Implement parser"))
        self.assertTrue(comp.accepted)
        self.assertEqual(comp.confidence, 94)
        self.assertEqual(comp.candidate.provider, "openai")
        self.assertEqual(comp.judge.provider, "anthropic")
        self.assertIsNotNone(OllamaQwenLLMProvider)

    async def test_venture_factory_shopify_url_and_binary_clone_executable_tests(self) -> None:
        gateway = PluginGateway()
        shopify = ShopifyPlugin(store_path=self.temp_dir / "shopify.json", database_path=self.temp_dir / "shopify.db")
        gateway.register(shopify)
        vf = VentureFactoryPlugin(gateway=gateway, ventures_dir=self.temp_dir / "ventures")
        gateway.register(vf)

        await vf.invoke(
            "create_venture",
            {"approved": True, "name": "log_analyzer", "title": "Log Analyzer Pro", "price_try": 350, "plan": "annual"},
        )
        pub_shopify = await vf.invoke("publish_venture", {"approved": True, "name": "log_analyzer", "platform": "shopify"})
        self.assertIn("myshopify.com/products/log-analyzer", pub_shopify["buy_url"])
        self.assertNotIn("shopier.com", pub_shopify["buy_url"])

        bin_plugin = BinaryAnalysisPlugin()
        cloned = await bin_plugin.invoke(
            "clone_software",
            {
                "approved": True,
                "spec": {
                    "target_name": "net_scanner_clean",
                    "subsystem": "console",
                    "detected_capabilities": ["network_communication"],
                    "cli_flags_detected": ["--verbose", "--json-out"],
                },
            },
        )
        clone_path = Path(cloned["path"])
        proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "unittest", "discover", "-s", str(clone_path), "-p", "test_*.py"],
            cwd=str(clone_path),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    async def test_qt_settings_cloud_hub_lists_claude_gpt_gemini(self) -> None:
        from PySide6.QtWidgets import QApplication

        from desktop.config import Settings
        from desktop.context import AppContext
        from desktop.page_settings import SettingsPage

        _app = QApplication.instance() or QApplication(["qt-settings-test", "-platform", "offscreen"])
        ctx = AppContext(Settings(include_vscode_mcp=False))
        page = SettingsPage(ctx, lambda: None)
        try:
            provider_ids = [page.cloud_provider_box.itemData(i) for i in range(page.cloud_provider_box.count())]
            self.assertIn("anthropic", provider_ids)
            self.assertIn("openai", provider_ids)
            self.assertIn("gemini", provider_ids)
            page.cloud_provider_box.setCurrentIndex(provider_ids.index("anthropic"))
            self.assertEqual(page.cloud_model.currentText(), "claude-sonnet-4-6")
            page.cloud_provider_box.setCurrentIndex(provider_ids.index("openai"))
            self.assertEqual(page.cloud_model.currentText(), "gpt-4.1")
        finally:
            page.deleteLater()

    async def test_gemini_retired_model_404_falls_back_to_gemini_3_5_flash(self) -> None:
        attempted: list[str] = []

        def mock_gemini(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            attempted.append(body["model"])
            if body["model"] == "gemini-2.5-flash":
                return httpx.Response(404, json={"error": {"code": 404, "message": "retired"}})
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [{"message": {"content": "FALLBACK_OK"}, "finish_reason": "stop"}],
                },
            )

        cloud = CloudProvidersPlugin(
            self.temp_dir / "providers_fallback.json",
            transport=httpx.MockTransport(mock_gemini),
        )
        res = await cloud.invoke(
            "chat",
            {"provider": "gemini", "model": "gemini-2.5-flash", "message": "Ping"},
        )
        self.assertEqual(attempted, ["gemini-2.5-flash", "gemini-3.5-flash"])
        self.assertEqual(res["message"]["content"], "FALLBACK_OK")

    async def test_gemini_key_sanitization_2_5_flash_preservation_and_http_400_handling(self) -> None:
        attempted_models: list[str] = []

        def mock_google(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            attempted_models.append(body["model"])
            if request.headers.get("Authorization") == "Bearer AIzaSyBadKey12345678901234":
                return httpx.Response(
                    400,
                    json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}},
                )
            if body["model"] == "gemini-3.5-flash":
                return httpx.Response(404, json={"error": {"code": 404, "message": "not found"}})
            return httpx.Response(
                200,
                json={"model": body["model"], "choices": [{"message": {"content": "GEMINI_OK"}, "finish_reason": "stop"}]},
            )

        cloud = CloudProvidersPlugin(
            self.temp_dir / "providers_gemini_fix.json",
            transport=httpx.MockTransport(mock_google),
        )
        # Paste with GEMINI_API_KEY=... and quotes + spaces should save cleanly & preserve gemini-2.5-flash!
        saved = await cloud.invoke(
            "save_key",
            {
                "provider": "gemini",
                "api_key": '  GEMINI_API_KEY="AIzaSyValidTestKey1234567890"  ',
                "model": "gemini-2.5-flash",
            },
        )
        self.assertTrue(saved["configured"])
        self.assertEqual(saved["model"], "gemini-2.5-flash")

        # Live fallback from gemini-3.5-flash 404 -> gemini-2.5-flash
        res_ok = await cloud.invoke("chat", {"provider": "gemini", "model": "gemini-3.5-flash", "message": "Hi"})
        self.assertEqual(attempted_models, ["gemini-3.5-flash", "gemini-2.5-flash"])
        self.assertEqual(res_ok["message"]["content"], "GEMINI_OK")

        # HTTP 400 invalid API key gives clear API key message (not bogus model-name error)
        await cloud.invoke("save_key", {"provider": "gemini", "api_key": "AIzaSyBadKey12345678901234"})
        with self.assertRaisesRegex(Exception, "API anahtarı geçersiz"):
            await cloud.invoke("chat", {"provider": "gemini", "model": "gemini-2.5-flash", "message": "Hi"})


if __name__ == "__main__":
    unittest.main()
