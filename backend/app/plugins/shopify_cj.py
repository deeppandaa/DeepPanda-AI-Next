from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import re
import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

import httpx
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.worker_lifecycle import (
    drain_registered_workers,
    persist_cancellation,
    run_thread,
    start_worker,
)

logger = logging.getLogger(__name__)


class ShopifyCjApprovalRequired(Exception):
    pass


class ShopifyCjConfigError(Exception):
    pass


class ShopifyCjWebhookError(Exception):
    pass


class ShopifyCjApiError(Exception):
    pass


def _dec(value: Any, name: str, *, allow_zero: bool = True, maximum: Decimal = Decimal(10000000)) -> Decimal:
    if isinstance(value, bool) or value is None or value == "":
        raise ValueError(f"{name} geçerli bir sayı olmalıdır.")
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} geçerli bir ondalık sayı olmalıdır.") from exc
    if not d.is_finite():
        raise ValueError(f"{name} sonlu bir sayı olmalıdır.")
    if (allow_zero and d < Decimal(0)) or (not allow_zero and d <= Decimal(0)):
        raise ValueError(f"{name} {'negatif olamaz' if allow_zero else 'sıfırdan büyük olmalıdır'}.")
    if d > maximum:
        raise ValueError(f"{name} {maximum} sınırını aşıyor.")
    return d


class ShopifyCjPlugin:
    """Shopify + CJDropshipping bridge, deterministic FX/margin guard, webhook verifier, and background worker."""

    manifest = PluginManifest(
        plugin_id="shopify_cj",
        display_name="Shopify + CJDropshipping & Fiyat Koruma",
        description=(
            "CJDropshipping stok sorgulama, deterministik kur/maliyet/minimum kâr marjı koruması, "
            "tekil (idempotent) CJ sipariş gönderimi, HMAC webhook doğrulaması ve 7/24 jobs worker entegrasyonu."
        ),
        actions=(
            "status",
            "save_cj_config",
            "evaluate_pricing",
            "prepare_listing_draft",
            "check_stock",
            "sync_orders",
            "create_cj_order",
            "verify_webhook",
            "start_sync_job",
            "resume_job",
        ),
    )

    default_base_url: ClassVar[str] = "https://developers.cjdropshipping.com/api2.0/v1"

    def __init__(
        self,
        gateway: PluginGateway | None = None,
        store_path: str | Path | None = None,
        database_path: str | Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.gateway = gateway
        data_root = resolve_ai_data_dir()
        self.store_path = Path(store_path or (data_root / "shopify_cj.json")).expanduser().resolve()
        self.database_path = Path(database_path or (data_root / "shopify_cj.db")).expanduser().resolve()
        self.transport = transport
        self._workers: set[asyncio.Task[None]] = set()
        self.worker_id = f"shopify-cj-{uuid.uuid4().hex[:10]}"

    async def drain_workers(self) -> None:
        await drain_registered_workers(self._workers)

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cj_dispatches (
                shopify_order_id TEXT PRIMARY KEY,
                cj_order_id TEXT NOT NULL,
                sku TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                net_margin_pct TEXT NOT NULL,
                status TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cj_webhooks (
                webhook_id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                received_at TEXT NOT NULL
            )
            """
        )
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _read_config(self) -> dict[str, Any]:
        if not self.store_path.is_file():
            return {}
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError) as exc:
            raise ShopifyCjConfigError("Shopify-CJ yapılandırma dosyası okunamadı.") from exc

    def _write_config(self, data: dict[str, Any]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.store_path.parent, prefix=".shopify-cj-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.store_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        async_handlers = {
            "evaluate_pricing": self._evaluate_pricing,
            "prepare_listing_draft": self._prepare_listing_draft,
            "check_stock": self._check_stock,
            "sync_orders": self._sync_orders,
            "create_cj_order": self._create_cj_order,
            "verify_webhook": self._verify_webhook,
            "start_sync_job": self._start_sync_job,
            "resume_job": self._resume_job,
        }
        if action in async_handlers:
            return await async_handlers[action](payload)
        if action == "status":
            return await run_thread(self._status, logger)
        if action == "save_cj_config":
            return await run_thread(partial(self._save_cj_config, payload), logger)
        raise ValueError(f"Unsupported shopify_cj action: {action}")

    def _status(self) -> dict[str, Any]:
        cfg = self._read_config()
        with self._connection() as conn:
            dispatch_count = conn.execute("SELECT COUNT(*) FROM cj_dispatches").fetchone()[0]
            webhook_count = conn.execute("SELECT COUNT(*) FROM cj_webhooks").fetchone()[0]
        return {
            "cj_configured": bool(cfg.get("cj_access_token")),
            "webhook_secret_configured": bool(cfg.get("webhook_secret")),
            "base_url": cfg.get("base_url") or self.default_base_url,
            "min_margin_pct": cfg.get("min_margin_pct", "20.00"),
            "max_fx_drift_pct": cfg.get("max_fx_drift_pct", "5.00"),
            "gateway_fee_pct": cfg.get("gateway_fee_pct", "3.50"),
            "baseline_fx_rate": cfg.get("baseline_fx_rate", "1.00"),
            "dispatched_orders": dispatch_count,
            "verified_webhooks": webhook_count,
        }

    def _save_cj_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("CJ bağlantısı ve kâr kurallarını kaydetmek için approved=true gereklidir.")
        current = self._read_config()
        prev_base_url = str(current.get("base_url") or self.default_base_url).strip().rstrip("/")
        base_url = str(payload.get("base_url") or prev_base_url).strip().rstrip("/")
        parsed = urlparse(base_url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            raise ValueError("base_url geçerli bir HTTPS adresi olmalıdır.")
        if host != "developers.cjdropshipping.com" and not host.endswith(".cjdropshipping.com"):
            raise ValueError("base_url yalnızca resmi CJDropshipping API alan adlarına işaret edebilir.")
        current["base_url"] = base_url

        token = payload.get("cj_access_token")
        if token is not None and str(token).strip():
            current["cj_access_token"] = str(token).strip()[:512]
        elif base_url != prev_base_url:
            current["cj_access_token"] = ""
        secret = payload.get("webhook_secret")
        if secret is not None and str(secret).strip():
            current["webhook_secret"] = str(secret).strip()[:512]

        min_margin = _dec(payload.get("min_margin_pct", current.get("min_margin_pct", "20")), "min_margin_pct", maximum=Decimal(95))
        max_drift = _dec(payload.get("max_fx_drift_pct", current.get("max_fx_drift_pct", "5")), "max_fx_drift_pct", maximum=Decimal(100))
        fee_pct = _dec(payload.get("gateway_fee_pct", current.get("gateway_fee_pct", "3.5")), "gateway_fee_pct", maximum=Decimal(50))
        base_fx = _dec(payload.get("baseline_fx_rate", current.get("baseline_fx_rate", "1.0")), "baseline_fx_rate", allow_zero=False)

        current["min_margin_pct"] = str(min_margin.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        current["max_fx_drift_pct"] = str(max_drift.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        current["gateway_fee_pct"] = str(fee_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        current["baseline_fx_rate"] = str(base_fx.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        self._write_config(current)
        return self._status()

    def _evaluate_pricing_sync(self, payload: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = cfg if cfg is not None else self._read_config()
        supplier_cost = _dec(payload.get("supplier_cost"), "supplier_cost")
        shipping_cost = _dec(payload.get("shipping_cost", "0"), "shipping_cost")
        sale_price = _dec(payload.get("sale_price"), "sale_price", allow_zero=False)
        fx_rate = _dec(payload.get("fx_rate", cfg.get("baseline_fx_rate", "1.0")), "fx_rate", allow_zero=False)
        baseline_fx = _dec(payload.get("baseline_fx_rate", cfg.get("baseline_fx_rate", str(fx_rate))), "baseline_fx_rate", allow_zero=False)
        min_margin_pct = _dec(payload.get("min_margin_pct", cfg.get("min_margin_pct", "20")), "min_margin_pct", maximum=Decimal(95))
        max_fx_drift_pct = _dec(payload.get("max_fx_drift_pct", cfg.get("max_fx_drift_pct", "5")), "max_fx_drift_pct", maximum=Decimal(100))
        gateway_fee_pct = _dec(payload.get("gateway_fee_pct", cfg.get("gateway_fee_pct", "3.5")), "gateway_fee_pct", maximum=Decimal(50))
        tax_pct = _dec(payload.get("extra_tax_pct", "0"), "extra_tax_pct", maximum=Decimal(100))

        q2 = Decimal("0.01")
        landed_cost = ((supplier_cost + shipping_cost) * fx_rate * (Decimal(1) + tax_pct / Decimal(100))).quantize(
            q2, rounding=ROUND_HALF_UP
        )
        gateway_fee = (sale_price * gateway_fee_pct / Decimal(100)).quantize(q2, rounding=ROUND_HALF_UP)
        total_cost = (landed_cost + gateway_fee).quantize(q2, rounding=ROUND_HALF_UP)
        net_profit = (sale_price - total_cost).quantize(q2, rounding=ROUND_HALF_UP)
        net_margin_pct = ((net_profit / sale_price) * Decimal(100)).quantize(q2, rounding=ROUND_HALF_UP)
        fx_drift_pct = (abs(fx_rate - baseline_fx) / baseline_fx * Decimal(100)).quantize(q2, rounding=ROUND_HALF_UP)

        # Solve: P * (1 - fee/100 - min_margin/100) >= landed_cost
        keep_ratio = Decimal(1) - (gateway_fee_pct + min_margin_pct) / Decimal(100)
        if keep_ratio <= Decimal("0.01"):
            keep_ratio = Decimal("0.05")
        recommended_min_price = (landed_cost / keep_ratio).quantize(q2, rounding=ROUND_HALF_UP)

        violations: list[str] = []
        if net_profit <= Decimal(0):
            violations.append("loss_sale_detected")
        if net_margin_pct < min_margin_pct:
            violations.append("below_min_margin")
        if fx_drift_pct > max_fx_drift_pct:
            violations.append("fx_drift_exceeded")

        return {
            "safe_to_sell": len(violations) == 0,
            "violations": violations,
            "landed_cost": str(landed_cost),
            "gateway_fee": str(gateway_fee),
            "total_cost": str(total_cost),
            "sale_price": str(sale_price.quantize(q2, rounding=ROUND_HALF_UP)),
            "net_profit": str(net_profit),
            "net_margin_pct": str(net_margin_pct),
            "min_margin_pct": str(min_margin_pct),
            "fx_drift_pct": str(fx_drift_pct),
            "recommended_min_price": str(recommended_min_price),
        }

    async def _evaluate_pricing(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = await run_thread(self._read_config, logger)
        result = self._evaluate_pricing_sync(payload, cfg=cfg)
        violations = result["violations"]
        net_margin_pct = result["net_margin_pct"]
        min_margin_pct = result["min_margin_pct"]
        recommended_min_price = result["recommended_min_price"]

        if violations and payload.get("emit_alert") is True and self.gateway is not None:
            sku = str(payload.get("sku") or "UNKNOWN-SKU")[:80]
            try:
                await self.gateway.invoke(
                    "notifications",
                    "send_alert",
                    {
                        "severity": "critical" if "loss_sale_detected" in violations else "warning",
                        "category": "pricing_guard",
                        "title": f"Fiyat/Marj İhlali: {sku}",
                        "message": (
                            f"{sku} için net kâr marjı %{net_margin_pct} (hedef min %{min_margin_pct}). "
                            f"Önerilen en düşük satış fiyatı: {recommended_min_price}."
                        ),
                        "metadata": result,
                    },
                )
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                pass
        return result

    async def _check_stock(self, payload: dict[str, Any]) -> dict[str, Any]:
        vid = str(payload.get("variant_id") or payload.get("sku") or "").strip()
        if not 1 <= len(vid) <= 120:
            raise ValueError("variant_id veya sku (1-120 karakter) zorunludur.")

        local_inventory = payload.get("mock_inventory")
        if isinstance(local_inventory, int) and not isinstance(local_inventory, bool):
            qty = max(0, local_inventory)
            return {
                "variant_id": vid,
                "source": "provided_snapshot",
                "total_stock": qty,
                "in_stock": qty > 0,
                "low_stock": 0 < qty <= 5,
            }

        cfg = await run_thread(self._read_config, logger)
        token = cfg.get("cj_access_token")
        if not token:
            raise ShopifyCjConfigError("CJ API anahtarı yapılandırılmamış. Önce save_cj_config çalıştırın.")
        base_url = cfg.get("base_url") or self.default_base_url

        async with httpx.AsyncClient(timeout=15.0, transport=self.transport) as client:
            try:
                resp = await client.get(
                    f"{base_url}/product/stock/queryByVid",
                    params={"vid": vid},
                    headers={"CJ-Access-Token": token},
                )
            except httpx.HTTPError as exc:
                raise ShopifyCjApiError(f"CJDropshipping stok servisine ulaşılamadı: {exc}") from exc

        if resp.status_code >= 400:
            raise ShopifyCjApiError(f"CJDropshipping stok sorgusu HTTP {resp.status_code} döndürdü.")
        body = resp.json() if resp.content else {}
        stocks = body.get("data") if isinstance(body, dict) else []
        total_qty = 0
        if isinstance(stocks, list):
            for entry in stocks:
                if isinstance(entry, dict):
                    raw_num = entry.get("totalInventoryNum", entry.get("storageNum", 0))
                    if isinstance(raw_num, int) and not isinstance(raw_num, bool):
                        total_qty += max(0, raw_num)
        return {
            "variant_id": vid,
            "source": "cjdropshipping_api",
            "total_stock": total_qty,
            "in_stock": total_qty > 0,
            "low_stock": 0 < total_qty <= 5,
        }

    async def _create_cj_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("CJDropshipping siparişi oluşturmak için approved=true gereklidir.")
        shopify_order_id = str(payload.get("shopify_order_id") or "").strip()
        sku = str(payload.get("sku") or "").strip()
        quantity = payload.get("quantity", 1)
        if not 1 <= len(shopify_order_id) <= 120 or not 1 <= len(sku) <= 120:
            raise ValueError("shopify_order_id ve sku zorunludur.")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 500:
            raise ValueError("quantity 1 ile 500 arasında tam sayı olmalıdır.")

        dry_run = bool(payload.get("dry_run", False))

        # Idempotency check before any external call (allow upgrading a prior dry_run to live dispatch)
        def check_existing() -> dict[str, Any] | None:
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT * FROM cj_dispatches WHERE shopify_order_id=?", (shopify_order_id,)
                ).fetchone()
                return dict(row) if row is not None else None

        existing = await run_thread(check_existing, logger)
        if existing is not None and (dry_run or existing.get("status") != "dry_run"):
            return {
                "status": "already_dispatched",
                "idempotent": True,
                "shopify_order_id": shopify_order_id,
                "cj_order_id": existing["cj_order_id"],
                "net_margin_pct": existing["net_margin_pct"],
            }

        if payload.get("supplier_cost") is None or payload.get("sale_price") is None:
            raise ValueError("Sipariş marj denetimi için supplier_cost ve sale_price alanları zorunludur.")
        unit_cost = _dec(payload.get("supplier_cost"), "supplier_cost")
        total_supplier_cost = unit_cost * Decimal(quantity)
        eval_payload: dict[str, Any] = {
            "sku": sku,
            "supplier_cost": str(total_supplier_cost),
            "shipping_cost": payload.get("shipping_cost", "0"),
            "sale_price": payload.get("sale_price"),
            "emit_alert": True,
        }
        if payload.get("fx_rate") not in (None, ""):
            eval_payload["fx_rate"] = payload["fx_rate"]
        pricing = await self._evaluate_pricing(eval_payload)
        if not pricing["safe_to_sell"] and payload.get("force_override") is not True:
            return {
                "status": "blocked_by_pricing_guard",
                "shopify_order_id": shopify_order_id,
                "pricing": pricing,
                "message": "Zararına satış veya düşük kâr marjı nedeniyle sipariş durduruldu.",
            }

        cfg = await run_thread(self._read_config, logger)
        token = cfg.get("cj_access_token")
        cj_order_id = f"CJ-DRY-{uuid.uuid4().hex[:10].upper()}"
        response_data: dict[str, Any] = {"mode": "dry_run"}

        if not dry_run:
            if not token:
                raise ShopifyCjConfigError("Canlı CJ siparişi için CJ API anahtarı yapılandırılmamış.")
            shipping_address = payload.get("shipping_address")
            if not isinstance(shipping_address, dict) or not shipping_address.get("countryCode"):
                raise ValueError("Canlı sipariş için shipping_address.countryCode zorunludur.")
            base_url = cfg.get("base_url") or self.default_base_url
            cj_req = {
                "orderNumber": shopify_order_id,
                "shippingCountryCode": shipping_address["countryCode"],
                "shippingCustomerName": str(shipping_address.get("name") or "")[:120],
                "shippingAddress": str(shipping_address.get("address1") or "")[:250],
                "shippingCity": str(shipping_address.get("city") or "")[:120],
                "shippingZip": str(shipping_address.get("zip") or "")[:40],
                "products": [{"vid": sku, "quantity": quantity}],
            }
            async with httpx.AsyncClient(timeout=20.0, transport=self.transport) as client:
                try:
                    resp = await client.post(
                        f"{base_url}/shopping/order/createOrderV2",
                        json=cj_req,
                        headers={"CJ-Access-Token": token},
                    )
                except httpx.HTTPError as exc:
                    raise ShopifyCjApiError(f"CJ sipariş API hatası: {exc}") from exc
            if resp.status_code >= 400:
                raise ShopifyCjApiError(f"CJ sipariş API HTTP {resp.status_code} döndürdü.")
            response_data = resp.json() if resp.content else {}
            cj_order_id = str((response_data.get("data") or {}).get("orderId") or f"CJ-{uuid.uuid4().hex[:10].upper()}")

        now = datetime.now(UTC).isoformat(timespec="seconds")

        def save_dispatch() -> None:
            with self._connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO cj_dispatches VALUES(?,?,?,?,?,?,?,?)",
                    (
                        shopify_order_id,
                        cj_order_id,
                        sku,
                        quantity,
                        pricing["net_margin_pct"],
                        "dry_run" if dry_run else "dispatched",
                        json.dumps(response_data, ensure_ascii=False)[:10_000],
                        now,
                    ),
                )

        await run_thread(save_dispatch, logger)
        return {
            "status": "dry_run" if dry_run else "dispatched",
            "idempotent": False,
            "shopify_order_id": shopify_order_id,
            "cj_order_id": cj_order_id,
            "pricing": pricing,
        }

    async def _sync_orders(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("Sipariş senkronizasyonu için approved=true gereklidir.")
        orders = payload.get("orders")
        if orders is None and self.gateway is not None:
            try:
                shop_res = await self.gateway.invoke("shopify", "list_orders", {"limit": 25, "financial_status": "paid"})
                orders = shop_res.get("orders", [])
            except Exception as exc:
                raise ShopifyCjConfigError(f"Shopify sipariş listesi alınamadı: {exc}") from exc
        if not isinstance(orders, list):
            raise TypeError("orders bir liste olmalıdır.")

        dry_run = bool(payload.get("dry_run", True))
        processed: list[dict[str, Any]] = []
        for item in orders[:50]:
            if not isinstance(item, dict):
                continue
            oid = str(item.get("id") or item.get("shopify_order_id") or "").strip()
            sku = str(item.get("sku") or "DEFAULT-SKU").strip()
            if not oid:
                continue
            order_payload: dict[str, Any] = {
                "approved": True,
                "dry_run": dry_run,
                "shopify_order_id": oid,
                "sku": sku,
                "quantity": int(item.get("quantity", 1)),
                "supplier_cost": item.get("supplier_cost", "5.00"),
                "shipping_cost": item.get("shipping_cost", "2.00"),
                "sale_price": item.get("sale_price", "25.00"),
                "shipping_address": item.get("shipping_address", {"countryCode": "US"}),
            }
            if item.get("fx_rate") not in (None, ""):
                order_payload["fx_rate"] = item["fx_rate"]
            res = await self._create_cj_order(order_payload)
            processed.append({"shopify_order_id": oid, "status": res["status"], "cj_order_id": res.get("cj_order_id")})
        return {"synced_count": len(processed), "dry_run": dry_run, "results": processed}

    async def _verify_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = await run_thread(self._read_config, logger)
        secret = cfg.get("webhook_secret") or ""
        if not secret:
            raise ShopifyCjConfigError("Webhook doğrulama sırrı (webhook_secret) yapılandırılmamış.")

        raw_body = str(payload.get("raw_body") or "")
        signature = str(payload.get("signature_sha256") or "").strip().lower()
        topic = str(payload.get("topic") or "order_received").strip()[:80]
        webhook_id = str(payload.get("webhook_id") or "").strip()[:120]
        if not raw_body or not signature or not webhook_id:
            raise ShopifyCjWebhookError("raw_body, signature_sha256 ve webhook_id zorunludur.")

        expected = hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest().lower()
        if not hmac.compare_digest(expected, signature):
            if self.gateway is not None:
                try:
                    await self.gateway.invoke(
                        "notifications",
                        "send_alert",
                        {
                            "severity": "critical",
                            "category": "webhook_security",
                            "title": "Geçersiz CJ/Mağaza Webhook İmzası",
                            "message": f"Webhook {webhook_id} ({topic}) HMAC doğrulamasından geçemedi.",
                        },
                    )
                except Exception:  # noqa: BLE001
                    logger.debug("Could not record webhook security alert.")
            raise ShopifyCjWebhookError("Webhook HMAC-SHA256 imzası geçersiz.")

        now = datetime.now(UTC).isoformat(timespec="seconds")

        def record_webhook() -> bool:
            with self._connection() as conn:
                exists = conn.execute("SELECT 1 FROM cj_webhooks WHERE webhook_id=?", (webhook_id,)).fetchone()
                if exists is not None:
                    return True
                conn.execute(
                    "INSERT INTO cj_webhooks VALUES(?,?,?,?)",
                    (webhook_id, topic, raw_body[:20_000], now),
                )
                return False

        duplicate = await run_thread(record_webhook, logger)
        if duplicate:
            return {"verified": True, "duplicate": True, "webhook_id": webhook_id, "topic": topic}

        parsed_data: dict[str, Any] = {}
        try:
            loaded = json.loads(raw_body)
            if isinstance(loaded, dict):
                parsed_data = loaded
        except ValueError:
            parsed_data = {}

        if self.gateway is not None:
            mapped_event = (
                "stock_or_price_changed"
                if "stock" in topic or "price" in topic
                else "order_received"
            )
            try:
                await self.gateway.invoke(
                    "agentic_core",
                    "emit_event",
                    {"event_type": mapped_event, "source": "shopify_cj.webhook", "data": parsed_data},
                )
            except Exception:  # noqa: BLE001
                logger.debug("Could not emit agentic_core event for verified CJ webhook.")

        return {"verified": True, "duplicate": False, "webhook_id": webhook_id, "topic": topic}

    async def _start_sync_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("Arka plan sipariş senkronizasyonu başlatmak için approved=true gereklidir.")
        if self.gateway is None:
            raise ShopifyCjConfigError("Jobs altyapısı bağlı değil.")
        orders = payload.get("orders") if isinstance(payload.get("orders"), list) else []
        dry_run = bool(payload.get("dry_run", True))
        job = await self.gateway.invoke(
            "jobs",
            "create",
            {"approved": True, "kind": "shopify_cj_sync", "input": {"orders": orders[:50], "dry_run": dry_run}},
        )
        return await self._resume_job({"approved": True, "job_id": job["job_id"]})

    async def _resume_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("İş devam ettirmek için approved=true gereklidir.")
        if self.gateway is None:
            raise ShopifyCjConfigError("Jobs altyapısı bağlı değil.")
        job = (await self.gateway.invoke("jobs", "get", {"job_id": payload.get("job_id")}))["job"]
        if job["kind"] != "shopify_cj_sync" or job["status"] != "queued":
            raise ValueError("Yalnızca bekleyen (queued) shopify_cj_sync işleri başlatılabilir.")
        job_input = job.get("input") or {}
        orders = job_input.get("orders") if isinstance(job_input.get("orders"), list) else []
        dry_run = bool(job_input.get("dry_run", True))
        worker = {"job_id": job["job_id"], "worker_id": self.worker_id}
        await self.gateway.invoke("jobs", "claim", worker)
        start_worker(
            partial(self._run_sync_worker, job["job_id"], orders, dry_run),
            self._workers,
            self.gateway,
            worker,
            logger,
            f"cj-sync-{job['job_id']}",
        )
        return {"status": "running", "job_id": job["job_id"], "dry_run": dry_run}

    async def _run_sync_worker(self, job_id: str, orders: list[Any], dry_run: bool) -> None:
        assert self.gateway is not None
        worker = {"job_id": job_id, "worker_id": self.worker_id}
        try:
            update = await self.gateway.invoke(
                "jobs",
                "progress",
                {**worker, "progress": 25, "message": "Sipariş ve kâr marjı doğrulaması yürütülüyor."},
            )
            if update.get("status") == "cancelled":
                return
            sync_result = await self._sync_orders({"approved": True, "orders": orders, "dry_run": dry_run})
            await self.gateway.invoke(
                "jobs",
                "complete",
                {**worker, "result": sync_result},
            )
        except asyncio.CancelledError:
            await persist_cancellation(self.gateway, worker, logger)
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Shopify-CJ background worker failed for %s: %s", job_id, exc)
            try:
                await self.gateway.invoke(
                    "jobs",
                    "fail",
                    {**worker, "error": str(exc)[:400]},
                )
            except Exception:  # noqa: BLE001
                logger.debug("Could not persist CJ sync worker failure for %s.", job_id)

    async def _prepare_listing_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        sku = str(payload.get("sku") or "SKU-001").strip()[:80]
        if not sku:
            raise ValueError("sku boş olamaz.")
        product_hint = str(payload.get("product_hint") or sku).strip()[:300]
        language = str(payload.get("language") or "tr").strip().lower()
        if language not in {"tr", "en"}:
            raise ValueError("language 'tr' veya 'en' olmalıdır.")

        save_processed_image = bool(payload.get("save_processed_image", False))
        if save_processed_image and payload.get("approved") is not True:
            raise ShopifyCjApprovalRequired("İşlenmiş ürün görselini kaydetmek için approved=true gereklidir.")

        raw_b64 = str(payload.get("content_base64") or "").strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1].strip()
        filename = str(payload.get("filename") or f"{sku}.png").strip()[:120]
        preset = str(payload.get("preset") or "square_1080").strip()

        processed_image: dict[str, Any] | None = None
        if raw_b64 and save_processed_image and self.gateway is not None:
            processed_image = await self.gateway.invoke(
                "media",
                "process_product_image",
                {
                    "approved": True,
                    "filename": filename,
                    "content_base64": raw_b64,
                    "preset": preset,
                    "output_format": "webp",
                },
            )

        eval_req: dict[str, Any] = {
            "sku": sku,
            "supplier_cost": payload.get("supplier_cost", "10.00"),
            "shipping_cost": payload.get("shipping_cost", "3.00"),
            "sale_price": payload.get("sale_price") or "0.01",
            "emit_alert": False,
        }
        if payload.get("fx_rate") not in (None, ""):
            eval_req["fx_rate"] = payload["fx_rate"]
        initial_pricing = await self._evaluate_pricing(eval_req)
        if not payload.get("sale_price") or not initial_pricing["safe_to_sell"]:
            rec_price = initial_pricing["recommended_min_price"]
            if not payload.get("sale_price"):
                eval_req["sale_price"] = rec_price
                initial_pricing = await self._evaluate_pricing(eval_req)

        vision_model = str(payload.get("vision_model") or os.getenv("VISION_MODEL", "qwen2.5vl:3b")).strip()
        if "-cloud" in vision_model.lower() or ":cloud" in vision_model.lower():
            raise ValueError("Cloud vision model tags are not permitted in local Ollama calls.")
        ollama_url = os.getenv("OLLAMA_BASE_URL", "").strip().rstrip("/")
        raw_override_ollama = str(payload.get("ollama_base_url") or "").strip().rstrip("/")
        if raw_override_ollama and payload.get("approved") is True:
            ov = urlparse(raw_override_ollama)
            ov_host = (ov.hostname or "").lower()
            if (
                ov.scheme in {"http", "https"}
                and not ov.username
                and not ov.password
                and not ov.query
                and not ov.fragment
                and (self.transport is not None or ov_host in {"127.0.0.1", "localhost", "ollama"})
            ):
                ollama_url = f"{ov.scheme}://{ov.netloc}"
        vision_used = False
        seo_title = ""
        bullets: list[str] = []
        tags: list[str] = []
        visual_notes = ""

        if raw_b64 and ollama_url:
            lang_label = "Türkçe" if language == "tr" else "English"
            prompt = (
                f"E-ticaret ürün görselini incele (İpucu: {product_hint}, SKU: {sku}). "
                f"Yalnızca geçerli JSON döndür ({lang_label}): "
                '{"seo_title": "...", "bullets": ["...", "...", "...", "..."], '
                '"tags": ["...", "...", "..."], "visual_notes": "..."}'
            )
            try:
                async with httpx.AsyncClient(timeout=25.0, transport=self.transport) as client:
                    resp = await client.post(
                        f"{ollama_url}/api/chat",
                        json={
                            "model": vision_model,
                            "stream": False,
                            "format": "json",
                            "messages": [{"role": "user", "content": prompt, "images": [raw_b64]}],
                        },
                    )
                if resp.status_code == 200:
                    msg_content = ((resp.json().get("message") or {}).get("content") or "").strip()
                    parsed = json.loads(msg_content) if msg_content else {}
                    if isinstance(parsed, dict) and parsed.get("seo_title"):
                        vision_used = True
                        seo_title = str(parsed["seo_title"]).strip()[:140]
                        raw_b = parsed.get("bullets")
                        if isinstance(raw_b, list):
                            bullets = [str(x).strip()[:240] for x in raw_b if str(x).strip()][:6]
                        raw_t = parsed.get("tags")
                        if isinstance(raw_t, list):
                            tags = [str(x).strip()[:40] for x in raw_t if str(x).strip()][:10]
                        visual_notes = str(parsed.get("visual_notes") or "").strip()[:300]
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                logger.debug("Vision listing copy fallback for %s: %s", sku, exc)

        if not seo_title:
            if language == "tr":
                seo_title = f"{product_hint} — Premium Kalite & Hızlı Gönderim ({sku})"[:140]
                bullets = [
                    f"{product_hint} günlük ve profesyonel kullanım için dayanıklı tasarım sunar.",
                    "Kalite kontrolünden geçirilmiş malzeme ve özenli koruyucu paketleme.",
                    "Pratik kurulum, ergonomik yapı ve uzun ömürlü performans.",
                    "Müşteri memnuniyeti odaklı takip kodlu hızlı sevkiyat.",
                ]
                tags = [w.lower() for w in re.findall(r"[\wçğıöşüÇĞİÖŞÜ]{3,}", product_hint)[:5]] or ["urun", " firsat"]
            else:
                seo_title = f"{product_hint} — Premium Quality & Tracked Shipping ({sku})"[:140]
                bullets = [
                    f"{product_hint} engineered for reliable everyday performance.",
                    "Quality-checked materials with protective retail packaging.",
                    "Ergonomic design, easy setup, and durable finish.",
                    "Fast tracked fulfillment with dedicated customer support.",
                ]
                tags = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", product_hint)[:5]] or ["featured", "shop"]

        safe_title = html.escape(seo_title, quote=True)
        li_html = "".join(f"<li>{html.escape(b, quote=True)}</li>" for b in bullets)
        description_html = f"<p><strong>{safe_title}</strong></p><ul>{li_html}</ul>"
        final_price = (
            initial_pricing["sale_price"]
            if initial_pricing["safe_to_sell"]
            else initial_pricing["recommended_min_price"]
        )
        return {
            "status": "draft_ready",
            "sku": sku,
            "language": language,
            "vision_used": vision_used,
            "vision_model": vision_model if raw_b64 else None,
            "visual_notes": visual_notes,
            "seo_title": seo_title,
            "bullets": bullets,
            "tags": tags,
            "description_html": description_html,
            "processed_image": processed_image,
            "pricing": initial_pricing,
            "recommended_listing_price": final_price,
            "shopify_product_payload": {
                "title": seo_title,
                "body_html": description_html,
                "tags": ", ".join(tags),
                "status": "draft",
                "variants": [{"sku": sku, "price": final_price}],
            },
        }
