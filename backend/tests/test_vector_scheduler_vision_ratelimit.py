from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import httpx
from app.main import create_app
from app.plugins.agentic_core import AgenticCorePlugin
from app.plugins.assets import AssetsPlugin
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.jobs import JobsPlugin
from app.plugins.media import MediaPlugin
from app.plugins.memory import MemoryPlugin
from app.plugins.notifications import NotificationsPlugin
from app.plugins.sessions import SessionsPlugin
from app.plugins.shopify_cj import ShopifyCjPlugin
from app.plugins.workflows import WorkflowsPlugin
from app.plugins.workspace import WorkspacePlugin
from app.rate_limiter import DistributedRateLimiter, _encode_resp
from PIL import Image


def _sample_png_b64() -> str:
    img = Image.new("RGB", (240, 240), color=(40, 120, 210))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class FakeFailingCloudJudge:
    manifest = PluginManifest("cloud_providers", "Cloud", "Failing primary judge", ("models", "chat"))

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "models":
            return {"provider": payload.get("provider", "gemini"), "models": ["gemini-2.5-flash"]}
        from app.plugins.cloud_providers import CloudProviderError

        raise CloudProviderError("Google Gemini HTTP 404 model not found")


class FakeLocalFallbackOllama:
    manifest = PluginManifest("ollama", "Ollama", "Local answer + fallback judge", ("models", "chat"))

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "models":
            return {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "qwen3.8:latest"}]}
        msgs = payload.get("messages") or []
        prompt = str(payload.get("message") or "") + " " + " ".join(
            str(m.get("content") or "") for m in msgs if isinstance(m, dict)
        )
        if payload.get("model") == "qwen3.8:latest" or '"approved"' in prompt or "alternative" in prompt:
            return {
                "model": "qwen3.8:latest",
                "message": {
                    "content": '{"approved":true,"summary":"local fallback judge verified","risks":[],"alternative":"","confidence":89}'
                },
            }
        return {"model": "qwen2.5-coder:7b", "message": {"content": "Primary answer ok"}}


class VectorSchedulerVisionRateLimitTests(unittest.TestCase):
    def test_qdrant_vector_memory_upsert_search_reindex_and_fallback(self) -> None:
        collections: dict[str, dict[Any, dict[str, Any]]] = {}

        def mock_handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            if url.endswith("/api/embed"):
                txt = str(body.get("input") or "").casefold()
                # Orthogonal 4D toy embedding separating FX/currency from CSS/styling
                vec = [
                    0.95 if any(k in txt for k in ("kur", "döviz", "decimal", "fx", "fiyat")) else 0.05,
                    0.95 if any(k in txt for k in ("css", "tema", "renk")) else 0.05,
                    0.2,
                    0.1,
                ]
                return httpx.Response(200, json={"embeddings": [vec]})
            if "/collections" in url:
                path = request.url.path
                if path == "/collections" and request.method == "GET":
                    return httpx.Response(200, json={"result": {"collections": list(collections)}})
                parts = [p for p in path.split("/") if p]
                col = parts[1] if len(parts) >= 2 else ""
                if len(parts) == 2 and request.method == "GET":
                    if col not in collections:
                        return httpx.Response(404, json={"status": "not_found"})
                    return httpx.Response(200, json={"result": {"points_count": len(collections[col])}})
                if len(parts) == 2 and request.method == "PUT":
                    collections.setdefault(col, {})
                    return httpx.Response(200, json={"status": "ok"})
                if len(parts) == 3 and parts[2] == "points" and request.method == "PUT":
                    store = collections.setdefault(col, {})
                    for pt in body.get("points", []):
                        store[pt["id"]] = pt
                    return httpx.Response(200, json={"status": "ok"})
                if len(parts) == 4 and parts[2] == "points" and parts[3] == "search":
                    qvec = body["vector"]
                    store = collections.get(col, {})
                    hits = []
                    for pid, pt in store.items():
                        v = pt["vector"]
                        score = sum(a * b for a, b in zip(qvec, v, strict=True))
                        hits.append({"id": pid, "score": min(0.99, score), "payload": pt.get("payload", {})})
                    hits.sort(key=lambda x: x["score"], reverse=True)
                    return httpx.Response(200, json={"result": hits[: body.get("limit", 10)]})
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryPlugin(
                Path(tmp) / "memory.db",
                qdrant_url="http://qdrant.local:6333",
                ollama_base_url="http://ollama.local:11434",
                embed_model="nomic-embed-text:latest",
                http_transport=httpx.MockTransport(mock_handler),
            )
            saved = asyncio.run(
                mem.invoke(
                    "remember",
                    {
                        "approved": True,
                        "title": "Decimal Yuvarlama Kuralı",
                        "category": "ecommerce",
                        "content": "Tedarikçi döviz hesaplarında Decimal kullanılır.",
                    },
                )
            )
            self.assertTrue(saved["vector_indexed"])
            pb = asyncio.run(
                mem.invoke(
                    "save_playbook",
                    {
                        "approved": True,
                        "title": "FX Kur Sapması Koruması",
                        "domain": "ecommerce",
                        "trigger_pattern": "fx kur sıçraması",
                        "steps": ["Baz kuru kontrol et", "Satış fiyatını yeniden hesapla"],
                    },
                )
            )
            self.assertTrue(pb["vector_indexed"])

            v_stat = asyncio.run(mem.invoke("vector_status", {}))
            self.assertTrue(v_stat["qdrant_reachable"])
            self.assertTrue(v_stat["embed_ready"])
            self.assertEqual(v_stat["memories_points"], 1)
            self.assertEqual(v_stat["playbooks_points"], 1)

            sem = asyncio.run(mem.invoke("semantic_search", {"query": "fiyat kur hesaplama"}))
            self.assertEqual(sem["engine"], "qdrant_vector")
            self.assertEqual(sem["memories"][0]["title"], "Decimal Yuvarlama Kuralı")

            matched = asyncio.run(mem.invoke("match_playbook", {"scenario": "döviz fiyat artışı"}))
            self.assertEqual(matched["engine"], "qdrant_vector")
            self.assertEqual(matched["matches"][0]["playbook_id"], pb["playbook_id"])

            reindexed = asyncio.run(mem.invoke("vector_reindex", {"approved": True}))
            self.assertEqual(reindexed["indexed_memories"], 1)
            self.assertEqual(reindexed["indexed_playbooks"], 1)

    def test_scheduled_autonomous_engine_and_reject_approval_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            gw = PluginGateway()
            jobs = JobsPlugin(database_path=tmp_p / "jobs.db", gateway=gw)
            ws = WorkspacePlugin()
            cj = ShopifyCjPlugin(gateway=gw, store_path=tmp_p / "cj.json", database_path=tmp_p / "cj.db")
            core = AgenticCorePlugin(gw, database_path=tmp_p / "core.db")
            for p in (jobs, ws, cj, core):
                gw.register(p)

            # 1) Read-only schedule runs automatically
            s_read = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "register_schedule",
                    {
                        "approved": True,
                        "name": "30dk CJ durum kontrolü",
                        "interval_seconds": 1800,
                        "target_plugin": "shopify_cj",
                        "target_action": "status",
                        "run_immediately": True,
                    },
                )
            )
            self.assertFalse(s_read["will_require_approval_on_fire"])

            # 2) Write schedule with smuggled approved=True must trap in approval_queue!
            s_write = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "register_schedule",
                    {
                        "approved": True,
                        "name": "Gece dosya yazımı",
                        "interval_seconds": 3600,
                        "target_plugin": "workspace",
                        "target_action": "write",
                        "static_payload": {"approved": True, "path": "auto.txt", "content": "x"},
                        "run_immediately": True,
                    },
                )
            )
            self.assertTrue(s_write["will_require_approval_on_fire"])

            due = asyncio.run(gw.invoke("agentic_core", "run_due_schedules", {}))
            self.assertEqual(due["due_count"], 2)
            by_target = {r["target"]: r for r in due["results"]}
            self.assertEqual(by_target["shopify_cj.status"]["status"], "executed_auto")
            self.assertEqual(by_target["workspace.write"]["status"], "queued_for_approval")
            qid = by_target["workspace.write"]["queue_id"]

            # Reject queued action cleanly
            rej = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "reject_queued_action",
                    {"approved": True, "queue_id": qid, "reason": "Gereksiz yazma reddedildi"},
                )
            )
            self.assertEqual(rej["status"], "rejected")
            st = asyncio.run(gw.invoke("agentic_core", "status", {}))
            self.assertEqual(st["pending_approvals"], 0)

            # Start and cleanly stop scheduler daemon
            d_on = asyncio.run(
                gw.invoke("agentic_core", "configure_scheduler_daemon", {"approved": True, "enabled": True, "tick_seconds": 60})
            )
            self.assertTrue(d_on["scheduler_daemon_running"])
            asyncio.run(core.stop_daemon())

    def test_vision_listing_draft_pipeline(self) -> None:
        async def vision_mock(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/api/chat"):
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "content": json.dumps({
                                "seo_title": "Minimalist Mat Mavi Masa Lambası — LED Dokunmatik",
                                "bullets": ["Göz yormayan 3 kademeli LED ışık", "USB-C hızlı şarjlı taşınabilir gövde"],
                                "tags": ["masa-lambasi", "led", "dekorasyon"],
                                "visual_notes": "Mat mavi metal gövde algılandı.",
                            })
                        }
                    },
                )
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            gw = PluginGateway()
            assets = AssetsPlugin(data_dir=tmp_p / "assets")
            media = MediaPlugin(gw)
            cj = ShopifyCjPlugin(
                gateway=gw,
                store_path=tmp_p / "cj.json",
                database_path=tmp_p / "cj.db",
                transport=httpx.MockTransport(vision_mock),
            )
            for p in (assets, media, cj):
                gw.register(p)

            res = asyncio.run(
                gw.invoke(
                    "shopify_cj",
                    "prepare_listing_draft",
                    {
                        "approved": True,
                        "sku": "LAMP-BLUE-01",
                        "product_hint": "LED Masa Lambası",
                        "language": "tr",
                        "supplier_cost": "12.00",
                        "shipping_cost": "4.00",
                        "sale_price": "14.00",  # intentionally below cost so recommended_listing_price protects margin!
                        "content_base64": _sample_png_b64(),
                        "save_processed_image": True,
                        "ollama_base_url": "http://ollama.local:11434",
                    },
                )
            )
            self.assertEqual(res["status"], "draft_ready")
            self.assertTrue(res["vision_used"])
            self.assertIn("Masa Lambası", res["seo_title"])
            self.assertIsNotNone(res["processed_image"])
            self.assertEqual(res["processed_image"]["output_format"], "webp")
            # Loss-making 14.00 overridden by safe recommended_min_price in listing payload!
            self.assertGreater(float(res["recommended_listing_price"]), 20.0)
            self.assertEqual(
                res["shopify_product_payload"]["variants"][0]["price"],
                res["recommended_listing_price"],
            )

    def test_chained_judge_fallback_and_rate_limiter_429(self) -> None:
        resp_pkt = _encode_resp(["INCR", "dp:rl:test"])
        self.assertIn(b"INCR", resp_pkt)

        with tempfile.TemporaryDirectory() as tmp:
            gw = PluginGateway()
            gw.register(FakeLocalFallbackOllama())
            gw.register(FakeFailingCloudJudge())
            gw.register(WorkflowsPlugin())
            gw.register(SessionsPlugin(Path(tmp) / "sessions.db"))
            gw.register(NotificationsPlugin(database_path=Path(tmp) / "n.db", config_path=Path(tmp) / "c.json"))
            app = create_app(gw)
            # Replace rate limiter without Redis URL to test deterministic sliding-window 429
            app.state.rate_limiter = DistributedRateLimiter(redis_url="")

            env_patch = {
                "ENABLE_JUDGE_MODE": "true",
                "JUDGE_PROVIDER": "gemini",
                "DEEPPANDA_RATE_LIMIT_RPM": "3",
            }

            async def exercise() -> tuple[httpx.Response, list[int]]:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    chat_res = await client.post("/api/chat", json={"message": "check fallback"})
                    codes = []
                    for _ in range(4):
                        r = await client.post("/api/plugins/notifications/actions/status", json={"payload": {}})
                        codes.append(r.status_code)
                    return chat_res, codes

            with patch.dict(os.environ, env_patch, clear=False):
                chat_resp, burst_codes = asyncio.run(exercise())

            self.assertEqual(chat_resp.status_code, 200)
            jr = chat_resp.json()["judge_review"]
            self.assertEqual(jr["status"], "ok")
            self.assertTrue(jr["fallback_used"])
            self.assertEqual(jr["primary_provider"], "gemini")
            self.assertEqual(jr["fallback_provider"], "qwen")
            # 1 chat + 2 status = 3 allowed, next requests hit 429 Too Many Requests!
            self.assertIn(429, burst_codes)

    def test_qt_command_center_page_headless(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from desktop.config import Settings
        from desktop.context import AppContext
        from desktop.page_command_center import CommandCenterPage

        _app = QApplication.instance() or QApplication([])
        ctx = AppContext(Settings(include_vscode_mcp=False))
        ctx.api = Mock()
        ctx.api.action.side_effect = lambda plugin, action, _payload: {
            ("agentic_core", "status"): {"pending_approvals": 1, "active_schedules": 2},
            ("agentic_core", "list_triggers"): {
                "pending_approvals": [{"queue_id": "apq-1", "target": "workspace.write", "payload": {"path": "a.txt"}}]
            },
            ("agentic_core", "list_schedules"): {
                "schedules": [
                    {
                        "name": "Stok Kontrolü",
                        "target_plugin": "shopify_cj",
                        "target_action": "status",
                        "enabled": True,
                        "interval_seconds": 1800,
                        "last_status": "executed_auto",
                    }
                ]
            },
            ("agentic_core", "event_log"): {"events": []},
            ("notifications", "status"): {"unread_count": 1, "unread_critical": 1},
            ("notifications", "list_alerts"): {
                "alerts": [{"alert_id": "alt-1", "severity": "critical", "title": "Marj İhlali", "message": "Test"}]
            },
            ("memory", "vector_status"): {
                "qdrant_reachable": True,
                "embed_ready": True,
                "memories_points": 12,
                "playbooks_points": 3,
            },
        }[(plugin, action)]

        with patch("desktop.page_command_center.run_background", side_effect=lambda fn, done, _fail: done(fn())):
            page = CommandCenterPage(ctx)
            page.activate()
            self.assertEqual(page.kpi_pending.text(), "1")
            self.assertIn("12 anı", page.kpi_vector.text())
            page.queue_list.setCurrentRow(0)
            self.assertTrue(page.approve_btn.isEnabled())
            self.assertTrue(page.reject_btn.isEnabled())
            page.alerts_list.setCurrentRow(0)
            self.assertTrue(page.ack_btn.isEnabled())
            page.deleteLater()
