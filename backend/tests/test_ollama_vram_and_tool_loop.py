from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from app.chat_planning import ToolDefinition, ToolPlanRequest, propose_tool
from app.chat_tools import complete_with_read_only_tools
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.ollama import OllamaPlugin
from app.plugins.workflows import WorkflowsPlugin


def test_docker_compose_and_modelfiles_define_8gb_vram_optimizations() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((repo_root / "docker-compose.yml").read_text(encoding="utf-8"))
    ollama_env = compose["services"]["ollama"]["environment"]
    assert "OLLAMA_FLASH_ATTENTION" in ollama_env
    assert "OLLAMA_KV_CACHE_TYPE" in ollama_env
    assert "OLLAMA_NUM_PARALLEL" in ollama_env
    assert "OLLAMA_MAX_LOADED_MODELS" in ollama_env
    assert "OLLAMA_KEEP_ALIVE" in ollama_env
    assert "q8_0" in str(ollama_env["OLLAMA_KV_CACHE_TYPE"])
    assert "15m" in str(ollama_env["OLLAMA_KEEP_ALIVE"])

    ollama_dir = repo_root / "packaging" / "ollama"
    for fname, expected_ctx, expected_temp in (
        ("Modelfile.fast", "PARAMETER num_ctx 4096", "PARAMETER temperature 0.2"),
        ("Modelfile.rag-coder", "PARAMETER num_ctx 8192", "PARAMETER temperature 0.1"),
        ("Modelfile.tool-agent", "PARAMETER num_ctx 8192", "PARAMETER temperature 0.0"),
    ):
        text = (ollama_dir / fname).read_text(encoding="utf-8")
        assert text.startswith("FROM ")
        assert "PARAMETER num_gpu 99" in text
        assert "PARAMETER num_keep 512" in text
        assert expected_ctx in text
        assert expected_temp in text
        # Must NOT override native Qwen .Tools TEMPLATE
        assert "\nTEMPLATE " not in text


def test_ollama_plugin_forwards_deterministic_tool_and_vram_options() -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"message": {"content": "{}"}}

    class FakeClient:
        request_body: dict[str, Any] | None = None

        def __init__(self, **_: Any) -> None:
            pass

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def post(self, path: str, json: dict[str, Any]) -> FakeResponse:
            FakeClient.request_body = json
            return FakeResponse()

    async def exercise() -> None:
        plugin = OllamaPlugin()
        with patch("app.plugins.ollama.httpx.AsyncClient", FakeClient):
            await plugin.invoke(
                "chat",
                {
                    "message": "Call tool",
                    "format": "json",
                    "temperature": 0.0,
                    "top_p": 0.85,
                    "repeat_penalty": 1.05,
                    "num_keep": 512,
                    "num_gpu": 99,
                    "max_context_tokens": 8192,
                },
            )
            assert FakeClient.request_body is not None
            assert FakeClient.request_body["options"] == {
                "num_predict": 700,
                "temperature": 0.0,
                "top_p": 0.85,
                "repeat_penalty": 1.05,
                "num_keep": 512,
                "num_gpu": 99,
                "num_ctx": 8192,
            }

            for bad_field, bad_val in (
                ("temperature", -0.1),
                ("temperature", True),
                ("top_p", 0.0),
                ("repeat_penalty", 0.1),
                ("num_keep", 5000),
                ("num_gpu", -1),
            ):
                with pytest.raises(ValueError):
                    await plugin.invoke("chat", {"message": "test", bad_field: bad_val})

    asyncio.run(exercise())


def test_propose_tool_and_read_only_loop_string_args_and_duplicate_guard() -> None:
    class FakePlannerOllama:
        manifest = PluginManifest("ollama", "Ollama", "test", ("chat",))

        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            self.calls.append(payload)
            if payload.get("format") == "json":
                return {
                    "message": {
                        "content": json.dumps({
                            "tool": "get_workflow",
                            "arguments": {"mode": "debug"},
                            "reason": "Inspect debug workflow",
                        })
                    }
                }
            # Round 1: return stringified JSON arguments (common in local models)
            if len(self.calls) == 2:
                return {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "get_workflow", "arguments": '{"mode": "debug"}'}}
                        ],
                    }
                }
            # Round 2: repeat exact same tool call -> duplicate guard must stop tools on Round 3
            if len(self.calls) == 3:
                return {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "get_workflow", "arguments": {"mode": "debug"}}}
                        ],
                    }
                }
            return {"message": {"content": "Debug workflow summarized."}}

    gateway = PluginGateway()
    fake_ollama = FakePlannerOllama()
    gateway.register(fake_ollama)  # type: ignore[arg-type]
    gateway.register(WorkflowsPlugin())

    async def exercise() -> None:
        plan_req = ToolPlanRequest(
            message="Check debug workflow",
            tools=[
                ToolDefinition(
                    name="get_workflow",
                    description="Get workflow",
                    parameters={
                        "type": "object",
                        "properties": {"mode": {"type": "string"}},
                        "required": ["mode"],
                        "additionalProperties": False,
                    },
                )
            ],
        )
        planned = await propose_tool(gateway, plan_req, "qwen2.5-tool-agent:7b")
        assert planned["tool"] == "get_workflow"
        assert fake_ollama.calls[0]["temperature"] == 0.1
        assert fake_ollama.calls[0]["num_keep"] == 512

        resp, used = await complete_with_read_only_tools(
            gateway,
            {"message": "Explain debug workflow", "model": "qwen2.5-tool-agent:7b"},
        )
        assert resp["message"]["content"] == "Debug workflow summarized."
        assert used == [{"name": "get_workflow", "status": "completed"}]
        # Initial tool call used temperature=0.0 & num_keep=512; after duplicate detection, tools=[]
        assert fake_ollama.calls[1]["temperature"] == 0.0
        assert fake_ollama.calls[1]["num_keep"] == 512
        assert fake_ollama.calls[-1]["tools"] == []

    asyncio.run(exercise())
