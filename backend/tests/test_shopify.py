from __future__ import annotations

import base64
import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from app.plugins.shopify import (
    ShopifyApprovalRequired,
    ShopifyPlugin,
    ShopifyWebhookError,
)


class ShopifyPluginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.store = root / "shopify.json"
        self.database = root / "shopify-events.db"

    def plugin(self, handler: object | None = None) -> ShopifyPlugin:
        transport = httpx.MockTransport(handler) if handler is not None else None
        return ShopifyPlugin(self.store, self.database, transport)

    def configure(self, plugin: ShopifyPlugin) -> None:
        result = self._run(plugin.invoke(
            "save_connection",
            {
                "approved": True,
                "shop_domain": "demo.myshopify.com",
                "access_token": "shpat_test_token",
                "webhook_secret": "webhook-secret",
                "webhook_base_url": "https://deeppanda.example.com",
            },
        ))
        self.assertTrue(result["configured"])

    def test_connection_status_never_exposes_token_and_onboarding_is_safe(self) -> None:
        plugin = self.plugin()
        result = self._run(plugin.invoke("save_connection", {
            "approved": True,
            "shop_domain": "demo.myshopify.com",
            "access_token": "shpat_secret_value",
        }))
        self.assertTrue(result["configured"])
        self.assertNotIn("access_token", result)
        self.assertNotIn("shpat_secret_value", json.dumps(result))
        onboarding = self._run(plugin.invoke("onboarding", {}))
        self.assertFalse(onboarding["safety"]["automatic_payments"])
        self.assertFalse(onboarding["safety"]["automatic_account_creation"])
        self.assertEqual(onboarding["required_admin_api_scopes"][:2], ["read_products", "write_products"])

    def test_product_write_requires_approval_then_uses_shopify_admin_api(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                200,
                json={"product": {"id": 42, "title": "Seed product"}},
            )

        plugin = self.plugin(handler)
        self.configure(plugin)
        product = {"title": "Seed product", "status": "draft", "variants": [{"sku": "SKU-1", "price": "99.90"}]}
        with self.assertRaises(ShopifyApprovalRequired):
            self._run(plugin.invoke("create_product", {"product": product}))
        created = self._run(plugin.invoke(
            "create_product",
            {"approved": True, "product": product, "idempotency_key": "product:seed:1"},
        ))
        self.assertEqual(created["product_id"], 42)
        self.assertEqual(requests[0].url.host, "demo.myshopify.com")
        self.assertEqual(requests[0].headers["X-Shopify-Access-Token"], "shpat_test_token")
        self.assertEqual(requests[0].headers["X-Shopify-Idempotency-Key"], "product:seed:1")

    def test_invalid_product_image_and_inventory_are_rejected_before_network(self) -> None:
        plugin = self.plugin()
        self.configure(plugin)
        preview = {
            "title": "Unsafe",
            "images": ["http://127.0.0.1/private.png"],
        }
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self._run(plugin.invoke("preview_product", {"product": preview}))
        with self.assertRaisesRegex(ValueError, "available"):
            self._run(plugin.invoke("sync_inventory", {
                "approved": True,
                "inventory_item_id": 1,
                "location_id": 2,
                "available": -1,
            }))

    def test_webhook_hmac_is_verified_idempotently(self) -> None:
        plugin = self.plugin()
        self.configure(plugin)
        body = json.dumps({"id": 123, "financial_status": "paid"}).encode()
        signature = base64.b64encode(
            hmac.new(b"webhook-secret", body, hashlib.sha256).digest()
        ).decode()
        payload = {
            "raw_base64": base64.b64encode(body).decode(),
            "hmac_sha256": signature,
            "topic": "orders/paid",
            "webhook_id": "wh-123",
            "shop_domain": "demo.myshopify.com",
        }
        first = self._run(plugin.invoke("receive_webhook", payload))
        duplicate = self._run(plugin.invoke("receive_webhook", payload))
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(duplicate["status"], "duplicate")
        events = self._run(plugin.invoke("events", {"limit": 10}))
        self.assertEqual(events["count"], 1)
        self.assertEqual(events["events"][0]["topic"], "orders/paid")
        with self.assertRaises(ShopifyWebhookError):
            self._run(plugin.invoke("receive_webhook", {**payload, "hmac_sha256": "bad"}))

    @staticmethod
    def _run(awaitable: object) -> object:
        import asyncio

        return asyncio.run(awaitable)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
