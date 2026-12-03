from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from app.chat_tools import complete_with_read_only_tools
from app.main import create_app
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.tool_envelope import (
    ToolCallBudgetTracker,
    is_semantically_empty,
    sanitize_tool_error,
    wrap_tool_result,
)


def test_wrap_tool_result_ok_not_found_and_traceback_sanitization() -> None:
    # 1. Bare empties AND container-dict empties -> ok=True, has_data=False, status="not_found"
    for empty_val in (
        [],
        {},
        "",
        None,
        {"query": "missing", "limit": 3, "count": 0, "results": []},
        {"query": "GhostSymbol", "matches": []},
        {"found": False, "path": []},
    ):
        assert is_semantically_empty(empty_val) is True
        env = json.loads(wrap_tool_result("search_docs", empty_val))
        assert env["ok"] is True
        assert env["has_data"] is False
        assert env["status"] == "not_found"
        assert env["tool"] == "search_docs"
        assert env["error"] is None
        assert "tekrar çağırma" in env["next_action"].lower()

    # 2. Non-empty payload -> ok=True, has_data=True, status="ok"
    ok_env = json.loads(wrap_tool_result("search_docs", {"results": [{"title": "Doc1"}]}))
    assert ok_env["ok"] is True
    assert ok_env["has_data"] is True
    assert ok_env["status"] == "ok"

    # 3. Multiline Python stack trace -> stripped to concise <= 300 char single-line error
    noisy_tb = (
        "Traceback (most recent call last):\n"
        '  File "/app/plugins/db.py", line 88, in query\n'
        "    raise PermissionError('Korumalı tabloya erişim reddedildi: ' + 'X' * 400)\n"
        "PermissionError: Korumalı tabloya erişim reddedildi: " + ("X" * 400)
    )
    cleaned = sanitize_tool_error(noisy_tb)
    assert "Traceback" not in cleaned
    assert len(cleaned) <= 300
    err_env = json.loads(wrap_tool_result("db_query", error=noisy_tb))
    assert err_env["ok"] is False
    assert err_env["has_data"] is False
    assert err_env["status"] == "error"
    assert len(err_env["error"]) <= 300

    # 4. Oversized data truncates cleanly while preserving envelope keys
    huge_env = json.loads(wrap_tool_result("big_tool", {"items": ["A" * 5000, "B" * 5000, "C" * 5000]}))
    assert huge_env["ok"] is True
    assert huge_env["has_data"] is True
    assert huge_env["data"]["truncated"] is True


def test_budget_tracker_prunes_paraphrase_retry_loops_across_chat_and_sse() -> None:
    tracker = ToolCallBudgetTracker(max_calls_per_tool=2, max_consecutive_non_ok=2)
    schemas = [
        {"type": "function", "function": {"name": "search_docs"}},
        {"type": "function", "function": {"name": "calculate_vram_usage"}},
    ]

    e1 = tracker.register_outcome("search_docs", {"query": "q1", "count": 0, "results": []})
    assert e1["status"] == "not_found"
    assert "search_docs" not in tracker.exhausted_tools

    # 2nd paraphrased query ("q2") also returns empty -> search_docs is now exhausted and pruned!
    e2 = tracker.register_outcome("search_docs", {"query": "q2", "count": 0, "results": []})
    assert e2["status"] == "not_found"
    assert "ÇAĞIRMA" in e2["next_action"]
    assert "search_docs" in tracker.exhausted_tools
    remaining = [s["function"]["name"] for s in tracker.filter_tools(schemas)]
    assert remaining == ["calculate_vram_usage"]

    # Verify end-to-end inside complete_with_read_only_tools & /api/agent/stream
    class EmptyCodeGraph:
        manifest = PluginManifest("codegraph", "CodeGraph", "test", ("search",))

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {"query": payload["query"], "matches": []}

    class ParaphraseRetryingOllama:
        manifest = PluginManifest("ollama", "Ollama", "test", ("models", "chat"))

        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            if action == "models":
                return {"models": [{"name": "qwen2.5-tool-agent:7b"}]}
            self.calls.append(payload)
            available_names = {t["function"]["name"] for t in (payload.get("tools") or [])}
            if "search_code_symbols" in available_names:
                q = f"NonExistentSymbol_{len(self.calls)}"
                return {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {"function": {"name": "search_code_symbols", "arguments": {"query": q}}}
                        ],
                    }
                }
            # Once search_code_symbols is pruned by ToolCallBudgetTracker, model exits cleanly!
            return {"message": {"content": "Aranan sembol kod grafiğinde bulunamadı."}}

    async def exercise() -> None:
        gw = PluginGateway()
        fake_llm = ParaphraseRetryingOllama()
        gw.register(fake_llm)  # type: ignore[arg-type]
        gw.register(EmptyCodeGraph())  # type: ignore[arg-type]

        # A) complete_with_read_only_tools
        chat_res, used = await complete_with_read_only_tools(
            gw, {"message": "Find NonExistentSymbol", "model": "qwen2.5-tool-agent:7b"}
        )
        assert len(used) == 2
        assert "bulunamadı" in chat_res["message"]["content"]
        tool_msgs = [m for m in fake_llm.calls[-1]["messages"] if m.get("role") == "tool"]
        parsed_env = json.loads(tool_msgs[-1]["content"])
        assert parsed_env["status"] == "not_found"
        assert parsed_env["has_data"] is False

        # B) /api/agent/stream SSE endpoint
        fake_llm2 = ParaphraseRetryingOllama()
        gw2 = PluginGateway()
        gw2.register(fake_llm2)  # type: ignore[arg-type]
        gw2.register(EmptyCodeGraph())  # type: ignore[arg-type]
        app = create_app(gw2)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            sse_resp = await api.post(
                "/api/agent/stream",
                json={"prompt": "Find NonExistentSymbol", "max_steps": 6, "stream_tokens": False},
            )
        assert sse_resp.status_code == 200
        assert '"status": "not_found"' in sse_resp.text
        assert '"has_data": false' in sse_resp.text
        assert "event: final_answer" in sse_resp.text
        assert '"steps_executed": 3' in sse_resp.text

    asyncio.run(exercise())
