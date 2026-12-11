"""DeepPanda AI Next — Ed25519 (VANA1) Lisans Üreteci (Admin Keygen).

Bu araç, DeepPanda AI Next ürününün lisanslarını üretmek, doğrulamak ve anahtar çiftlerini
yönetmek için geliştirilmiştir.
"""

from __future__ import annotations

import argparse
import base64
import csv
from datetime import datetime, timezone
import json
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
except ImportError:
    print("HATA: 'cryptography' paketi gerekli. pip install cryptography çalıştırın.", file=sys.stderr)
    sys.exit(1)

PREFIX = "VANA1"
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

    payload: dict[str, Any] = {
        "version": 1,
        "machine_id": norm_id,
        "plan": plan,
        "issued_at": round(now, 2),
        "expires_at": round(expires_at, 2),
        "customer": str(customer).strip()[:200],
        "license_id": license_id or f"dp-{uuid.uuid4().hex[:12]}",
    }

    payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signature = priv.sign(payload_json)

    payload_part = b64url_encode(payload_json)
    sig_part = b64url_encode(signature)

    return f"{PREFIX}.{payload_part}.{sig_part}"


def verify_license_string(license_key: str, public_key_b64: str) -> dict[str, Any]:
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

    if not isinstance(payload, dict) or payload.get("version") != 1:
        return {"valid": False, "signature_valid": False, "message": "Desteklenmeyen lisans şeması sürümü."}
    try:
        expires_at = float(payload.get("expires_at", 0))
    except (TypeError, ValueError):
        return {"valid": False, "signature_valid": False, "message": "Lisans bitiş zamanı geçersiz."}
    expired = time.time() > expires_at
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
    """Issue a replacement VANA1 license bound to a new machine_id WITHOUT extending expiry."""
    priv = load_private_key(private_key_path)
    pub_raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")

    verified = verify_license_string(existing_license_key, pub_b64)
    if not verified.get("signature_valid"):
        raise ValueError(verified.get("message") or "Eski lisans mevcut vendor anahtarıyla doğrulanamadı.")
    original = verified.get("payload")
    if not isinstance(original, dict):
        raise ValueError("Eski lisans gövdesi geçersiz.")

    current_ts = float(time.time() if now is None else now)
    issued_at = int(original.get("issued_at", 0))
    expires_at = int(original.get("expires_at", 0))
    if expires_at <= current_ts:
        raise ValueError("Süresi dolmuş lisans yeni cihaza transfer edilemez.")

    plan = str(original.get("plan") or "")
    if plan not in PLAN_DURATIONS:
        raise ValueError(f"Desteklenmeyen plan: {plan!r}")
    if expires_at <= issued_at or expires_at > issued_at + PLAN_DURATIONS[plan] + 120:
        raise ValueError("Eski lisansın geçerlilik süresi plan sınırlarıyla uyuşmuyor.")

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
    sub_issue.add_argument("--key-path", type=Path, default=None, help="Özel anahtar (PEM) dosya yolu")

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
            )
            print("\n=== LİSANS ANAHTARI BAŞARIYLA ÜRETİLDİ ===")
            print(f"Müşteri:   {args.customer}")
            print(f"Plan:      {args.plan}")
            print(f"Anahtar:\n{lic}\n")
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
