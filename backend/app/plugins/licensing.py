from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import math
import os
import platform
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from cryptography.exceptions import InvalidSignature

logger = logging.getLogger(__name__)


class LicenseDependencyError(Exception):
    pass


class LicenseApprovalRequired(Exception):
    pass


class LicenseStateError(Exception):
    pass


def detect_msix_package_identity() -> str | None:
    """Detect whether the current Windows process is running inside an MSIX / Microsoft Store package."""
    env_override = os.getenv("DEEPPANDA_MSIX_PACKAGE_FULL_NAME", "").strip()
    if env_override:
        return env_override[:256]
    if os.name != "nt":
        return None
    try:
        import ctypes

        length = ctypes.c_uint32(0)
        rc = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        # APPMODEL_ERROR_NO_PACKAGE == 15700; ERROR_INSUFFICIENT_BUFFER == 122
        if rc != 122 or length.value == 0 or length.value > 512:
            return None
        buf = ctypes.create_unicode_buffer(length.value)
        if ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), buf) == 0:
            return buf.value or None
    except (AttributeError, OSError):
        return None
    return None


class LicensingPlugin:
    """Offline Ed25519 (VANA1) license verification with a 30-day trial, ported from LocalQwenAgent."""

    manifest = PluginManifest(
        plugin_id="licensing",
        display_name="Offline License",
        description="VANA1 Ed25519 imzalı lisans anahtarlarını çevrimdışı doğrular; 30 günlük deneme, aylık kota/cihaz sınırı ve saat geri alma tespiti.",
        actions=("status", "verify_only", "activate", "deactivate", "quota_status", "consume_quota"),
    )

    PUBLIC_KEY_B64: ClassVar[str] = "QxmwT3iyKal0VRlYPil0yVrizvSwm6EWVVd3YcOgSec="
    PREFIX: ClassVar[str] = "VANA1"
    UNIVERSAL_MACHINE_ID: ClassVar[str] = "0" * 64
    TRIAL_SECONDS: ClassVar[int] = 30 * 24 * 60 * 60
    PLAN_DURATIONS: ClassVar[dict[str, int]] = {
        "monthly": 30 * 24 * 60 * 60,
        "quarterly": 90 * 24 * 60 * 60,
        "annual": 365 * 24 * 60 * 60,
        "biennial": 730 * 24 * 60 * 60,
        "2year": 730 * 24 * 60 * 60,
        "triennial": 1095 * 24 * 60 * 60,
        "3year": 1095 * 24 * 60 * 60,
        "lifetime": 100 * 365 * 24 * 60 * 60,
    }
    PLAN_QUOTAS: ClassVar[dict[str, tuple[int, int]]] = {
        "trial": (250, 1),
        "monthly": (5_000, 2),
        "quarterly": (20_000, 3),
        "annual": (100_000, 5),
        "biennial": (500_000, 10),
        "2year": (500_000, 10),
        "triennial": (1_000_000, 10),
        "3year": (1_000_000, 10),
        "lifetime": (1_000_000, 10),
    }
    # Explicit offline rate & cumulative ceilings: (daily_limit, total_plan_limit_or_None)
    PLAN_TRACKING_LIMITS: ClassVar[dict[str, tuple[int, int | None]]] = {
        "trial": (40, 250),
        "monthly": (500, 5_000),
        "quarterly": (1_500, 60_000),
        "annual": (5_000, 1_200_000),
        "biennial": (25_000, 12_000_000),
        "2year": (25_000, 12_000_000),
        "triennial": (50_000, 36_000_000),
        "3year": (50_000, 36_000_000),
        "lifetime": (50_000, None),
    }
    CLOCK_ROLLBACK_TOLERANCE_SECONDS: ClassVar[int] = 3600
    max_key_chars: ClassVar[int] = 8_000

    def __init__(
        self,
        state_dir: str | Path | None = None,
        machine_id: str = "",
        public_key_b64: str = "",
        clock: Any = None,
        mirror_registry: bool | None = None,
    ) -> None:
        explicit_state_dir = state_dir is not None
        if state_dir is None:
            state_dir = resolve_ai_data_dir() / "license"
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.license_path = self.state_dir / "license.json"
        self.trial_path = self.state_dir / "trial_state.json"
        self.quota_path = self.state_dir / "quota_state.json"
        self.clock_path = self.state_dir / "clock_anchor.json"
        raw_mid = machine_id or os.getenv("DEEPPANDA_MACHINE_ID", "") or self._persistent_machine_id()
        self.machine_id = raw_mid.replace("-", "").replace(" ", "").strip().upper()
        self._public_key_b64 = public_key_b64 or os.getenv("LICENSE_PUBLIC_KEY_B64", "") or self.PUBLIC_KEY_B64
        self._public_key: Any = None
        self._clock = clock or time.time
        self._lock = threading.Lock()
        if mirror_registry is None:
            self._mirror_registry = (
                os.name == "nt"
                and not explicit_state_dir
                and not machine_id
                and not os.getenv("PYTEST_CURRENT_TEST")
            )
        else:
            self._mirror_registry = bool(mirror_registry and os.name == "nt")

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return self.status()
        if action == "verify_only":
            key = payload.get("license_key")
            if not isinstance(key, str) or not key.strip() or len(key) > self.max_key_chars:
                raise ValueError(f"license_key must be a non-empty string up to {self.max_key_chars} characters.")
            return {**self.verify_key(key.strip()), "installation_id": self.installation_id(), "mutated": False}
        if action == "activate":
            return self.activate(payload)
        if action == "quota_status":
            return self.quota_status()
        if action == "consume_quota":
            return self.consume_quota(payload)
        if action == "deactivate":
            if payload.get("approved") is not True:
                raise LicenseApprovalRequired("Removing the license requires approved=true.")
            with self._lock:
                self.license_path.unlink(missing_ok=True)
            return {**self.status(), "deactivated": True}
        raise ValueError(f"Unsupported licensing action: {action}")

    def is_active(self) -> bool:
        try:
            return bool(self.status().get("active"))
        except (LicenseStateError, LicenseDependencyError):
            logger.exception("License status could not be checked.")
            return False

    def installation_id(self) -> str:
        return "-".join(self.machine_id[index:index + 4] for index in range(0, len(self.machine_id), 4))

    def _state_hmac_key(self) -> bytes:
        material = f"{self._public_key_b64}|{self.machine_id}|dp-offline-seal-v2".encode("utf-8")
        return hashlib.sha256(material).digest()

    def _compute_state_mac(self, record: dict[str, Any]) -> str:
        clean = {k: v for k, v in record.items() if k != "_mac"}
        canonical = json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hmac.new(self._state_hmac_key(), canonical, hashlib.sha256).hexdigest()

    def _seal_record(self, record: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in record.items() if k != "_mac"}
        out["_mac"] = self._compute_state_mac(out)
        return out

    def _verify_sealed_record(self, record: Any) -> tuple[bool, bool]:
        """Return (is_authentic, has_mac). Rejects modified MACs cleanly."""
        if not isinstance(record, dict):
            return False, False
        raw_mac = record.get("_mac")
        if raw_mac is None:
            return False, False
        if not isinstance(raw_mac, str) or len(raw_mac) != 64:
            return False, True
        expected = self._compute_state_mac(record)
        return hmac.compare_digest(raw_mac.lower(), expected.lower()), True

    def _registry_anchor_subkey(self) -> str:
        digest = hashlib.sha256(f"{self.machine_id}|{self.state_dir}".encode("utf-8")).hexdigest()[:16]
        return rf"Software\DeepPanda\LicenseAnchor\{digest}"

    def _read_registry_anchor(self) -> dict[str, Any] | None:
        if not self._mirror_registry or os.name != "nt":
            return None
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._registry_anchor_subkey(), 0, winreg.KEY_READ) as key:
                raw, _ = winreg.QueryValueEx(key, "Anchor")
            data = json.loads(str(raw))
            ok, _has_mac = self._verify_sealed_record(data)
            return data if ok else None
        except (OSError, ValueError, TypeError):
            return None

    def _write_registry_anchor(self, update: dict[str, Any]) -> None:
        if not self._mirror_registry or os.name != "nt":
            return
        try:
            import winreg

            existing = self._read_registry_anchor() or {"machine_id": self.machine_id}
            merged = {**existing, **update, "machine_id": self.machine_id}
            sealed = self._seal_record(merged)
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self._registry_anchor_subkey(), 0, winreg.KEY_WRITE) as key:
                winreg.SetValueEx(key, "Anchor", 0, winreg.REG_SZ, json.dumps(sealed, ensure_ascii=False))
        except OSError:
            pass

    def _read_clock_anchor(self) -> tuple[float | None, bool]:
        """Return (last_seen_ts, corrupted). Merges local clock_anchor.json + HKCU mirror if enabled."""
        reg = self._read_registry_anchor()
        reg_last: float | None = None
        if isinstance(reg, dict) and isinstance(reg.get("last_seen"), (int, float)):
            cand = float(reg["last_seen"])
            if math.isfinite(cand) and cand >= 0:
                reg_last = cand
        if not self.clock_path.is_file():
            return reg_last, False
        try:
            data = json.loads(self.clock_path.read_text(encoding="utf-8"))
            ok, _has_mac = self._verify_sealed_record(data)
            if not ok or data.get("machine_id") != self.machine_id:
                return reg_last, True
            last_seen = float(data["last_seen"])
            if not (math.isfinite(last_seen) and last_seen >= 0):
                return reg_last, True
            merged = max(last_seen, reg_last) if reg_last is not None else last_seen
            return merged, False
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            return reg_last, True

    def _advance_clock_anchor(self, current: float, *, license_id: str | None = None) -> tuple[bool, str | None, float]:
        """Check and advance the global monotonic clock anchor across both trial and paid keys."""
        anchor_last, corrupted = self._read_clock_anchor()
        if corrupted:
            return False, "invalid_state", float(anchor_last or 0.0)
        if anchor_last is not None and current + self.CLOCK_ROLLBACK_TOLERANCE_SECONDS < anchor_last:
            return False, "clock_rollback", anchor_last
        new_last = max(anchor_last, current) if anchor_last is not None else current
        seen_ids: list[str] = []
        if self.clock_path.is_file():
            try:
                prev = json.loads(self.clock_path.read_text(encoding="utf-8"))
                ok, _ = self._verify_sealed_record(prev)
                if ok and isinstance(prev.get("seen_license_ids"), list):
                    seen_ids = [str(x)[:200] for x in prev["seen_license_ids"] if isinstance(x, str)][:64]
            except (OSError, ValueError, TypeError):
                seen_ids = []
        if license_id and license_id not in seen_ids:
            seen_ids.append(license_id[:200])
        payload = self._seal_record({
            "machine_id": self.machine_id,
            "last_seen": new_last,
            "seen_license_ids": seen_ids[-64:],
        })
        self._atomic_write(self.clock_path, payload)
        self._write_registry_anchor({"last_seen": new_last})
        return True, None, new_last

    @staticmethod
    def _positive_int_override(payload: dict[str, Any], field: str, default: int | None) -> tuple[bool, int | None]:
        if field not in payload or payload[field] is None:
            return True, default
        raw = payload[field]
        if isinstance(raw, bool):
            return False, default
        try:
            val = int(raw)
        except (TypeError, ValueError):
            return False, default
        if val <= 0:
            return False, default
        return True, val

    def verify_key(self, license_key: str, now: float | None = None) -> dict[str, Any]:
        public_key = self._load_public_key()
        try:
            prefix, payload_part, signature_part = str(license_key or "").strip().split(".", 2)
            if prefix != self.PREFIX:
                raise ValueError("prefix")
            payload_bytes = self._b64_decode(payload_part)
            public_key.verify(self._b64_decode(signature_part), payload_bytes)
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (ValueError, UnicodeError, binascii.Error, InvalidSignature):
            return {"status": "invalid", "active": False, "message": "Lisans anahtarı veya imzası geçersiz."}
        if not isinstance(payload, dict):
            return {"status": "invalid", "active": False, "message": "Lisans verisi geçersiz."}
        raw_version = payload.get("version", 0)
        try:
            version = 0 if isinstance(raw_version, bool) else int(raw_version)
        except (TypeError, ValueError):
            version = 0
        if version not in {1, 2}:
            return {"status": "invalid", "active": False, "message": "Desteklenmeyen lisans sürümü."}
        payload_mid = str(payload.get("machine_id", "")).replace("-", "").replace(" ", "").strip().upper()
        is_universal = payload_mid == self.UNIVERSAL_MACHINE_ID
        if not is_universal and payload_mid != self.machine_id:
            return {"status": "wrong_machine", "active": False, "message": "Lisans başka bir kuruluma ait."}
        plan = str(payload.get("plan", ""))
        if plan not in self.PLAN_DURATIONS:
            return {"status": "invalid", "active": False, "message": "Geçersiz lisans planı."}
        expires_at = payload.get("expires_at")
        issued_at = payload.get("issued_at")
        try:
            exp_f = float(expires_at)  # type: ignore[arg-type]
            iss_f = float(issued_at)  # type: ignore[arg-type]
            valid_expiry = (
                expires_at is not None
                and issued_at is not None
                and not isinstance(expires_at, bool)
                and not isinstance(issued_at, bool)
                and math.isfinite(exp_f)
                and math.isfinite(iss_f)
                and iss_f >= 0
                and exp_f > iss_f
                and exp_f <= iss_f + self.PLAN_DURATIONS[plan] + 60
            )
        except (TypeError, ValueError, OverflowError):
            valid_expiry = False
        if not valid_expiry:
            return {"status": "invalid", "active": False, "message": "Lisans bitiş tarihi planla uyuşmuyor."}

        default_monthly, default_devices = self.PLAN_QUOTAS[plan]
        default_daily, default_total = self.PLAN_TRACKING_LIMITS[plan]
        ok_m, monthly_limit = self._positive_int_override(payload, "monthly_limit", default_monthly)
        ok_d, daily_limit = self._positive_int_override(payload, "daily_limit", default_daily)
        ok_t, total_limit = self._positive_int_override(payload, "total_limit", default_total)
        ok_dev, max_devices = self._positive_int_override(payload, "max_devices", default_devices)
        if not (ok_m and ok_d and ok_t and ok_dev):
            return {"status": "invalid", "active": False, "message": "Lisans takip sınırı alanları geçersiz."}

        current = float(now if now is not None else self._clock())
        # Reject system clocks rolled far before the license issuance timestamp
        if current + 86400 < iss_f:
            return {
                "status": "clock_rollback",
                "active": False,
                "plan": plan,
                "message": "Sistem saati lisans düzenlenme tarihinden geride; saat ayarını kontrol edin.",
                "issued_at": issued_at,
                "expires_at": expires_at,
            }
        # Enforce monotonic clock anchor (read-only check here so verify_only stays side-effect free)
        anchor_last, corrupted = self._read_clock_anchor()
        if corrupted:
            return {"status": "invalid_state", "active": False, "plan": plan, "message": "Saat güvenlik kaydı bozuk; lisans doğrulanamadı."}
        if anchor_last is not None and current + self.CLOCK_ROLLBACK_TOLERANCE_SECONDS < anchor_last:
            return {
                "status": "clock_rollback",
                "active": False,
                "plan": plan,
                "message": "Sistem saati geri alınmış; lisans doğrulanamadı.",
                "expires_at": expires_at,
            }

        if current > float(expires_at):
            return {"status": "expired", "active": False, "plan": plan, "message": "Lisansın süresi doldu.", "expires_at": expires_at}
        return {
            "status": "valid",
            "active": True,
            "message": "Lisans geçerli.",
            "version": version,
            "plan": plan,
            "universal": is_universal,
            "customer": str(payload.get("customer", ""))[:200],
            "license_id": str(payload.get("license_id", ""))[:200],
            "issued_at": issued_at,
            "expires_at": expires_at,
            "remaining_days": max(0, int(float(expires_at) - current) + 86399) // 86400,
            "monthly_limit": monthly_limit,
            "daily_limit": daily_limit,
            "total_limit": total_limit,
            "max_devices": max_devices,
            "tracking_mode": str(payload.get("tracking_mode") or ("universal_per_install" if is_universal else "machine_locked")),
        }

    def activate(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise LicenseApprovalRequired("Activating the license requires approved=true.")
        key = payload.get("license_key")
        if not isinstance(key, str) or not key.strip() or len(key) > self.max_key_chars:
            raise ValueError(f"license_key must be a non-empty string up to {self.max_key_chars} characters.")
        key = key.strip()
        current = float(self._clock())
        with self._lock:
            clock_ok, clock_err, _ = self._advance_clock_anchor(current)
            if not clock_ok:
                msg = (
                    "Sistem saati geri alınmış; lisans etkinleştirilemedi."
                    if clock_err == "clock_rollback"
                    else "Saat güvenlik kaydı bozuk; lisans etkinleştirilemedi."
                )
                return {"status": clock_err, "active": False, "message": msg, "installation_id": self.installation_id()}
            result = self.verify_key(key, now=current)
            if not result["active"]:
                return {**result, "installation_id": self.installation_id()}
            self._advance_clock_anchor(current, license_id=str(result.get("license_id") or ""))
            self._trial_status(current)
            self._atomic_write(self.license_path, self._seal_record({"license_key": key, "activated_at": current}))
        return {**result, "installation_id": self.installation_id(), "message": "Lisans etkinleştirildi."}

    def status(self) -> dict[str, Any]:
        current = float(self._clock())
        msix_pkg = detect_msix_package_identity()
        explicit_channel = os.getenv("DEEPPANDA_DISTRIBUTION_CHANNEL", "").strip().lower()
        is_msix = bool(msix_pkg) or explicit_channel == "microsoft_store_msix"
        channel_info = {
            "distribution_channel": "microsoft_store_msix" if is_msix else "direct_win32",
            "msix_package_full_name": msix_pkg,
        }
        with self._lock:
            clock_ok, clock_err, _anchor_last = self._advance_clock_anchor(current)
            if self.license_path.is_file():
                try:
                    stored = json.loads(self.license_path.read_text(encoding="utf-8"))
                    if not isinstance(stored, dict):
                        raise ValueError("invalid license file")
                    # Support seamless read of legacy license.json without _mac, but reject modified _mac
                    if "_mac" in stored:
                        ok_mac, _ = self._verify_sealed_record(stored)
                        if not ok_mac:
                            return {
                                "status": "invalid_state",
                                "active": False,
                                "message": "Kayıtlı lisans dosyası bütünlük doğrulamasından geçemedi.",
                                **channel_info,
                                "installation_id": self.installation_id(),
                            }
                    result = self.verify_key(str(stored.get("license_key", "")), now=current)
                except (OSError, ValueError, AttributeError):
                    result = {"status": "invalid", "active": False, "message": "Lisans dosyası okunamadı."}
                if not clock_ok and result.get("active"):
                    result = {
                        "status": clock_err,
                        "active": False,
                        "plan": result.get("plan"),
                        "message": "Sistem saati geri alınmış; lisans doğrulanamadı.",
                        "expires_at": result.get("expires_at"),
                    }
                return {**result, **channel_info, "installation_id": self.installation_id()}
            if not clock_ok:
                return {
                    "status": clock_err,
                    "active": False,
                    "plan": "trial",
                    "message": "Sistem saati geri alınmış; deneme doğrulanamadı."
                    if clock_err == "clock_rollback"
                    else "Deneme güvenlik kaydı bozuk; kayıt sıfırlanmadı.",
                    **channel_info,
                    "installation_id": self.installation_id(),
                }
            return {**self._trial_status(current), **channel_info}

    def _trial_status(self, now: float) -> dict[str, Any]:
        reg = self._read_registry_anchor()
        reg_first = float(reg["trial_first_seen"]) if isinstance(reg, dict) and isinstance(reg.get("trial_first_seen"), (int, float)) else None
        reg_last = float(reg["last_seen"]) if isinstance(reg, dict) and isinstance(reg.get("last_seen"), (int, float)) else None

        first_seen = reg_first if reg_first is not None else now
        last_seen = reg_last if reg_last is not None else now
        try:
            raw = self.trial_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = None
        except UnicodeError:
            return self._invalid_trial_state()
        except OSError as exc:
            raise LicenseStateError("Deneme kaydı okunamadı; veri dizini izinlerini kontrol edin.") from exc
        if raw is not None:
            try:
                state = json.loads(raw)
                if not isinstance(state, dict) or state.get("machine_id") != self.machine_id:
                    return self._invalid_trial_state()
                if "_mac" in state:
                    ok_mac, _ = self._verify_sealed_record(state)
                    if not ok_mac:
                        return self._invalid_trial_state()
                file_first = float(state["first_seen"])
                file_last = float(state["last_seen"])
                first_seen = min(first_seen, file_first) if reg_first is not None else file_first
                last_seen = max(last_seen, file_last) if reg_last is not None else file_last
            except (ValueError, KeyError, TypeError, OverflowError):
                return self._invalid_trial_state()
            if not (math.isfinite(first_seen) and math.isfinite(last_seen) and 0 <= first_seen <= last_seen):
                return self._invalid_trial_state()
        if now + self.CLOCK_ROLLBACK_TOLERANCE_SECONDS < last_seen:
            return {
                "status": "clock_rollback",
                "active": False,
                "plan": "trial",
                "message": "Sistem saati geri alınmış; deneme doğrulanamadı.",
                "installation_id": self.installation_id(),
            }
        last_seen = max(last_seen, now)
        sealed_trial = self._seal_record({
            "machine_id": self.machine_id,
            "first_seen": first_seen,
            "last_seen": last_seen,
        })
        self._atomic_write(self.trial_path, sealed_trial)
        self._write_registry_anchor({"trial_first_seen": first_seen, "last_seen": last_seen})
        expires_at = first_seen + self.TRIAL_SECONDS
        remaining = max(0, int(expires_at - now))
        return {
            "status": "trial" if remaining else "expired",
            "active": bool(remaining),
            "plan": "trial",
            "message": "30 günlük deneme aktif." if remaining else "30 günlük deneme sona erdi.",
            "first_seen": first_seen,
            "expires_at": expires_at,
            "remaining_seconds": remaining,
            "remaining_days": (remaining + 86399) // 86400,
            "installation_id": self.installation_id(),
        }

    def _invalid_trial_state(self) -> dict[str, Any]:
        logger.warning("Invalid trial state; the existing record has not been reset.")
        return {
            "status": "invalid_state",
            "active": False,
            "plan": "trial",
            "message": "Deneme kaydı bozuk veya başka kuruluma ait; kayıt sıfırlanmadı.",
            "installation_id": self.installation_id(),
        }

    def _load_public_key(self) -> Any:
        if self._public_key is None:
            try:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                    Ed25519PublicKey,
                )
            except ImportError as exc:
                raise LicenseDependencyError("The cryptography package is required for license verification.") from exc
            self._public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(self._public_key_b64, validate=True))
        return self._public_key

    def _atomic_write(self, path: Path, value: dict[str, Any]) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            raise LicenseStateError("Lisans durumu kaydedilemedi; veri dizini izinlerini kontrol edin.") from exc

    @staticmethod
    def _b64_decode(value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    def _current_month_bucket(self, ts: float | None = None) -> str:
        return time.strftime("%Y-%m", time.gmtime(float(self._clock() if ts is None else ts)))

    def _current_day_bucket(self, ts: float | None = None) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(float(self._clock() if ts is None else ts)))

    def _plan_limits(self, st: dict[str, Any]) -> tuple[int, int, int | None, int]:
        plan = str(st.get("plan") or "trial")
        def_monthly, def_devices = self.PLAN_QUOTAS.get(plan, self.PLAN_QUOTAS["trial"])
        def_daily, def_total = self.PLAN_TRACKING_LIMITS.get(plan, self.PLAN_TRACKING_LIMITS["trial"])
        monthly = int(st.get("monthly_limit") or def_monthly)
        daily = int(st.get("daily_limit") or def_daily)
        total = st.get("total_limit")
        total_int = int(total) if isinstance(total, (int, float)) and not isinstance(total, bool) and int(total) > 0 else def_total
        devices = int(st.get("max_devices") or def_devices)
        return monthly, daily, total_int, devices

    def _load_quota_state(self, month_bucket: str, day_bucket: str) -> tuple[dict[str, Any], bool]:
        reg = self._read_registry_anchor()
        reg_total = int(reg.get("total_requests", 0)) if isinstance(reg, dict) and isinstance(reg.get("total_requests"), int) else 0
        default_state = {
            "machine_id": self.machine_id,
            "bucket": month_bucket,
            "day_bucket": day_bucket,
            "used_requests": 0,
            "daily_used": 0,
            "total_requests": max(0, reg_total),
            "devices": [self.installation_id()],
        }
        if not self.quota_path.is_file():
            return default_state, False
        try:
            data = json.loads(self.quota_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return default_state, True
            if "_mac" in data:
                ok_mac, _ = self._verify_sealed_record(data)
                if not ok_mac or data.get("machine_id") != self.machine_id:
                    return default_state, True
            total_requests = max(reg_total, max(0, int(data.get("total_requests", data.get("used_requests", 0)))))
            devices = [str(d)[:80] for d in data.get("devices", []) if isinstance(d, str) and d.strip()]
            stored_month = data.get("bucket")
            stored_day = data.get("day_bucket")
            used = max(0, int(data.get("used_requests", 0))) if stored_month == month_bucket else 0
            daily_used = max(0, int(data.get("daily_used", 0))) if stored_day == day_bucket else 0
            return {
                "machine_id": self.machine_id,
                "bucket": month_bucket,
                "day_bucket": day_bucket,
                "used_requests": used,
                "daily_used": daily_used,
                "total_requests": total_requests,
                "devices": devices or [self.installation_id()],
            }, False
        except (OSError, ValueError, TypeError):
            return default_state, True

    def quota_status(self) -> dict[str, Any]:
        st = self.status()
        plan = str(st.get("plan") or "trial")
        monthly_limit, daily_limit, total_limit, max_devices = self._plan_limits(st)
        now = float(self._clock())
        month_bucket = self._current_month_bucket(now)
        day_bucket = self._current_day_bucket(now)
        with self._lock:
            q, tampered = self._load_quota_state(month_bucket, day_bucket)
        remaining_total = None if total_limit is None else max(0, total_limit - q["total_requests"])
        return {
            "active": bool(st.get("active")) and not tampered,
            "license_status": "tampered_state" if tampered else str(st.get("status") or ""),
            "plan": plan,
            "bucket": month_bucket,
            "day_bucket": day_bucket,
            "used_requests": q["used_requests"],
            "monthly_limit": monthly_limit,
            "remaining_requests": max(0, monthly_limit - q["used_requests"]),
            "daily_used": q["daily_used"],
            "daily_limit": daily_limit,
            "remaining_daily_requests": max(0, daily_limit - q["daily_used"]),
            "total_requests": q["total_requests"],
            "total_limit": total_limit,
            "remaining_total_requests": remaining_total,
            "devices": q["devices"],
            "max_devices": max_devices,
            "tamper_protected": True,
            "tampered": tampered,
        }

    def consume_quota(self, payload: dict[str, Any]) -> dict[str, Any]:
        units = payload.get("units", 1)
        if isinstance(units, bool) or not isinstance(units, int) or not 1 <= units <= 1_000:
            raise ValueError("units must be an integer between 1 and 1000.")
        device_id = str(payload.get("device_id") or self.installation_id()).strip()[:80]
        st = self.status()
        if not st.get("active"):
            reason = str(st.get("status") or "license_inactive")
            if reason not in {"clock_rollback", "invalid_state", "expired", "wrong_machine"}:
                reason = "license_inactive"
            return {"allowed": False, "reason": reason, **self.quota_status()}
        plan = str(st.get("plan") or "trial")
        monthly_limit, daily_limit, total_limit, max_devices = self._plan_limits(st)
        now = float(self._clock())
        month_bucket = self._current_month_bucket(now)
        day_bucket = self._current_day_bucket(now)
        with self._lock:
            q, tampered = self._load_quota_state(month_bucket, day_bucket)
            if tampered:
                return {
                    "allowed": False,
                    "reason": "tampered_state",
                    "plan": plan,
                    "used_requests": q["used_requests"],
                    "monthly_limit": monthly_limit,
                }
            devices = list(q["devices"])
            if device_id not in devices:
                if len(devices) >= max_devices:
                    return {
                        "allowed": False,
                        "reason": "device_limit_exceeded",
                        "plan": plan,
                        "devices": devices,
                        "max_devices": max_devices,
                    }
                devices.append(device_id)
            if q["daily_used"] + units > daily_limit:
                return {
                    "allowed": False,
                    "reason": "daily_quota_exceeded",
                    "plan": plan,
                    "daily_used": q["daily_used"],
                    "daily_limit": daily_limit,
                }
            if q["used_requests"] + units > monthly_limit:
                return {
                    "allowed": False,
                    "reason": "monthly_quota_exceeded",
                    "plan": plan,
                    "used_requests": q["used_requests"],
                    "monthly_limit": monthly_limit,
                }
            if total_limit is not None and q["total_requests"] + units > total_limit:
                return {
                    "allowed": False,
                    "reason": "total_quota_exceeded",
                    "plan": plan,
                    "total_requests": q["total_requests"],
                    "total_limit": total_limit,
                }
            q["daily_used"] += units
            q["used_requests"] += units
            q["total_requests"] += units
            q["devices"] = devices
            self._atomic_write(self.quota_path, self._seal_record(q))
            self._write_registry_anchor({"total_requests": q["total_requests"], "last_seen": now})
        remaining_total = None if total_limit is None else max(0, total_limit - q["total_requests"])
        return {
            "allowed": True,
            "plan": plan,
            "bucket": month_bucket,
            "day_bucket": day_bucket,
            "used_requests": q["used_requests"],
            "monthly_limit": monthly_limit,
            "remaining_requests": monthly_limit - q["used_requests"],
            "daily_used": q["daily_used"],
            "daily_limit": daily_limit,
            "remaining_daily_requests": daily_limit - q["daily_used"],
            "total_requests": q["total_requests"],
            "total_limit": total_limit,
            "remaining_total_requests": remaining_total,
            "devices": devices,
            "max_devices": max_devices,
        }

    def _persistent_machine_id(self) -> str:
        """Pin the first computed fingerprint so container rebuilds keep the same installation id."""
        path = self.state_dir / "machine_id"
        try:
            stored = path.read_text(encoding="utf-8").strip().upper()
        except FileNotFoundError:
            stored = None
        except (OSError, UnicodeError) as exc:
            raise LicenseStateError("Kalıcı kurulum kimliği okunamadı; kayıt değiştirilmedi.") from exc
        if stored is not None:
            if len(stored) != 64 or any(char not in "0123456789ABCDEF" for char in stored):
                raise LicenseStateError("Kalıcı kurulum kimliği bozuk; kayıt değiştirilmedi.")
            return stored
        fingerprint = self._machine_fingerprint()
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(fingerprint, encoding="utf-8")
        except OSError as exc:
            raise LicenseStateError("Kalıcı kurulum kimliği kaydedilemedi.") from exc
        return fingerprint

    @staticmethod
    def _machine_fingerprint() -> str:
        components = [platform.node(), platform.machine()]
        machine_id_file = Path("/etc/machine-id")
        if os.name == "nt":
            try:
                import winreg

                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Cryptography",
                    0,
                    winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
                ) as key:
                    components.append(str(winreg.QueryValueEx(key, "MachineGuid")[0]))
            except OSError:
                pass
        elif machine_id_file.is_file():
            try:
                components.append(machine_id_file.read_text(encoding="utf-8").strip())
            except OSError:
                pass
        value = "|".join(item.strip().lower() for item in components if item)
        return hashlib.sha256(value.encode("utf-8")).hexdigest().upper()
