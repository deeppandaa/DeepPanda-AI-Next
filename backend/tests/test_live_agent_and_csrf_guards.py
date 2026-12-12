from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.main import create_app
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.intent_router import IntentRouterPlugin
from app.plugins.sessions import SessionsPlugin
from app.plugins.workflows import WorkflowsPlugin

from desktop.windows_host import WindowsHost, _normalize_user_folder_path


def test_normalize_user_folder_path_resolves_placeholders_and_shortcuts(tmp_path: Path) -> None:
    fake_home = tmp_path / "emre_home"
    fake_desktop = fake_home / "Desktop"
    fake_desktop.mkdir(parents=True)

    with patch("desktop.windows_host.Path.home", return_value=fake_home):
        assert _normalize_user_folder_path(r"~\Desktop\notlar.md") == str(fake_desktop / "notlar.md")
        assert _normalize_user_folder_path(r"%USERPROFILE%\Desktop\ayarlar.json") == str(
            fake_desktop / "ayarlar.json"
        )
        assert _normalize_user_folder_path(r"$env:USERPROFILE\Desktop\dogrula.py") == str(
            fake_desktop / "dogrula.py"
        )
        assert _normalize_user_folder_path(r"Desktop\DeepPanda_Canli_Test") == str(
            fake_desktop / "DeepPanda_Canli_Test"
        )
        assert _normalize_user_folder_path(r"Masaüstü\DeepPanda_Canli_Test\rapor.md") == str(
            fake_desktop / "DeepPanda_Canli_Test" / "rapor.md"
        )
        # Non-existent LLM placeholder user folder -> real Desktop
        placeholder = r"C:\Users\YourUsername\Desktop\DeepPanda_Canli_Test\sistem_ozeti.md"
        if not Path(r"C:\Users\YourUsername").exists():
            assert _normalize_user_folder_path(placeholder) == str(
                fake_desktop / "DeepPanda_Canli_Test" / "sistem_ozeti.md"
            )
        # UNC paths must never be rewritten
        assert _normalize_user_folder_path(r"\\evil-server\share\Desktop\a.txt") == r"\\evil-server\share\Desktop\a.txt"


@pytest.mark.skipif(os.name != "nt", reason="WindowsHost path canonicalization is Windows-specific")
def test_windows_host_blocks_autorun_hooks_and_dangerous_suffixes() -> None:
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent, prefix="host_guard_") as raw_dir:
        safe_dir = Path(raw_dir) / "sandbox"
        safe_dir.mkdir(parents=True)

        # Normal text/code targets succeed
        resolved = WindowsHost._target(str(safe_dir / "sistem_ozeti.md"))
        assert resolved.name == "sistem_ozeti.md"

        # Hidden VCS / IDE hook directories must be rejected
        for blocked_rel in (
            Path(".git") / "hooks" / "pre-commit",
            Path(".vscode") / "tasks.json",
            Path(".cursor") / "mcp.json",
        ):
            parent = safe_dir / blocked_rel.parent
            parent.mkdir(parents=True, exist_ok=True)
            with pytest.raises(ValueError, match="dışlanmıştır"):
                WindowsHost._target(str(safe_dir / blocked_rel))

        # Shortcut / scriptlet / Python startup injection suffixes must be rejected
        for suffix in (".lnk", ".url", ".scf", ".hta", ".scr", ".pif", ".cpl", ".pth"):
            with pytest.raises(ValueError, match="dışlanmıştır"):
                WindowsHost._target(str(safe_dir / f"payload{suffix}"))

        # PUBLIC directory protection
        fake_public = Path(raw_dir) / "Public"
        fake_public.mkdir(parents=True)
        with (
            patch.dict(os.environ, {"PUBLIC": str(fake_public)}),
            pytest.raises(ValueError, match="genel dosya erişimi verilmez"),
        ):
            WindowsHost._target(str(fake_public / "shared.txt"))


def test_loopback_csrf_bearer_token_and_a2a_content_type_guards(tmp_path: Path) -> None:
    from app.plugins.agent_harness import AgentHarnessPlugin
    from app.plugins.agentic_core import AgenticCorePlugin

    with patch.dict(os.environ, {"AI_DATA_DIR": str(tmp_path)}):
        gateway = PluginGateway()
        gateway.register(WorkflowsPlugin())
        gateway.register(AgenticCorePlugin(gateway))
        harness = AgentHarnessPlugin(gateway)
        gateway.register(harness)
        gateway.set_trace_observer(harness.record_gateway_span_sync)
        app = create_app(gateway)

        async def exercise() -> None:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                target_url = "/api/plugins/workflows/actions/catalog"
                # 1. Cross-origin Origin header blocked with 403
                bad_origin = await client.post(
                    target_url,
                    json={"payload": {}},
                    headers={"Origin": "https://malicious.example"},
                )
                assert bad_origin.status_code == 403
                assert "CSRF" in bad_origin.json()["detail"]

                # 2. Loopback Origin allowed
                ok_origin = await client.post(
                    target_url,
                    json={"payload": {}},
                    headers={"Origin": "http://127.0.0.1:8788"},
                )
                assert ok_origin.status_code == 200

                # 3. Explicit DEEPPANDA_ALLOWED_ORIGINS allowlist
                with patch.dict(os.environ, {"DEEPPANDA_ALLOWED_ORIGINS": "https://studio.corp.internal"}):
                    corp_ok = await client.post(
                        target_url,
                        json={"payload": {}},
                        headers={"Origin": "https://studio.corp.internal"},
                    )
                    assert corp_ok.status_code == 200

                # 4. Optional API_BEARER_TOKEN enforcement
                with patch.dict(
                    os.environ,
                    {"API_BEARER_TOKEN": "dp-local-secret-token", "DEEPPANDA_REQUIRE_JWT": "off"},
                ):
                    health_ok = await client.get("/api/health")
                    assert health_ok.status_code == 200

                    missing_tok = await client.post(target_url, json={"payload": {}})
                    assert missing_tok.status_code == 401

                    wrong_tok = await client.post(
                        target_url,
                        json={"payload": {}},
                        headers={"Authorization": "Bearer wrong-token"},
                    )
                    assert wrong_tok.status_code == 401

                    valid_tok = await client.post(
                        target_url,
                        json={"payload": {}},
                        headers={"Authorization": "Bearer dp-local-secret-token"},
                    )
                    assert valid_tok.status_code == 200

                # 5. /api/a2a rejects text/plain simple-request smuggling with 415
                smuggled = await client.post(
                    "/api/a2a",
                    content='{"jsonrpc":"2.0","id":1,"method":"agent/card"}',
                    headers={"Content-Type": "text/plain"},
                )
                assert smuggled.status_code == 415

                valid_a2a = await client.post(
                    "/api/a2a",
                    json={
                        "jsonrpc": "2.0",
                        "id": "rpc-1",
                        "method": "tasks/send",
                        "params": {
                            "id": "a2a-guard-1",
                            "message": {"role": "user", "parts": [{"type": "text", "text": "Ping"}]},
                        },
                    },
                )
                assert valid_a2a.status_code == 200
                assert valid_a2a.json()["result"]["status"]["state"] == "completed"

        asyncio.run(exercise())


def test_action_request_desktop_prompt_skips_false_local_tool_502(tmp_path: Path) -> None:
    class FakeRouterOllama:
        manifest = PluginManifest("ollama", "Ollama", "test", ("models", "chat"))

        async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
            if action == "models":
                return {"default_model": "qwen2.5-coder:7b", "models": [{"name": "qwen2.5-coder:7b"}]}
            if payload.get("format") == "json":
                return {
                    "message": {
                        "content": json.dumps({
                            "intent": "action_request",
                            "confidence": 0.92,
                            "rationale": "User wants files created on Desktop.",
                            "next_step": "Use Windows host file tools.",
                            "requires_local_tools": True,
                            "learning_proposal": None,
                        })
                    }
                }
            # Simulate model answering directly without calling read-only tools
            return {
                "model": "qwen2.5-coder:7b",
                "message": {"role": "assistant", "content": "DeepPanda Qt üzerinden dosyalar hazırlanabilir."},
            }

    gateway = PluginGateway()
    gateway.register(FakeRouterOllama())  # type: ignore[arg-type]
    gateway.register(SessionsPlugin(tmp_path / "sessions.db"))
    gateway.register(WorkflowsPlugin())
    router = IntentRouterPlugin(gateway)
    gateway.register(router)

    # Desktop file creation action_request normalizes requires_local_tools -> False
    routed_desktop = asyncio.run(
        router.invoke(
            "route",
            {"message": "Masaüstümde DeepPanda_Canli_Test klasörü aç ve ayarlar.json oluştur."},
        )
    )
    assert routed_desktop["intent"] == "action_request"
    assert routed_desktop["requires_local_tools"] is False

    # Model/workflow inspection action_request preserves requires_local_tools -> True
    routed_models = asyncio.run(
        router.invoke(
            "route",
            {"message": "Yerel ollama modellerini ve workflow listesini kontrol et."},
        )
    )
    assert routed_models["requires_local_tools"] is True

    # Full /api/chat round-trip succeeds with 200 instead of 502 even if 0 read-only tools are called
    app = create_app(gateway)

    async def call_chat() -> httpx.Response:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(
                "/api/chat",
                json={"message": "Yerel ollama modellerini kontrol et."},
            )

    resp = asyncio.run(call_chat())
    assert resp.status_code == 200
    assert "DeepPanda Qt" in resp.json()["message"]["content"]


def test_dns_rebinding_security_headers_docs_gating_and_worker_rbac(tmp_path: Path) -> None:
    from app.plugins.agentic_core import PUBLIC_WEB_BLOCKED_PLUGINS
    from app.plugins.gateway import ADMIN_ONLY_PLUGINS

    assert "worker_bridge" in ADMIN_ONLY_PLUGINS
    assert "worker_bridge" in PUBLIC_WEB_BLOCKED_PLUGINS

    with patch.dict(os.environ, {"AI_DATA_DIR": str(tmp_path)}):
        gateway = PluginGateway()
        gateway.register(WorkflowsPlugin())
        gateway.register(SessionsPlugin(tmp_path / "sessions.db"))
        app = create_app(gateway)

        async def check_local_guards() -> None:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                rebind_get = await client.get(
                    "/api/chat/sessions",
                    headers={"Host": "evil-rebind.com:8787"},
                )
                assert rebind_get.status_code == 403
                assert "DNS rebinding" in rebind_get.json()["detail"]

                health = await client.get("/api/health")
                assert health.status_code == 200
                assert health.headers.get("X-Content-Type-Options") == "nosniff"
                assert health.headers.get("X-Frame-Options") == "DENY"
                assert health.headers.get("Referrer-Policy") == "no-referrer"

                with patch.dict(
                    os.environ,
                    {"API_BEARER_TOKEN": "dp-docs-secret", "DEEPPANDA_REQUIRE_JWT": "off"},
                ):
                    unauth_docs = await client.get("/docs")
                    assert unauth_docs.status_code == 401
                    auth_docs = await client.get("/docs", headers={"Authorization": "Bearer dp-docs-secret"})
                    assert auth_docs.status_code == 200

        asyncio.run(check_local_guards())

    with patch.dict(os.environ, {"AI_DATA_DIR": str(tmp_path), "DEEPPANDA_PUBLIC_WEB_MODE": "1"}):
        pub_app = create_app(PluginGateway())

        async def check_public_docs_disabled() -> None:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=pub_app), base_url="http://test") as client:
                assert (await client.get("/docs")).status_code == 404
                assert (await client.get("/openapi.json")).status_code == 404

        asyncio.run(check_public_docs_disabled())
