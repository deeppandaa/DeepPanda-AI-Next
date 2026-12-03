from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import httpx
from app.plugins.shopier import (
    ShopierApprovalRequired,
    ShopierPlugin,
    ShopierWebhookError,
)


class ShopierPluginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.store = root / "shopier.json"
        self.database = root / "shopier-events.db"
        # CI'da gerçek yönetici anahtarı yok; lisans üretimi geçici Ed25519 anahtarıyla çalışır.
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key_b64 = base64.b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode("ascii")
        self._key_patch = unittest.mock.patch.dict("os.environ", {"LICENSE_PRIVATE_KEY_B64": key_b64})
        self._key_patch.start()
        self.addCleanup(self._key_patch.stop)

    @staticmethod
    def execute(value: object) -> object:
        return asyncio.run(value)  # type: ignore[arg-type]

    def test_simple_status_and_token_save_do_not_expose_secret(self) -> None:
        plugin = ShopierPlugin(self.store, self.database)
        with self.assertRaises(ShopierApprovalRequired):
            self.execute(plugin.invoke("save_connection", {"access_token": "pat_secret"}))
        result = self.execute(plugin.invoke("save_connection", {
            "approved": True,
            "access_token": "pat_secret",
            "webhook_token": "webhook_secret",
        }))
        self.assertTrue(result["configured"])
        self.assertNotIn("pat_secret", json.dumps(result))
        onboarding = self.execute(plugin.invoke("onboarding", {}))
        self.assertEqual(len(onboarding["setup_urls"]), 3)
        self.assertFalse(onboarding["automatic_actions"])

    def test_balance_and_product_requests_use_official_bearer_api(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path == "/v1/balance":
                return httpx.Response(200, json=[{"currency": "TRY", "amount": "120.50"}])
            return httpx.Response(200, json=[{"id": "p1", "title": "Demo"}])

        plugin = ShopierPlugin(
            self.store,
            self.database,
            httpx.MockTransport(handler),
        )
        self.execute(plugin.invoke("save_connection", {
            "approved": True,
            "access_token": "pat_secret",
        }))
        balance = self.execute(plugin.invoke("balance", {}))
        products = self.execute(plugin.invoke("products", {"limit": 25, "page": 2}))
        self.assertEqual(balance["balance"][0]["currency"], "TRY")
        self.assertEqual(products["count"], 1)
        self.assertTrue(all(
            request.url.host == "api.shopier.com"
            and request.headers["Authorization"] == "Bearer pat_secret"
            for request in requests
        ))
        self.assertEqual(requests[1].url.params["page"], "2")

    def test_webhook_signature_is_verified_and_deduplicated(self) -> None:
        plugin = ShopierPlugin(self.store, self.database)
        self.execute(plugin.invoke("save_connection", {
            "approved": True,
            "access_token": "pat_secret",
            "webhook_token": "webhook_secret",
        }))
        raw = json.dumps({"id": "order-1"}).encode()
        signature = base64.b64encode(
            hmac.new(b"webhook_secret", raw, hashlib.sha256).digest()
        ).decode()
        payload = {
            "raw_base64": base64.b64encode(raw).decode(),
            "signature": signature,
            "event_type": "order.created",
            "event_id": "event-1",
        }
        self.assertEqual(self.execute(plugin.invoke("receive_webhook", payload))["status"], "accepted")
        self.assertEqual(self.execute(plugin.invoke("receive_webhook", payload))["status"], "duplicate")
        self.assertEqual(self.execute(plugin.invoke("events", {"limit": 10}))["count"], 1)
        with self.assertRaises(ShopierWebhookError):
            self.execute(plugin.invoke("receive_webhook", {**payload, "signature": "invalid"}))

    def test_issue_license_and_auto_webhook_fulfillment(self) -> None:
        plugin = ShopierPlugin(self.store, self.database)
        self.execute(plugin.invoke("save_connection", {
            "approved": True,
            "access_token": "pat_secret",
            "webhook_token": "webhook_secret",
        }))
        machine_id = "C" * 64
        # 1. Manual issue_license action
        lic_result = self.execute(plugin.invoke("issue_license", {
            "approved": True,
            "order_id": "shopier-order-100",
            "installation_id": machine_id,
            "customer": "Musteri",
            "plan": "annual",
        }))
        self.assertEqual(lic_result["status"], "issued")
        self.assertTrue(lic_result["license_key"].startswith("VANA1."))

        # Re-issuing the same order returns already_issued with identical key
        repeat = self.execute(plugin.invoke("issue_license", {
            "approved": True,
            "order_id": "shopier-order-100",
            "installation_id": machine_id,
        }))
        self.assertEqual(repeat["status"], "already_issued")
        self.assertEqual(repeat["license_key"], lic_result["license_key"])

        # 2. Webhook with auto-fulfillment
        raw = json.dumps({
            "id": "order-200",
            "installation_id": machine_id,
            "buyer_name": "Otomatik Musteri",
            "plan": "quarterly",
        }).encode()
        signature = base64.b64encode(
            hmac.new(b"webhook_secret", raw, hashlib.sha256).digest()
        ).decode()
        webhook_res = self.execute(plugin.invoke("receive_webhook", {
            "raw_base64": base64.b64encode(raw).decode(),
            "signature": signature,
            "event_type": "order.paid",
            "event_id": "event-order-200",
        }))
        self.assertEqual(webhook_res["status"], "accepted")
        self.assertIn("issued_license", webhook_res)
        self.assertEqual(webhook_res["issued_license"]["plan"], "quarterly")


if __name__ == "__main__":
    unittest.main()
