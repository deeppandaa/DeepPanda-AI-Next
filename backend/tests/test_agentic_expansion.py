from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.main import create_app
from app.plugins.agentic_core import (
    AgenticCorePlugin,
    AgenticPolicyViolation,
)
from app.plugins.assets import AssetsPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.gemini_cli import GeminiCliApprovalRequired, GeminiCliPlugin
from app.plugins.jobs import JobsPlugin
from app.plugins.licensing import LicensingPlugin
from app.plugins.media import MediaPlugin
from app.plugins.memory import MemoryPlugin
from app.plugins.notifications import NotificationApprovalRequired, NotificationsPlugin
from app.plugins.shopify_cj import (
    ShopifyCjPlugin,
    ShopifyCjWebhookError,
)
from fastapi.testclient import TestClient
from PIL import Image


class AgenticAndGeminiCliExpansionTests(unittest.TestCase):
    def test_gemini_cli_status_and_headless_execution_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / ".tools" / "gemini-cli" / "bundle" / "gemini.js"
            pkg = root / ".tools" / "gemini-cli" / "package.json"
            node_exe = root / ".tools" / "runtime" / "node-v24.22.2-win-x64" / "node.exe"
            bundle.parent.mkdir(parents=True)
            node_exe.parent.mkdir(parents=True)
            bundle.write_text("// bundle", encoding="utf-8")
            pkg.write_text(json.dumps({"version": "0.71.0-test"}), encoding="utf-8")
            node_exe.write_bytes(b"MZ")
            (root / ".ai-next-cloud.env").write_text("GEMINI_API_KEY=test-key-not-exposed\n", encoding="utf-8")
            (root / "backend").mkdir()

            calls: list[tuple[list[str], Path, dict[str, str], int]] = []

            def fake_runner(cmd: list[str], cwd: Path, env: dict[str, str], timeout_sec: int) -> tuple[int, str, str]:
                calls.append((cmd, cwd, env, timeout_sec))
                return 0, json.dumps({"response": "GEMINI_PLAN_OK", "stats": {"tokens": 42}}), ""

            plugin = GeminiCliPlugin(workspace_root=root, runner=fake_runner)
            status = asyncio.run(plugin.invoke("status", {}))
            self.assertTrue(status["installed"])
            self.assertTrue(status["ready"])
            self.assertEqual(status["version"], "0.71.0-test")
            self.assertNotIn("test-key-not-exposed", json.dumps(status))

            with self.assertRaises(GeminiCliApprovalRequired):
                asyncio.run(plugin.invoke("plan_task", {"prompt": "Analyze architecture"}))

            with self.assertRaises(ValueError):
                asyncio.run(plugin.invoke("plan_task", {"approved": True, "prompt": "x", "subdir": "../escape"}))

            res = asyncio.run(
                plugin.invoke(
                    "plan_task",
                    {"approved": True, "prompt": "Analyze backend", "subdir": "backend", "model": "gemini-2.5-pro"},
                )
            )
            self.assertEqual(res["response"], "GEMINI_PLAN_OK")
            self.assertEqual(res["approval_mode"], "plan")
            self.assertEqual(res["cwd"], "backend")
            self.assertIn("--approval-mode", calls[0][0])
            self.assertIn("plan", calls[0][0])

    def test_memory_semantic_search_and_playbooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryPlugin(database_path=Path(tmp) / "memory.db")
            asyncio.run(
                mem.invoke(
                    "remember",
                    {
                        "approved": True,
                        "title": "Shopify kur yuvarlama hatası çözümü",
                        "category": "ecommerce",
                        "content": "Tedarikçi maliyeti ve döviz kuru çarpımında Decimal ROUND_HALF_UP kullanılmalı.",
                    },
                )
            )
            sem = asyncio.run(mem.invoke("semantic_search", {"query": "döviz kur yuvarlama problemi"}))
            self.assertGreaterEqual(len(sem["memories"]), 1)
            self.assertGreater(sem["memories"][0]["similarity_score"], 0.15)

            pb = asyncio.run(
                mem.invoke(
                    "save_playbook",
                    {
                        "approved": True,
                        "title": "Düşük Kâr Marjı Kurtarma Reçetesi",
                        "domain": "ecommerce",
                        "trigger_pattern": "below_min_margin fx_drift stok fiyat uyumsuzluğu",
                        "steps": [
                            "CJ varyant stok ve güncel kur bilgisini salt okunur doğrula",
                            "Önerilen minimum satış fiyatını hesapla ve kullanıcı onayına sun",
                        ],
                    },
                )
            )
            self.assertEqual(pb["status"], "saved")
            pb2 = asyncio.run(
                mem.invoke(
                    "save_playbook",
                    {
                        "approved": True,
                        "title": "Düşük Kâr Marjı Kurtarma Reçetesi",
                        "domain": "ecommerce",
                        "trigger_pattern": "below_min_margin fx_drift stok fiyat uyumsuzluğu",
                        "steps": ["CJ varyant stok ve güncel kur bilgisini doğrula"],
                    },
                )
            )
            self.assertEqual(pb2["status"], "updated")
            self.assertEqual(pb2["success_count"], 2)

            matched = asyncio.run(
                mem.invoke("match_playbook", {"scenario": "Siparişte below_min_margin ve kur uyumsuzluğu oluştu"})
            )
            self.assertGreaterEqual(len(matched["matches"]), 1)
            self.assertEqual(matched["matches"][0]["playbook_id"], pb["playbook_id"])

    def test_agentic_core_policy_critic_event_bus_and_replanning_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            gw = PluginGateway()
            mem = MemoryPlugin(database_path=tmp_path / "memory.db")
            jobs = JobsPlugin(database_path=tmp_path / "jobs.db", gateway=gw)
            notif = NotificationsPlugin(database_path=tmp_path / "notif.db", config_path=tmp_path / "ch.json")
            cj = ShopifyCjPlugin(
                gateway=gw, store_path=tmp_path / "cj.json", database_path=tmp_path / "cj.db"
            )
            core = AgenticCorePlugin(gw, database_path=tmp_path / "core.db")
            for p in (mem, jobs, notif, cj, core):
                gw.register(p)

            # Critic blocks self-approval injection by model
            critic = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "critic_review",
                    {
                        "plugin_id": "shopify_cj",
                        "action": "create_cj_order",
                        "step_payload": {"approved": True, "shopify_order_id": "1001"},
                        "human_confirmed": False,
                    },
                )
            )
            self.assertEqual(critic["verdict"], "blocked")

            # Register a high-risk trigger (create_cj_order) -> must park in approval_queue, NOT auto-execute!
            trig = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "register_trigger",
                    {
                        "approved": True,
                        "name": "Yeni siparişte CJ dry-run kuyruğu",
                        "event_type": "order_received",
                        "target_plugin": "shopify_cj",
                        "target_action": "create_cj_order",
                        "static_payload": {
                            "dry_run": True,
                            "sku": "CJ-SKU-99",
                            "supplier_cost": "5.00",
                            "shipping_cost": "2.00",
                            "sale_price": "29.99",
                        },
                    },
                )
            )
            self.assertTrue(trig["will_require_approval_on_fire"])

            emitted = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "emit_event",
                    {"event_type": "order_received", "data": {"shopify_order_id": "ORD-777"}},
                )
            )
            self.assertEqual(emitted["dispatched"][0]["status"], "queued_for_approval")
            queue_id = emitted["dispatched"][0]["queue_id"]

            # Approve queued high-risk action explicitly
            executed = asyncio.run(
                gw.invoke("agentic_core", "approve_queued_action", {"approved": True, "queue_id": queue_id})
            )
            self.assertEqual(executed["status"], "executed")
            self.assertEqual(executed["result"]["shopify_order_id"], "ORD-777")

            # Goal decomposition + replanning + duplicate error loop guard
            goal = asyncio.run(
                gw.invoke("agentic_core", "decompose_goal", {"goal": "Shopify stok ve kur uyumsuzluğunu çöz"})
            )
            self.assertGreaterEqual(len(goal["steps"]), 3)
            replanned = asyncio.run(
                gw.invoke(
                    "agentic_core",
                    "replan_goal",
                    {
                        "goal_id": goal["goal_id"],
                        "failed_step_id": "step-1",
                        "failure_evidence": "CJ API timeout on variant VID-10",
                    },
                )
            )
            self.assertEqual(replanned["replan_count"], 1)
            with self.assertRaises(AgenticPolicyViolation):
                asyncio.run(
                    gw.invoke(
                        "agentic_core",
                        "replan_goal",
                        {
                            "goal_id": goal["goal_id"],
                            "failed_step_id": "step-1",
                            "failure_evidence": "CJ API timeout on variant VID-10",
                        },
                    )
                )

    def test_shopify_cj_pricing_guard_idempotency_webhook_and_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            gw = PluginGateway()
            jobs = JobsPlugin(database_path=tmp_path / "jobs.db", gateway=gw)
            notif = NotificationsPlugin(database_path=tmp_path / "notif.db", config_path=tmp_path / "ch.json")
            cj = ShopifyCjPlugin(
                gateway=gw, store_path=tmp_path / "cj.json", database_path=tmp_path / "cj.db"
            )
            core = AgenticCorePlugin(gw, database_path=tmp_path / "core.db")
            for p in (jobs, notif, cj, core):
                gw.register(p)

            asyncio.run(
                cj.invoke(
                    "save_cj_config",
                    {
                        "approved": True,
                        "cj_access_token": "cj-secret-token",
                        "webhook_secret": "wh-hmac-secret",
                        "min_margin_pct": "25",
                        "max_fx_drift_pct": "5",
                        "gateway_fee_pct": "3.5",
                        "baseline_fx_rate": "34.00",
                    },
                )
            )

            # Loss / low margin order MUST be blocked deterministically and emit critical/warning alert
            blocked = asyncio.run(
                cj.invoke(
                    "create_cj_order",
                    {
                        "approved": True,
                        "dry_run": True,
                        "shopify_order_id": "ORD-LOSS-1",
                        "sku": "SKU-LOSS",
                        "supplier_cost": "20.00",
                        "shipping_cost": "6.00",
                        "sale_price": "22.00",
                        "fx_rate": "1.00",
                    },
                )
            )
            self.assertEqual(blocked["status"], "blocked_by_pricing_guard")
            alerts = asyncio.run(notif.invoke("list_alerts", {"unread_only": True}))["alerts"]
            self.assertGreaterEqual(len(alerts), 1)

            # Profitable order within 5% FX drift succeeds once, and second call is idempotent
            ok1 = asyncio.run(
                cj.invoke(
                    "create_cj_order",
                    {
                        "approved": True,
                        "dry_run": True,
                        "shopify_order_id": "ORD-OK-1",
                        "sku": "SKU-OK",
                        "supplier_cost": "5.00",
                        "shipping_cost": "2.00",
                        "sale_price": "450.00",
                        "fx_rate": "34.20",
                    },
                )
            )
            self.assertEqual(ok1["status"], "dry_run")
            ok2 = asyncio.run(
                cj.invoke(
                    "create_cj_order",
                    {
                        "approved": True,
                        "dry_run": True,
                        "shopify_order_id": "ORD-OK-1",
                        "sku": "SKU-OK",
                        "supplier_cost": "5.00",
                        "shipping_cost": "2.00",
                        "sale_price": "450.00",
                        "fx_rate": "34.20",
                    },
                )
            )
            self.assertEqual(ok2["status"], "already_dispatched")
            self.assertTrue(ok2["idempotent"])

            # Webhook HMAC verification + replay deduplication
            body = json.dumps({"shopify_order_id": "ORD-WH-1"})
            good_sig = hmac.new(b"wh-hmac-secret", body.encode("utf-8"), hashlib.sha256).hexdigest()
            with self.assertRaises(ShopifyCjWebhookError):
                asyncio.run(
                    cj.invoke(
                        "verify_webhook",
                        {"raw_body": body, "signature_sha256": "deadbeef", "webhook_id": "wh-1"},
                    )
                )
            wh1 = asyncio.run(
                cj.invoke(
                    "verify_webhook",
                    {"raw_body": body, "signature_sha256": good_sig, "webhook_id": "wh-1"},
                )
            )
            self.assertTrue(wh1["verified"])
            self.assertFalse(wh1["duplicate"])
            wh2 = asyncio.run(
                cj.invoke(
                    "verify_webhook",
                    {"raw_body": body, "signature_sha256": good_sig, "webhook_id": "wh-1"},
                )
            )
            self.assertTrue(wh2["duplicate"])

            # SSRF guard on notification webhook channel
            with self.assertRaises(ValueError):
                asyncio.run(
                    notif.invoke(
                        "configure_channel",
                        {"approved": True, "name": "ssrf", "webhook_url": "https://169.254.169.254/latest"},
                    )
                )
            with self.assertRaises(NotificationApprovalRequired):
                asyncio.run(
                    notif.invoke(
                        "send_alert",
                        {"title": "T", "message": "M", "dispatch_external": True},
                    )
                )

    def test_product_image_pipeline_license_quota_and_public_web_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            gw = PluginGateway()
            assets = AssetsPlugin(data_dir=tmp_path)
            jobs = JobsPlugin(database_path=tmp_path / "jobs.db", gateway=gw)
            media = MediaPlugin(gw)
            gw.register(assets)
            gw.register(jobs)
            gw.register(media)

            # Create a tiny test PNG in memory
            img = Image.new("RGBA", (300, 180), (20, 120, 220, 255))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")

            processed = asyncio.run(
                media.invoke(
                    "process_product_image",
                    {
                        "approved": True,
                        "filename": "watch.png",
                        "content_base64": b64,
                        "preset": "square_1080",
                        "fit_mode": "pad",
                        "output_format": "webp",
                    },
                )
            )
            self.assertEqual(processed["width"], 1080)
            self.assertEqual(processed["height"], 1080)
            self.assertEqual(processed["output_format"], "webp")

            # License quota & device limit check
            lic = LicensingPlugin(state_dir=tmp_path / "lic", machine_id="A" * 64)
            q0 = asyncio.run(lic.invoke("quota_status", {}))
            self.assertEqual(q0["plan"], "trial")
            self.assertEqual(q0["monthly_limit"], 250)
            c1 = asyncio.run(lic.invoke("consume_quota", {"units": 10}))
            self.assertTrue(c1["allowed"])
            self.assertEqual(c1["used_requests"], 10)
            # Second device on trial (max_devices=1) is rejected
            c_dev = asyncio.run(lic.invoke("consume_quota", {"units": 1, "device_id": "SECOND-DEVICE"}))
            self.assertFalse(c_dev["allowed"])
            self.assertEqual(c_dev["reason"], "device_limit_exceeded")

            # Public web multi-tenant mode blocks local host plugins over HTTP
            with patch.dict(os.environ, {"AI_DATA_DIR": str(tmp_path), "DEEPPANDA_PUBLIC_WEB_MODE": "1"}):
                client = TestClient(create_app())
                blocked_resp = client.post("/api/plugins/windows_host/actions/status", json={"payload": {}})
                self.assertEqual(blocked_resp.status_code, 403)
                allowed_resp = client.post("/api/plugins/licensing/actions/quota_status", json={"payload": {}})
                self.assertEqual(allowed_resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
