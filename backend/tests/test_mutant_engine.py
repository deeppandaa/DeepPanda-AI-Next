from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.main import create_app
from app.model_routing import ModelRoutingPreferences
from app.mutant_engine import (
    MUTANT_MODEL_ID,
    classify_mutant_task,
    run_mutant_turn,
    select_mutant_specialists,
    strip_thinking_blocks,
)
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.sessions import SessionsPlugin
from app.plugins.workflows import WorkflowsPlugin
from app.plugins.workspace import WorkspacePlugin
from fastapi.testclient import TestClient


class _FakeMutantOllama:
    manifest = PluginManifest("ollama", "Fake Ollama", "test", ("models", "chat", "status"))

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {"status": "online", "running": True}
        if action == "models":
            return {
                "default_model": "qwen2.5-coder:7b",
                "models": [
                    {"name": "qwen2.5-fast:7b"},
                    {"name": "deepseek-r1:8b"},
                    {"name": "qwen2.5-coder:14b"},
                    {"name": "qwen2.5-tool-agent:7b"},
                ],
            }
        if action != "chat":
            raise ValueError(f"Unsupported action: {action}")
        self.calls.append(payload)
        model = str(payload.get("model") or "qwen2.5-fast:7b")
        msg = str(payload.get("message") or "")
        if payload.get("format") == "json" and "hallucination_risk" in msg:
            return {
                "model": model,
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "hallucination_risk": True,
                        "reason": "Taslak sahte ret ve eksik dosya/web kanıtı içeriyor.",
                        "needs_web_search": True,
                        "search_query": "python 3.13 release",
                        "needs_workspace_read": True,
                        "workspace_path": "README.md",
                    }),
                },
            }
        if payload.get("format") == "json" and "tools" not in payload:
            # Tool planner response
            return {
                "model": model,
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "tool": "workspace.write",
                        "arguments": {"path": "notes.txt", "content": "mutant"},
                        "reason": "İstenen dosyayı yazmak için.",
                    }),
                },
            }
        if "Kanıtlar" in msg or "Geri Dönüşlü Araştırma Kanıtları" in msg:
            return {
                "model": model,
                "message": {
                    "role": "assistant",
                    "content": "<think>gizli düsünce</think>\nDoğrulanmış Mutant yanıtı: README ve canlı web sonuçları incelendi.",
                },
            }
        return {
            "model": model,
            "message": {
                "role": "assistant",
                "content": "Emin değilim ve dosya okuma/yazma yapamam gibi görünüyor.",
            },
        }


class _FakeResearch:
    manifest = PluginManifest("research", "Fake Research", "test", ("search", "fetch_url"))

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "search":
            return {
                "query": payload.get("query"),
                "results": [{"title": "Python Release", "url": "https://example.org/py", "snippet": "Official release"}],
            }
        return {"status": "fetched", "url": payload.get("url"), "title": "Doc", "excerpt": "Clean doc"}


class MutantEngineTests(unittest.TestCase):
    def test_specialist_selection_and_think_tag_stripping(self) -> None:
        catalog = {
            "models": [
                {"name": "qwen2.5-fast:7b"},
                {"name": "deepseek-r1:8b"},
                {"name": "qwen2.5-coder:7b"},
                {"name": "qwen2.5-coder:14b"},
                {"name": "qwen2.5-tool-agent:7b"},
            ]
        }
        routing = ModelRoutingPreferences()
        code_pick = select_mutant_specialists(catalog, "code", routing)
        chat_pick = select_mutant_specialists(catalog, "chat", routing)
        self.assertEqual(classify_mutant_task("Python FastAPI endpoint yaz"), "code")
        self.assertEqual(classify_mutant_task("internette son durumu araştır"), "research")
        self.assertEqual(code_pick["draft"], "qwen2.5-coder:7b")
        self.assertEqual(code_pick["critic"], "deepseek-r1:8b")
        self.assertEqual(code_pick["code_planner"], "qwen2.5-coder:7b")
        self.assertEqual(chat_pick["draft"], "qwen2.5-fast:7b")
        self.assertEqual(chat_pick["critic"], "deepseek-r1:8b")
        self.assertEqual(chat_pick["tool_planner"], "qwen2.5-tool-agent:7b")
        self.assertEqual(strip_thinking_blocks("<think>abc</think>Net sonuç"), "Net sonuç")

    def test_mutant_chat_hallucination_backtrack_and_tool_plan_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws_root = tmp_path / "ws"
            ws_root.mkdir()
            (ws_root / "README.md").write_text("# DeepPanda Mutant Workspace", encoding="utf-8")

            with patch.dict(os.environ, {"AI_DATA_DIR": str(tmp_path / "data")}):
                gw = PluginGateway()
                ollama = _FakeMutantOllama()
                gw.register(ollama)
                gw.register(WorkflowsPlugin())
                gw.register(SessionsPlugin(tmp_path / "data" / "sessions.db"))
                gw.register(WorkspacePlugin(ws_root, tmp_path / "backups"))
                gw.register(_FakeResearch())

                app = create_app(gw)
                client = TestClient(app)

                chat_res = client.post(
                    "/api/chat",
                    json={
                        "model": MUTANT_MODEL_ID,
                        "message": "README.md dosyasını ve web durumunu kontrol et",
                        "mode": "agent",
                    },
                )
                self.assertEqual(chat_res.status_code, 200, chat_res.text)
                body = chat_res.json()
                self.assertEqual(body["model"], MUTANT_MODEL_ID)
                self.assertEqual(body["intent_route"]["routing_status"], "mutant_backtracked")
                self.assertEqual(body["judge_review"]["status"], "ok")
                self.assertTrue(body["judge_review"]["accepted"])
                content = body["message"]["content"]
                self.assertIn("Mutant Hibrit", content)
                self.assertIn("Doğrulanmış Mutant yanıtı", content)
                self.assertNotIn("<think>", content)
                used = {item["name"] for item in body["tools_used"]}
                self.assertIn("mutant.backtrack_workspace_read", used)
                self.assertIn("mutant.backtrack_web_search", used)
                from app.mutant_engine import _deterministic_hallucination_check
                lazy_chk = _deterministic_hallucination_check(
                    "masa üstüne exe yaz",
                    "Ancak, bu konuda daha fazla detay vermek istemiyorum.",
                    "code",
                    [],
                    [],
                )
                self.assertTrue(lazy_chk["risk"])

                cap_plan = client.post(
                    "/api/chat/tool-plan",
                    json={
                        "model": MUTANT_MODEL_ID,
                        "message": "neler yapabiliyorsun ?",
                        "tools": [
                            {
                                "name": "windows_host.status",
                                "description": "Status",
                                "parameters": {"type": "object", "properties": {}},
                            }
                        ],
                    },
                )
                self.assertEqual(cap_plan.status_code, 200)
                self.assertIsNone(cap_plan.json()["tool"])

                models_res = client.get("/v1/models")
                self.assertEqual(models_res.status_code, 200)
                model_ids = {item["id"] for item in models_res.json()["data"]}
                self.assertIn(MUTANT_MODEL_ID, model_ids)

                plan_res = client.post(
                    "/api/chat/tool-plan",
                    json={
                        "model": MUTANT_MODEL_ID,
                        "message": "notes.txt dosyasını yaz",
                        "tools": [
                            {
                                "name": "workspace.write",
                                "description": "Write file",
                                "parameters": {
                                    "type": "object",
                                    "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                                    "required": ["path", "content"],
                                },
                            }
                        ],
                    },
                )
                self.assertEqual(plan_res.status_code, 200, plan_res.text)
                self.assertEqual(plan_res.json()["tool"], "workspace.write")
                self.assertIn("Mutant", plan_res.json()["reason"])

                asyncio.run(asyncio.sleep(0))

    def test_mutant_supplied_tools_skips_bogus_web_search_and_reports_exe(self) -> None:
        from app.mutant_engine import (
            _deterministic_hallucination_check,
            run_mutant_turn,
        )

        supplied = [
            {
                "name": "api:windows_host / windows_host.project_package",
                "status": "completed",
                "result": {
                    "packaged": True,
                    "onefile": True,
                    "windowed": True,
                    "desktop_executable": r"C:\Users\demo\Desktop\snake_game_5.exe",
                    "smoke_test": {"smoke_exit_code": 0},
                },
            }
        ]
        bad_chk = _deterministic_hallucination_check(
            "yılan oyunu yapıp masaüstüne exe kaydet",
            "Tamam! Adım 1: GUI elemanlarını ekleyeceğiz.",
            "code",
            [],
            supplied,
        )
        self.assertTrue(bad_chk["risk"])
        self.assertFalse(bad_chk["needs_web_search"])

        class _SuppliedToolsGateway:
            def __init__(self) -> None:
                self.research_called = False
                self.chat_payloads: list[dict[str, Any]] = []

            def list_plugins(self) -> list[dict[str, Any]]:
                return [{"id": "windows_host", "actions": ["project_package"]}]

            async def invoke(self, plugin_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
                if plugin_id == "research":
                    self.research_called = True
                    return {"results": []}
                if plugin_id == "ollama" and action == "models":
                    return {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "deepseek-r1:8b"}]}
                if plugin_id == "ollama" and action == "chat":
                    self.chat_payloads.append(payload)
                    if payload.get("format") == "json":
                        return {
                            "message": {
                                "content": json.dumps({
                                    "answers_question": True,
                                    "hallucination_risk": False,
                                    "reason": "EXE teslim edildi.",
                                    "needs_web_search": True,
                                    "search_query": "snake game",
                                    "needs_workspace_read": False,
                                    "workspace_path": ".",
                                })
                            }
                        }
                    return {"message": {"content": "Yılan oyunu derlendi ve doğrulandı."}}
                raise ValueError(f"Unexpected call {plugin_id}.{action}")

        gw = _SuppliedToolsGateway()
        result = asyncio.run(
            run_mutant_turn(
                gw,
                ModelRoutingPreferences(),
                message="şimdi exe masaüstüne kaydet",
                prior_messages=[{"role": "assistant", "content": "Adım 1: ekleyeceğiz"}],
                supplied_tools=supplied,
                capabilities_text="Test capabilities",
            )
        )
        self.assertFalse(gw.research_called)
        self.assertFalse(result["audit"]["needs_web_search"])
        self.assertEqual(gw.chat_payloads[0]["messages"], [])
        self.assertIn(r"C:\Users\demo\Desktop\snake_game_5.exe", result["content"])

    def test_mutant_turn_uses_english_instructions_for_hi_prompt(self) -> None:
        class _EnglishChatGateway:
            def __init__(self) -> None:
                self.prompts: list[dict[str, Any]] = []

            def list_plugins(self) -> list[dict[str, Any]]:
                return [{"id": "workspace", "actions": ["read", "write"]}]

            async def invoke(self, plugin_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
                if plugin_id == "ollama" and action == "models":
                    return {"models": [{"name": "qwen2.5-coder:7b"}]}
                if plugin_id == "ollama" and action == "chat":
                    self.prompts.append(payload)
                    return {"message": {"content": "Hello! I am DeepPanda, ready to help."}}
                raise ValueError(f"Unexpected call {plugin_id}.{action}")

        gw = _EnglishChatGateway()
        result = asyncio.run(
            run_mutant_turn(
                gw,
                ModelRoutingPreferences(),
                message="Hİ",
                prior_messages=[],
                supplied_tools=[],
                capabilities_text="Test capabilities",
            )
        )
        self.assertIn("Hello!", result["content"])
        self.assertIn("Mutant Hybrid", result["content"])
        self.assertIn("Hallucination Gate", result["content"])
        self.assertNotIn("Mutant Hibrit", result["content"])
        self.assertTrue(gw.prompts)
        draft_system = str(gw.prompts[0].get("system_prompt") or "")
        self.assertIn("100% in fluent English", draft_system)
        self.assertNotIn("Türkçe", draft_system)

    def test_mutant_falls_back_to_configured_cloud_when_ollama_empty(self) -> None:
        class _CloudFallbackGateway:
            def list_plugins(self) -> list[dict[str, Any]]:
                return [{"id": "cloud_providers", "actions": ["catalog", "chat"]}]

            async def invoke(self, plugin_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
                if plugin_id == "ollama" and action == "models":
                    return {"models": []}
                if plugin_id == "cloud_providers" and action == "catalog":
                    return {"providers": [{"id": "gemini", "configured": True, "model": "gemini-2.5-flash"}]}
                if plugin_id == "cloud_providers" and action == "chat":
                    if payload.get("format") == "json":
                        return {"message": {"content": json.dumps({
                            "answers_question": True, "hallucination_risk": False,
                            "reason": "ok", "needs_web_search": False, "search_query": "",
                            "needs_workspace_read": False, "workspace_path": ".",
                        })}}
                    return {"message": {"content": "Gemini fallback answer for Mutant Hybrid."}}
                raise ValueError(f"Unexpected {plugin_id}.{action}")

        result = asyncio.run(
            run_mutant_turn(
                _CloudFallbackGateway(),
                ModelRoutingPreferences(),
                message="Explain how Mutant works",
                prior_messages=[],
                supplied_tools=[],
                capabilities_text="Test",
                allow_cloud_fallback=True,
            )
        )
        self.assertIn("gemini:gemini-2.5-flash", result["draft_model"])
        self.assertIn("Gemini fallback answer", result["content"])


if __name__ == "__main__":
    unittest.main()
