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

    def test_supplier_feed_preview_computes_margin_and_safe_draft(self) -> None:
        plugin = self.plugin()
        preview = self._run(plugin.invoke("preview_supplier_feed", {
            "rows": [{
                "sku": "SUP-42",
                "title": "Supplier product",
                "cost": "100.00",
                "stock": 12,
                "image_url": "https://cdn.example.com/product.jpg",
            }],
            "margin_percent": 35,
        }))
        product = preview["products"][0]
        self.assertEqual(product["sale_price"], "135.00")
        self.assertEqual(product["stock"], 12)
        self.assertEqual(product["shopify_product"]["status"], "draft")
        self.assertTrue(preview["approved_required"])

    def test_supplier_dispatch_is_signed_and_deduplicated(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path.endswith("/orders.json"):
                return httpx.Response(200, json={"orders": [{
                    "id": 9001,
                    "name": "#9001",
                    "total_price": "250.00",
                    "currency": "USD",
                    "line_items": [{"id": 1, "sku": "SUP-42", "quantity": 2}],
                }]})
            return httpx.Response(202, json={"accepted": True})

        plugin = self.plugin(handler)
        self.configure(plugin)
        self._run(plugin.invoke("save_supplier", {
            "approved": True,
            "name": "Supplier One",
            "webhook_url": "https://supplier.example.com/orders",
            "secret": "supplier-secret",
        }))
        result = self._run(plugin.invoke("dispatch_supplier_orders", {
            "approved": True,
            "limit": 20,
        }))
        self.assertEqual(result["count"], 1)
        order_request = requests[1]
        self.assertEqual(order_request.headers["X-Idempotency-Key"], "shopify-order:9001")
        body = json.loads(order_request.content)
        self.assertEqual(body["items"][0]["sku"], "SUP-42")
        self.assertNotIn("shipping_address", body)
        self.assertNotIn("email", body)
        again = self._run(plugin.invoke("supplier_order_preview", {"limit": 20}))
        self.assertEqual(again["count"], 0)

    @staticmethod
    def _run(awaitable: object) -> object:
        import asyncio

        return asyncio.run(awaitable)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
