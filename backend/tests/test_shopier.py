from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
