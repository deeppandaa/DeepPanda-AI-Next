from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import socket
import sqlite3
import tempfile
import time
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

import httpx
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest


class ShopifyApprovalRequired(Exception):
    pass


class ShopifyConfigurationError(Exception):
    pass


class ShopifyApiError(Exception):
    pass


class ShopifyWebhookError(Exception):
    pass


class ShopifyPlugin:
    manifest = PluginManifest(
        plugin_id="shopify",
        display_name="Shopify Dropshipping",
        description=(
            "Shopify mağaza bağlantısı, dropshipping ürün/stok akışı, sipariş izleme ve "
            "HMAC doğrulamalı webhook olayları."
        ),
        actions=(
            "status",
            "save_connection",
            "remove_connection",
            "onboarding",
            "test_connection",
            "list_products",
            "list_orders",
            "preview_product",
            "create_product",
            "update_product",
            "sync_inventory",
            "register_webhooks",
            "events",
            "receive_webhook",
            "save_supplier",
            "preview_supplier_feed",
            "sync_supplier_feed",
            "supplier_order_preview",
            "dispatch_supplier_orders",
            "automation_report",
        ),
    )

    default_topics: ClassVar[tuple[str, ...]] = (
        "products/create",
        "products/update",
        "inventory_levels/update",
        "orders/paid",
        "orders/fulfilled",
        "orders/cancelled",
    )
    max_products: ClassVar[int] = 250

    def __init__(
        self,
        store_path: Path | None = None,
        database_path: Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        data_dir = resolve_ai_data_dir()
        self.store_path = store_path or data_dir / "shopify.json"
        self.database_path = database_path or data_dir / "shopify-events.db"
        self.transport = transport
        self._initialize_database()

    def _initialize_database(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    shop_domain TEXT NOT NULL,
                    received_at INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS webhook_events_topic_time ON webhook_events(topic, received_at DESC)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS supplier_dispatches (
                    order_id TEXT PRIMARY KEY,
                    supplier_name TEXT NOT NULL,
                    dispatched_at INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    response_json TEXT NOT NULL
                )
                """
            )
            connection.commit()

    def _read_store(self) -> dict[str, str]:
        try:
            value = json.loads(self.store_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise ShopifyConfigurationError("Shopify bağlantı dosyası okunamadı.") from exc
        return value if isinstance(value, dict) else {}

    def _write_store(self, value: dict[str, str]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.store_path.parent, prefix=".shopify-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.store_path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _connection(self) -> dict[str, str]:
        stored = self._read_store()
        values = {
            "shop_domain": stored.get("shop_domain") or os.getenv("SHOPIFY_SHOP_DOMAIN", ""),
            "access_token": stored.get("access_token") or os.getenv("SHOPIFY_ACCESS_TOKEN", ""),
            "webhook_secret": stored.get("webhook_secret") or os.getenv("SHOPIFY_WEBHOOK_SECRET", ""),
            "api_version": stored.get("api_version") or os.getenv("SHOPIFY_API_VERSION", "2026-10"),
            "webhook_base_url": stored.get("webhook_base_url") or os.getenv("SHOPIFY_WEBHOOK_BASE_URL", ""),
        }
        return {key: str(value).strip() for key, value in values.items()}

    def _supplier(self) -> dict[str, str]:
        stored = self._read_store()
        return {
            "name": str(stored.get("supplier_name") or "").strip(),
            "webhook_url": str(stored.get("supplier_webhook_url") or "").strip(),
            "secret": str(stored.get("supplier_webhook_secret") or "").strip(),
        }

    def _configured_connection(self) -> dict[str, str]:
        connection = self._connection()
        shop = self._shop_domain(connection["shop_domain"])
        connection["shop_domain"] = shop
        if len(connection["access_token"]) < 8:
            raise ShopifyConfigurationError("Shopify Admin API access token eksik.")
        version = connection["api_version"]
        if not version or any(character not in "0123456789-" for character in version):
            raise ShopifyConfigurationError("Shopify API sürümü YYYY-MM biçiminde olmalıdır.")
        return connection

    @staticmethod
    def _shop_domain(value: Any) -> str:
        if not isinstance(value, str):
            raise TypeError("shop_domain geçerli bir mağaza adresi olmalıdır.")
        candidate = value.strip().lower()
        if "://" in candidate:
            parsed = urlparse(candidate)
            candidate = (parsed.hostname or "").lower()
        if not candidate.endswith(".myshopify.com") or len(candidate) > 253:
            raise ValueError("shop_domain yalnız mağazanız.myshopify.com biçiminde olmalıdır.")
        label = candidate.removesuffix(".myshopify.com")
        if not label or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789-" for character in label):
            raise ValueError("Shopify mağaza adı geçersiz.")
        return candidate

    @staticmethod
    def _public_https_url(value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} geçerli bir public HTTPS adresi olmalıdır.")
        parsed = urlparse(value.strip())
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError(f"{field} public HTTPS adresi olmalıdır.")
        host = parsed.hostname.strip("[]").lower()
        if host in {"localhost", "localhost.localdomain", "127.0.0.1"} or host.endswith(
            (".localhost", ".local", ".internal")
        ):
            raise ValueError(f"{field} localhost veya özel ağ adresi olamaz.")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and not ip.is_global:
            raise ValueError(f"{field} localhost veya özel ağ adresi olamaz.")
        return value.strip().rstrip("/")

    def _assert_global_dns(self, url: str, field: str) -> None:
        if self.transport is not None:
            return
        parsed = urlparse(url)
        host = (parsed.hostname or "").strip("[]").lower()
        try:
            ip = ipaddress.ip_address(host)
            if not ip.is_global:
                raise ValueError(f"{field} özel veya iç ağ IP adresine çözümlenemez.")
            return
        except ValueError as exc:
            if "çözümlenemez" in str(exc):
                raise
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ShopifyApiError(f"{field} alan adı çözümlenemedi.") from exc
        resolved_ips = []
        for info in infos:
            try:
                resolved_ips.append(ipaddress.ip_address(info[4][0]))
            except (ValueError, IndexError, TypeError):
                continue
        if not resolved_ips or any(not addr.is_global for addr in resolved_ips):
            raise ValueError(f"{field} özel veya iç ağ IP adresine çözümlenemez.")

    @staticmethod
    def _approve(payload: dict[str, Any], action: str) -> None:
        if payload.get("approved") is not True:
            raise ShopifyApprovalRequired(f"{action} için approved=true gerekir.")

    def _client(self, connection: dict[str, str]) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=f"https://{connection['shop_domain']}/admin/api/{connection['api_version']}",
            headers={
                "X-Shopify-Access-Token": connection["access_token"],
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(45.0, connect=10.0),
            transport=self.transport,
        )

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return self._status()
        if action == "save_connection":
            return self._save_connection(payload)
        if action == "remove_connection":
            return self._remove_connection(payload)
        if action == "onboarding":
            return self._onboarding()
        if action == "test_connection":
            return await self._test_connection()
        if action == "list_products":
            return await self._list_products(payload)
        if action == "list_orders":
            return await self._list_orders(payload)
        if action == "preview_product":
            return {"preview": self._product(payload.get("product")), "approved_required": True}
        if action == "create_product":
            return await self._create_product(payload)
        if action == "update_product":
            return await self._update_product(payload)
        if action == "sync_inventory":
            return await self._sync_inventory(payload)
        if action == "register_webhooks":
            return await self._register_webhooks(payload)
        if action == "events":
            return self._events(payload)
        if action == "receive_webhook":
            return self._receive_webhook(payload)
        if action == "save_supplier":
            return self._save_supplier(payload)
        if action == "preview_supplier_feed":
            return await self._preview_supplier_feed(payload)
        if action == "sync_supplier_feed":
            return await self._sync_supplier_feed(payload)
        if action == "supplier_order_preview":
            return await self._supplier_order_preview(payload)
        if action == "dispatch_supplier_orders":
            return await self._dispatch_supplier_orders(payload)
        if action == "automation_report":
            return self._automation_report()
        raise ValueError(f"Unsupported shopify action: {action}")

    def _status(self) -> dict[str, Any]:
        connection = self._connection()
        return {
            "configured": bool(connection["shop_domain"] and connection["access_token"]),
            "webhooks_configured": bool(connection["webhook_secret"] and connection["webhook_base_url"]),
            "shop_domain": connection["shop_domain"] or None,
            "api_version": connection["api_version"],
            "token_source": "configured" if connection["access_token"] else None,
            "public_webhook_url": (
                f"{connection['webhook_base_url']}/api/shopify/webhooks"
                if connection["webhook_base_url"]
                else None
            ),
            "supplier_configured": bool(
                self._supplier()["name"] and self._supplier()["webhook_url"]
            ),
            "supplier_name": self._supplier()["name"] or None,
        }

    def _save_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify bağlantısı kaydı")
        current = self._connection()
        shop = self._shop_domain(payload.get("shop_domain", current["shop_domain"]))
        token = payload.get("access_token")
        if token is None:
            token = current["access_token"] if shop == current["shop_domain"] else ""
        if not isinstance(token, str) or len(token.strip()) < 8 or len(token.strip()) > 512:
            raise ValueError("access_token 8-512 karakter olmalıdır.")
        version = payload.get("api_version") or current["api_version"]
        if not isinstance(version, str) or len(version) > 16 or any(char not in "0123456789-" for char in version):
            raise ValueError("api_version YYYY-MM biçiminde olmalıdır.")
        webhook_secret = payload.get("webhook_secret", current["webhook_secret"])
        if webhook_secret is None:
            webhook_secret = ""
        if not isinstance(webhook_secret, str) or len(webhook_secret) > 512:
            raise ValueError("webhook_secret en fazla 512 karakter olmalıdır.")
        base_url = payload.get("webhook_base_url", current["webhook_base_url"])
        if base_url:
            base_url = self._public_https_url(base_url, "webhook_base_url")
        stored = self._read_store()
        stored.update({
            "shop_domain": shop,
            "access_token": token.strip(),
            "webhook_secret": webhook_secret.strip(),
            "api_version": version.strip(),
            "webhook_base_url": str(base_url).strip(),
        })
        self._write_store(stored)
        return self._status()

    def _save_supplier(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Tedarikçi bağlantısı kaydı")
        name = payload.get("name")
        webhook_url = payload.get("webhook_url")
        secret = payload.get("secret", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            raise ValueError("name 1-120 karakter olmalıdır.")
        if not isinstance(secret, str) or len(secret) > 512:
            raise ValueError("secret en fazla 512 karakter olmalıdır.")
        stored = self._read_store()
        stored.update({
            "supplier_name": name.strip(),
            "supplier_webhook_url": self._public_https_url(webhook_url, "supplier webhook_url"),
            "supplier_webhook_secret": secret.strip(),
        })
        self._write_store(stored)
        return self._status()

    def _remove_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify bağlantısını kaldırma")
        self.store_path.unlink(missing_ok=True)
        return {"removed": True}

    def _onboarding(self) -> dict[str, Any]:
        connection = self._connection()
        shop = connection["shop_domain"]
        admin_url = f"https://admin.shopify.com/store/{shop.split('.')[0]}" if shop else "https://admin.shopify.com"
        return {
            "status": self._status(),
            "setup_urls": [
                {"name": "Shopify mağaza oluştur / giriş yap", "url": "https://www.shopify.com/free-trial"},
                {"name": "Mağaza yönetimi", "url": admin_url},
                {"name": "Uygulamalar ve özel uygulama ayarları", "url": f"{admin_url}/settings/apps/development"},
            ],
            "required_admin_api_scopes": [
                "read_products", "write_products", "read_inventory", "write_inventory",
                "read_locations", "read_orders", "write_orders",
            ],
            "webhooks": list(self.default_topics),
            "steps": [
                "Shopify hesabı veya mağazaya giriş yapın; CAPTCHA, e-posta doğrulama ve ödeme bilgileri kullanıcı tarafından tamamlanmalıdır.",
                "Ayarlar > Uygulamalar > Geliştirme uygulamaları üzerinden özel uygulama oluşturun.",
                "Yalnız gerekli Admin API kapsamlarını seçin ve access token oluşturun.",
                "DeepPanda Shopify formuna mağaza alanını ve access token değerini girin; token sohbet geçmişine yazılmaz.",
                "Webhook'lar için public HTTPS callback alanını girip kayıt işlemini açıkça onaylayın.",
                "Tedarikçi ürün feed'ini doğrulayın; önce önizleme, sonra onaylı ürün ve stok yazımı çalıştırın.",
                "Ödemeler, vergiler, iadeler, kargo ve yasal metinler mağaza sahibinin açık onayıyla tamamlanır.",
            ],
            "safety": {
                "automatic_payments": False,
                "automatic_account_creation": False,
                "requires_user_approval_for": [
                    "product_create", "product_update", "inventory_write",
                    "webhook_registration", "connection_removal",
                ],
            },
        }

    async def _test_connection(self) -> dict[str, Any]:
        connection = self._configured_connection()
        async with self._client(connection) as client:
            response = await self._request(client.get("/shop.json"))
        shop = response.get("shop", {})
        return {
            "status": "ok",
            "shop_id": shop.get("id"),
            "name": shop.get("name"),
            "domain": shop.get("domain"),
            "plan": shop.get("plan_display_name") or shop.get("plan_name"),
            "currency": shop.get("currency"),
            "timezone": shop.get("iana_timezone") or shop.get("timezone"),
        }

    async def _list_products(self, payload: dict[str, Any]) -> dict[str, Any]:
        connection = self._configured_connection()
        limit = self._limit(payload.get("limit"), 50)
        params = {"limit": limit, "fields": "id,title,handle,status,vendor,product_type,variants,updated_at"}
        if payload.get("status") in {"active", "draft", "archived"}:
            params["status"] = str(payload["status"])
        async with self._client(connection) as client:
            response = await self._request(client.get("/products.json", params=params))
        products = response.get("products")
        return {"products": products if isinstance(products, list) else [], "count": len(products or [])}

    async def _preview_supplier_feed(self, payload: dict[str, Any]) -> dict[str, Any]:
        rows = await self._supplier_rows(payload)
        margin = self._decimal(payload.get("margin_percent", 40), "margin_percent")
        if margin < 0 or margin > 1000:
            raise ValueError("margin_percent 0-1000 aralığında olmalıdır.")
        products = []
        errors = []
        for index, row in enumerate(rows):
            try:
                products.append(self._supplier_product(row, margin))
            except (TypeError, ValueError) as exc:
                errors.append({"row": index + 1, "error": str(exc)})
        return {
            "products": products,
            "count": len(products),
            "error_count": len(errors),
            "errors": errors,
            "write_plan": "draft" if payload.get("publish") is not True else "active",
            "approved_required": True,
        }

    async def _sync_supplier_feed(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Tedarikçi feed ürün senkronizasyonu")
        preview = await self._preview_supplier_feed(payload)
        if preview["error_count"]:
            raise ValueError("Feed geçersiz satırlar içeriyor; önce preview errors alanını düzeltin.")
        connection = self._configured_connection()
        publish = payload.get("publish") is True
        batch_id = str(payload.get("idempotency_prefix") or f"feed:{int(time.time())}")[:200]
        async with self._client(connection) as client:
            existing_response = await self._request(
                client.get(
                    "/products.json",
                    params={
                        "limit": 250,
                        "fields": "id,title,status,vendor,product_type,variants,images,updated_at",
                    },
                )
            )
            existing_by_sku: dict[str, dict[str, Any]] = {}
            for product in existing_response.get("products", []):
                if not isinstance(product, dict):
                    continue
                for variant in product.get("variants", []):
                    if isinstance(variant, dict) and isinstance(variant.get("sku"), str):
                        existing_by_sku[variant["sku"]] = product
            results = []
            for index, prepared in enumerate(preview["products"]):
                sku = prepared["source_sku"]
                product = dict(prepared["shopify_product"])
                product["status"] = "active" if publish else "draft"
                current = existing_by_sku.get(sku)
                if current is not None:
                    variant_id = next(
                        (
                            variant.get("id")
                            for variant in current.get("variants", [])
                            if isinstance(variant, dict) and variant.get("sku") == sku
                        ),
                        None,
                    )
                    if variant_id:
                        product["variants"][0]["id"] = variant_id
                    response = await self._request(
                        client.put(
                            f"/products/{current['id']}.json",
                            json={"product": product},
                            headers={"X-Shopify-Idempotency-Key": f"{batch_id}:{index}:{sku}"},
                        )
                    )
                    results.append({
                        "sku": sku,
                        "action": "updated",
                        "product_id": current.get("id"),
                        "status": response.get("product", {}).get("status"),
                    })
                else:
                    response = await self._request(
                        client.post(
                            "/products.json",
                            json={"product": product},
                            headers={"X-Shopify-Idempotency-Key": f"{batch_id}:{index}:{sku}"},
                        )
                    )
                    created = response.get("product", {})
                    results.append({
                        "sku": sku,
                        "action": "created",
                        "product_id": created.get("id"),
                        "status": created.get("status"),
                    })
        return {
            "status": "completed",
            "batch_id": batch_id,
            "processed": len(results),
            "created": sum(item["action"] == "created" for item in results),
            "updated": sum(item["action"] == "updated" for item in results),
            "results": results,
            "published": publish,
        }

    async def _supplier_rows(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        rows = payload.get("rows")
        source_url = payload.get("feed_url")
        if rows is not None:
            if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
                raise ValueError("rows 1-50 öğeli bir liste olmalıdır.")
            return [row for row in rows if isinstance(row, dict)]
        if not source_url:
            raise ValueError("rows veya feed_url gerekir.")
        url = self._public_https_url(source_url, "feed_url")
        self._assert_global_dns(url, "feed_url")
        chunks = bytearray()
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            transport=self.transport,
            follow_redirects=False,
        ) as client:
            try:
                async with client.stream("GET", url) as response:
                    if response.status_code >= 400:
                        raise ShopifyApiError(f"Tedarikçi feed hatası: HTTP {response.status_code}")
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > 5_000_000:
                            raise ValueError("Tedarikçi feed 5 MiB sınırını aşıyor.")
            except httpx.HTTPError as exc:
                raise ShopifyApiError(f"Tedarikçi feed bağlantısı başarısız: {exc.__class__.__name__}") from exc
        content = bytes(chunks).decode("utf-8", errors="replace")
        stripped = content.lstrip()
        if stripped.startswith(("[", "{")):
            value = json.loads(content)
            if isinstance(value, dict):
                value = value.get("products")
            if not isinstance(value, list):
                raise ValueError("JSON feed products listesi döndürmelidir.")
            rows = value
        else:
            import csv
            import io

            rows = list(csv.DictReader(io.StringIO(content)))
        if len(rows) > 50:
            raise ValueError("Tedarikçi feed en fazla 50 ürün içermelidir.")
        return [row for row in rows if isinstance(row, dict)]

    @staticmethod
    def _decimal(value: Any, field: str) -> Decimal:
        try:
            if isinstance(value, bool) or value is None:
                raise InvalidOperation
            result = Decimal(str(value).strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{field} geçerli bir sayı olmalıdır.") from exc
        if not result.is_finite():
            raise ValueError(f"{field} sonlu bir sayı olmalıdır.")
        return result

    @classmethod
    def _supplier_product(cls, row: dict[str, Any], margin: Decimal) -> dict[str, Any]:
        sku = str(row.get("sku") or row.get("source_id") or "").strip()
        title = str(row.get("title") or "").strip()
        vendor = str(row.get("vendor") or row.get("supplier") or "Dropshipping supplier").strip()
        stock_raw = row.get("stock", row.get("inventory", 0))
        if not sku or len(sku) > 200:
            raise ValueError("sku 1-200 karakter olmalıdır.")
        if not title or len(title) > 255:
            raise ValueError("title 1-255 karakter olmalıdır.")
        cost = cls._decimal(row.get("cost", row.get("supplier_price")), "cost")
        if cost <= 0 or cost > 1_000_000:
            raise ValueError("cost 0'dan büyük ve 1.000.000'dan küçük olmalıdır.")
        try:
            stock = int(stock_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("stock tam sayı olmalıdır.") from exc
        if stock < 0 or stock > 1_000_000:
            raise ValueError("stock 0-1.000.000 aralığında olmalıdır.")
        sale_price = (cost * (Decimal(1) + margin / Decimal(100))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        product_type = str(row.get("product_type") or "").strip()
        body = str(row.get("description") or row.get("body_html") or "").strip()
        images = []
        image_url = row.get("image_url")
        if image_url:
            images.append({
                "src": cls._public_https_url(image_url, "supplier image_url"),
                "alt": title[:255],
            })
        product = {
            "title": title,
            "vendor": vendor[:255],
            "product_type": product_type[:255],
            "body_html": body[:100_000],
            "status": "draft",
            "variants": [{
                "sku": sku,
                "price": str(sale_price),
                "inventory_quantity": stock,
                "inventory_management": "shopify",
            }],
        }
        if images:
            product["images"] = images
        return {
            "source_sku": sku,
            "supplier_cost": str(cost),
            "margin_percent": str(margin),
            "sale_price": str(sale_price),
            "stock": stock,
            "shopify_product": cls._product(product),
        }

    async def _list_orders(self, payload: dict[str, Any]) -> dict[str, Any]:
        connection = self._configured_connection()
        limit = self._limit(payload.get("limit"), 50)
        params = {"limit": limit, "status": "any", "fields": "id,name,created_at,financial_status,fulfillment_status,total_price,currency,line_items"}
        if payload.get("financial_status") in {"paid", "pending", "authorized", "partially_paid", "refunded", "voided"}:
            params["financial_status"] = str(payload["financial_status"])
        async with self._client(connection) as client:
            response = await self._request(client.get("/orders.json", params=params))
        orders = response.get("orders")
        return {"orders": orders if isinstance(orders, list) else [], "count": len(orders or [])}

    async def _supplier_order_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        supplier = self._supplier()
        if not supplier["name"]:
            raise ShopifyConfigurationError("Tedarikçi adı yapılandırılmadı.")
        orders_result = await self._list_orders({
            "limit": self._limit(payload.get("limit"), 20),
            "financial_status": "paid",
        })
        prepared = []
        with closing(sqlite3.connect(self.database_path)) as database:
            dispatched = {
                str(row[0])
                for row in database.execute("SELECT order_id FROM supplier_dispatches WHERE status = 'accepted'")
            }
        for order in orders_result.get("orders", []):
            if not isinstance(order, dict):
                continue
            order_id = str(order.get("id") or "")
            if not order_id or order_id in dispatched:
                continue
            line_items = []
            for item in order.get("line_items", []):
                if not isinstance(item, dict):
                    continue
                sku = str(item.get("sku") or "").strip()
                if sku:
                    line_items.append({
                        "sku": sku,
                        "quantity": int(item.get("quantity") or 0),
                        "shopify_line_item_id": item.get("id"),
                    })
            if line_items:
                prepared.append({
                    "shopify_order_id": order_id,
                    "shopify_order_name": order.get("name"),
                    "supplier": supplier["name"],
                    "items": line_items,
                    "customer_contact": {
                        "email_present": bool(order.get("email")),
                        "shipping_address_present": bool(order.get("shipping_address")),
                    },
                    "total_price": order.get("total_price"),
                    "currency": order.get("currency"),
                })
        return {
            "orders": prepared,
            "count": len(prepared),
            "already_dispatched": len(orders_result.get("orders", [])) - len(prepared),
            "approved_required": True,
            "sensitive_data": (
                "Preview intentionally excludes customer email/address. "
                "Dispatch forwards only SKU and quantity by default."
            ),
        }

    async def _dispatch_supplier_orders(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Tedarikçi sipariş gönderimi")
        supplier = self._supplier()
        if not supplier["webhook_url"]:
            raise ShopifyConfigurationError("Tedarikçi webhook_url yapılandırılmadı.")
        if not supplier["secret"]:
            raise ShopifyConfigurationError("Tedarikçi webhook secret yapılandırılmadı.")
        preview = await self._supplier_order_preview(payload)
        dispatched = []
        url = self._public_https_url(supplier["webhook_url"], "supplier webhook_url")
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=10.0),
            transport=self.transport,
            follow_redirects=False,
        ) as client:
            for order in preview["orders"]:
                body = json.dumps(order, ensure_ascii=False, separators=(",", ":")).encode()
                signature = hmac.new(supplier["secret"].encode(), body, hashlib.sha256).hexdigest()
                request_id = f"shopify-order:{order['shopify_order_id']}"
                try:
                    response = await client.post(
                        url,
                        content=body,
                        headers={
                            "Content-Type": "application/json",
                            "X-DeepPanda-Signature": signature,
                            "X-Idempotency-Key": request_id,
                        },
                    )
                except httpx.HTTPError as exc:
                    raise ShopifyApiError(
                        f"Tedarikçi sipariş gönderimi başarısız: {exc.__class__.__name__}"
                    ) from exc
                accepted = response.is_success
                response_body = response.text[:2_000]
                with closing(sqlite3.connect(self.database_path)) as database:
                    if accepted:
                        database.execute(
                            "INSERT OR IGNORE INTO supplier_dispatches("
                            "order_id, supplier_name, dispatched_at, status, response_json"
                            ") VALUES (?, ?, ?, ?, ?)",
                            (
                                order["shopify_order_id"],
                                supplier["name"],
                                int(time.time()),
                                "accepted",
                                json.dumps({"status": response.status_code, "body": response_body}),
                            ),
                        )
                        database.commit()
                dispatched.append({
                    "order_id": order["shopify_order_id"],
                    "accepted": accepted,
                    "status_code": response.status_code,
                    "response": response_body,
                })
                if not accepted:
                    raise ShopifyApiError(
                        f"Tedarikçi siparişi reddetti (HTTP {response.status_code}): {response_body[:500]}"
                    )
        return {"status": "completed", "dispatched": dispatched, "count": len(dispatched)}

    def _automation_report(self) -> dict[str, Any]:
        with closing(sqlite3.connect(self.database_path)) as database:
            webhook_count = database.execute("SELECT COUNT(*) FROM webhook_events").fetchone()[0]
            supplier_count = database.execute(
                "SELECT COUNT(*) FROM supplier_dispatches WHERE status = 'accepted'"
            ).fetchone()[0]
        status = self._status()
        return {
            "shopify": {
                "configured": status["configured"],
                "shop_domain": status["shop_domain"],
                "webhooks_configured": status["webhooks_configured"],
            },
            "supplier": {
                "configured": status["supplier_configured"],
                "name": status["supplier_name"],
            },
            "webhook_events": webhook_count,
            "supplier_dispatches": supplier_count,
            "automatic_account_creation": False,
            "automatic_payments": False,
            "approval_required_writes": True,
        }

    @classmethod
    def _product(cls, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise TypeError("product bir nesne olmalıdır.")
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 255:
            raise ValueError("product.title 1-255 karakter olmalıdır.")
        product: dict[str, Any] = {"title": title.strip()}
        for key, maximum in (("body_html", 100_000), ("vendor", 255), ("product_type", 255), ("handle", 255)):
            value = raw.get(key)
            if value is not None:
                if not isinstance(value, str) or len(value) > maximum:
                    raise ValueError(f"product.{key} en fazla {maximum} karakter olmalıdır.")
                product[key] = value.strip()
        tags = raw.get("tags")
        if tags is not None:
            if isinstance(tags, list):
                if any(not isinstance(tag, str) or len(tag) > 100 for tag in tags):
                    raise ValueError("product.tags liste içindeki her etiket metin ve en fazla 100 karakter olmalıdır.")
                product["tags"] = ", ".join(tags)
            elif isinstance(tags, str) and len(tags) <= 5_000:
                product["tags"] = tags
            else:
                raise ValueError("product.tags metin veya etiket listesi olmalıdır.")
        status = raw.get("status", "draft")
        if status not in {"active", "draft", "archived"}:
            raise ValueError("product.status active, draft veya archived olmalıdır.")
        product["status"] = status
        variants = raw.get("variants")
        if variants is not None:
            if not isinstance(variants, list) or len(variants) > 100:
                raise ValueError("product.variants en fazla 100 öğeli bir liste olmalıdır.")
            product["variants"] = [cls._variant(item) for item in variants]
        images = raw.get("images")
        if images is not None:
            if not isinstance(images, list) or len(images) > 40:
                raise ValueError("product.images en fazla 40 öğeli bir liste olmalıdır.")
            normalized_images = []
            for item in images:
                if isinstance(item, str):
                    source = item
                    alt = ""
                elif isinstance(item, dict):
                    source = item.get("src")
                    alt = item.get("alt", "")
                else:
                    raise TypeError("product.images öğeleri URL veya {src, alt} nesnesi olmalıdır.")
                normalized_images.append({"src": cls._public_https_url(source, "product image"), "alt": str(alt)[:255]})
            product["images"] = normalized_images
        return product

    @staticmethod
    def _variant(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise TypeError("Her varyant nesne olmalıdır.")
        result: dict[str, Any] = {}
        for key in ("title", "sku", "barcode"):
            if key in raw:
                value = raw[key]
                if not isinstance(value, str) or len(value) > 255:
                    raise ValueError(f"variant.{key} en fazla 255 karakter olmalıdır.")
                result[key] = value
        for key in ("price", "compare_at_price"):
            if key in raw:
                value = raw[key]
                if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                    raise ValueError(f"variant.{key} sayı veya metinsel fiyat olmalıdır.")
                result[key] = str(value)
        if "inventory_quantity" in raw:
            quantity = raw["inventory_quantity"]
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0 or quantity > 1_000_000:
                raise ValueError("variant.inventory_quantity 0-1000000 arası tam sayı olmalıdır.")
            result["inventory_quantity"] = quantity
        result.setdefault("inventory_management", "shopify")
        return result

    async def _create_product(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify ürün oluşturma")
        product = self._product(payload.get("product"))
        connection = self._configured_connection()
        async with self._client(connection) as client:
            response = await self._request(
                client.post("/products.json", json={"product": product}, headers=self._idempotency_header(payload))
            )
        created = response.get("product")
        return {"status": "created", "product": created, "product_id": created.get("id") if isinstance(created, dict) else None}

    async def _update_product(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify ürün güncelleme")
        product_id = self._positive_id(payload.get("product_id"), "product_id")
        product = self._product(payload.get("product"))
        connection = self._configured_connection()
        async with self._client(connection) as client:
            response = await self._request(
                client.put(
                    f"/products/{product_id}.json",
                    json={"product": product},
                    headers=self._idempotency_header(payload),
                )
            )
        updated = response.get("product")
        return {"status": "updated", "product": updated, "product_id": product_id}

    async def _sync_inventory(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify stok güncelleme")
        inventory_item_id = self._positive_id(payload.get("inventory_item_id"), "inventory_item_id")
        location_id = self._positive_id(payload.get("location_id"), "location_id")
        available = payload.get("available")
        if isinstance(available, bool) or not isinstance(available, int) or not 0 <= available <= 1_000_000:
            raise ValueError("available 0-1000000 arası tam sayı olmalıdır.")
        connection = self._configured_connection()
        async with self._client(connection) as client:
            response = await self._request(
                client.post(
                    "/inventory_levels/set.json",
                    json={
                        "location_id": location_id,
                        "inventory_item_id": inventory_item_id,
                        "available": available,
                    },
                    headers=self._idempotency_header(payload),
                )
            )
        return {"status": "synced", "inventory_level": response.get("inventory_level")}

    async def _register_webhooks(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopify webhook kaydı")
        connection = self._configured_connection()
        if not connection["webhook_base_url"]:
            raise ShopifyConfigurationError("Webhook kaydı için webhook_base_url gerekir.")
        callback = f"{connection['webhook_base_url']}/api/shopify/webhooks"
        requested_topics = payload.get("topics") or list(self.default_topics)
        if (
            not isinstance(requested_topics, list)
            or not 1 <= len(requested_topics) <= 50
            or any(topic not in self.default_topics for topic in requested_topics)
        ):
            raise ValueError("topics yalnız desteklenen webhook konuları içermelidir.")
        registered = []
        async with self._client(connection) as client:
            existing = await self._request(client.get("/webhooks.json", params={"limit": 250}))
            existing_addresses = {
                (item.get("topic"), item.get("address"))
                for item in existing.get("webhooks", [])
                if isinstance(item, dict)
            }
            for topic in requested_topics:
                if (topic, callback) in existing_addresses:
                    registered.append({"topic": topic, "address": callback, "status": "already_registered"})
                    continue
                response = await self._request(
                    client.post(
                        "/webhooks.json",
                        json={"webhook": {"topic": topic, "address": callback, "format": "json"}},
                        headers=self._idempotency_header({**payload, "idempotency_key": f"webhook:{topic}"}),
                    )
                )
                registered.append({**response.get("webhook", {}), "status": "registered"})
        return {"callback": callback, "webhooks": registered}

    def _events(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = self._limit(payload.get("limit"), 50)
        topic = payload.get("topic")
        query = "SELECT id, topic, shop_domain, received_at, payload_json FROM webhook_events"
        params: list[Any] = []
        if topic:
            if not isinstance(topic, str) or len(topic) > 80:
                raise ValueError("topic en fazla 80 karakter olmalıdır.")
            query += " WHERE topic = ?"
            params.append(topic)
        query += " ORDER BY received_at DESC LIMIT ?"
        params.append(limit)
        with closing(sqlite3.connect(self.database_path)) as connection:
            rows = connection.execute(query, params).fetchall()
        events = []
        for event_id, event_topic, shop_domain, received_at, payload_json in rows:
            payload_value = json.loads(payload_json)
            events.append({
                "id": event_id,
                "topic": event_topic,
                "shop_domain": shop_domain,
                "received_at": received_at,
                "payload": payload_value,
            })
        return {"events": events, "count": len(events)}

    def _receive_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        connection = self._connection()
        secret = connection["webhook_secret"]
        if not secret:
            raise ShopifyWebhookError("Shopify webhook secret yapılandırılmadı.")
        raw_base64 = payload.get("raw_base64")
        signature = payload.get("hmac_sha256")
        if not isinstance(raw_base64, str) or not isinstance(signature, str):
            raise ShopifyWebhookError("Webhook gövdesi ve HMAC gereklidir.")
        if len(raw_base64) > 1_400_000:
            raise ShopifyWebhookError("Webhook gövdesi 1 MiB sınırını aşıyor.")
        try:
            raw = base64.b64decode(raw_base64, validate=True)
        except ValueError as exc:
            raise ShopifyWebhookError("Webhook gövdesi geçersiz base64.") from exc
        if len(raw) > 1_000_000:
            raise ShopifyWebhookError("Webhook gövdesi 1 MiB sınırını aşıyor.")
        expected = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
        if not hmac.compare_digest(expected, signature):
            raise ShopifyWebhookError("Shopify webhook HMAC doğrulanamadı.")
        shop_domain = self._shop_domain(payload.get("shop_domain"))
        if connection["shop_domain"] and shop_domain != connection["shop_domain"]:
            raise ShopifyWebhookError("Webhook mağaza alanı yapılandırılmış mağazayla eşleşmiyor.")
        topic = payload.get("topic")
        event_id = payload.get("webhook_id")
        if not isinstance(topic, str) or topic not in self.default_topics:
            raise ShopifyWebhookError("Desteklenmeyen webhook konusu.")
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 200:
            raise ShopifyWebhookError("Webhook kimliği geçersiz.")
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ShopifyWebhookError("Shopify webhook geçerli JSON değil.") from exc
        received_at = int(time.time())
        with closing(sqlite3.connect(self.database_path)) as database:
            database.execute(
                "INSERT OR IGNORE INTO webhook_events(id, topic, shop_domain, received_at, payload_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (event_id.strip(), topic, shop_domain, received_at, json.dumps(value, ensure_ascii=False)),
            )
            inserted = database.total_changes
            database.commit()
        return {
            "status": "accepted" if inserted else "duplicate",
            "webhook_id": event_id.strip(),
            "topic": topic,
            "shop_domain": shop_domain,
        }

    async def _request(self, request: Any) -> dict[str, Any]:
        try:
            response = await request
        except httpx.HTTPError as exc:
            raise ShopifyApiError(f"Shopify API bağlantısı başarısız: {exc.__class__.__name__}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise ShopifyApiError(f"Shopify geçersiz JSON döndürdü ({response.status_code}).") from exc
        if response.is_error or not isinstance(body, dict):
            errors = body.get("errors") if isinstance(body, dict) else None
            raise ShopifyApiError(
                f"Shopify API hatası ({response.status_code}): {str(errors or response.reason_phrase)[:500]}"
            )
        return body

    @staticmethod
    def _positive_id(value: Any, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{field} pozitif tam sayı olmalıdır.")
        return value

    @staticmethod
    def _limit(value: Any, default: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 250:
            raise ValueError("limit 1-250 arası tam sayı olmalıdır.")
        return value

    @staticmethod
    def _idempotency_header(payload: dict[str, Any]) -> dict[str, str]:
        value = payload.get("idempotency_key")
        if value is None:
            return {}
        if not isinstance(value, str) or not 1 <= len(value) <= 255:
            raise ValueError("idempotency_key 1-255 karakter olmalıdır.")
        return {"X-Shopify-Idempotency-Key": value}
