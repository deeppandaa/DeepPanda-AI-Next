from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
from app.plugins.contracts import PluginManifest


class ShopierApprovalRequired(Exception):
    pass


class ShopierConfigurationError(Exception):
    pass


class ShopierApiError(Exception):
    pass


class ShopierWebhookError(Exception):
    pass


class ShopierPlugin:
    manifest = PluginManifest(
        plugin_id="shopier",
        display_name="Shopier",
        description=(
            "Shopier mağaza durumu, bakiye, ürünler, siparişler, ödemeler ve "
            "doğrulanmış webhook olayları için sade araçlar."
        ),
        actions=(
            "onboarding",
            "status",
            "save_connection",
            "remove_connection",
            "balance",
            "products",
            "orders",
            "order",
            "payouts",
            "complete_order",
            "events",
            "receive_webhook",
        ),
    )

    def __init__(
        self,
        store_path: Path | None = None,
        database_path: Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        data_dir = Path(os.getenv("AI_DATA_DIR", "/data"))
        self.store_path = store_path or data_dir / "shopier.json"
        self.database_path = database_path or data_dir / "shopier-events.db"
        self.transport = transport
        self._initialize_database()

    def _initialize_database(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    received_at INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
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
            raise ShopierConfigurationError("Shopier bağlantı dosyası okunamadı.") from exc
        return value if isinstance(value, dict) else {}

    def _write_store(self, value: dict[str, str]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.store_path.parent, prefix=".shopier-")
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
        return {
            "access_token": str(stored.get("access_token") or os.getenv("SHOPIER_ACCESS_TOKEN", "")).strip(),
            "webhook_token": str(stored.get("webhook_token") or os.getenv("SHOPIER_WEBHOOK_TOKEN", "")).strip(),
        }

    def _client(self) -> httpx.AsyncClient:
        connection = self._connection()
        if len(connection["access_token"]) < 8:
            raise ShopierConfigurationError("Shopier Personal Access Token veya uygulama token'ı eksik.")
        return httpx.AsyncClient(
            base_url="https://api.shopier.com/v1",
            headers={
                "Authorization": f"Bearer {connection['access_token']}",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(30.0, connect=10.0),
            transport=self.transport,
        )

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "onboarding":
            return self._onboarding()
        if action == "status":
            connection = self._connection()
            return {
                "configured": bool(connection["access_token"]),
                "webhook_configured": bool(connection["webhook_token"]),
                "base_url": "https://api.shopier.com/v1",
            }
        if action == "save_connection":
            return self._save_connection(payload)
        if action == "remove_connection":
            self._approve(payload, "Shopier bağlantısını kaldırma")
            self.store_path.unlink(missing_ok=True)
            return {"removed": True}
        if action == "balance":
            return {"balance": await self._get("/balance")}
        if action in {"products", "orders", "payouts"}:
            endpoint = f"/{action}"
            params = self._pagination(payload)
            if action == "orders":
                for key in ("fulfillmentStatus", "dateStart", "dateEnd", "customerEmail", "productId"):
                    if payload.get(key):
                        params[key] = str(payload[key])
            if action == "products" and payload.get("stockStatus"):
                params["stockStatus"] = str(payload["stockStatus"])
            result = await self._get(endpoint, params)
            return {action: result, "count": len(result) if isinstance(result, list) else None}
        if action == "order":
            order_id = self._identifier(payload.get("order_id"), "order_id")
            return {"order": await self._get(f"/orders/{order_id}")}
        if action == "complete_order":
            return await self._complete_order(payload)
        if action == "events":
            return self._events(payload)
        if action == "receive_webhook":
            return self._receive_webhook(payload)
        raise ValueError(f"Unsupported shopier action: {action}")

    def _onboarding(self) -> dict[str, Any]:
        return {
            "setup_urls": [
                {"name": "Shopier hesabı", "url": "https://www.shopier.com/"},
                {"name": "Shopier geliştirici portalı", "url": "https://developer.shopier.com/"},
                {"name": "PAT ve uygulama erişimi", "url": "https://developer.shopier.com/docs/pats-and-apps"},
            ],
            "steps": [
                "Shopier hesabına giriş yapın; giriş/CAPTCHA/kimlik doğrulama kullanıcı tarafından tamamlanır.",
                "Shopier geliştirici hesabından Personal Access Token veya uygulama OAuth token oluşturun.",
                "Token'ı Araçlar > Shopier > Bağlantı kur ekranına kaydedin.",
                "Önce bakiye, ürün ve sipariş listesini okuyarak bağlantıyı doğrulayın.",
                "Webhook kullanacaksanız webhook token ve public HTTPS callback adresini Shopier panelinde kaydedin.",
            ],
            "automatic_actions": False,
            "approval_required": ["connection_save", "connection_remove", "order_completion"],
        }

    def _save_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopier bağlantı kaydı")
        token = payload.get("access_token")
        if not isinstance(token, str) or not 8 <= len(token.strip()) <= 512:
            raise ValueError("access_token 8-512 karakter olmalıdır.")
        webhook_token = payload.get("webhook_token", "")
        if not isinstance(webhook_token, str) or len(webhook_token) > 512:
            raise ValueError("webhook_token en fazla 512 karakter olmalıdır.")
        self._write_store({
            "access_token": token.strip(),
            "webhook_token": webhook_token.strip(),
        })
        return {"configured": True, "webhook_configured": bool(webhook_token.strip())}

    async def _complete_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._approve(payload, "Shopier siparişi tamamlama")
        order_id = self._identifier(payload.get("order_id"), "order_id")
        body: dict[str, Any] = {"status": "fulfilled"}
        async with self._client() as client:
            response = await self._request(client.put(f"/orders/{order_id}", json=body))
        return {"status": "updated", "order": response}

    async def _get(self, path: str, params: dict[str, str | int] | None = None) -> Any:
        async with self._client() as client:
            return await self._request(client.get(path, params=params or {}))

    async def _request(self, request: Any) -> Any:
        try:
            response = await request
        except httpx.HTTPError as exc:
            raise ShopierApiError(f"Shopier API bağlantısı başarısız: {exc.__class__.__name__}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise ShopierApiError(f"Shopier geçersiz JSON döndürdü ({response.status_code}).") from exc
        if response.is_error:
            detail = body.get("message") if isinstance(body, dict) else body
            raise ShopierApiError(f"Shopier API hatası ({response.status_code}): {str(detail)[:500]}")
        return body

    def _events(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = payload.get("limit", 50)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 250:
            raise ValueError("limit 1-250 arası tam sayı olmalıdır.")
        with closing(sqlite3.connect(self.database_path)) as connection:
            rows = connection.execute(
                "SELECT id, event_type, received_at, payload_json "
                "FROM webhook_events ORDER BY received_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return {
            "events": [
                {
                    "id": event_id,
                    "event_type": event_type,
                    "received_at": received_at,
                    "payload": json.loads(payload_json),
                }
                for event_id, event_type, received_at, payload_json in rows
            ],
            "count": len(rows),
        }

    def _receive_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        token = self._connection()["webhook_token"]
        if not token:
            raise ShopierWebhookError("Shopier webhook token yapılandırılmadı.")
        raw_base64 = payload.get("raw_base64")
        signature = payload.get("signature")
        event_type = payload.get("event_type")
        event_id = payload.get("event_id")
        if not isinstance(raw_base64, str) or not isinstance(signature, str):
            raise ShopierWebhookError("Webhook gövdesi ve imzası gerekir.")
        try:
            raw = base64.b64decode(raw_base64, validate=True)
        except ValueError as exc:
            raise ShopierWebhookError("Webhook gövdesi geçersiz base64.") from exc
        if len(raw) > 1_000_000:
            raise ShopierWebhookError("Webhook gövdesi 1 MiB sınırını aşıyor.")
        digest = hmac.new(token.encode(), raw, hashlib.sha256).digest()
        expected_signatures = {
            base64.b64encode(digest).decode(),
            digest.hex(),
        }
        if not any(hmac.compare_digest(candidate, signature) for candidate in expected_signatures):
            raise ShopierWebhookError("Shopier webhook imzası doğrulanamadı.")
        if not isinstance(event_type, str) or not event_type.strip() or len(event_type) > 100:
            raise ShopierWebhookError("Shopier webhook event type geçersiz.")
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 200:
            raise ShopierWebhookError("Shopier webhook kimliği geçersiz.")
        try:
            body = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ShopierWebhookError("Shopier webhook geçerli JSON değil.") from exc
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO webhook_events(id, event_type, received_at, payload_json) "
                "VALUES (?, ?, ?, ?)",
                (event_id.strip(), event_type.strip(), int(time.time()), json.dumps(body, ensure_ascii=False)),
            )
            inserted = connection.total_changes
            connection.commit()
        return {
            "status": "accepted" if inserted else "duplicate",
            "event_id": event_id.strip(),
            "event_type": event_type.strip(),
        }

    @staticmethod
    def _approve(payload: dict[str, Any], action: str) -> None:
        if payload.get("approved") is not True:
            raise ShopierApprovalRequired(f"{action} için approved=true gerekir.")

    @staticmethod
    def _identifier(value: Any, field: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValueError(f"{field} 1-200 karakter olmalıdır.")
        return value.strip()

    @staticmethod
    def _pagination(payload: dict[str, Any]) -> dict[str, str | int]:
        limit = payload.get("limit", 50)
        page = payload.get("page", 1)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit 1-100 arası tam sayı olmalıdır.")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise ValueError("page pozitif tam sayı olmalıdır.")
        return {"limit": limit, "page": page}
