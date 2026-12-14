"""Ed25519-signed release update verification & remote check plugin (`updater`).

Ported and hardened from legacy DeepPanda `UpdateService`:
- Verifies Ed25519-signed `update-manifest.json` envelopes (`format=1`)
- Enforces HTTPS + public-IP SSRF checks on remote manifest URLs
- Compares semantic release versions against current runtime version (`APP_VERSION`)
- Verifies local installer SHA-256 and byte length against a verified manifest
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import urllib.parse
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

import httpx
from app.data_paths import resolve_ai_data_dir
from app.native_brain_core import native_brain_data_dir, resolve_gpu_worker_python
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

logger = logging.getLogger(__name__)

APP_VERSION = "2.1.8"
UPDATE_MANIFEST_FORMAT = 1

PUBLIC_GITHUB_RELEASE_API = (
    "https://api.github.com/repos/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/latest"
)
PUBLIC_YANDEX_API_URL = (
    "https://cloud-api.yandex.net/v1/disk/public/resources"
    "?public_key=https%3A%2F%2Fdisk.yandex.com.tr%2Fd%2Fsq0NBiS1dJ-ctg&limit=25"
)
PUBLIC_PORTAL_BENCHMARKS_URL = (
    "https://deeppandaa.github.io/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/benchmarks.json"
)
PUBLIC_RELEASE_PAGE_URL = (
    "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/latest"
)
PUBLIC_PORTAL_URL = (
    "https://deeppandaa.github.io/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/"
    "?ydisk=https%3A%2F%2Fdisk.yandex.com.tr%2Fd%2Fsq0NBiS1dJ-ctg"
)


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
        display_name="Signed Release Updater & Onboarding",
        description="Ed25519 imzalı update-manifest.json doğrulaması, SSRF korumalı SHA-256 güncelleme indirme/hazırlama ve ilk kurulum sihirbazı durumu.",
        actions=(
            "status",
            "verify_manifest",
            "check_remote",
            "check_public_release",
            "verify_installer_file",
            "configure",
            "onboarding_status",
            "download_and_stage_update",
            "download_public_update",
            "apply_staged_update",
        ),
    )

    DEFAULT_PUBLIC_KEY_B64: ClassVar[str] = "lPCAhbjRtXc3Iw9wfWLmPw9zDq5bCE3Dni0Z4YVC/k8="
    MAX_MANIFEST_BYTES: ClassVar[int] = 1024 * 1024
    MAX_INSTALLER_BYTES: ClassVar[int] = 180 * 1024 * 1024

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

        if action == "check_public_release":
            return await self._check_public_release(payload)

        if action == "onboarding_status":
            return await run_thread(self._onboarding_status_sync, logger)

        if action == "download_and_stage_update":
            if payload.get("approved") is not True:
                raise UpdaterApprovalRequired("İmzalı güncelleme paketini indirip hazırlamak için approved=true gereklidir.")
            return await self._download_and_stage_update(payload)

        if action == "download_public_update":
            if payload.get("approved") is not True:
                raise UpdaterApprovalRequired("Genel güncelleme paketini indirmek için approved=true gereklidir.")
            return await self._download_public_update(payload)

        if action == "apply_staged_update":
            if payload.get("approved") is not True:
                raise UpdaterApprovalRequired("Hazırlanan güncellemeyi başlatmak için approved=true gereklidir.")
            return await run_thread(partial(self._apply_staged_update_sync, payload), logger)

        raise ValueError(f"Unsupported updater action: {action}")

    async def _fetch_public_json(self, client: httpx.AsyncClient, raw_url: str) -> dict[str, Any]:
        if self.transport is None:
            checked = await run_thread(partial(_validate_https_public_url, raw_url), logger)
        else:
            if not raw_url.lower().startswith("https://"):
                raise UpdaterValidationError("Public update endpoint must use https://.")
            checked = raw_url
        resp = await client.get(checked, headers={"Accept": "application/json", "User-Agent": "DeepPanda-Updater/2.1.8"})
        resp.raise_for_status()
        if len(resp.content) > self.MAX_MANIFEST_BYTES:
            raise UpdaterValidationError("Public release metadata exceeds 1 MiB limit.")
        data = resp.json()
        if not isinstance(data, dict):
            raise UpdaterValidationError("Public release metadata must be a JSON object.")
        return data

    async def _check_public_release(self, payload: dict[str, Any]) -> dict[str, Any]:
        gh_api = str(payload.get("github_api_url") or PUBLIC_GITHUB_RELEASE_API).strip()
        yd_api = str(payload.get("yandex_api_url") or PUBLIC_YANDEX_API_URL).strip()
        pages_api = str(payload.get("portal_benchmarks_url") or PUBLIC_PORTAL_BENCHMARKS_URL).strip()
        errors: list[str] = []

        async with httpx.AsyncClient(
            transport=self.transport,
            timeout=6.0,
            follow_redirects=False,
        ) as client:
            # 1) Primary: Public GitHub Releases API
            try:
                rel = await self._fetch_public_json(client, gh_api)
                tag = str(rel.get("tag_name") or "").strip().lstrip("vV")
                if tag:
                    latest_ver = tag
                    update_avail = parse_semver_tuple(latest_ver) > parse_semver_tuple(self.current_version)
                    assets = rel.get("assets") if isinstance(rel.get("assets"), list) else []
                    dl_url = ""
                    dl_name = ""
                    dl_size = 0
                    sha_url = ""
                    for cand_name, sha_name in (
                        ("DeepPanda-Setup.exe", "DeepPanda-Setup.sha256"),
                        ("DeepPanda-Trial-Setup.exe", "DeepPanda-Trial-Setup.sha256"),
                    ):
                        hit = next((a for a in assets if isinstance(a, dict) and a.get("name") == cand_name), None)
                        if hit and isinstance(hit.get("browser_download_url"), str):
                            u = hit["browser_download_url"].strip()
                            if u.startswith("https://"):
                                dl_url = u
                                dl_name = cand_name
                                dl_size = int(hit.get("size") or 0)
                                sha_hit = next((a for a in assets if isinstance(a, dict) and a.get("name") == sha_name), None)
                                if sha_hit and isinstance(sha_hit.get("browser_download_url"), str):
                                    su = sha_hit["browser_download_url"].strip()
                                    if su.startswith("https://"):
                                        sha_url = su
                                break
                    rel_html = str(rel.get("html_url") or PUBLIC_RELEASE_PAGE_URL).strip()
                    if not rel_html.startswith("https://"):
                        rel_html = PUBLIC_RELEASE_PAGE_URL
                    return {
                        "checked": True,
                        "source": "github_release",
                        "current_version": self.current_version,
                        "latest_version": latest_ver,
                        "update_available": update_avail,
                        "release_url": rel_html,
                        "download_url": dl_url or rel_html,
                        "installer_name": dl_name,
                        "download_size_bytes": dl_size,
                        "sha256_url": sha_url,
                        "portal_url": PUBLIC_PORTAL_URL,
                        "published_at": str(rel.get("published_at") or ""),
                        "release_notes": str(rel.get("body") or "").strip(),
                    }
            except (httpx.HTTPError, ValueError, UpdaterValidationError) as exc:
                errors.append(f"github:{exc}")

            # 2) Fallback: Yandex Disk Cloud Public API sidecar & GitHub Pages benchmarks.json
            try:
                ymeta = await self._fetch_public_json(client, yd_api)
                items = (ymeta.get("_embedded") or {}).get("items") or []
                for it in items:
                    name = str((it or {}).get("name") or "")
                    m = re.match(r"dp-live-state--v([0-9.]+)--", name)
                    if m:
                        latest_ver = m.group(1)
                        update_avail = parse_semver_tuple(latest_ver) > parse_semver_tuple(self.current_version)
                        return {
                            "checked": True,
                            "source": "yandex_disk",
                            "current_version": self.current_version,
                            "latest_version": latest_ver,
                            "update_available": update_avail,
                            "release_url": PUBLIC_RELEASE_PAGE_URL,
                            "download_url": PUBLIC_PORTAL_URL,
                            "portal_url": PUBLIC_PORTAL_URL,
                            "published_at": str((it or {}).get("modified") or ""),
                            "release_notes": "Detected via Yandex Disk live manifest.",
                        }
            except (httpx.HTTPError, ValueError, UpdaterValidationError) as exc:
                errors.append(f"yandex:{exc}")

            try:
                bm = await self._fetch_public_json(client, pages_api)
                latest_ver = str(bm.get("version") or "").strip().lstrip("vV")
                if latest_ver:
                    update_avail = parse_semver_tuple(latest_ver) > parse_semver_tuple(self.current_version)
                    return {
                        "checked": True,
                        "source": "github_pages",
                        "current_version": self.current_version,
                        "latest_version": latest_ver,
                        "update_available": update_avail,
                        "release_url": PUBLIC_RELEASE_PAGE_URL,
                        "download_url": PUBLIC_PORTAL_URL,
                        "portal_url": PUBLIC_PORTAL_URL,
                        "published_at": str(bm.get("updated_utc") or ""),
                        "release_notes": "Detected via GitHub Pages benchmarks manifest.",
                    }
            except (httpx.HTTPError, ValueError, UpdaterValidationError) as exc:
                errors.append(f"pages:{exc}")

        return {
            "checked": False,
            "current_version": self.current_version,
            "latest_version": self.current_version,
            "update_available": False,
            "release_url": PUBLIC_RELEASE_PAGE_URL,
            "portal_url": PUBLIC_PORTAL_URL,
            "error": "; ".join(errors) if errors else "Offline",
        }

    def _onboarding_status_sync(self) -> dict[str, Any]:
        data_root = self.config_path.parent
        nb_dir = native_brain_data_dir()
        gpu_worker = resolve_gpu_worker_python()
        master_pt = nb_dir / "deeppanda_brain_core.pt"
        sub_pt = nb_dir / "dream_subcortex" / "dream_subcortex.pt"
        staged_dir = data_root / "staged-updates"
        staged_exes = sorted(p.name for p in staged_dir.glob("*.exe")) if staged_dir.is_dir() else []

        ollama_reachable = False
        ollama_endpoint = ""
        for cand_url in ("http://127.0.0.1:11434/api/version", "http://127.0.0.1:11435/api/version"):
            try:
                resp = httpx.get(cand_url, timeout=1.2)
                if resp.status_code == 200:
                    ollama_reachable = True
                    ollama_endpoint = cand_url.rsplit("/api/", 1)[0]
                    break
            except httpx.HTTPError:
                continue

        steps = [
            {
                "id": "python_runtime",
                "title": "Sabitlenmiş Python 3.12 Çalışma Zamanı",
                "ready": True,
                "detail": f"Python {sys.version.split()[0]} aktif.",
            },
            {
                "id": "native_brain_gpu",
                "title": "Sovereign 506M Yerel GPU Beyni (.venv-native-brain)",
                "ready": bool(gpu_worker and master_pt.is_file()),
                "detail": (
                    f"GPU çalışanı ve çekirdek ağırlıklar hazır (Rüya Alt-Beyni: {'hazır' if sub_pt.is_file() else 'ilk uykuda oluşacak'})."
                    if (gpu_worker and master_pt.is_file())
                    else "İsteğe bağlı GPU hızlandırması için proje kökünde .\\setup-native-brain.ps1 çalıştırabilirsiniz."
                ),
            },
            {
                "id": "local_ollama",
                "title": "Yerel Ollama Model Sunucusu",
                "ready": ollama_reachable,
                "detail": f"Bağlı ({ollama_endpoint})" if ollama_reachable else "Çevrimdışı (Sovereign Cortex veya Bulut modlarıyla çalışmaya devam eder).",
            },
        ]
        recommended_profile = (
            "sovereign_gpu_hybrid" if (gpu_worker and ollama_reachable)
            else "sovereign_native_only" if gpu_worker
            else "balanced_ollama" if ollama_reachable
            else "lightweight_standalone"
        )
        return {
            "current_version": self.current_version,
            "recommended_profile": recommended_profile,
            "ready_count": sum(1 for s in steps if s["ready"]),
            "total_steps": len(steps),
            "steps": steps,
            "staged_updates": staged_exes,
        }

    async def _download_and_stage_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        pub_override = payload.get("public_key_b64") if isinstance(payload.get("public_key_b64"), str) else None
        doc = payload.get("manifest_document")
        if isinstance(doc, dict):
            verified = self.verify_manifest_document(doc, pub_override)
        else:
            verified = await self.invoke("check_remote", payload)

        if not verified.get("valid") or not verified.get("signature_valid"):
            raise UpdaterValidationError(
                f"İmzalı güncelleme manifesti doğrulanamadı: {verified.get('message', 'geçersiz imza')}"
            )

        manifest_body = verified["manifest"]
        desktop = manifest_body["desktop"]
        expected_sha = str(desktop["sha256"]).strip().lower()
        expected_size = int(desktop["size"])
        target_ver = str(desktop["version"]).strip()
        if expected_size <= 0 or expected_size > self.MAX_INSTALLER_BYTES:
            raise UpdaterValidationError(f"Geçersiz kurucu boyutu: {expected_size} bayt.")
        safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", target_ver)[:32]

        current_url = str(desktop["url"]).strip()
        staged_dir = (self.config_path.parent / "staged-updates").resolve()
        staged_dir.mkdir(parents=True, exist_ok=True)
        final_exe = staged_dir / f"DeepPanda-Setup-v{safe_ver}.exe"

        fd, tmp_raw = tempfile.mkstemp(dir=str(staged_dir), prefix=".dp-upd-", suffix=".part")
        os.close(fd)
        tmp_path = Path(tmp_raw)

        try:
            async with httpx.AsyncClient(
                transport=self.transport,
                timeout=60.0,
                follow_redirects=False,
            ) as client:
                # Follow up to 3 HTTPS redirect hops (e.g. GitHub Releases -> objects.githubusercontent.com) with SSRF check on each hop
                for _hop in range(4):
                    if self.transport is None:
                        checked_url = await run_thread(partial(_validate_https_public_url, current_url), logger)
                    else:
                        if not current_url.lower().startswith("https://"):
                            raise UpdaterValidationError("İndirme adresi https:// kullanmalıdır.")
                        checked_url = current_url

                    async with client.stream("GET", checked_url) as resp:
                        if resp.status_code in {301, 302, 303, 307, 308}:
                            nxt = resp.headers.get("location", "").strip()
                            if not nxt:
                                raise UpdaterValidationError("Yönlendirme yanıtında Location başlığı eksik.")
                            current_url = urllib.parse.urljoin(checked_url, nxt)
                            continue
                        resp.raise_for_status()
                        digest = hashlib.sha256()
                        total = 0
                        with tmp_path.open("wb") as out_fh:
                            async for chunk in resp.aiter_bytes(chunk_size=262_144):
                                total += len(chunk)
                                if total > self.MAX_INSTALLER_BYTES or total > expected_size:
                                    raise UpdaterValidationError("İndirilen kurucu boyutu imzalı manifest sınırını aştı.")
                                digest.update(chunk)
                                out_fh.write(chunk)
                        break
                else:
                    raise UpdaterValidationError("İndirme yönlendirme sınırı (3) aşıldı.")

            actual_sha = digest.hexdigest().lower()
            if total != expected_size or actual_sha != expected_sha:
                raise UpdaterValidationError(
                    f"Kurucu bütünlük doğrulaması başarısız (beklenen sha256={expected_sha[:12]}../{expected_size}B, "
                    f"gelen={actual_sha[:12]}../{total}B)."
                )
            os.replace(str(tmp_path), str(final_exe))
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        return {
            "staged": True,
            "version": target_ver,
            "current_version": self.current_version,
            "staged_installer_path": str(final_exe),
            "sha256": actual_sha,
            "size_bytes": total,
            "signature_verified": True,
            "silent_upgrade_command": f'"{final_exe}" /quiet',
        }

    async def _download_https_stream(
        self,
        url: str,
        dest_path: Path | None = None,
        *,
        max_bytes: int,
    ) -> tuple[bytes | None, str, int]:
        current_url = url.strip()
        async with httpx.AsyncClient(transport=self.transport, timeout=60.0, follow_redirects=False) as client:
            for _hop in range(4):
                if self.transport is None:
                    checked_url = await run_thread(partial(_validate_https_public_url, current_url), logger)
                else:
                    if not current_url.lower().startswith("https://"):
                        raise UpdaterValidationError("İndirme adresi https:// kullanmalıdır.")
                    checked_url = current_url
                async with client.stream("GET", checked_url) as resp:
                    if resp.status_code in {301, 302, 303, 307, 308}:
                        nxt = resp.headers.get("location", "").strip()
                        if not nxt:
                            raise UpdaterValidationError("Yönlendirme yanıtında Location başlığı eksik.")
                        current_url = urllib.parse.urljoin(checked_url, nxt)
                        continue
                    resp.raise_for_status()
                    digest = hashlib.sha256()
                    total = 0
                    chunks: list[bytes] = []
                    if dest_path is not None:
                        with dest_path.open("wb") as out_fh:
                            async for chunk in resp.aiter_bytes(chunk_size=262_144):
                                total += len(chunk)
                                if total > max_bytes:
                                    raise UpdaterValidationError("İndirilen dosya izin verilen boyut sınırını aştı.")
                                digest.update(chunk)
                                out_fh.write(chunk)
                        return None, digest.hexdigest().lower(), total
                    async for chunk in resp.aiter_bytes(chunk_size=65_536):
                        total += len(chunk)
                        if total > max_bytes:
                            raise UpdaterValidationError("Özet dosyası boyutu beklenenden büyük.")
                        digest.update(chunk)
                        chunks.append(chunk)
                    return b"".join(chunks), digest.hexdigest().lower(), total
            raise UpdaterValidationError("İndirme yönlendirme sınırı (3) aşıldı.")

    async def _download_public_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        rel = await self._check_public_release(payload)
        if not rel.get("checked"):
            raise UpdaterValidationError(f"Güncelleme sunucusuna ulaşılamadı: {rel.get('error', 'çevrimdışı')}")
        dl_url = str(rel.get("download_url") or "").strip()
        sha_url = str(rel.get("sha256_url") or "").strip()
        if not dl_url.lower().endswith(".exe"):
            raise UpdaterValidationError("Son sürümde doğrulanabilir Windows .exe kurucu adresi bulunamadı.")

        expected_sha = str(payload.get("expected_sha256") or "").strip().lower()
        if not expected_sha and sha_url:
            sha_raw, _d, _n = await self._download_https_stream(sha_url, None, max_bytes=4096)
            if sha_raw:
                first_tok = sha_raw.decode("utf-8", errors="replace").strip().split()[0].lower()
                if re.fullmatch(r"[0-9a-f]{64}", first_tok):
                    expected_sha = first_tok
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
            raise UpdaterValidationError("Yayınlanan kurucu için SHA-256 doğrulama özeti bulunamadı.")

        target_ver = str(rel.get("latest_version") or self.current_version).strip()
        safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", target_ver)[:32]
        staged_dir = (self.config_path.parent / "staged-updates").resolve()
        staged_dir.mkdir(parents=True, exist_ok=True)
        final_exe = staged_dir / f"DeepPanda-Setup-v{safe_ver}.exe"

        fd, tmp_raw = tempfile.mkstemp(dir=str(staged_dir), prefix=".dp-pub-", suffix=".part")
        os.close(fd)
        tmp_path = Path(tmp_raw)
        try:
            _none, actual_sha, total = await self._download_https_stream(
                dl_url, tmp_path, max_bytes=self.MAX_INSTALLER_BYTES
            )
            if actual_sha != expected_sha:
                raise UpdaterValidationError(
                    f"Kurucu SHA-256 eşleşmiyor (beklenen={expected_sha[:12]}.., gelen={actual_sha[:12]}..)."
                )
            expected_size = int(rel.get("download_size_bytes") or 0)
            if expected_size > 0 and total != expected_size:
                raise UpdaterValidationError(f"Kurucu boyutu uyuşmuyor ({total} != {expected_size}).")
            os.replace(str(tmp_path), str(final_exe))
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        return {
            "staged": True,
            "version": target_ver,
            "current_version": self.current_version,
            "source": rel.get("source", "github_release"),
            "staged_installer_path": str(final_exe),
            "sha256": actual_sha,
            "size_bytes": total,
            "sha256_verified": True,
            "silent_upgrade_command": f'"{final_exe}" /quiet',
        }

    def _apply_staged_update_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_path = str(payload.get("staged_installer_path") or "").strip()
        if not raw_path:
            raise UpdaterValidationError("staged_installer_path zorunludur.")
        staged_dir = (self.config_path.parent / "staged-updates").resolve()
        exe_path = Path(raw_path).expanduser().resolve()
        if not exe_path.is_relative_to(staged_dir):
            raise UpdaterValidationError("Güvenlik nedeniyle yalnızca staged-updates dizinindeki kurucu başlatılabilir.")
        if exe_path.suffix.lower() != ".exe" or not exe_path.is_file():
            raise UpdaterValidationError("Hazırlanan kurucu (.exe) dosyası bulunamadı.")

        expected_sha = str(payload.get("expected_sha256") or "").strip().lower()
        actual_sha = hashlib.sha256(exe_path.read_bytes()).hexdigest().lower()
        if expected_sha and actual_sha != expected_sha:
            raise UpdaterValidationError("Kurulum öncesi SHA-256 doğrulaması başarısız.")

        quiet = bool(payload.get("quiet", True))
        if os.name == "nt" and bool(payload.get("launch", True)):
            args = [str(exe_path), "/quiet"] if quiet else [str(exe_path)]
            proc = subprocess.Popen(args, close_fds=True)  # noqa: S603
            pid = proc.pid
        else:
            pid = 0
        return {
            "launched": pid > 0,
            "pid": pid,
            "installer_path": str(exe_path),
            "sha256": actual_sha,
            "quiet": quiet,
        }
