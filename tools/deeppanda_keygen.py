"""DeepPanda AI Next — Ed25519 (VANA1) Lisans Üreteci (Admin Keygen).

Bu araç, DeepPanda AI Next ürününün lisanslarını üretmek, doğrulamak ve anahtar çiftlerini
yönetmek için geliştirilmiştir.
"""

from __future__ import annotations

import argparse
import base64
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
        Ed25519PublicKey,
    )
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    print("HATA: 'cryptography' paketi gerekli. pip install cryptography çalıştırın.", file=sys.stderr)
    sys.exit(1)

PREFIX = "VANA1"
DPLIC_PREFIX = "DPENC1"
DEFAULT_PUBLIC_KEY_B64 = "QxmwT3iyKal0VRlYPil0yVrizvSwm6EWVVd3YcOgSec="
UNIVERSAL_MACHINE_ID = "0" * 64
PLAN_DURATIONS: dict[str, int] = {
    "monthly": 30 * 24 * 60 * 60,
    "quarterly": 90 * 24 * 60 * 60,
    "annual": 365 * 24 * 60 * 60,
    "biennial": 730 * 24 * 60 * 60,
    "2year": 730 * 24 * 60 * 60,
    "triennial": 1095 * 24 * 60 * 60,
    "3year": 1095 * 24 * 60 * 60,
    "lifetime": 100 * 365 * 24 * 60 * 60,
}
PLAN_QUOTAS: dict[str, tuple[int, int]] = {
    "monthly": (5_000, 2),
    "quarterly": (20_000, 3),
    "annual": (100_000, 5),
    "biennial": (500_000, 10),
    "2year": (500_000, 10),
    "triennial": (1_000_000, 10),
    "3year": (1_000_000, 10),
    "lifetime": (1_000_000, 10),
}
PLAN_TRACKING_LIMITS: dict[str, tuple[int, int | None]] = {
    "monthly": (500, 5_000),
    "quarterly": (1_500, 60_000),
    "annual": (5_000, 1_200_000),
    "biennial": (25_000, 12_000_000),
    "2year": (25_000, 12_000_000),
    "triennial": (50_000, 36_000_000),
    "3year": (50_000, 36_000_000),
    "lifetime": (50_000, None),
}

DEFAULT_KEYS_DIR = Path(__file__).resolve().parent / "license_admin"


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def b64url_decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded)


def normalize_machine_id(identifier: str) -> str:
    raw = str(identifier or "").strip()
    if raw.lower() in {"universal", "evrensel", "*"}:
        return UNIVERSAL_MACHINE_ID
    cleaned = raw.replace("-", "").replace(" ", "").strip().upper()
    if len(cleaned) != 64 or any(c not in "0123456789ABCDEF" for c in cleaned):
        raise ValueError(f"Geçersiz Machine ID / Kurulum Kimliği: '{identifier}'. 64 karakterli onaltılık (HEX) olmalıdır.")
    return cleaned


def generate_keypair(output_dir: Path | None = None) -> tuple[str, str, Path, Path]:
    output_dir = output_dir or DEFAULT_KEYS_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    priv_path = output_dir / "license_private_key.pem"
    pub_path = output_dir / "license_public_key.pem"

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    priv_path.write_bytes(priv_pem)
    pub_path.write_bytes(pub_pem)

    raw_pub_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(raw_pub_bytes).decode("utf-8")

    raw_priv_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    priv_b64 = base64.b64encode(raw_priv_bytes).decode("utf-8")

    return priv_b64, pub_b64, priv_path, pub_path


def load_private_key(key_source: str | Path | None = None) -> Ed25519PrivateKey:
    # 1. Ortam değişkeni kontrolü (Base64 raw veya PEM)
    env_key = os.getenv("LICENSE_PRIVATE_KEY_B64")
    if env_key and not key_source:
        try:
            raw = base64.b64decode(env_key.strip())
            return Ed25519PrivateKey.from_private_bytes(raw)
        except (ValueError, TypeError):
            raw = b""

    # 2. Dosya yolu kontrolü
    if key_source:
        path = Path(key_source)
    else:
        path = DEFAULT_KEYS_DIR / "license_private_key.pem"
        if not path.is_file():
            b64_file = DEFAULT_KEYS_DIR / "license_private_key.b64"
            if b64_file.is_file():
                path = b64_file

    if not path.is_file():
        raise FileNotFoundError(f"Özel anahtar dosyası bulunamadı: {path}. Önce 'init-keys' çalıştırın.")

    content = path.read_bytes()
    if b"BEGIN PRIVATE KEY" in content:
        return serialization.load_pem_private_key(content, password=None)  # type: ignore[return-value]
    # Raw 32 bytes
    if len(content) == 32:
        return Ed25519PrivateKey.from_private_bytes(content)
    # Base64 decoded
    decoded = base64.b64decode(content.strip())
    return Ed25519PrivateKey.from_private_bytes(decoded)


def issue_license(
    machine_id: str,
    customer: str,
    plan: str = "annual",
    private_key: Ed25519PrivateKey | None = None,
    private_key_path: Path | None = None,
    issued_at: float | None = None,
    license_id: str | None = None,
    custom_days: int | None = None,
    monthly_limit: int | None = None,
    daily_limit: int | None = None,
    max_devices: int | None = None,
    total_limit: int | None = None,
) -> str:
    if plan not in PLAN_DURATIONS:
        raise ValueError(f"Bilinmeyen plan: {plan}. Geçerli planlar: {list(PLAN_DURATIONS.keys())}")

    norm_id = normalize_machine_id(machine_id)
    priv = private_key or load_private_key(private_key_path)

    now = issued_at if issued_at is not None else time.time()
    max_duration = PLAN_DURATIONS[plan]
    if custom_days is not None:
        max_days = max_duration // 86400
        if not 1 <= int(custom_days) <= max_days:
            raise ValueError(f"Özel gün sayısı '{plan}' planı için 1 ile {max_days} arasında olmalıdır.")
        duration = int(custom_days) * 86400
    else:
        duration = max_duration
    expires_at = now + duration

    default_monthly, default_devices = PLAN_QUOTAS[plan]
    default_daily, default_total = PLAN_TRACKING_LIMITS[plan]
    eff_monthly = default_monthly if monthly_limit is None else int(monthly_limit)
    eff_daily = default_daily if daily_limit is None else int(daily_limit)
    eff_devices = default_devices if max_devices is None else int(max_devices)
    eff_total = default_total if total_limit is None else int(total_limit)
    if eff_monthly <= 0 or eff_daily <= 0 or eff_devices <= 0 or (eff_total is not None and eff_total <= 0):
        raise ValueError("Takip kotaları (aylık/günlük/toplam/cihaz) pozitif tam sayı olmalıdır.")

    payload: dict[str, Any] = {
        "version": 1,
        "machine_id": norm_id,
        "plan": plan,
        "issued_at": round(now, 2),
        "expires_at": round(expires_at, 2),
        "customer": str(customer).strip()[:200],
        "license_id": license_id or f"dp-{uuid.uuid4().hex[:12]}",
        "monthly_limit": eff_monthly,
        "daily_limit": eff_daily,
        "max_devices": eff_devices,
        "tracking_mode": "universal_per_install" if norm_id == UNIVERSAL_MACHINE_ID else "machine_locked",
    }
    if eff_total is not None:
        payload["total_limit"] = eff_total

    payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signature = priv.sign(payload_json)

    payload_part = b64url_encode(payload_json)
    sig_part = b64url_encode(signature)

    return f"{PREFIX}.{payload_part}.{sig_part}"


def _dplic_aead_key(public_key_b64: str) -> bytes:
    material = f"{public_key_b64}|dp-dplic-aes256-v1".encode("utf-8")
    return hashlib.sha256(material).digest()


def _pub_b64_from_priv(priv: Ed25519PrivateKey) -> str:
    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def wrap_dplic_container(
    vana1_key: str,
    *,
    public_key_b64: str | None = None,
    private_key: Ed25519PrivateKey | None = None,
    private_key_path: Path | None = None,
    bind_on_first_use: bool = True,
) -> str:
    """Wrap a signed VANA1 key inside an AES-256-GCM encrypted DPENC1 container for .dplic distribution."""
    pub_b64 = (public_key_b64 or "").strip()
    if not pub_b64:
        if private_key is not None:
            pub_b64 = _pub_b64_from_priv(private_key)
        else:
            try:
                pub_b64 = _pub_b64_from_priv(load_private_key(private_key_path))
            except Exception:
                pub_b64 = DEFAULT_PUBLIC_KEY_B64
    ver = verify_license_string(vana1_key, pub_b64)
    if not ver.get("signature_valid"):
        raise ValueError(ver.get("message") or "VANA1 anahtarı imzası geçersiz.")
    pl = ver["payload"]
    plan = str(pl.get("plan") or "annual")
    max_devices = int(pl.get("max_devices") or PLAN_QUOTAS.get(plan, (100_000, 1))[1])
    container: dict[str, Any] = {
        "format": DPLIC_PREFIX,
        "vana1_key": vana1_key.strip(),
        "license_id": str(pl.get("license_id") or ""),
        "max_devices": max_devices,
        "bind_on_first_use": bool(bind_on_first_use),
        "used": False,
        "used_status": "BEKLEMEDE",
        "used_count": 0,
        "bound_machines": [],
        "activations": [],
        "first_activated_at": None,
        "last_activated_at": None,
        "last_seen": None,
    }
    nonce = os.urandom(12)
    aes = AESGCM(_dplic_aead_key(pub_b64))
    raw = json.dumps(container, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct = aes.encrypt(nonce, raw, b"DPENC1")
    return f"{DPLIC_PREFIX}.{b64url_encode(nonce)}.{b64url_encode(ct)}"


def unwrap_dplic_container(token: str, public_key_b64: str) -> dict[str, Any]:
    parts = str(token or "").strip().split(".", 2)
    if len(parts) != 3 or parts[0] != DPLIC_PREFIX:
        raise ValueError("Geçersiz .dplic (DPENC1) biçimi.")
    nonce = b64url_decode(parts[1])
    ct = b64url_decode(parts[2])
    aes = AESGCM(_dplic_aead_key(public_key_b64.strip()))
    plain = aes.decrypt(nonce, ct, b"DPENC1")
    data = json.loads(plain.decode("utf-8"))
    if not isinstance(data, dict) or data.get("format") != DPLIC_PREFIX:
        raise ValueError("Geçersiz .dplic konteyner içeriği.")
    return data


def issue_license_file(
    output_path: Path,
    machine_id: str,
    customer: str,
    plan: str = "annual",
    *,
    private_key: Ed25519PrivateKey | None = None,
    private_key_path: Path | None = None,
    public_key_b64: str | None = None,
    issued_at: float | None = None,
    license_id: str | None = None,
    custom_days: int | None = None,
    monthly_limit: int | None = None,
    daily_limit: int | None = None,
    max_devices: int | None = None,
    total_limit: int | None = None,
    bind_on_first_use: bool = True,
) -> tuple[Path, str, str]:
    """Generate a VANA1 key and write its AES-256-GCM encrypted .dplic file."""
    priv = private_key or load_private_key(private_key_path)
    pub_b64 = (public_key_b64 or "").strip() or _pub_b64_from_priv(priv)
    vana1_key = issue_license(
        machine_id=machine_id,
        customer=customer,
        plan=plan,
        private_key=priv,
        issued_at=issued_at,
        license_id=license_id,
        custom_days=custom_days,
        monthly_limit=monthly_limit,
        daily_limit=daily_limit,
        max_devices=max_devices,
        total_limit=total_limit,
    )
    dplic_token = wrap_dplic_container(
        vana1_key,
        public_key_b64=pub_b64,
        private_key=priv,
        bind_on_first_use=bind_on_first_use,
    )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dplic_token, encoding="utf-8")
    return out, dplic_token, vana1_key


def verify_license_string(license_key: str, public_key_b64: str, now: float | None = None) -> dict[str, Any]:
    try:
        raw_pub = base64.b64decode(public_key_b64, validate=True)
        public_key = Ed25519PublicKey.from_public_bytes(raw_pub)
    except Exception as exc:  # noqa: BLE001
        return {"valid": False, "signature_valid": False, "message": f"Geçersiz genel anahtar: {exc}"}

    parts = license_key.strip().split(".", 2)
    if len(parts) != 3 or parts[0] != PREFIX:
        return {"valid": False, "signature_valid": False, "message": "Geçersiz lisans biçimi veya önek."}

    try:
        payload_bytes = b64url_decode(parts[1])
        sig_bytes = b64url_decode(parts[2])
        public_key.verify(sig_bytes, payload_bytes)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"valid": False, "signature_valid": False, "message": f"İmza doğrulanamadı: {exc}"}

    raw_ver = payload.get("version") if isinstance(payload, dict) else None
    if not isinstance(payload, dict) or isinstance(raw_ver, bool) or raw_ver not in {1, 2}:
        return {"valid": False, "signature_valid": False, "message": "Desteklenmeyen lisans şeması sürümü."}
    plan = str(payload.get("plan", ""))
    if plan not in PLAN_DURATIONS:
        return {"valid": False, "signature_valid": True, "message": "Geçersiz lisans planı.", "payload": payload}
    try:
        raw_iss = payload.get("issued_at")
        raw_exp = payload.get("expires_at")
        if raw_iss is None or raw_exp is None or isinstance(raw_iss, bool) or isinstance(raw_exp, bool):
            raise ValueError("bool/missing timestamp")
        issued_at = float(raw_iss)
        expires_at = float(raw_exp)
        if not (math.isfinite(issued_at) and math.isfinite(expires_at) and issued_at >= 0):
            raise ValueError("non-finite")
        if expires_at <= issued_at or expires_at > issued_at + PLAN_DURATIONS[plan] + 60:
            raise ValueError("plan bounds mismatch")
    except (TypeError, ValueError, OverflowError):
        return {"valid": False, "signature_valid": True, "message": "Lisans tarihleri plan sınırlarıyla uyuşmuyor.", "payload": payload}
    current = float(time.time() if now is None else now)
    if current + 86400 < issued_at:
        return {
            "valid": False,
            "signature_valid": True,
            "clock_rollback": True,
            "message": "Sistem saati lisans düzenlenme tarihinden geride.",
            "payload": payload,
        }
    expired = current > expires_at
    if expired:
        return {
            "valid": False,
            "signature_valid": True,
            "expired": True,
            "message": "Lisans süresi dolmuş.",
            "payload": payload,
        }
    return {"valid": True, "signature_valid": True, "expired": False, "payload": payload}


def transfer_license(
    existing_license_key: str,
    new_machine_id: str,
    *,
    private_key_path: str | Path | None = None,
    expected_old_machine_id: str | None = None,
    reason: str = "Onaylanan cihaz değişikliği",
    audit_csv_path: Path | None = None,
    now: float | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Issue a replacement VANA1 license bound to a new machine_id WITHOUT extending expiry or exceeding max transfer seats."""
    priv = load_private_key(private_key_path)
    pub_raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")

    current_ts = float(time.time() if now is None else now)
    verified = verify_license_string(existing_license_key, pub_b64, now=current_ts)
    if not verified.get("signature_valid"):
        raise ValueError(verified.get("message") or "Eski lisans mevcut vendor anahtarıyla doğrulanamadı.")
    original = verified.get("payload")
    if not isinstance(original, dict):
        raise ValueError("Eski lisans gövdesi geçersiz.")

    issued_at = int(original.get("issued_at", 0))
    expires_at = int(original.get("expires_at", 0))
    if expires_at <= current_ts:
        raise ValueError("Süresi dolmuş lisans yeni cihaza transfer edilemez.")

    plan = str(original.get("plan") or "")
    if plan not in PLAN_DURATIONS:
        raise ValueError(f"Desteklenmeyen plan: {plan!r}")
    if expires_at <= issued_at or expires_at > issued_at + PLAN_DURATIONS[plan] + 120:
        raise ValueError("Eski lisansın geçerlilik süresi plan sınırlarıyla uyuşmuyor.")

    default_max_devices = PLAN_QUOTAS[plan][1]
    max_transfers = int(original.get("max_devices") or default_max_devices)
    prev_transfers = int(original.get("transfer_count") or 0)
    if prev_transfers >= max_transfers:
        raise ValueError(f"Bu lisansın maksimum cihaz transfer hakkı doldu ({prev_transfers}/{max_transfers}).")

    old_mid = normalize_machine_id(str(original.get("machine_id") or ""))
    if expected_old_machine_id:
        expected_norm = normalize_machine_id(expected_old_machine_id)
        if old_mid != expected_norm:
            raise ValueError("Eski kurulum kimliği lisans içindeki kimlikle eşleşmiyor.")

    new_mid = normalize_machine_id(new_machine_id)
    if new_mid == UNIVERSAL_MACHINE_ID:
        raise ValueError("Cihaz transferi evrensel (universal) anahtara dönüştürülemez.")
    if new_mid == old_mid:
        raise ValueError("Yeni kurulum kimliği eski kurulum kimliğinden farklı olmalıdır.")

    new_payload: dict[str, Any] = {
        **original,
        "license_id": uuid.uuid4().hex,
        "machine_id": new_mid,
        "transferred_from_license_id": str(original.get("license_id") or ""),
        "transfer_count": prev_transfers + 1,
        "tracking_mode": "machine_locked",
    }
    raw_json = json.dumps(new_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig = priv.sign(raw_json)
    replacement_key = f"{PREFIX}.{b64url_encode(raw_json)}.{b64url_encode(sig)}"

    csv_target = audit_csv_path or (DEFAULT_KEYS_DIR / "records" / "license_transfers.csv")
    csv_target.parent.mkdir(parents=True, exist_ok=True)
    write_header = not csv_target.exists()
    with csv_target.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        if write_header:
            writer.writerow(
                [
                    "transferred_utc",
                    "customer",
                    "plan",
                    "old_license_id",
                    "new_license_id",
                    "old_machine_id",
                    "new_machine_id",
                    "expires_at",
                    "reason",
                ]
            )
        writer.writerow(
            [
                datetime.now(timezone.utc).isoformat(),
                str(original.get("customer") or ""),
                plan,
                str(original.get("license_id") or ""),
                new_payload["license_id"],
                old_mid,
                new_mid,
                expires_at,
                reason.strip(),
            ]
        )

    return replacement_key, new_payload, original


def main() -> None:
    parser = argparse.ArgumentParser(description="DeepPanda AI Next — Lisans Üreteci (Keygen)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # init-keys
    sub_init = subparsers.add_parser("init-keys", help="Yeni bir Ed25519 anahtar çifti üretir")
    sub_init.add_argument("--out-dir", type=Path, default=None, help="Anahtarların kaydedileceği dizin")
    sub_init.add_argument("--show-private", action="store_true", help="Özel anahtarın Base64 değerini terminale yazdır")

    # issue
    sub_issue = subparsers.add_parser("issue", help="Belirtilen makine için imzalı lisans üretir")
    sub_issue.add_argument("--machine-id", required=True, help="Müşterinin Kurulum Kimliği (Installation ID / 64 Hex)")
    sub_issue.add_argument("--customer", required=True, help="Müşteri adı veya e-posta adresi")
    sub_issue.add_argument("--plan", choices=list(PLAN_DURATIONS.keys()), default="annual", help="Lisans süresi")
    sub_issue.add_argument("--days", type=int, default=None, help="Opsiyonel özel geçerlilik günü")
    sub_issue.add_argument("--monthly-limit", type=int, default=None, help="İmzalı aylık çevrimdışı istek kotası")
    sub_issue.add_argument("--daily-limit", type=int, default=None, help="İmzalı günlük çevrimdışı hız/istek sınırı")
    sub_issue.add_argument("--total-limit", type=int, default=None, help="İmzalı toplam ömür boyu istek sınırı")
    sub_issue.add_argument("--max-devices", type=int, default=None, help="İmzalı maksimum cihaz/transfer hakkı")
    sub_issue.add_argument("--out-dplic", type=Path, default=None, help="Ayrıca şifreli .dplic dosyası olarak kaydet")
    sub_issue.add_argument("--key-path", type=Path, default=None, help="Özel anahtar (PEM) dosya yolu")

    # inspect-file
    sub_inspect = subparsers.add_parser("inspect-file", help="Şifreli .dplic dosyasının kullanım/cihaz sayacını ve imzasını inceler")
    sub_inspect.add_argument("--file", type=Path, required=True, help="İncelenecek .dplic dosya yolu")
    sub_inspect.add_argument("--pub-key", required=False, help="Genel anahtar (Base64)")

    # verify
    sub_verify = subparsers.add_parser("verify", help="Üretilen lisans anahtarını doğrular")
    sub_verify.add_argument("--key", required=True, help="Doğrulanacak VANA1 lisans anahtarı")
    sub_verify.add_argument("--pub-key", required=False, help="Genel anahtar (Base64). Boşsa kod içindeki kullanılır")

    # transfer
    sub_transfer = subparsers.add_parser(
        "transfer",
        help="Mevcut geçerli lisansı bitiş süresini uzatmadan yeni Kurulum Kimliğine (cihaza) aktarır",
    )
    sub_transfer.add_argument("--old-key", required=True, help="Mevcut VANA1 lisans anahtarı veya .txt dosya yolu")
    sub_transfer.add_argument("--new-machine-id", required=True, help="Yeni cihazın 64 karakterli HEX Kurulum Kimliği")
    sub_transfer.add_argument("--old-machine-id", required=False, help="Opsiyonel eski Kurulum Kimliği doğrulaması")
    sub_transfer.add_argument("--reason", default="Onaylanan cihaz değişikliği", help="Denetim izi gerekçesi")
    sub_transfer.add_argument("--key-path", type=Path, default=None, help="Özel anahtar (PEM) dosya yolu")

    args = parser.parse_args()

    if args.command == "init-keys":
        priv_b64, pub_b64, priv_p, pub_p = generate_keypair(args.out_dir)
        print("=== YENİ ED25519 LİSANS ANAHTAR ÇİFTİ ÜRETİLDİ ===")
        print(f"Özel Anahtar Dosyası (GİZLİ TUTUN): {priv_p}")
        print(f"Genel Anahtar Dosyası:              {pub_p}")
        print("\n--- licensing.py veya .env için Genel Anahtar (Base64) ---")
        print(f"LICENSE_PUBLIC_KEY_B64={pub_b64}")
        if args.show_private:
            print("\n--- Sunucu/Admin Ortamı için Özel Anahtar (Base64) ---")
            print(f"LICENSE_PRIVATE_KEY_B64={priv_b64}")

    elif args.command == "issue":
        try:
            lic = issue_license(
                machine_id=args.machine_id,
                customer=args.customer,
                plan=args.plan,
                private_key_path=args.key_path,
                custom_days=args.days,
                monthly_limit=args.monthly_limit,
                daily_limit=args.daily_limit,
                max_devices=args.max_devices,
                total_limit=args.total_limit,
            )
            print("\n=== LİSANS ANAHTARI BAŞARIYLA ÜRETİLDİ ===")
            print(f"Müşteri:   {args.customer}")
            print(f"Plan:      {args.plan}")
            print(f"Anahtar:\n{lic}\n")
            if getattr(args, "out_dplic", None):
                priv = load_private_key(args.key_path)
                dplic_tok = wrap_dplic_container(lic, private_key=priv)
                Path(args.out_dplic).parent.mkdir(parents=True, exist_ok=True)
                Path(args.out_dplic).write_text(dplic_tok, encoding="utf-8")
                print(f"Şifreli .dplic Dosyası: {args.out_dplic}")
        except (OSError, ValueError, TypeError) as exc:
            print(f"HATA: Lisans üretilemedi: {exc}", file=sys.stderr)
            sys.exit(1)

    elif args.command == "verify":
        pub = args.pub_key or os.getenv("LICENSE_PUBLIC_KEY_B64")
        if not pub:
            pub_file = DEFAULT_KEYS_DIR / "license_public_key.pem"
            b64_file = DEFAULT_KEYS_DIR / "license_public_key.b64"
            if pub_file.is_file():
                key_obj = serialization.load_pem_public_key(pub_file.read_bytes())
                raw = key_obj.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)  # type: ignore[attr-defined]
                pub = base64.b64encode(raw).decode("utf-8")
            elif b64_file.is_file():
                pub = b64_file.read_text(encoding="utf-8").strip()
        if not pub:
            print("HATA: Genel anahtar bulunamadı. --pub-key belirtin.", file=sys.stderr)
            sys.exit(1)

        res = verify_license_string(args.key, pub)
        if res["valid"]:
            print("LISANS GEÇERLİ:")
            print(json.dumps(res["payload"], indent=2, ensure_ascii=False))
        else:
            print(f"GEÇERSİZ: {res['message']}", file=sys.stderr)
            sys.exit(1)

    elif args.command == "inspect-file":
        pub = args.pub_key or os.getenv("LICENSE_PUBLIC_KEY_B64") or DEFAULT_PUBLIC_KEY_B64
        try:
            raw_tok = Path(args.file).read_text(encoding="utf-8").strip()
            container = unwrap_dplic_container(raw_tok, pub)
            ver = verify_license_string(str(container.get("vana1_key") or ""), pub)
            print(json.dumps({"container": {k: v for k, v in container.items() if k != "vana1_key"}, "verification": ver}, indent=2, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            print(f"HATA: .dplic çözümlenemedi: {exc}", file=sys.stderr)
            sys.exit(1)

    elif args.command == "transfer":
        try:
            raw_old = str(args.old_key).strip()
            candidate_file = Path(raw_old)
            if not raw_old.startswith(f"{PREFIX}.") and candidate_file.is_file():
                raw_old = candidate_file.read_text(encoding="utf-8-sig").strip()
            new_key, new_payload, _ = transfer_license(
                raw_old,
                args.new_machine_id,
                private_key_path=args.key_path,
                expected_old_machine_id=args.old_machine_id,
                reason=args.reason,
            )
            print("\n=== KONTROLLÜ CİHAZ TRANSFERİ TAMAMLANDI ===")
            print(f"Müşteri:         {new_payload.get('customer')}")
            print(f"Plan:            {new_payload.get('plan')}")
            print(f"Yeni Cihaz ID:   {new_payload.get('machine_id')}")
            print(f"Korunan Bitiş:   {new_payload.get('expires_at')}")
            print(f"Yeni Anahtar:\n{new_key}\n")
        except (OSError, ValueError, TypeError) as exc:
            print(f"HATA: Cihaz transferi başarısız: {exc}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
