"""Offline KVKK / GDPR Data-Loss-Prevention (DLP) PII Redactor (TCKN/IBAN/Luhn Checksums) & k-Anonymity Auditor."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
import hashlib
import hmac
import logging
from pathlib import Path
import re
from typing import Any
import uuid

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class PrivacyDlpApprovalRequired(Exception):
    pass


class PrivacyDlpValidationError(Exception):
    pass


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,12}\b")
_TR_IBAN_RE = re.compile(r"\bTR\d{2}(?:[\s-]?\d{4}){5}[\s-]?\d{2}\b", re.IGNORECASE)
_ELEVEN_DIGITS_RE = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,18}\d(?!\d)")
_TR_PHONE_RE = re.compile(r"(?<!\d)(?:\+90|0)\s*\(?\s*5\d{2}\s*\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}(?!\d)")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")


def _is_valid_tckn(digits: str) -> bool:
    """Verify official Turkish Republic ID (TC Kimlik No) 10th and 11th modulo-10 checksum digits."""
    if len(digits) != 11 or not digits.isdigit() or digits[0] == "0":
        return False
    d = [int(c) for c in digits]
    d10 = ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10
    if d[9] != d10:
        return False
    d11 = sum(d[:10]) % 10
    return d[10] == d11


def _is_valid_iban_mod97(raw_iban: str) -> bool:
    """Verify ISO 7064 Mod-97-10 checksum for Turkish IBAN (`TR` + 24 digits = 26 chars)."""
    compact = re.sub(r"[\s-]+", "", raw_iban).upper()
    if len(compact) != 26 or not compact.startswith("TR") or not compact[2:].isdigit():
        return False
    rearranged = compact[4:] + compact[:4]
    numeric_str = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(numeric_str) % 97 == 1


def _is_valid_luhn_card(raw_card: str) -> bool:
    digits = re.sub(r"[\s-]+", "", raw_card)
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    # Exclude 11-digit TCKN or all-zero
    if len(set(digits)) == 1:
        return False
    total = 0
    rev = digits[::-1]
    for idx, ch in enumerate(rev):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class PrivacyDlpPlugin:
    manifest = PluginManifest(
        plugin_id="privacy_dlp",
        display_name="KVKK / GDPR Veri Sızıntısı Önleme (DLP) & k-Anonimlik Stüdyosu",
        description=(
            "Matematiksel sağlama toplamlı (TC Kimlik No Mod-10, TR IBAN ISO-7064 Mod-97, Kredi Kartı Luhn, E-posta, Telefon, JWT) "
            "çevrimdışı kişisel veri maskeleyici, HMAC takma-adlaştırıcı ve k-Anonimlik / l-Çeşitlilik denetçisi."
        ),
        actions=(
            "status",
            "scan_pii_and_secrets",
            "redact_for_cloud_prompt",
            "evaluate_k_anonymity",
            "export_dlp_audit_log",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "privacy_dlp",
                "checksum_verified_detectors": [
                    "TR_TCKN_Mod10",
                    "TR_IBAN_ISO7064_Mod97",
                    "CreditCard_Luhn",
                    "Email",
                    "TR_Mobile_Phone",
                    "JWT_Bearer_Token",
                ],
                "redaction_modes": ["placeholder_tags", "hmac_pseudonym", "mask_stars"],
                "privacy_metrics": ["k_anonymity", "l_diversity"],
            }

        if action == "scan_pii_and_secrets":
            return await run_thread(partial(self._scan_sync, payload), logger)

        if action == "redact_for_cloud_prompt":
            return await run_thread(partial(self._redact_sync, payload), logger)

        if action == "evaluate_k_anonymity":
            return await run_thread(partial(self._k_anonymity_sync, payload), logger)

        if action == "export_dlp_audit_log":
            if payload.get("approved") is not True:
                raise PrivacyDlpApprovalRequired("KVKK/GDPR DLP denetim sertifikasını dışa aktarmak için approved=true gereklidir.")
            return await run_thread(partial(self._export_audit_sync, payload), logger)

        raise ValueError(f"Unsupported privacy_dlp action: {action}")

    def _collect_spans(self, text: str) -> list[tuple[int, int, str, str]]:
        """Collect non-overlapping (start, end, category, matched_value) PII spans."""
        candidates: list[tuple[int, int, str, str]] = []

        for m in _TR_IBAN_RE.finditer(text):
            if _is_valid_iban_mod97(m.group(0)):
                candidates.append((m.start(), m.end(), "TR_IBAN", m.group(0)))

        for m in _JWT_RE.finditer(text):
            candidates.append((m.start(), m.end(), "JWT_TOKEN", m.group(0)))

        for m in _EMAIL_RE.finditer(text):
            candidates.append((m.start(), m.end(), "EMAIL", m.group(0)))

        for m in _TR_PHONE_RE.finditer(text):
            candidates.append((m.start(), m.end(), "TR_PHONE", m.group(0)))

        for m in _CARD_CANDIDATE_RE.finditer(text):
            if _is_valid_luhn_card(m.group(0)):
                candidates.append((m.start(), m.end(), "CREDIT_CARD", m.group(0)))

        for m in _ELEVEN_DIGITS_RE.finditer(text):
            if _is_valid_tckn(m.group(0)):
                candidates.append((m.start(), m.end(), "TR_TCKN", m.group(0)))

        # Sort by start index, longest match first, and drop overlapping inner matches
        candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        accepted: list[tuple[int, int, str, str]] = []
        cursor = -1
        for s, e, cat, val in candidates:
            if s >= cursor:
                accepted.append((s, e, cat, val))
                cursor = e
        return accepted

    def _scan_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text") or "")
        if not text.strip():
            raise PrivacyDlpValidationError("Taranacak text boş olamaz.")

        spans = self._collect_spans(text)
        counts: dict[str, int] = {}
        previews: list[dict[str, Any]] = []
        for s, e, cat, val in spans:
            counts[cat] = counts.get(cat, 0) + 1
            masked_preview = val[:3] + "***" + val[-2:] if len(val) > 6 else "***"
            previews.append({"category": cat, "offset": s, "length": e - s, "masked_preview": masked_preview})

        return {
            "pii_found": len(spans) > 0,
            "total_entities": len(spans),
            "counts_by_category": counts,
            "kvkk_cloud_transfer_blocked": len(spans) > 0,
            "entities": previews,
        }

    def _redact_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text") or "")
        if not text.strip():
            raise PrivacyDlpValidationError("Maskelenecek text boş olamaz.")
        mode = str(payload.get("mode") or "placeholder_tags").strip().lower()
        if mode not in {"placeholder_tags", "hmac_pseudonym", "mask_stars"}:
            raise PrivacyDlpValidationError("mode 'placeholder_tags', 'hmac_pseudonym' veya 'mask_stars' olmalıdır.")
        salt = str(payload.get("pseudonym_salt") or "deeppanda-local-kvkk-salt").encode("utf-8")

        spans = self._collect_spans(text)
        cat_counters: dict[str, int] = {}
        value_to_token: dict[tuple[str, str], str] = {}

        out_parts: list[str] = []
        last_idx = 0
        for s, e, cat, val in spans:
            out_parts.append(text[last_idx:s])
            norm_val = re.sub(r"\s+", "", val).lower()
            key = (cat, norm_val)
            if key not in value_to_token:
                cat_counters[cat] = cat_counters.get(cat, 0) + 1
                if mode == "placeholder_tags":
                    value_to_token[key] = f"[KVKK:{cat}_{cat_counters[cat]}]"
                elif mode == "hmac_pseudonym":
                    digest = hmac.new(salt, norm_val.encode("utf-8"), hashlib.sha256).hexdigest()[:10]
                    value_to_token[key] = f"[{cat}:{digest}]"
                else:
                    value_to_token[key] = "*" * max(6, min(len(val), 12))
            out_parts.append(value_to_token[key])
            last_idx = e
        out_parts.append(text[last_idx:])

        redacted = "".join(out_parts)
        return {
            "mode": mode,
            "redacted_entity_count": len(spans),
            "unique_entity_count": len(value_to_token),
            "safe_for_external_llm": True,
            "redacted_text": redacted,
            "redacted_sha256": hashlib.sha256(redacted.encode("utf-8")).hexdigest(),
        }

    def _k_anonymity_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        records = payload.get("records")
        quasi_cols = payload.get("quasi_identifiers")
        sensitive_col = str(payload.get("sensitive_attribute") or "").strip()

        if not isinstance(records, list) or not records:
            raise PrivacyDlpValidationError("records boş olmayan bir JSON kayıt listesi olmalıdır.")
        if not isinstance(quasi_cols, list) or not quasi_cols:
            raise PrivacyDlpValidationError("quasi_identifiers en az bir sütun adı içermelidir.")

        q_keys = [str(c) for c in quasi_cols]
        groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for row in records[:10000]:
            if not isinstance(row, dict):
                continue
            sig = tuple(str(row.get(col, "")) for col in q_keys)
            groups.setdefault(sig, []).append(row)

        if not groups:
            raise PrivacyDlpValidationError("Geçerli satır bulunamadı.")

        class_sizes = [len(g) for g in groups.values()]
        k_val = min(class_sizes)
        min_l_diversity = 0
        if sensitive_col:
            min_l_diversity = min(
                len({str(r.get(sensitive_col, "")) for r in g})
                for g in groups.values()
            )

        reid_risk = round(1.0 / max(1, k_val), 4)
        return {
            "record_count": sum(class_sizes),
            "equivalence_class_count": len(groups),
            "k_anonymity": k_val,
            "l_diversity": min_l_diversity if sensitive_col else None,
            "max_reidentification_probability": reid_risk,
            "kvkk_safe_threshold_k3_met": k_val >= 3,
            "recommendation": (
                "Veri kümesi k>=3 anonimlik eşiğini karşılıyor."
                if k_val >= 3
                else "Tekil yeniden kimliklendirme riski yüksek (k<3)! Yaş aralığı veya posta kodu genelleştirmesi uygulayın."
            ),
        }

    def _export_audit_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        red = self._redact_sync(payload)
        scan = self._scan_sync(payload)

        aid = f"dlp-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "privacy-dlp" / aid).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        # Store ONLY redacted text & counts — NEVER persist raw PII!
        md = (
            f"# DeepPanda KVKK / GDPR DLP Maskeleme Denetim Kaydı\n\n"
            f"- **Kayıt Kimliği:** `{aid}`\n"
            f"- **Maskeleme Modu:** `{red['mode']}`\n"
            f"- **Tespit & Maskelenen Varlık Sayısı:** `{red['redacted_entity_count']}` (`{scan['counts_by_category']}`)\n"
            f"- **Maskelenmiş Metin SHA-256:** `{red['redacted_sha256']}`\n\n"
            f"## Güvenli (Maskelenmiş) Çıktı\n\n```text\n{red['redacted_text']}\n```\n"
        )
        md_bytes = md.encode("utf-8")
        path = out_dir / "KVKK_DLP_AUDIT.md"
        path.write_bytes(md_bytes)
        return {
            "audit_id": aid,
            "audit_path": str(path),
            "audit_sha256": hashlib.sha256(md_bytes).hexdigest(),
            "raw_pii_persisted": False,
            "redacted_entity_count": red["redacted_entity_count"],
        }
