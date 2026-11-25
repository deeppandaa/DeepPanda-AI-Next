from __future__ import annotations

import ipaddress
import json
import logging
import os
import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

import httpx
from app.plugins.contracts import PluginManifest
from app.plugins.memory import memory_rejection_reason
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class NotificationApprovalRequired(Exception):
    pass


class NotificationConfigError(Exception):
    pass


class NotificationDeliveryError(Exception):
    pass


def _validate_webhook_url(url: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError("webhook_url geçerli bir HTTP/HTTPS adresi olmalıdır.")
    host = parsed.hostname.lower()
    if parsed.scheme == "http" and host not in {"127.0.0.1", "localhost"}:
        raise ValueError("Dış bildirim kanalları yalnızca HTTPS kullanabilir (yerel test için 127.0.0.1 hariç).")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or (ip.is_private and not ip.is_loopback):
            raise ValueError("Özel ağ / bulut metadata adreslerine webhook gönderilemez.")
    except ValueError as exc:
        if "webhook" in str(exc) or "HTTPS" in str(exc):
            raise
    return cleaned


class NotificationsPlugin:
    """Persistent alert inbox and approved outbound webhook notifications for jobs, orders, and errors."""

    manifest = PluginManifest(
        plugin_id="notifications",
        display_name="Bildirim ve Uyarı Merkezi",
        description=(
            "Sipariş, webhook, stok/kâr marjı ve arka plan iş (jobs) hataları için kalıcı uyarı kutusu "
            "ve onaylı dış webhook (Slack/Discord/özel HTTPS) dağıtımı."
        ),
        actions=(
            "status",
            "configure_channel",
            "send_alert",
            "list_alerts",
            "acknowledge_alert",
        ),
    )

    severities: ClassVar[frozenset[str]] = frozenset({"info", "warning", "critical"})

    def __init__(
        self,
        database_path: str | Path | None = None,
        config_path: str | Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        data_root = Path(os.getenv("AI_DATA_DIR", "/data")).expanduser()
        self.database_path = Path(database_path or (data_root / "notifications.db")).expanduser().resolve()
        self.config_path = Path(config_path or (data_root / "notifications-channels.json")).expanduser().resolve()
        self.transport = transport

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                alert_id TEXT PRIMARY KEY,
                severity TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                delivered_channels_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_ack_time ON alerts(acknowledged, created_at DESC)")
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

    def _read_channels(self) -> dict[str, dict[str, str]]:
        if not self.config_path.is_file():
            return {}
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError) as exc:
            raise NotificationConfigError("Bildirim kanalı yapılandırması okunamadı.") from exc

    def _write_channels(self, channels: dict[str, dict[str, str]]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.config_path.parent, prefix=".notif-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(channels, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.config_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "send_alert":
            return await self._send_alert(payload)
        handlers = {
            "status": self._status,
            "configure_channel": partial(self._configure_channel, payload),
            "list_alerts": partial(self._list_alerts, payload),
            "acknowledge_alert": partial(self._acknowledge_alert, payload),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported notifications action: {action}")
        return await run_thread(handler, logger)

    def _status(self) -> dict[str, Any]:
        channels = self._read_channels()
        with self._connection() as conn:
            unread_total = conn.execute("SELECT COUNT(*) FROM alerts WHERE acknowledged=0").fetchone()[0]
            unread_critical = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE acknowledged=0 AND severity='critical'"
            ).fetchone()[0]
        return {
            "configured_channels": [
                {"name": name, "kind": info.get("kind", "generic_https")}
                for name, info in sorted(channels.items())
            ],
            "unread_count": unread_total,
            "unread_critical": unread_critical,
        }

    def _configure_channel(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise NotificationApprovalRequired("Bildirim kanalı kaydetmek için approved=true gereklidir.")
        name = str(payload.get("name") or "default").strip()
        if not 1 <= len(name) <= 64 or not name.replace("-", "").replace("_", "").isalnum():
            raise ValueError("name yalnızca harf, rakam, tire ve alt çizgi içerebilir (1-64 karakter).")
        kind = str(payload.get("kind") or "generic_https").strip()
        if kind not in {"generic_https", "slack", "discord"}:
            raise ValueError("kind generic_https, slack veya discord olmalıdır.")
        url = _validate_webhook_url(str(payload.get("webhook_url") or ""))
        channels = self._read_channels()
        channels[name] = {"kind": kind, "webhook_url": url}
        self._write_channels(channels)
        return {"status": "configured", "channel": name, "kind": kind}

    async def _send_alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        severity = str(payload.get("severity") or "warning").strip().lower()
        if severity not in self.severities:
            raise ValueError("severity info, warning veya critical olmalıdır.")
        category = str(payload.get("category") or "general").strip()[:80]
        title = str(payload.get("title") or "").strip()
        message = str(payload.get("message") or "").strip()
        if not 1 <= len(title) <= 200 or not 1 <= len(message) <= 4_000:
            raise ValueError("title (1-200) ve message (1-4000) dolu metin olmalıdır.")
        if memory_rejection_reason(f"{title}\n{message}") == "credential_like_content":
            raise ValueError("Uyarı metninde gizli anahtar/parola sızıntısı tespit edildi; kaydedilmedi.")

        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        dispatch_external = bool(payload.get("dispatch_external", False))
        if dispatch_external and payload.get("approved") is not True:
            raise NotificationApprovalRequired("Dış webhook kanalına uyarı göndermek için approved=true gereklidir.")

        delivered: list[str] = []
        if dispatch_external:
            channels = await run_thread(self._read_channels, logger)
            target_channel = str(payload.get("channel") or "").strip()
            selected = (
                {target_channel: channels[target_channel]}
                if target_channel and target_channel in channels
                else channels
            )
            if not selected:
                raise NotificationConfigError("Yapılandırılmış bildirim kanalı bulunamadı.")
            async with httpx.AsyncClient(timeout=10.0, transport=self.transport) as client:
                for ch_name, ch_info in selected.items():
                    kind = ch_info.get("kind", "generic_https")
                    text_body = f"[{severity.upper()}] {title}\n{message}"
                    body: dict[str, Any]
                    if kind == "discord":
                        body = {"content": text_body[:1950]}
                    elif kind == "slack":
                        body = {"text": text_body}
                    else:
                        body = {
                            "severity": severity,
                            "category": category,
                            "title": title,
                            "message": message,
                            "metadata": metadata,
                        }
                    try:
                        resp = await client.post(ch_info["webhook_url"], json=body)
                        if resp.status_code >= 400:
                            raise NotificationDeliveryError(
                                f"{ch_name} webhook HTTP {resp.status_code} döndürdü."
                            )
                        delivered.append(ch_name)
                    except httpx.HTTPError as exc:
                        raise NotificationDeliveryError(f"{ch_name} kanalına ulaşılamadı: {exc}") from exc

        alert_id = f"alt-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")

        def persist() -> None:
            with self._connection() as conn:
                conn.execute(
                    "INSERT INTO alerts VALUES(?,?,?,?,?,?,0,?,?)",
                    (
                        alert_id,
                        severity,
                        category,
                        title,
                        message,
                        json.dumps(metadata, ensure_ascii=False)[:8_000],
                        json.dumps(delivered),
                        now,
                    ),
                )

        await run_thread(persist, logger)
        return {
            "status": "recorded",
            "alert_id": alert_id,
            "severity": severity,
            "delivered_channels": delivered,
            "created_at": now,
        }

    def _list_alerts(self, payload: dict[str, Any]) -> dict[str, Any]:
        unread_only = bool(payload.get("unread_only", False))
        severity = str(payload.get("severity") or "").strip().lower()
        limit = payload.get("limit", 30)
        if isinstance(limit, bool) or not isinstance(limit, int):
            limit = 30
        limit = max(1, min(limit, 100))

        sql = "SELECT * FROM alerts WHERE 1=1"
        params: list[Any] = []
        if unread_only:
            sql += " AND acknowledged=0"
        if severity in self.severities:
            sql += " AND severity=?"
            params.append(severity)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {
            "alerts": [
                {
                    "alert_id": r["alert_id"],
                    "severity": r["severity"],
                    "category": r["category"],
                    "title": r["title"],
                    "message": r["message"],
                    "metadata": json.loads(r["metadata_json"]),
                    "acknowledged": bool(r["acknowledged"]),
                    "delivered_channels": json.loads(r["delivered_channels_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        }

    def _acknowledge_alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        alert_id = str(payload.get("alert_id") or "").strip()
        if not alert_id:
            raise ValueError("alert_id zorunludur.")
        with self._connection() as conn:
            updated = conn.execute(
                "UPDATE alerts SET acknowledged=1 WHERE alert_id=?", (alert_id,)
            ).rowcount
        return {"status": "acknowledged" if updated else "not_found", "alert_id": alert_id}
