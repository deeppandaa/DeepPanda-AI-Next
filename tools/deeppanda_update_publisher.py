"""Vendor CLI & library for generating Ed25519-signed `update-manifest.json` releases.

Ported and modernized from legacy `DeepPandaUpdatePublisher`:
- `init-keys`: Creates Ed25519 update signing keypair in `tools/license_admin/` (gitignored)
- `sign-manifest`: Hashes `DeepPanda-Setup.exe` (SHA-256 + byte size) and produces signed `update-manifest.json`
- `verify-manifest`: Offline verification of a signed `update-manifest.json`
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

DEFAULT_ADMIN_DIR = Path(__file__).resolve().parent / "license_admin"
UPDATE_MANIFEST_FORMAT = 1


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def generate_update_keypair(out_dir: Path | None = None) -> tuple[str, Path, Path]:
    target_dir = (out_dir or DEFAULT_ADMIN_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    priv_path = target_dir / "update_private_key.pem"
    pub_path = target_dir / "update_public_key.pem"

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()

    priv_path.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_path.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    pub_b64 = base64.b64encode(
        pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode("ascii")
    return pub_b64, priv_path, pub_path


def build_signed_update_manifest(
    *,
    private_key_path: Path,
    installer_path: Path,
    version: str,
    download_url: str,
    channel: str = "stable",
    mandatory: bool = False,
    release_notes: str = "",
) -> dict[str, Any]:
    if not download_url.lower().startswith("https://"):
        raise ValueError("download_url must start with https://")
    target_exe = installer_path.resolve()
    if not target_exe.is_file():
        raise FileNotFoundError(f"Installer file not found: {target_exe}")

    priv = serialization.load_pem_private_key(private_key_path.read_bytes(), password=None)
    if not isinstance(priv, Ed25519PrivateKey):
        raise ValueError("Private key must be an Ed25519 PEM key.")

    payload: dict[str, Any] = {
        "format": UPDATE_MANIFEST_FORMAT,
        "published_utc": datetime.now(UTC).isoformat(),
        "channel": channel,
        "mandatory": bool(mandatory),
        "release_notes": release_notes,
        "desktop": {
            "version": version.strip().lstrip("vV"),
            "url": download_url.strip(),
            "sha256": _sha256_file(target_exe),
            "size": target_exe.stat().st_size,
        },
    }
    raw_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signature = priv.sign(raw_payload)
    return {
        "payload": _b64url_encode(raw_payload),
        "signature": _b64url_encode(signature),
    }


def verify_signed_update_manifest(document: dict[str, Any], public_key_b64: str) -> dict[str, Any]:
    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64.strip(), validate=True))
    payload_bytes = _b64url_decode(str(document["payload"]))
    sig_bytes = _b64url_decode(str(document["signature"]))
    pub.verify(sig_bytes, payload_bytes)
    return json.loads(payload_bytes.decode("utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeepPanda Ed25519 Signed Update Manifest Publisher")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-keys", help="Generate Ed25519 update signing keys.")
    p_init.add_argument("--out-dir", type=Path, default=None)

    p_sign = sub.add_parser("sign-manifest", help="Sign DeepPanda-Setup.exe into update-manifest.json.")
    p_sign.add_argument("--key-path", type=Path, default=DEFAULT_ADMIN_DIR / "update_private_key.pem")
    p_sign.add_argument("--installer", type=Path, default=Path("dist/DeepPanda-Setup.exe"))
    p_sign.add_argument("--version", required=True)
    p_sign.add_argument("--download-url", required=True, help="HTTPS download URL for the Setup.exe.")
    p_sign.add_argument("--channel", default="stable")
    p_sign.add_argument("--mandatory", action="store_true")
    p_sign.add_argument("--notes", default="")
    p_sign.add_argument("--output", type=Path, default=Path("dist/update-manifest.json"))

    p_verify = sub.add_parser("verify-manifest", help="Verify a signed update-manifest.json.")
    p_verify.add_argument("--manifest", type=Path, required=True)
    p_verify.add_argument("--pub-key-b64", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "init-keys":
            pub_b64, priv_p, pub_p = generate_update_keypair(args.out_dir)
            print(f"Private key (KEEP SECRET): {priv_p}")
            print(f"Public key:                {pub_p}")
            print(f"DEEPPANDA_UPDATE_PUBLIC_KEY_B64={pub_b64}")
            return 0
        if args.command == "sign-manifest":
            doc = build_signed_update_manifest(
                private_key_path=args.key_path,
                installer_path=args.installer,
                version=args.version,
                download_url=args.download_url,
                channel=args.channel,
                mandatory=args.mandatory,
                release_notes=args.notes,
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            print(f"Signed manifest written to: {args.output}")
            return 0
        doc = json.loads(args.manifest.read_text(encoding="utf-8"))
        decoded = verify_signed_update_manifest(doc, args.pub_key_b64)
        print(json.dumps(decoded, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
