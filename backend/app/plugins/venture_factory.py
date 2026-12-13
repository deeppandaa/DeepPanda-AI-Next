"""DeepPanda AI Next — Autonomous Venture Factory (Otonom Yazılım Fabrikası).

Bu eklenti, tek bir fikirden veya isterden satılabilir, paketlenmiş, lisanslı
ve e-ticaret (Shopier/Shopify) satışına hazır bir yazılım mikro-girişimi (Micro-SaaS)
inşa eder. Tüm dosya yolları, kod üretimi ve fiyat/plan alanları sıkı doğrulanır.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.agency_nexus import audit_venture_readiness
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest

if TYPE_CHECKING:
    from app.plugins.gateway import PluginGateway

logger = logging.getLogger(__name__)

VENTURE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
WINDOWS_RESERVED = frozenset({
    "con", "prn", "aux", "nul", "dist",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
VALID_PLANS = frozenset({"monthly", "quarterly", "annual", "lifetime"})
VALID_PLATFORMS = frozenset({"shopier", "shopify", "gumroad"})


class VentureApprovalRequired(Exception):
    pass


class VentureBuildError(Exception):
    pass


class VentureFactoryPlugin:
    manifest = PluginManifest(
        plugin_id="venture_factory",
        display_name="Autonomous Venture Factory",
        description=(
            "Fikirden satılabilir ürüne: Kodlama, Ed25519 lisanslama, bağımsız yürütülebilir "
            "(.zip ve PyInstaller .exe) paketleme ve e-ticaret (Shopier/Shopify) vitrinini kuran otonom girişim motoru."
        ),
        actions=(
            "create_venture",
            "package_venture",
            "build_venture_exe",
            "build_gumroad_bundle",
            "publish_venture",
            "list_ventures",
            "nexus_readiness",
        ),
    )

    def __init__(
        self,
        gateway: PluginGateway | None = None,
        ventures_dir: Path | None = None,
        exe_builder: Any = None,
    ) -> None:
        self.gateway = gateway
        data_dir = resolve_ai_data_dir()
        self.ventures_dir = (ventures_dir or data_dir / "ventures").resolve()
        self.ventures_dir.mkdir(parents=True, exist_ok=True)
        self._db_file = self.ventures_dir / "ventures_index.json"
        self._exe_builder = exe_builder
        self._lock = threading.Lock()

    def _validate_venture_name(self, raw_name: Any) -> tuple[str, Path]:
        if not isinstance(raw_name, str):
            raise TypeError("Girişim adı (name) metin olmalıdır.")
        venture_name = raw_name.strip().lower().replace(" ", "_")
        if not VENTURE_NAME_PATTERN.fullmatch(venture_name) or venture_name in WINDOWS_RESERVED:
            raise ValueError(
                f"Geçersiz girişim adı: '{raw_name}'. Yalnız küçük harf, rakam ve alt çizgi (2-64 karakter) kullanılabilir."
            )
        venture_path = (self.ventures_dir / venture_name).resolve()
        if not venture_path.is_relative_to(self.ventures_dir) or venture_path == self.ventures_dir:
            raise ValueError("Girişim yolu izinli dizin dışına çıkamaz.")
        return venture_name, venture_path

    def _read_index(self) -> dict[str, Any]:
        try:
            if self._db_file.is_file():
                value = json.loads(self._db_file.read_text(encoding="utf-8"))
                return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}
        return {}

    def _write_index(self, data: dict[str, Any]) -> None:
        self.ventures_dir.mkdir(parents=True, exist_ok=True)
        temp_file = self._db_file.with_suffix(".tmp")
        temp_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp_file.replace(self._db_file)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "create_venture":
            return await self._create_venture(payload)
        if action == "package_venture":
            return self._package_venture(payload)
        if action == "build_venture_exe":
            return await self._build_venture_exe(payload)
        if action == "build_gumroad_bundle":
            return self._build_gumroad_bundle(payload)
        if action == "publish_venture":
            return await self._publish_venture(payload)
        if action == "list_ventures":
            return self._list_ventures()
        if action == "nexus_readiness":
            return self._nexus_readiness(payload)
        raise ValueError(f"Desteklenmeyen eylem: {action}")

    async def _synthesize_ai_code(self, title: str, description: str) -> str | None:
        if self.gateway is None:
            return None
        prompt = (
            f"Ürün başlığı: {title}\nAçıklama: {description}\n"
            "Standart kütüphane kullanan, tek dosyada çalışan (`main()` içeren) temiz bir Python CLI/yardımcı aracını "
            "yalnızca ```python ... ``` bloğu içinde üret."
        )
        try:
            res = await self.gateway.invoke(
                "multi_agent",
                "hybrid_run",
                {"approved": True, "request": prompt},
            )
            answer = res.get("answer", "") if isinstance(res, dict) else ""
            blocks = re.findall(r"```(?:python|py)\s*\n(.*?)```", answer, re.DOTALL | re.IGNORECASE)
            if blocks:
                candidate = blocks[0].strip()
                ast.parse(candidate)
                return candidate + "\n"
        except Exception:
            logger.debug("Venture AI synthesis fallback triggered.", exc_info=True)
        return None

    async def _create_venture(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise VentureApprovalRequired("Yeni girişim oluşturmak için approved=true gereklidir.")

        venture_name, venture_path = self._validate_venture_name(payload.get("name", ""))
        title = str(payload.get("title", "")).strip()[:120] or venture_name.replace("_", " ").title()
        description = str(payload.get("description", "")).strip()[:500] or "Otonom üretilmiş mikro-yazılım."

        raw_price = payload.get("price_try", 299.0)
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float)):
            try:
                price_try = float(raw_price)
            except (TypeError, ValueError) as exc:
                raise ValueError("price_try geçerli bir sayı olmalıdır.") from exc
        else:
            price_try = float(raw_price)
        if not math.isfinite(price_try) or not 0 < price_try <= 1_000_000:
            raise ValueError("price_try 0 ile 1.000.000 arasında sonlu bir pozitif sayı olmalıdır.")

        plan = str(payload.get("plan", "annual")).strip().lower()
        if plan not in VALID_PLANS:
            raise ValueError(f"Geçersiz lisans planı: '{plan}'. Geçerli planlar: {sorted(VALID_PLANS)}")

        custom_code = payload.get("app_code")
        ai_generated = False
        if custom_code is not None and (not isinstance(custom_code, str) or custom_code.strip()):
            if not isinstance(custom_code, str) or not custom_code.strip() or len(custom_code) > 100_000:
                raise ValueError("app_code 1-100000 karakter arası geçerli Python kodu olmalıdır.")
        else:
            custom_code = None
            if payload.get("use_ai") is True:
                custom_code = await self._synthesize_ai_code(title, description)
                ai_generated = custom_code is not None
            if custom_code is None:
                safe_doc = json.dumps(f"{title} — Powered by DeepPanda AI", ensure_ascii=False)
                safe_banner = json.dumps(f"=== {title} Başlatıldı ===", ensure_ascii=False)
                safe_desc = json.dumps(f"Açıklama: {description}", ensure_ascii=False)
                custom_code = (
                    f"{safe_doc}\n\n"
                    f"import argparse\n"
                    f"from license_guard import verify_license\n\n"
                    f"def main(argv: list[str] | None = None) -> int:\n"
                    f"    parser = argparse.ArgumentParser(description={safe_desc})\n"
                    f'    parser.add_argument("--license-key", default="", help="VANA1 lisans anahtarı")\n'
                    f'    parser.add_argument("--machine-id", default="", help="64 HEX kurulum kimliği")\n'
                    f"    args = parser.parse_args(argv)\n"
                    f"    if args.license_key and not verify_license(args.license_key, args.machine_id):\n"
                    f'        print("Geçersiz veya süresi dolmuş lisans.")\n'
                    f"        return 1\n"
                    f"    print({safe_banner})\n"
                    f"    print({safe_desc})\n"
                    f"    return 0\n\n"
                    f'if __name__ == "__main__":\n'
                    f"    raise SystemExit(main())\n"
                )

        try:
            ast.parse(custom_code)
        except SyntaxError as exc:
            raise ValueError(f"Uygulama kodunda Python sözdizimi hatası: {exc}") from exc

        license_client_code = '''"""VANA1 Lisans Doğrulama İstemcisi."""
import base64
import json
import math
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUBLIC_KEY_B64 = "QxmwT3iyKal0VRlYPil0yVrizvSwm6EWVVd3YcOgSec="
PLAN_MAX_SECONDS = {
    "monthly": 30 * 86400,
    "quarterly": 90 * 86400,
    "annual": 365 * 86400,
    "biennial": 730 * 86400,
    "2year": 730 * 86400,
    "triennial": 1095 * 86400,
    "3year": 1095 * 86400,
    "lifetime": 100 * 365 * 86400,
}

def verify_license(key_str: str, machine_id: str) -> bool:
    try:
        parts = key_str.strip().split(".", 2)
        if len(parts) != 3 or parts[0] != "VANA1":
            return False
        raw_pub = base64.b64decode(PUBLIC_KEY_B64)
        pub = Ed25519PublicKey.from_public_bytes(raw_pub)
        payload_bytes = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        sig_bytes = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4))
        pub.verify(sig_bytes, payload_bytes)
        payload = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("version") not in {1, 2} or isinstance(payload.get("version"), bool):
            return False
        target_mid = str(payload.get("machine_id", "")).replace("-", "").strip().upper()
        norm_local = machine_id.replace("-", "").strip().upper()
        if target_mid != ("0" * 64) and target_mid != norm_local:
            return False
        plan = str(payload.get("plan", ""))
        if plan not in PLAN_MAX_SECONDS:
            return False
        issued_at = float(payload.get("issued_at", -1))
        expires_at = float(payload.get("expires_at", 0))
        now = time.time()
        if not (math.isfinite(issued_at) and math.isfinite(expires_at) and issued_at >= 0):
            return False
        if expires_at <= issued_at or expires_at > issued_at + PLAN_MAX_SECONDS[plan] + 60:
            return False
        if now + 86400 < issued_at or expires_at < now:
            return False
        return True
    except Exception:
        return False
'''
        with self._lock:
            venture_path.mkdir(parents=True, exist_ok=True)
            (venture_path / "license_guard.py").write_text(license_client_code, encoding="utf-8")
            (venture_path / "app.py").write_text(custom_code, encoding="utf-8")

            index = self._read_index()
            index[venture_name] = {
                "name": venture_name,
                "title": title,
                "description": description,
                "price_try": round(price_try, 2),
                "plan": plan,
                "path": str(venture_path),
                "status": "created",
                "created_at": time.time(),
            }
            self._write_index(index)

        return {
            "status": "created",
            "venture": venture_name,
            "title": title,
            "ai_generated": ai_generated,
            "path": str(venture_path),
            "files": ["license_guard.py", "app.py"],
        }

    def _package_venture(self, payload: dict[str, Any]) -> dict[str, Any]:
        venture_name, _expected_path = self._validate_venture_name(payload.get("name", ""))
        with self._lock:
            index = self._read_index()
            if venture_name not in index:
                raise ValueError(f"Girişim bulunamadı: {venture_name}")

            venture_info = index[venture_name]
            venture_path = Path(venture_info["path"]).resolve()
            if not venture_path.is_relative_to(self.ventures_dir) or not venture_path.is_dir():
                raise ValueError(f"Girişim dizini geçersiz veya eksik: {venture_name}")

            dist_dir = (self.ventures_dir / "dist").resolve()
            dist_dir.mkdir(parents=True, exist_ok=True)
            zip_path = (dist_dir / f"{venture_name}-portable.zip").resolve()
            if not zip_path.is_relative_to(dist_dir):
                raise ValueError("Paket çıktı yolu geçersiz.")

            py_files = sorted(venture_path.glob("*.py"))
            if not py_files:
                raise ValueError("Paketlenebilecek kaynak dosyası bulunamadı.")

            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
                for file in py_files:
                    archive.write(file, arcname=file.name)

            venture_info["status"] = "packaged"
            venture_info["package_file"] = str(zip_path)
            index[venture_name] = venture_info
            self._write_index(index)

        return {
            "status": "packaged",
            "venture": venture_name,
            "package_file": str(zip_path),
            "size_bytes": zip_path.stat().st_size,
        }

    async def _build_venture_exe(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise VentureApprovalRequired("Bağımsız .exe derlemek için approved=true gereklidir.")
        venture_name, _expected = self._validate_venture_name(payload.get("name", ""))
        with self._lock:
            index = self._read_index()
            if venture_name not in index:
                raise ValueError(f"Girişim bulunamadı: {venture_name}")
            venture_info = dict(index[venture_name])

        venture_path = Path(venture_info["path"]).resolve()
        app_entry = venture_path / "app.py"
        if not venture_path.is_relative_to(self.ventures_dir) or not app_entry.is_file():
            raise ValueError(f"Girişim giriş dosyası (app.py) bulunamadı: {venture_name}")

        dist_dir = (self.ventures_dir / "dist").resolve()
        dist_dir.mkdir(parents=True, exist_ok=True)
        exe_suffix = ".exe" if os.name == "nt" else ""
        exe_path = (dist_dir / f"{venture_name}{exe_suffix}").resolve()
        if not exe_path.is_relative_to(dist_dir):
            raise ValueError("EXE çıktı yolu geçersiz.")

        if self._exe_builder is not None:
            await asyncio.to_thread(self._exe_builder, venture_path, exe_path)
        else:
            await asyncio.to_thread(self._run_pyinstaller, venture_name, venture_path, dist_dir)

        if not exe_path.is_file():
            raise VentureBuildError("PyInstaller tamamlandı ancak beklenen yürütülebilir dosya üretilemedi.")

        digest = hashlib.sha256(exe_path.read_bytes()).hexdigest()
        size_bytes = exe_path.stat().st_size
        sha_file = dist_dir / f"{exe_path.name}.sha256"
        sha_file.write_text(f"{digest}  {exe_path.name}\n", encoding="ascii")

        desktop_exe_str: str | None = None
        if payload.get("deliver_to_desktop") is True and os.name == "nt":
            desktop_dir = Path.home() / "Desktop"
            if desktop_dir.is_dir() and not desktop_dir.is_symlink():
                desktop_target = desktop_dir / exe_path.name
                if not desktop_target.is_dir() and not desktop_target.is_symlink():
                    shutil.copy2(exe_path, desktop_target)
                    desktop_exe_str = str(desktop_target)

        with self._lock:
            index = self._read_index()
            current = index.get(venture_name, venture_info)
            current["status"] = "exe_built"
            current["exe_file"] = str(exe_path)
            current["exe_sha256"] = digest
            current["exe_size_bytes"] = size_bytes
            if desktop_exe_str:
                current["desktop_exe_file"] = desktop_exe_str
            index[venture_name] = current
            self._write_index(index)

        out: dict[str, Any] = {
            "status": "exe_built",
            "venture": venture_name,
            "exe_file": str(exe_path),
            "sha256_file": str(sha_file),
            "sha256": digest,
            "size_bytes": size_bytes,
        }
        if desktop_exe_str:
            out["desktop_executable"] = desktop_exe_str
        return out

    @staticmethod
    def _run_pyinstaller(venture_name: str, venture_path: Path, dist_dir: Path) -> None:
        if importlib.util.find_spec("PyInstaller") is None and shutil.which("pyinstaller") is None:
            raise VentureBuildError(
                "PyInstaller kurulu değil; tek dosya .exe derlemesi için PyInstaller gereklidir."
            )
        with tempfile.TemporaryDirectory(prefix="venture-pyinstaller-") as tmp_build:
            work_dir = Path(tmp_build) / "work"
            spec_dir = Path(tmp_build) / "spec"
            cmd = (
                [sys.executable, "-m", "PyInstaller"]
                if importlib.util.find_spec("PyInstaller") is not None
                else [str(shutil.which("pyinstaller"))]
            )
            cmd.extend([
                "--noconfirm",
                "--clean",
                "--onefile",
                "--name",
                venture_name,
                "--distpath",
                str(dist_dir),
                "--workpath",
                str(work_dir),
                "--specpath",
                str(spec_dir),
                "--paths",
                str(venture_path),
                str(venture_path / "app.py"),
            ])
            safe_env = {
                k: v
                for k, v in os.environ.items()
                if not k.upper().endswith(("_API_KEY", "_SECRET", "_TOKEN", "_PRIVATE_KEY", "_PRIVATE_KEY_B64"))
            }
            proc = subprocess.run(
                cmd,
                cwd=venture_path,
                env=safe_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout)[-500:]
                raise VentureBuildError(f"PyInstaller hata kodu {proc.returncode}: {tail}")

    def _build_gumroad_bundle(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise VentureApprovalRequired("Gumroad satış paketi oluşturmak için approved=true gereklidir.")
        venture_name, venture_path = self._validate_venture_name(payload.get("name", ""))
        if not venture_path.is_dir():
            raise ValueError(f"Girişim dizini bulunamadı: {venture_name}")

        with self._lock:
            index = self._read_index()
            if venture_name not in index:
                raise ValueError(f"Girişim kaydı bulunamadı: {venture_name}")
            venture_info = dict(index[venture_name])

        raw_usd = payload.get("price_usd")
        if raw_usd is None or raw_usd == "":
            price_usd = max(5.0, round(float(venture_info.get("price_try", 299.0)) / 36.0, 2))
        else:
            price_usd = float(raw_usd)
            if not math.isfinite(price_usd) or price_usd <= 0 or price_usd > 50_000:
                raise ValueError("price_usd 0 ile 50000 arasında geçerli bir sayı olmalıdır.")

        bundle_dir = (venture_path / "gumroad_bundle").resolve()
        bundle_dir.mkdir(parents=True, exist_ok=True)
        zip_path = bundle_dir / f"{venture_name}-gumroad-release.zip"
        excluded = {".env", ".git", "__pycache__", ".pytest_cache", "gumroad_bundle", "dist", "build"}

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(venture_path.rglob("*")):
                rel_parts = item.relative_to(venture_path).parts
                if any(p in excluded or p.startswith(".env.") for p in rel_parts):
                    continue
                if item.is_file():
                    zf.write(item, arcname=str(item.relative_to(venture_path)).replace("\\", "/"))

        zip_sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        slug = venture_name.replace("_", "-")
        handle = os.getenv("GUMROAD_CREATOR_HANDLE", "deeppanda").strip() or "deeppanda"
        tiers = [
            {"tier": "Standard", "price_usd": price_usd, "license_plan": "annual"},
            {"tier": "Unlimited Pro", "price_usd": round(price_usd * 2.4, 2), "license_plan": "lifetime"},
        ]
        listing_md = (
            f"# {venture_info['title']}\n\n"
            f"{venture_info['description']}\n\n"
            "## What's Included\n"
            f"- Clean-room verified source & portable package (`{zip_path.name}`)\n"
            f"- Offline Ed25519 `VANA1` License Guard (`{venture_info.get('plan', 'annual')}`)\n"
            f"- SHA-256 Integrity Digest: `{zip_sha256}`\n"
        )
        (bundle_dir / "GUMROAD_LISTING.md").write_text(listing_md, encoding="utf-8")

        bundle_manifest = {
            "product_name": venture_info["title"],
            "slug": slug,
            "currency": "USD",
            "price_usd": price_usd,
            "tiers": tiers,
            "archive_name": zip_path.name,
            "archive_sha256": zip_sha256,
            "archive_bytes": zip_path.stat().st_size,
            "suggested_url": f"https://{handle}.gumroad.com/l/{slug}",
            "webhook_endpoint": "/api/webhooks/payment/gumroad",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        manifest_path = venture_path / "gumroad_bundle.json"
        manifest_path.write_text(json.dumps(bundle_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (bundle_dir / "gumroad_sale_ready.json").write_text(
            json.dumps(bundle_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        with self._lock:
            index = self._read_index()
            if venture_name in index:
                index[venture_name]["gumroad_bundle"] = bundle_manifest
                self._write_index(index)

        return {
            "status": "gumroad_bundled",
            "venture": venture_name,
            "manifest_path": str(manifest_path),
            "archive_path": str(zip_path),
            "archive_sha256": zip_sha256,
            "price_usd": price_usd,
            "tiers": tiers,
            "suggested_url": bundle_manifest["suggested_url"],
        }

    async def _publish_venture(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise VentureApprovalRequired("Girişimi mağazada yayınlamak için approved=true gereklidir.")

        venture_name, _expected_path = self._validate_venture_name(payload.get("name", ""))
        platform = str(payload.get("platform", "shopier")).strip().lower()
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"Desteklenmeyen mağaza platformu: '{platform}'.")

        with self._lock:
            index = self._read_index()
            if venture_name not in index:
                raise ValueError(f"Girişim bulunamadı: {venture_name}")
            venture_info = dict(index[venture_name])

        buy_url = f"https://shopier.com/ShowProductNew.php?id={venture_name}"
        live_synced = False
        if platform == "shopify":
            shop_domain = "myshopify.com"
            if self.gateway is not None:
                try:
                    st = await self.gateway.invoke("shopify", "status", {})
                    if isinstance(st, dict) and st.get("shop_domain"):
                        shop_domain = str(st["shop_domain"])
                    if isinstance(st, dict) and st.get("configured"):
                        created = await self.gateway.invoke(
                            "shopify",
                            "create_product",
                            {
                                "approved": True,
                                "idempotency_key": f"venture-{venture_name}",
                                "product": {
                                    "title": venture_info["title"],
                                    "body_html": venture_info["description"],
                                    "status": "active",
                                    "variants": [{"price": str(venture_info["price_try"]), "sku": venture_name.upper()}],
                                },
                            },
                        )
                        prod = created.get("product", {}) if isinstance(created, dict) else {}
                        handle = prod.get("handle") or venture_name.replace("_", "-")
                        buy_url = f"https://{shop_domain}/products/{handle}"
                        live_synced = True
                except Exception:
                    logger.debug("Shopify live publish skipped; using offline listing record.", exc_info=True)
            if not live_synced:
                buy_url = f"https://{shop_domain}/products/{venture_name.replace('_', '-')}"
        elif platform == "gumroad":
            bundle_res = self._build_gumroad_bundle(
                {"approved": True, "name": venture_name, "price_usd": payload.get("price_usd")}
            )
            buy_url = bundle_res["suggested_url"]
            live_synced = bool(os.getenv("GUMROAD_ACCESS_TOKEN", "").strip())
        elif self.gateway is not None:
            try:
                st = await self.gateway.invoke("shopier", "status", {})
                live_synced = bool(isinstance(st, dict) and st.get("configured"))
            except (OSError, TypeError, ValueError, KeyError):
                live_synced = False

        publish_record = {
            "platform": platform,
            "title": venture_info["title"],
            "description": venture_info["description"],
            "price": venture_info["price_try"],
            "published_at": time.time(),
            "buy_url": buy_url,
            "live_store_configured": live_synced,
        }

        with self._lock:
            index = self._read_index()
            venture_info["status"] = "published"
            venture_info["published_info"] = publish_record
            index[venture_name] = venture_info
            self._write_index(index)

        return {
            "status": "published",
            "venture": venture_name,
            "platform": platform,
            "live_store_configured": live_synced,
            "buy_url": buy_url,
        }

    def _list_ventures(self) -> dict[str, Any]:
        with self._lock:
            index = self._read_index()
        return {"ventures": list(index.values()), "count": len(index)}

    def _nexus_readiness(self, payload: dict[str, Any]) -> dict[str, Any]:
        venture_name, _expected_path = self._validate_venture_name(payload.get("name", ""))
        with self._lock:
            index = self._read_index()
            if venture_name not in index:
                raise ValueError(f"Girişim bulunamadı: {venture_name}")
            venture_info = dict(index[venture_name])
        venture_path = Path(venture_info["path"]).resolve()
        if not venture_path.is_relative_to(self.ventures_dir) or not venture_path.is_dir():
            raise ValueError(f"Girişim dizini geçersiz veya eksik: {venture_name}")
        raw_fx = payload.get("fx_try_per_usd", 36.0)
        fx = float(raw_fx) if isinstance(raw_fx, (int, float)) and not isinstance(raw_fx, bool) else 36.0
        return audit_venture_readiness(venture_info, venture_path, fx_try_per_usd=fx)
