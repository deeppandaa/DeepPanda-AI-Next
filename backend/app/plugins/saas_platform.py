from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}$")


class SaasApprovalRequired(Exception):
    pass


class SaasAuthError(Exception):
    pass


class SaasWebhookError(Exception):
    pass


class SaasConfigError(Exception):
    pass


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


class SaasPlatformPlugin:
    """Multi-tenant JWT auth, user_id data/quota isolation, and global/local subscription webhooks."""

    manifest = PluginManifest(
        plugin_id="saas_platform",
        display_name="Bulut SaaS, JWT & Abonelik",
        description=(
            "Çok kullanıcılı (multi-tenant) PBKDF2-SHA256 + HS256 JWT kimlik doğrulama, user_id bazlı veri ve "
            "aylık kota izolasyonu, Lemon Squeezy / Paddle / PayTR / İyzico abonelik webhook köprüsü."
        ),
        actions=(
            "status",
            "register_user",
            "login_user",
            "verify_token",
            "consume_user_quota",
            "set_user_role",
            "tenant_save_note",
            "tenant_list_notes",
            "configure_payment_provider",
            "process_payment_webhook",
        ),
    )

    PLAN_QUOTAS: ClassVar[dict[str, int]] = {
        "free": 250,
        "starter": 2_500,
        "pro": 20_000,
        "enterprise": 200_000,
    }
    SUPPORTED_GATEWAYS: ClassVar[frozenset[str]] = frozenset(
        {"lemonsqueezy", "paddle", "paytr", "iyzico", "gumroad"}
    )
    TOKEN_TTL_SECONDS: ClassVar[int] = 24 * 60 * 60

    def __init__(
        self,
        database_path: str | Path | None = None,
        secrets_path: str | Path | None = None,
        jwt_secret: str | None = None,
        clock: Any = None,
    ) -> None:
        data_root = resolve_ai_data_dir()
        self.database_path = Path(database_path or (data_root / "saas_platform.db")).expanduser().resolve()
        self.secrets_path = Path(secrets_path or (data_root / "saas_gateways.json")).expanduser().resolve()
        self._jwt_secret_file = self.database_path.parent / "saas_jwt.secret"
        self._explicit_jwt_secret = jwt_secret
        self._clock = clock or time.time

    def _jwt_secret(self) -> bytes:
        if self._explicit_jwt_secret:
            return self._explicit_jwt_secret.encode("utf-8")
        env_secret = os.getenv("DEEPPANDA_JWT_SECRET", "").strip()
        if env_secret:
            if len(env_secret) < 24:
                raise SaasConfigError("DEEPPANDA_JWT_SECRET en az 24 karakter olmalıdır.")
            return env_secret.encode("utf-8")
        if self._jwt_secret_file.is_file():
            return self._jwt_secret_file.read_text(encoding="utf-8").strip().encode("utf-8")
        self._jwt_secret_file.parent.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_urlsafe(48)
        fd, tmp = tempfile.mkstemp(dir=self._jwt_secret_file.parent, prefix=".jwt-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(generated)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._jwt_secret_file)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return generated.encode("utf-8")

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS saas_users (
                user_id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                plan TEXT NOT NULL DEFAULT 'free',
                monthly_quota INTEGER NOT NULL DEFAULT 250,
                used_quota INTEGER NOT NULL DEFAULT 0,
                quota_month TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member'
            )
            """
        )
        user_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(saas_users)").fetchall()
        }
        if "role" not in user_cols:
            conn.execute(
                "ALTER TABLE saas_users ADD COLUMN role TEXT NOT NULL DEFAULT 'member'"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS saas_tenant_notes (
                note_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tenant_notes_user ON saas_tenant_notes(user_id, created_at DESC)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS saas_payments (
                event_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                user_email TEXT NOT NULL,
                plan TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                processed_at TEXT NOT NULL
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

    def _read_gateways(self) -> dict[str, str]:
        if not self.secrets_path.is_file():
            return {}
        try:
            raw = json.loads(self.secrets_path.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        except (OSError, ValueError) as exc:
            raise SaasConfigError("Ödeme sağlayıcı yapılandırması okunamadı.") from exc

    def _write_gateways(self, data: dict[str, str]) -> None:
        self.secrets_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.secrets_path.parent, prefix=".saas-gw-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.secrets_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    @staticmethod
    def _hash_password(password: str, salt_hex: str) -> str:
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 210_000)
        return dk.hex()

    def _issue_jwt(self, user_id: str, email: str, plan: str, role: str = "member") -> str:
        now = int(float(self._clock()))
        norm_role = "admin" if str(role).strip().lower() == "admin" else "member"
        header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
        claims = _b64url_encode(
            json.dumps(
                {
                    "sub": user_id,
                    "email": email,
                    "plan": plan,
                    "role": norm_role,
                    "iat": now,
                    "exp": now + self.TOKEN_TTL_SECONDS,
                },
                separators=(",", ":"),
            ).encode("utf-8")
        )
        signing_input = f"{header}.{claims}".encode("ascii")
        sig = _b64url_encode(hmac.new(self._jwt_secret(), signing_input, hashlib.sha256).digest())
        return f"{header}.{claims}.{sig}"

    def decode_jwt(self, token: str) -> dict[str, Any]:
        cleaned = str(token or "").strip()
        if cleaned.lower().startswith("bearer "):
            cleaned = cleaned[7:].strip()
        parts = cleaned.split(".")
        if len(parts) != 3:
            raise SaasAuthError("Geçersiz JWT biçimi.")
        header_b64, claims_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{claims_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(self._jwt_secret(), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise SaasAuthError("JWT imzası geçersiz.")
        try:
            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(claims_b64).decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise SaasAuthError("JWT içeriği çözümlenemedi.") from exc
        if not isinstance(header, dict) or header.get("alg") != "HS256" or not isinstance(claims, dict):
            raise SaasAuthError("Desteklenmeyen JWT başlığı.")
        exp = claims.get("exp")
        now = int(float(self._clock()))
        if not isinstance(exp, int) or now >= exp:
            raise SaasAuthError("Oturum süresi (JWT exp) dolmuş.")
        return claims

    def _month_bucket(self) -> str:
        return time.strftime("%Y-%m", time.gmtime(float(self._clock())))

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "status": self._status,
            "register_user": partial(self._register_user, payload),
            "login_user": partial(self._login_user, payload),
            "verify_token": partial(self._verify_token, payload),
            "consume_user_quota": partial(self._consume_user_quota, payload),
            "set_user_role": partial(self._set_user_role, payload),
            "tenant_save_note": partial(self._tenant_save_note, payload),
            "tenant_list_notes": partial(self._tenant_list_notes, payload),
            "configure_payment_provider": partial(self._configure_payment_provider, payload),
            "process_payment_webhook": partial(self._process_payment_webhook, payload),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported saas_platform action: {action}")
        return await run_thread(handler, logger)

    def _status(self) -> dict[str, Any]:
        gateways = self._read_gateways()
        with self._connection() as conn:
            total_users = conn.execute("SELECT COUNT(*) FROM saas_users").fetchone()[0]
            paid_users = conn.execute("SELECT COUNT(*) FROM saas_users WHERE plan != 'free'").fetchone()[0]
            payments = conn.execute("SELECT COUNT(*) FROM saas_payments").fetchone()[0]
        return {
            "jwt_enforcement": os.getenv("DEEPPANDA_REQUIRE_JWT", "").strip().lower() in {"1", "true", "yes", "on"},
            "public_web_mode": os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"},
            "total_users": total_users,
            "paid_subscribers": paid_users,
            "processed_webhooks": payments,
            "configured_gateways": sorted(gateways.keys()),
            "supported_gateways": sorted(self.SUPPORTED_GATEWAYS),
            "plans": self.PLAN_QUOTAS,
        }

    _REGISTER_ALLOWED_FIELDS: ClassVar[frozenset[str]] = frozenset({"email", "password", "display_name"})

    def _register_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        unexpected = sorted(set(payload.keys()) - self._REGISTER_ALLOWED_FIELDS)
        if unexpected:
            raise ValueError(
                f"Yetkisiz alan ataması (mass assignment) reddedildi: {', '.join(unexpected)}"
            )
        email = str(payload.get("email") or "").strip().lower()
        if not _EMAIL_RE.fullmatch(email):
            raise ValueError("Geçerli bir e-posta adresi girin.")
        password = str(payload.get("password") or "")
        if not 10 <= len(password) <= 256:
            raise ValueError("Parola en az 10, en fazla 256 karakter olmalıdır.")
        display_name = str(payload.get("display_name") or email.split("@")[0]).strip()[:120]

        salt_hex = secrets.token_hex(16)
        pw_hash = self._hash_password(password, salt_hex)
        user_id = f"usr-{uuid.uuid4().hex[:16]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        bucket = self._month_bucket()
        quota = self.PLAN_QUOTAS["free"]

        with self._connection() as conn:
            existing = conn.execute("SELECT 1 FROM saas_users WHERE email=?", (email,)).fetchone()
            if existing is not None:
                raise ValueError("Bu e-posta adresiyle kayıtlı bir hesap zaten mevcut.")
            conn.execute(
                "INSERT INTO saas_users(user_id, email, display_name, password_salt, password_hash, "
                "plan, monthly_quota, used_quota, quota_month, created_at, updated_at, role) "
                "VALUES(?,?,?,?,?,'free',?,0,?,?,?,'member')",
                (user_id, email, display_name, salt_hex, pw_hash, quota, bucket, now, now),
            )
        token = self._issue_jwt(user_id, email, "free", "member")
        return {
            "status": "registered",
            "user_id": user_id,
            "email": email,
            "display_name": display_name,
            "plan": "free",
            "role": "member",
            "monthly_quota": quota,
            "used_quota": 0,
            "access_token": token,
            "expires_in": self.TOKEN_TTL_SECONDS,
        }

    def _login_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        email = str(payload.get("email") or "").strip().lower()
        password = str(payload.get("password") or "")
        if not email or not password:
            raise SaasAuthError("E-posta ve parola zorunludur.")

        with self._connection() as conn:
            row = conn.execute("SELECT * FROM saas_users WHERE email=?", (email,)).fetchone()
            if row is None:
                raise SaasAuthError("E-posta veya parola hatalı.")
            candidate = self._hash_password(password, row["password_salt"])
            if not hmac.compare_digest(candidate, row["password_hash"]):
                raise SaasAuthError("E-posta veya parola hatalı.")
            bucket = self._month_bucket()
            used = int(row["used_quota"])
            if row["quota_month"] != bucket:
                used = 0
                conn.execute(
                    "UPDATE saas_users SET used_quota=0, quota_month=? WHERE user_id=?",
                    (bucket, row["user_id"]),
                )
            role = str(row["role"] or "member")
        token = self._issue_jwt(row["user_id"], row["email"], row["plan"], role)
        return {
            "status": "authenticated",
            "user_id": row["user_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "plan": row["plan"],
            "role": role,
            "monthly_quota": row["monthly_quota"],
            "used_quota": used,
            "access_token": token,
            "expires_in": self.TOKEN_TTL_SECONDS,
        }

    def _verify_token(self, payload: dict[str, Any]) -> dict[str, Any]:
        claims = self.decode_jwt(str(payload.get("access_token") or ""))
        user_id = str(claims.get("sub") or "")
        bucket = self._month_bucket()
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM saas_users WHERE user_id=?", (user_id,)).fetchone()
            if row is None:
                raise SaasAuthError("Kullanıcı kaydı bulunamadı.")
            used = int(row["used_quota"]) if row["quota_month"] == bucket else 0
            role = str(row["role"] or "member")
        return {
            "valid": True,
            "user_id": row["user_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "plan": row["plan"],
            "role": role,
            "monthly_quota": int(row["monthly_quota"]),
            "used_quota": used,
            "remaining_quota": max(0, int(row["monthly_quota"]) - used),
        }

    def _consume_user_quota(self, payload: dict[str, Any]) -> dict[str, Any]:
        claims = self.decode_jwt(str(payload.get("access_token") or ""))
        user_id = str(claims.get("sub") or "")
        units = payload.get("units", 1)
        if isinstance(units, bool) or not isinstance(units, int) or not 1 <= units <= 1_000:
            raise ValueError("units 1-1000 arası tam sayı olmalıdır.")
        bucket = self._month_bucket()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """
                UPDATE saas_users
                SET used_quota = CASE WHEN quota_month = ? THEN used_quota + ? ELSE ? END,
                    quota_month = ?,
                    updated_at = ?
                WHERE user_id = ?
                  AND (CASE WHEN quota_month = ? THEN used_quota ELSE 0 END) + ? <= monthly_quota
                """,
                (bucket, units, units, bucket, now, user_id, bucket, units),
            )
            row = conn.execute("SELECT * FROM saas_users WHERE user_id=?", (user_id,)).fetchone()
            if row is None:
                conn.rollback()
                raise SaasAuthError("Kullanıcı bulunamadı.")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        role = str(row["role"] or "member")
        limit = int(row["monthly_quota"])
        used_now = int(row["used_quota"]) if row["quota_month"] == bucket else 0
        if cursor.rowcount != 1:
            return {
                "allowed": False,
                "reason": "user_quota_exceeded",
                "user_id": user_id,
                "role": role,
                "plan": row["plan"],
                "used_quota": used_now,
                "monthly_quota": limit,
            }
        return {
            "allowed": True,
            "user_id": user_id,
            "role": role,
            "plan": row["plan"],
            "used_quota": used_now,
            "monthly_quota": limit,
            "remaining_quota": max(0, limit - used_now),
        }

    def _set_user_role(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SaasApprovalRequired("Kullanıcı rolü değiştirmek için approved=true gereklidir.")
        role = str(payload.get("role") or "").strip().lower()
        if role not in {"admin", "member"}:
            raise ValueError("role 'admin' veya 'member' olmalıdır.")
        target_uid = str(payload.get("target_user_id") or "").strip()
        target_email = str(payload.get("email") or "").strip().lower()
        if not target_uid and not target_email:
            raise ValueError("target_user_id veya email zorunludur.")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            row = (
                conn.execute("SELECT user_id, email FROM saas_users WHERE user_id=?", (target_uid,)).fetchone()
                if target_uid
                else conn.execute("SELECT user_id, email FROM saas_users WHERE email=?", (target_email,)).fetchone()
            )
            if row is None:
                raise SaasAuthError("Hedef kullanıcı bulunamadı.")
            conn.execute(
                "UPDATE saas_users SET role=?, updated_at=? WHERE user_id=?",
                (role, now, row["user_id"]),
            )
        return {"status": "role_updated", "user_id": row["user_id"], "email": row["email"], "role": role}

    def _tenant_save_note(self, payload: dict[str, Any]) -> dict[str, Any]:
        claims = self.decode_jwt(str(payload.get("access_token") or ""))
        user_id = str(claims.get("sub") or "")
        title = str(payload.get("title") or "").strip()
        content = str(payload.get("content") or "").strip()
        if not 1 <= len(title) <= 200 or not 1 <= len(content) <= 8_000:
            raise ValueError("title (1-200) ve content (1-8000) zorunludur.")
        note_id = f"tn-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO saas_tenant_notes VALUES(?,?,?,?,?)",
                (note_id, user_id, title, content, now),
            )
        return {"status": "saved", "note_id": note_id, "user_id": user_id}

    def _tenant_list_notes(self, payload: dict[str, Any]) -> dict[str, Any]:
        claims = self.decode_jwt(str(payload.get("access_token") or ""))
        user_id = str(claims.get("sub") or "")
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT note_id, title, content, created_at FROM saas_tenant_notes WHERE user_id=? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()
        return {"user_id": user_id, "notes": [dict(r) for r in rows]}

    def _configure_payment_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SaasApprovalRequired("Ödeme sağlayıcı sırrı kaydetmek için approved=true gereklidir.")
        provider = str(payload.get("provider") or "").strip().lower()
        if provider not in self.SUPPORTED_GATEWAYS:
            raise ValueError(f"provider şunlardan biri olmalıdır: {', '.join(sorted(self.SUPPORTED_GATEWAYS))}")
        webhook_secret = str(payload.get("webhook_secret") or "").strip()
        if len(webhook_secret) < 8 or len(webhook_secret) > 512:
            raise ValueError("webhook_secret 8-512 karakter olmalıdır.")
        gateways = self._read_gateways()
        gateways[provider] = webhook_secret
        self._write_gateways(gateways)
        return {"status": "configured", "provider": provider}

    def _process_payment_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        provider = str(payload.get("provider") or "").strip().lower()
        if provider not in self.SUPPORTED_GATEWAYS:
            raise SaasWebhookError(f"Desteklenmeyen ödeme sağlayıcı: {provider}")
        gateways = self._read_gateways()
        secret = gateways.get(provider) or os.getenv(f"DEEPPANDA_{provider.upper()}_WEBHOOK_SECRET", "").strip()
        if not secret:
            raise SaasConfigError(f"{provider} webhook sırrı yapılandırılmamış.")

        raw_body = str(payload.get("raw_body") or "")
        signature = str(payload.get("signature") or "").strip().lower()
        if not raw_body or not signature:
            raise SaasWebhookError("raw_body ve signature zorunludur.")

        # Support Paddle ts=...;h1=... format as well as plain hex HMAC-SHA256
        if provider == "paddle" and "h1=" in signature:
            parts = dict(item.split("=", 1) for item in signature.split(";") if "=" in item)
            ts = parts.get("ts", "")
            received_hex = parts.get("h1", "")
            expected_hex = hmac.new(
                secret.encode("utf-8"), f"{ts}:{raw_body}".encode(), hashlib.sha256
            ).hexdigest().lower()
        else:
            received_hex = signature
            expected_hex = hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest().lower()

        if not received_hex or not hmac.compare_digest(expected_hex, received_hex):
            raise SaasWebhookError(f"{provider} webhook HMAC imzası geçersiz.")

        try:
            body = json.loads(raw_body)
        except ValueError as exc:
            raise SaasWebhookError("Webhook gövdesi geçerli JSON değil.") from exc
        if not isinstance(body, dict):
            raise SaasWebhookError("Webhook JSON nesnesi bekleniyor.")

        # Normalize customer email, event_id, and target plan across Lemon Squeezy / Paddle / PayTR / Iyzico
        meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}

        event_id = str(
            body.get("event_id")
            or body.get("sale_id")
            or meta.get("event_id")
            or data.get("id")
            or body.get("merchant_oid")
            or body.get("iyziEventType", "") + "-" + str(body.get("paymentConversationId", ""))
        ).strip()[:160]
        if not event_id or event_id == "-":
            raise SaasWebhookError("Tekil ödeme event_id bulunamadı.")

        email = str(
            body.get("customer_email")
            or body.get("email")
            or body.get("purchaser_email")
            or attrs.get("user_email")
            or data.get("customer_email")
            or (meta.get("custom_data") or {}).get("email", "")
        ).strip().lower()
        if not _EMAIL_RE.fullmatch(email):
            raise SaasWebhookError("Webhook içinde geçerli müşteri e-postası bulunamadı.")

        event_kind = str(
            body.get("event_type")
            or body.get("event_name")
            or meta.get("event_name")
            or body.get("iyziEventType")
            or ""
        ).strip().lower()
        payment_status = str(
            body.get("status")
            or attrs.get("status")
            or data.get("status")
            or ""
        ).strip().lower()
        negative_markers = ("fail", "cancel", "refund", "chargeback", "expired", "past_due", "void", "declined")
        if any(marker in event_kind for marker in negative_markers) or any(
            marker in payment_status for marker in negative_markers
        ):
            return {
                "verified": True,
                "duplicate": False,
                "ignored": True,
                "reason": "non_paid_event",
                "provider": provider,
                "event_id": event_id,
            }

        # Prefer provider/server fields over buyer-modifiable custom_data
        raw_plan = str(
            attrs.get("variant_name")
            or body.get("plan")
            or body.get("tier")
            or ""
        ).strip().lower()
        if not raw_plan:
            raise SaasWebhookError("Webhook içinde doğrulanmış abonelik planı (plan/tier/variant_name) bulunamadı.")
        if raw_plan in self.PLAN_QUOTAS:
            plan = raw_plan
        elif "enterprise" in raw_plan:
            plan = "enterprise"
        elif "pro" in raw_plan:
            plan = "pro"
        elif "free" in raw_plan:
            plan = "free"
        else:
            raise SaasWebhookError(f"Desteklenmeyen abonelik planı: {raw_plan[:40]}")
        new_quota = self.PLAN_QUOTAS[plan]
        now = datetime.now(UTC).isoformat(timespec="seconds")
        bucket = self._month_bucket()

        with self._connection() as conn:
            dup = conn.execute("SELECT 1 FROM saas_payments WHERE event_id=?", (event_id,)).fetchone()
            if dup is not None:
                return {"verified": True, "duplicate": True, "event_id": event_id, "provider": provider}
            user = conn.execute("SELECT user_id FROM saas_users WHERE email=?", (email,)).fetchone()
            if user is None:
                raise SaasWebhookError("Ödeme e-postasıyla eşleşen kayıtlı kullanıcı bulunamadı.")
            conn.execute(
                "UPDATE saas_users SET plan=?, monthly_quota=?, used_quota=0, quota_month=?, updated_at=? WHERE email=?",
                (plan, new_quota, bucket, now, email),
            )
            conn.execute(
                "INSERT INTO saas_payments VALUES(?,?,?,?,?,?)",
                (event_id, provider, email, plan, raw_body[:16_000], now),
            )
        return {
            "verified": True,
            "duplicate": False,
            "provider": provider,
            "event_id": event_id,
            "email": email,
            "activated_plan": plan,
            "monthly_quota": new_quota,
        }
