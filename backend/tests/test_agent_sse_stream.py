from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
from app.chat_streaming import emit
from app.main import create_app
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.ollama import OllamaPlugin, OllamaProviderError
from app.plugins.sessions import SessionsPlugin
from app.plugins.workflows import WorkflowsPlugin


def _parse_sse_frames(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw_text.split("\n\n"):
        lines = [ln for ln in block.splitlines() if ln.strip() and not ln.startswith(":")]
        if not lines:
            continue
        ev_type = ""
        data_obj: dict[str, Any] = {}
        for ln in lines:
            if ln.startswith("event:"):
                ev_type = ln[len("event:") :].strip()
            elif ln.startswith("data:"):
                data_obj = json.loads(ln[len("data:") :].strip())
        if ev_type or data_obj:
            events.append({"sse_event": ev_type, "data": data_obj})
    return events


def test_sse_multi_step_tool_loop_streams_tokens_and_persists_session(tmp_path: Path) -> None:
    class FakeDocs:
        manifest = PluginManifest("documents", "Documents", "test", ("search",))

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "results": [
                    {
                        "filename": "Modelfile_Rehberi.md",
                        "snippet": "OLLAMA_KV_CACHE_TYPE=q8_0 VRAM tüketimini yarıya indirir.",
                    }
                ]
            }

    bodies: list[dict[str, Any]] = []

    async def mock_ollama_respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5-tool-agent:7b"}]})
        body = json.loads(request.content)
        bodies.append(body)
        # Step 1: call BOTH search_docs (stringified JSON args) and calculate_vram_usage (dict args)
        if len(bodies) == 1:
            return httpx.Response(
                200,
                content=json.dumps({
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "search_docs", "arguments": '{"query": "VRAM", "limit": 2}'}},
                            {
                                "function": {
                                    "name": "calculate_vram_usage",
                                    "arguments": {"model_size_gb": 4.7, "ctx_tokens": 8192, "kv_cache_type": "q8_0"},
                                }
                            },
                        ],
                    },
                    "done": True,
                }).encode("utf-8")
                + b"\n",
            )
        # Step 2: stream final answer tokens incrementally
        return httpx.Response(
            200,
            content=b"\n".join([
                b'{"message":{"content":"Toplam VRAM: "},"done":false}',
                b'{"message":{"content":"6.05 GB (%100 GPU)."},"done":false}',
                b'{"model":"qwen2.5-tool-agent:7b","message":{"content":""},"done":true}',
            ]),
        )

    gateway = PluginGateway()
    gateway.register(OllamaPlugin(default_model="qwen2.5-tool-agent:7b"))
    gateway.register(FakeDocs())  # type: ignore[arg-type]
    gateway.register(SessionsPlugin(tmp_path / "sse_sessions.db"))
    gateway.register(WorkflowsPlugin())
    app = create_app(gateway)

    client_cls = httpx.AsyncClient

    async def exercise() -> None:
        async with client_cls(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            with patch(
                "app.plugins.ollama.httpx.AsyncClient",
                side_effect=lambda **kw: client_cls(transport=httpx.MockTransport(mock_ollama_respond), **kw),
            ):
                resp = await api.post(
                    "/api/agent/stream",
                    json={"prompt": "VRAM kullanımını hesapla ve dokümanlarda ara.", "max_steps": 5},
                )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers["cache-control"] == "no-cache"
        assert resp.headers["x-accel-buffering"] == "no"

        frames = _parse_sse_frames(resp.text)
        names = [f["sse_event"] for f in frames]
        assert names == [
            "step_start",
            "tool_call",
            "tool_result",
            "tool_call",
            "tool_result",
            "step_start",
            "token",
            "token",
            "final_answer",
            "done",
        ]
        vram_res = frames[4]["data"]["output"]
        assert vram_res["kv_cache_type"] == "q8_0"
        assert vram_res["fits_100_percent_gpu"] is True
        assert frames[-2]["data"]["content"] == "Toplam VRAM: 6.05 GB (%100 GPU)."
        assert frames[-1]["data"]["steps_executed"] == 2
        assert frames[-1]["data"]["session_id"]

    asyncio.run(exercise())


def test_sse_max_steps_overflow_and_provider_error_emit_clean_sse_events() -> None:
    class LoopingOllama:
        manifest = PluginManifest("ollama", "Ollama", "test", ("models", "chat"))

        def __init__(self, fail: bool = False) -> None:
            self.fail = fail

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            if action == "models":
                return {"models": [{"name": "qwen2.5-tool-agent:7b"}]}
            if self.fail:
                raise OllamaProviderError("upstream ollama unreachable")
            return {
                "message": {
                    "content": "",
                    "tool_calls": [{"function": {"name": "list_workflows", "arguments": {}}}],
                }
            }

    async def exercise() -> None:
        # 1. max_steps overflow
        gw1 = PluginGateway()
        gw1.register(LoopingOllama(fail=False))  # type: ignore[arg-type]
        gw1.register(WorkflowsPlugin())
        app1 = create_app(gw1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app1), base_url="http://test") as api:
            r1 = await api.post("/api/agent/stream", json={"prompt": "Loop", "max_steps": 2, "stream_tokens": False})
        frames1 = _parse_sse_frames(r1.text)
        assert frames1[-2]["sse_event"] == "error"
        assert "Maksimum adım (2)" in frames1[-2]["data"]["message"]
        assert frames1[-1]["sse_event"] == "done"
        assert frames1[-1]["data"]["steps_executed"] == 2

        # 2. OllamaProviderError
        gw2 = PluginGateway()
        gw2.register(LoopingOllama(fail=True))  # type: ignore[arg-type]
        app2 = create_app(gw2)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://test") as api:
            r2 = await api.post("/api/agent/stream", json={"prompt": "Fail", "max_steps": 3})
        frames2 = _parse_sse_frames(r2.text)
        assert [f["sse_event"] for f in frames2] == ["step_start", "error", "done"]
        assert "upstream ollama unreachable" in frames2[1]["data"]["message"]

    asyncio.run(exercise())


def test_sse_client_disconnect_cancels_ollama_producer_cleanly() -> None:
    class HangingOllama:
        manifest = PluginManifest("ollama", "Ollama", "test", ("models", "chat"))
        cancelled = False

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            if action == "models":
                return {"models": [{"name": "qwen2.5-tool-agent:7b"}]}
            try:
                await emit({"type": "token", "content": "ilk-parca"})
                await asyncio.Event().wait()
            finally:
                self.cancelled = True
            raise AssertionError("unreachable")

    hanging = HangingOllama()
    gw = PluginGateway()
    gw.register(hanging)  # type: ignore[arg-type]
    app = create_app(gw)

    async def exercise() -> None:
        disconnect = asyncio.Event()
        sent = False
        chunks: list[bytes] = []

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {
                    "type": "http.request",
                    "body": json.dumps({"prompt": "Uzun yanit"}).encode("utf-8"),
                    "more_body": False,
                }
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(msg: dict[str, Any]) -> None:
            if msg["type"] == "http.response.body":
                body = msg.get("body", b"")
                chunks.append(body)
                if b"ilk-parca" in body:
                    disconnect.set()

        await asyncio.wait_for(
            app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": "/api/agent/stream",
                    "raw_path": b"/api/agent/stream",
                    "query_string": b"",
                    "headers": [(b"content-type", b"application/json")],
                    "server": ("test", 80),
                    "client": ("127.0.0.1", 50000),
                },
                receive,
                send,
            ),
            timeout=3.0,
        )
        assert any(b"event: token" in c and b"ilk-parca" in c for c in chunks)
        assert hanging.cancelled is True

    asyncio.run(exercise())
