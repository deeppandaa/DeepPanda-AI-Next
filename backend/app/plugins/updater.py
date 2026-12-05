"""Ed25519-signed release update verification & remote check plugin (`updater`).

Ported and hardened from legacy DeepPanda `UpdateService`:
- Verifies Ed25519-signed `update-manifest.json` envelopes (`format=1`)
- Enforces HTTPS + public-IP SSRF checks on remote manifest URLs
- Compares semantic release versions against current runtime version (`APP_VERSION`)
- Verifies local installer SHA-256 and byte length against a verified manifest
"""

from __future__ import annotations

import base64
from functools import partial
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import socket
import urllib.parse
from typing import Any, ClassVar

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import httpx

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)

APP_VERSION = "1.3.3"
UPDATE_MANIFEST_FORMAT = 1


class UpdaterApprovalRequired(Exception):
    pass


class UpdaterValidationError(ValueError):
    pass


def _b64url_decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded)


def parse_semver_tuple(value: str) -> tuple[int, ...]:
    cleaned = str(value or "").strip().lstrip("vV")
    parts = cleaned.split(".")
    if not parts or len(parts) > 4 or any(not p.isdigit() for p in parts):
        raise UpdaterValidationError(f"Invalid semantic version: {value!r}")
    return tuple(int(p) for p in parts)


def _validate_https_public_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise UpdaterValidationError("Update manifest URL must use https:// with a valid hostname.")
    if parsed.username or parsed.password:
        raise UpdaterValidationError("Credentials in update manifest URL are forbidden.")
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UpdaterValidationError(f"Could not resolve update host {host!r}: {exc}") from exc
    if not infos:
        raise UpdaterValidationError(f"Update host {host!r} resolved to no addresses.")
    for info in infos:
        ip_obj = ipaddress.ip_address(info[4][0])
        if not ip_obj.is_global:
            raise UpdaterValidationError(f"Refusing non-public IP address for update host: {ip_obj}")
    return parsed.geturl()


class UpdaterPlugin:
    manifest = PluginManifest(
        plugin_id="updater",
        display_name="Signed Release Updater",
        description="Ed25519 imzalı update-manifest.json doğrulaması, HTTPS güncelleme kontrolü ve kurulum SHA-256 bütünlük denetimi.",
        actions=("status", "verify_manifest", "check_remote", "verify_installer_file", "configure"),
    )

    DEFAULT_PUBLIC_KEY_B64: ClassVar[str] = "lPCAhbjRtXc3Iw9wfWLmPw9zDq5bCE3Dni0Z4YVC/k8="
    MAX_MANIFEST_BYTES: ClassVar[int] = 1024 * 1024

    def __init__(
        self,
        config_path: str | Path | None = None,
        public_key_b64: str = "",
        current_version: str = APP_VERSION,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        data_root = resolve_ai_data_dir()
        self.config_path = Path(config_path or (data_root / "updater_config.json")).expanduser().resolve()
        self.current_version = current_version
        self._explicit_pub_b64 = public_key_b64
        self.transport = transport

    def _load_config(self) -> dict[str, Any]:
        if not self.config_path.is_file():
            return {}
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _active_public_key_b64(self) -> str:
        if self._explicit_pub_b64.strip():
            return self._explicit_pub_b64.strip()
        env_key = os.getenv("DEEPPANDA_UPDATE_PUBLIC_KEY_B64", "").strip()
        if env_key:
            return env_key
        cfg = self._load_config()
        if isinstance(cfg.get("public_key_b64"), str) and cfg["public_key_b64"].strip():
            return cfg["public_key_b64"].strip()
        return self.DEFAULT_PUBLIC_KEY_B64

    def _public_key(self, override_b64: str | None = None) -> Ed25519PublicKey:
        raw_b64 = (override_b64 or self._active_public_key_b64()).strip()
        try:
            raw = base64.b64decode(raw_b64, validate=True)
            return Ed25519PublicKey.from_public_bytes(raw)
        except Exception as exc:
            raise UpdaterValidationError(f"Invalid Ed25519 update public key: {exc}") from exc

    def verify_manifest_document(
        self,
        document: dict[str, Any],
        public_key_b64: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(document, dict):
            raise UpdaterValidationError("Manifest document must be a JSON object.")
        payload_b64 = document.get("payload")
        sig_b64 = document.get("signature")
        if not isinstance(payload_b64, str) or not isinstance(sig_b64, str):
            raise UpdaterValidationError("Signed manifest requires string 'payload' and 'signature' fields.")
        if len(payload_b64) > self.MAX_MANIFEST_BYTES or len(sig_b64) > 512:
            raise UpdaterValidationError("Signed manifest exceeds size bounds.")

        pub = self._public_key(public_key_b64)
        try:
            payload_bytes = _b64url_decode(payload_b64)
            sig_bytes = _b64url_decode(sig_b64)
            pub.verify(sig_bytes, payload_bytes)
        except (InvalidSignature, ValueError) as exc:
            return {"valid": False, "signature_valid": False, "message": f"Güncelleme manifest imzası geçersiz: {exc}"}

        try:
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return {"valid": False, "signature_valid": True, "message": f"Manifest JSON okunamadı: {exc}"}

        if not isinstance(payload, dict) or payload.get("format") != UPDATE_MANIFEST_FORMAT:
            return {"valid": False, "signature_valid": True, "message": "Desteklenmeyen güncelleme manifest formatı."}

        desktop = payload.get("desktop")
        if not isinstance(desktop, dict):
            return {"valid": False, "signature_valid": True, "message": "Manifest içinde 'desktop' alanı eksik."}
        for req_key in ("version", "url", "sha256", "size"):
            if req_key not in desktop:
                return {"valid": False, "signature_valid": True, "message": f"Manifest desktop.{req_key} alanı eksik."}

        sha = str(desktop["sha256"]).strip().lower()
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            return {"valid": False, "signature_valid": True, "message": "Manifest desktop.sha256 geçersiz."}

        dl_url = str(desktop["url"]).strip()
        if not dl_url.lower().startswith("https://"):
            return {"valid": False, "signature_valid": True, "message": "İndirme adresi https:// kullanmalıdır."}

        latest_ver = str(desktop["version"]).strip()
        latest_tuple = parse_semver_tuple(latest_ver)
        current_tuple = parse_semver_tuple(self.current_version)
        update_available = latest_tuple > current_tuple

        return {
            "valid": True,
            "signature_valid": True,
            "current_version": self.current_version,
            "latest_version": latest_ver,
            "update_available": update_available,
            "mandatory": bool(payload.get("mandatory", False)),
            "channel": str(payload.get("channel") or "stable"),
            "manifest": payload,
        }

    def _verify_local_file(self, payload: dict[str, Any]) -> dict[str, Any]:
        file_path_raw = payload.get("file_path")
        expected_sha = str(payload.get("expected_sha256") or "").strip().lower()
        expected_size = payload.get("expected_size")
        if not isinstance(file_path_raw, str) or not file_path_raw.strip():
            raise UpdaterValidationError("file_path is required.")
        if len(expected_sha) != 64 or any(c not in "0123456789abcdef" for c in expected_sha):
            raise UpdaterValidationError("expected_sha256 must be 64 hex characters.")

        target = Path(file_path_raw).expanduser().resolve()
        if not target.is_file() or target.suffix.lower() != ".exe":
            raise UpdaterValidationError("file_path must point to an existing .exe file.")

        digest = hashlib.sha256()
        total = 0
        with target.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                total += len(chunk)
                digest.update(chunk)
        actual_sha = digest.hexdigest().lower()
        size_ok = expected_size is None or int(expected_size) == total
        sha_ok = actual_sha == expected_sha
        return {
            "verified": sha_ok and size_ok,
            "file_path": str(target),
            "actual_sha256": actual_sha,
            "actual_size": total,
            "sha256_match": sha_ok,
            "size_match": size_ok,
        }

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            cfg = self._load_config()
            return {
                "current_version": self.current_version,
                "manifest_url": cfg.get("manifest_url") or os.getenv("DEEPPANDA_UPDATE_MANIFEST_URL", ""),
                "channel": cfg.get("channel", "stable"),
                "public_key_configured": bool(self._active_public_key_b64()),
            }

        if action == "verify_manifest":
            doc = payload.get("manifest_document")
            pub = payload.get("public_key_b64")
            if not isinstance(doc, dict):
                raise UpdaterValidationError("manifest_document must be a JSON object.")
            if pub is not None and not isinstance(pub, str):
                raise UpdaterValidationError("public_key_b64 must be a string.")
            return self.verify_manifest_document(doc, pub)

        if action == "verify_installer_file":
            return await run_thread(partial(self._verify_local_file, payload), logger)

        if action == "configure":
            if payload.get("approved") is not True:
                raise UpdaterApprovalRequired("Updating manifest settings requires approved=true.")
            cfg = self._load_config()
            manifest_url = payload.get("manifest_url")
            if manifest_url is not None:
                if not isinstance(manifest_url, str):
                    raise UpdaterValidationError("manifest_url must be a string.")
                clean_url = manifest_url.strip()
                if clean_url:
                    parsed = urllib.parse.urlparse(clean_url)
                    if parsed.scheme.lower() != "https" or not parsed.hostname:
                        raise UpdaterValidationError("manifest_url must start with https://")
                cfg["manifest_url"] = clean_url
            pub_b64 = payload.get("public_key_b64")
            if pub_b64 is not None:
                if not isinstance(pub_b64, str):
                    raise UpdaterValidationError("public_key_b64 must be a string.")
                if pub_b64.strip():
                    self._public_key(pub_b64.strip())
                cfg["public_key_b64"] = pub_b64.strip()
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            return {"status": "configured", "manifest_url": cfg.get("manifest_url", "")}

        if action == "check_remote":
            cfg = self._load_config()
            raw_url = str(payload.get("manifest_url") or cfg.get("manifest_url") or os.getenv("DEEPPANDA_UPDATE_MANIFEST_URL", "")).strip()
            if not raw_url:
                raise UpdaterValidationError("manifest_url is not configured.")
            if self.transport is None:
                checked_url = await run_thread(partial(_validate_https_public_url, raw_url), logger)
            else:
                if not raw_url.lower().startswith("https://"):
                    raise UpdaterValidationError("manifest_url must use https://.")
                checked_url = raw_url

            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=10.0,
                follow_redirects=False,
            ) as client:
                resp = await client.get(checked_url, headers={"Accept": "application/json"})
                resp.raise_for_status()
                if len(resp.content) > self.MAX_MANIFEST_BYTES:
                    raise UpdaterValidationError("Remote update manifest exceeds 1 MiB limit.")
                doc = resp.json()
            pub_override = payload.get("public_key_b64") if isinstance(payload.get("public_key_b64"), str) else None
            return self.verify_manifest_document(doc, pub_override)

        raise ValueError(f"Unsupported updater action: {action}")
