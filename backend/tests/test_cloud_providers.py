from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.plugins.cloud_providers import (
    CloudProviderAuthRequired,
    CloudProviderError,
    CloudProvidersPlugin,
    detect_requested_provider,
)


class NvidiaProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Path(temporary.name) / "providers.json"
        self.requests: list[httpx.Request] = []
        self.environment = patch.dict("os.environ", {"NVIDIA_API_KEY": "", "NVIDIA_MODEL": ""})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def plugin(self, status: int = 200) -> CloudProvidersPlugin:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if status != 200:
                return httpx.Response(status, json={"error": "PRIVATE_PROVIDER_ERROR"})
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "test/model"}, {"id": "test/model"}]})
            return httpx.Response(200, json={
                "model": "test/model",
                "choices": [{"message": {"content": "NVIDIA_CONNECTION_OK"}, "finish_reason": "stop"}],
            })
        return CloudProvidersPlugin(self.store, transport=httpx.MockTransport(handle))

    def save(self, plugin: CloudProvidersPlugin) -> dict:
        return asyncio.run(plugin.invoke("save_key", {
            "provider": "nvidia", "api_key": "test-nvidia-not-a-real-key", "model": "test/model",
        }))

    def test_catalog_and_missing_credentials_never_send_network_request(self) -> None:
        plugin = self.plugin()
        catalog = asyncio.run(plugin.invoke("catalog", {}))
        entry = next(item for item in catalog["providers"] if item["id"] == "nvidia")
        self.assertFalse(entry["configured"])
        self.assertEqual(entry["model"], "meta/llama-3.1-8b-instruct")
        models = asyncio.run(plugin.invoke("models", {"provider": "nvidia"}))
        self.assertEqual(models["status"], "auth_required")
        with self.assertRaises(CloudProviderAuthRequired):
            asyncio.run(plugin.invoke("chat", {"provider": "nvidia", "message": "hello"}))
        self.assertFalse(self.requests)

    def test_save_models_chat_and_remove_use_shared_provider_contract(self) -> None:
        plugin = self.plugin()
        saved = self.save(plugin)
        self.assertTrue(saved["configured"])
        self.assertNotIn("api_key", saved)
        models = asyncio.run(plugin.invoke("models", {"provider": "nvidia"}))
        self.assertEqual(models["models"], ["test/model"])
        self.assertEqual(str(self.requests[-1].url), "https://integrate.api.nvidia.com/v1/models")
        result = asyncio.run(plugin.invoke("chat", {"provider": "nvidia", "message": "hello"}))
        request = self.requests[-1]
        self.assertEqual(str(request.url), "https://integrate.api.nvidia.com/v1/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer test-nvidia-not-a-real-key")
        self.assertEqual(json.loads(request.content), {
            "model": "test/model", "messages": [{"role": "user", "content": "hello"}], "stream": False,
        })
        self.assertEqual(result["provider"], "nvidia")
        self.assertEqual(result["message"]["content"], "NVIDIA_CONNECTION_OK")
        self.assertTrue(asyncio.run(plugin.invoke("remove_key", {"provider": "nvidia"}))["removed"])
        with self.assertRaises(CloudProviderAuthRequired):
            asyncio.run(plugin.invoke("chat", {"provider": "nvidia", "message": "hello"}))

    def test_auth_quota_and_provider_failures_are_explicit_and_sanitized(self) -> None:
        for status in (401, 403, 402, 429, 500):
            with self.subTest(status=status):
                plugin = self.plugin(status)
                self.save(plugin)
                with self.assertRaises(CloudProviderError) as error:
                    asyncio.run(plugin.invoke("chat", {"provider": "nvidia", "message": "hello"}))
                self.assertIn("NVIDIA NIM", str(error.exception))
                self.assertNotIn("PRIVATE_PROVIDER_ERROR", str(error.exception))
                self.assertNotIn("test-nvidia-not-a-real-key", str(error.exception))

    def test_environment_credentials_and_explicit_provider_routing(self) -> None:
        with patch.dict("os.environ", {"NVIDIA_API_KEY": "test-env-not-a-real-key", "NVIDIA_MODEL": "env/model"}):
            plugin = self.plugin()
            result = asyncio.run(plugin.invoke("chat", {"provider": "nvidia", "message": "hello"}))
            self.assertTrue(result["done"])
            self.assertEqual(json.loads(self.requests[-1].content)["model"], "env/model")
        self.assertEqual(detect_requested_provider("nvidia'ya sor bunu"), "nvidia")
        self.assertEqual(detect_requested_provider("nim kullan"), "nvidia")
        self.assertIsNone(detect_requested_provider("nvidia GPU sürücüsü nedir"))

    def test_ai_routing_policy_defaults_priority_advisor_gemini_and_qwen_fallback(self) -> None:
        import os
        import tempfile
        from pathlib import Path

        from app.data_paths import load_ai_routing_policy
        from app.main import cloud_suggestion, create_app
        from app.plugins.contracts import PluginManifest
        from app.plugins.gateway import PluginGateway
        from app.plugins.sessions import SessionsPlugin
        from app.plugins.system import SystemApprovalRequired, SystemPlugin
        from app.plugins.workflows import WorkflowsPlugin
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "ai_routing_policy.json"
            with patch.dict(os.environ, {"DEEPPANDA_AI_ROUTING_POLICY_CONFIG": str(cfg), "AI_DATA_DIR": str(Path(tmp) / "data"), "DEEPPANDA_FORCE_AI_POLICY": "1"}):
                pol = load_ai_routing_policy()
                self.assertEqual(pol["default_mode"], "own_models_first")
                self.assertEqual(pol["priority_advisor"], "gemini")
                self.assertEqual(pol["fallback_local_model"], "qwen2.5-coder:7b")

                sys_p = SystemPlugin(PluginGateway(), data_dir=Path(tmp) / "data")
                with self.assertRaises(SystemApprovalRequired):
                    asyncio.run(sys_p.invoke("set_ai_routing_policy", {"priority_advisor": "anthropic"}))
                saved = asyncio.run(sys_p.invoke("set_ai_routing_policy", {
                    "approved": True,
                    "default_mode": "own_models_first",
                    "priority_advisor": "gemini",
                    "fallback_local_model": "qwen2.5-coder:7b",
                }))
                self.assertEqual(saved["policy"]["priority_advisor"], "gemini")

                sugg = cloud_suggestion(
                    "Normal yanıt",
                    [
                        {"id": "openai", "name": "OpenAI GPT", "configured": True},
                        {"id": "gemini", "name": "Google Gemini", "configured": True},
                    ],
                    priority_advisor="gemini",
                    force_advisor=True,
                )
                self.assertIsNotNone(sugg)
                self.assertEqual(sugg["providers"][0]["id"], "gemini")

                class _FakeOllama:
                    manifest = PluginManifest("ollama", "Ollama", "test", ("models", "chat"))
                    def __init__(self) -> None:
                        self.models_called: list[str] = []
                    async def invoke(self, action: str, payload: dict) -> dict:
                        if action == "models":
                            return {"models": [{"name": "qwen2.5-fast:7b"}, {"name": "qwen2.5-coder:7b"}]}
                        self.models_called.append(str(payload.get("model")))
                        return {"message": {"content": "Qwen 2.5 7B yedek yanıtı başarıyla üretti."}}

                class _FakeCloud:
                    manifest = PluginManifest("cloud_providers", "Cloud", "test", ("catalog", "chat"))
                    def __init__(self, fail: bool) -> None:
                        self.fail = fail
                        self.calls = 0
                    async def invoke(self, action: str, payload: dict) -> dict:
                        if action == "catalog":
                            return {"providers": [{"id": "gemini", "name": "Google Gemini", "configured": True, "model": "gemini-2.5-flash"}]}
                        self.calls += 1
                        if self.fail:
                            raise CloudProviderError("Gemini geçici ağ hatası")
                        return {"model": "gemini:gemini-2.5-flash", "message": {"role": "assistant", "content": "Gemini öncelikli danışman yanıtı hazır."}}

                class _FakeNativeBrain:
                    manifest = PluginManifest("deeppanda_native_brain", "Native", "test", ("infer", "predict_next", "status", "dataset_stats"))
                    async def invoke(self, action: str, payload: dict) -> dict:
                        if action == "infer":
                            return {"output": ""}
                        if action == "predict_next":
                            return {"predicted_next_category": "general", "proactive_recommendation": "ok"}
                        return {}

                # Case A: Gemini priority advisor succeeds first under default Own->Gemini->Qwen flow
                gw1 = PluginGateway()
                ol1 = _FakeOllama()
                cl1 = _FakeCloud(fail=False)
                gw1.register(ol1)
                gw1.register(cl1)
                gw1.register(_FakeNativeBrain())
                gw1.register(WorkflowsPlugin())
                gw1.register(SessionsPlugin(Path(tmp) / "s1.db"))
                with TestClient(create_app(gw1)) as client:
                    res1 = client.post("/api/chat", json={"message": "Türkiye şirket kurmadan satış nasıl yapılır?"})
                    self.assertEqual(res1.status_code, 200, res1.text)
                    self.assertIn("ÖNCELİKLİ_DANIŞMAN", res1.json()["message"]["content"])
                    self.assertEqual(cl1.calls, 1)
                    self.assertEqual(ol1.models_called, [])

                # Case B: Gemini fails -> automatic fallback to qwen2.5-coder:7b
                gw2 = PluginGateway()
                ol2 = _FakeOllama()
                cl2 = _FakeCloud(fail=True)
                gw2.register(ol2)
                gw2.register(cl2)
                gw2.register(_FakeNativeBrain())
                gw2.register(WorkflowsPlugin())
                gw2.register(SessionsPlugin(Path(tmp) / "s2.db"))
                with TestClient(create_app(gw2)) as client:
                    res2 = client.post("/api/chat", json={"message": "Türkiye şirket kurmadan satış nasıl yapılır?"})
                    self.assertEqual(res2.status_code, 200, res2.text)
                    self.assertEqual(cl2.calls, 1)
                    self.assertIn("qwen2.5-coder:7b", ol2.models_called)
                    self.assertIn("Qwen 2.5 7B yedek", res2.json()["message"]["content"])

                # Case C: Follow-up translation request skips DreamSubcortex and routes to Gemini with history
                class _RecordingCloud(_FakeCloud):
                    def __init__(self) -> None:
                        super().__init__(fail=False)
                        self.last_payload: dict = {}
                    async def invoke(self, action: str, payload: dict) -> dict:
                        if action == "catalog":
                            return await super().invoke(action, payload)
                        self.last_payload = dict(payload)
                        self.calls += 1
                        return {
                            "model": "gemini:gemini-2.5-flash",
                            "message": {"role": "assistant", "content": "Here is the concise English summary of e-Fatura for SMEs."},
                        }

                gw3 = PluginGateway()
                cl3 = _RecordingCloud()
                gw3.register(_FakeOllama())
                gw3.register(cl3)
                gw3.register(_FakeNativeBrain())
                gw3.register(WorkflowsPlugin())
                gw3.register(SessionsPlugin(Path(tmp) / "s3.db"))
                with TestClient(create_app(gw3)) as client:
                    t1 = client.post("/api/chat", json={"message": "kobi e-fatura nedir kısa anlat"})
                    self.assertEqual(t1.status_code, 200)
                    sid = t1.json()["session_id"]
                    with patch(
                        "app.dream_subcortex.DreamSubcortexManager.query_chat_if_trusted",
                        side_effect=AssertionError("DreamSubcortex must be skipped on translation followup"),
                    ):
                        t2 = client.post(
                            "/api/chat",
                            json={"message": "bunu ingilizce olarak verir misin birde", "session_id": sid},
                        )
                    self.assertEqual(t2.status_code, 200, t2.text)
                    content_t2 = t2.json()["message"]["content"]
                    self.assertIn("English summary", content_t2)
                    self.assertIn("ISOLATED_TRANSLATION", content_t2)
                    self.assertIn("ONLY", cl3.last_payload.get("message", ""))
                    self.assertEqual(cl3.last_payload.get("messages"), [])

                    # Case D: Top-bar EN badge (`ui_language="en"`) enforces EN language lock + corrupted RAG chunk is filtered out
                    class _PoisonRagNativeBrain(_FakeNativeBrain):
                        manifest = PluginManifest(
                            "deeppanda_native_brain",
                            "Native",
                            "test",
                            ("infer", "predict_next", "status", "dataset_stats", "search_qdrant_engineering_kb"),
                        )
                        async def invoke(self, action: str, payload: dict) -> dict:
                            if action == "search_qdrant_engineering_kb":
                                return {
                                    "results": [
                                        {
                                            "title": "corrupted_ocr_chunk",
                                            "text": "eletC ^T* Webiselren redacted_ |lambda sınırıulur return Sometriker",
                                            "lexical_matches": 5,
                                            "score": 0.99,
                                        },
                                        {
                                            "title": "clean_architecture_note",
                                            "text": "DeepPanda Sovereign routes local tools and verifies Python via _dp_selftest.",
                                            "lexical_matches": 4,
                                            "score": 0.85,
                                        },
                                    ]
                                }
                            return await super().invoke(action, payload)

                    gw4 = PluginGateway()
                    cl4 = _RecordingCloud()
                    gw4.register(_FakeOllama())
                    gw4.register(cl4)
                    gw4.register(_PoisonRagNativeBrain())
                    gw4.register(WorkflowsPlugin())
                    gw4.register(SessionsPlugin(Path(tmp) / "s4.db"))
                    with TestClient(create_app(gw4)) as client4:
                        res_en = client4.post(
                            "/api/chat",
                            json={"message": "mimariden kısaca bahset lütfen", "ui_language": "en"},
                        )
                        self.assertEqual(res_en.status_code, 200, res_en.text)
                        self.assertNotIn("Webiselren", cl4.last_payload.get("message", ""))
                        self.assertIn("FINAL LANGUAGE LOCK", cl4.last_payload.get("system_prompt", ""))
                        self.assertIn("PRIORITY_ADVISOR", res_en.json()["message"]["content"])

                # Case E: Persistent config.json vs volatile runtime_state.json separation and startup reset
                cfg_p = Path(tmp) / "config.json"
                rs_p = Path(tmp) / "runtime_state.json"
                with patch.dict(os.environ, {"DEEPPANDA_CONFIG_PATH": str(cfg_p), "DEEPPANDA_RUNTIME_STATE_PATH": str(rs_p)}):
                    from app.data_paths import (
                        load_persistent_config,
                        reset_runtime_state,
                        update_runtime_state,
                    )

                    loaded_cfg = load_persistent_config("2.1.9")
                    self.assertEqual(loaded_cfg["version"], "2.1.9")
                    self.assertTrue(loaded_cfg["localization"]["disable_rag_on_translation"])
                    dirty = update_runtime_state(session_id="s1", service_status="running", total_steps=4, completed_steps=2, last_error="timeout")
                    self.assertEqual(dirty["service_status"], "running")
                    clean_rs = reset_runtime_state()
                    self.assertEqual(clean_rs["service_status"], "idle")
                    self.assertIsNone(clean_rs["last_error"])
                    self.assertEqual(clean_rs["multi_task"]["total_steps"], 0)
                    # Persistent config.json must stay clean of runtime errors/session fields
                    persisted_cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
                    self.assertNotIn("last_error", persisted_cfg)
                    self.assertNotIn("session_id", persisted_cfg)

                # Case F: Normal topical / multi-turn questions skip DreamSubcortex canned loop and route to Advisor
                with TestClient(create_app(gw3)) as client_loop:
                    s_a = client_loop.post("/api/chat", json={"message": "sohbette nasılsın peki"}).json()
                    self.assertIn("English summary", s_a["message"]["content"])  # routed via cl3 advisor, NOT DreamSubcortex
                    sid_loop = s_a["session_id"]
                    with patch(
                        "app.dream_subcortex.DreamSubcortexManager.query_chat_if_trusted",
                        side_effect=AssertionError("DreamSubcortex must NOT trap follow-up normal questions"),
                    ):
                        s_b = client_loop.post(
                            "/api/chat",
                            json={"message": "üretim de yeteneklerin neler peki", "session_id": sid_loop},
                        )
                    self.assertEqual(s_b.status_code, 200, s_b.text)
                    self.assertIn("English summary", s_b.json()["message"]["content"])
                    self.assertNotIn("Rüyaere", s_b.json()["message"]["content"])
