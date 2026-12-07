"""AI FinOps, Local GPU vs Cloud Energy/ROI Calculator & Structural Context Compressor."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
import hashlib
import json
import logging
import math
from pathlib import Path
import re
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class FinOpsApprovalRequired(Exception):
    pass


class FinOpsValidationError(Exception):
    pass


# USD per 1,000,000 tokens
_MODEL_PRICING_PER_1M: dict[str, dict[str, Any]] = {
    "sovereign_506m_local": {"label": "DeepPanda Sovereign 506M (Yerel GPU)", "in_usd": 0.0, "out_usd": 0.0, "tok_per_sec": 95.0, "local": True},
    "ollama_qwen_7b_local": {"label": "Ollama Qwen2.5-Coder 7B (Yerel GPU)", "in_usd": 0.0, "out_usd": 0.0, "tok_per_sec": 48.0, "local": True},
    "claude_sonnet_4_6": {"label": "Anthropic Claude Sonnet 4.6", "in_usd": 3.00, "out_usd": 15.00, "tok_per_sec": 65.0, "local": False},
    "gpt_4_1": {"label": "OpenAI GPT-4.1", "in_usd": 2.00, "out_usd": 8.00, "tok_per_sec": 75.0, "local": False},
    "gemini_2_5_flash": {"label": "Google Gemini 2.5 Flash", "in_usd": 0.15, "out_usd": 0.60, "tok_per_sec": 140.0, "local": False},
    "deepseek_v3": {"label": "DeepSeek-V3 API", "in_usd": 0.27, "out_usd": 1.10, "tok_per_sec": 60.0, "local": False},
    "groq_llama_70b": {"label": "Groq Llama-3.3-70B", "in_usd": 0.59, "out_usd": 0.79, "tok_per_sec": 260.0, "local": False},
}

_FENCE_SPLIT_RE = re.compile(r"(```[\s\S]*?```)")


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(math.ceil(len(text.encode("utf-8")) / 3.7)))


def _render_roi_svg(cloud_usd: float, hybrid_usd: float, local_elec_usd: float, cloud_label: str) -> str:
    width, height = 620, 210
    top_val = max(cloud_usd, hybrid_usd, local_elec_usd, 1.0)
    bars = [
        (f" Tam Bulut ({cloud_label[:24]})", cloud_usd, "#ef4444", 54),
        (" Hibrit (%80 Yerel + %20 Bulut)", hybrid_usd, "#f59e0b", 104),
        (" %100 Yerel DeepPanda (Elektrik)", local_elec_usd, "#10b981", 154),
    ]
    rects = []
    for label, val, color, y in bars:
        bar_w = max(6.0, (val / top_val) * 320.0)
        rects.append(
            f'<text x="18" y="{y + 15}" fill="#cbd5e1" font-family="Segoe UI, sans-serif" font-size="11">{label}</text>'
            f'<rect x="225" y="{y}" width="{bar_w:.1f}" height="22" rx="5" fill="{color}"/>'
            f'<text x="{233 + bar_w:.1f}" y="{y + 15}" fill="#f8fafc" font-family="Segoe UI, sans-serif" font-size="11" font-weight="600">${val:.2f}/ay</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" rx="10" fill="#0f172a"/>'
        '<text x="18" y="26" fill="#f8fafc" font-family="Segoe UI, sans-serif" font-size="13" font-weight="700">'
        "DeepPanda FinOps — Aylık Yapay Zekâ Maliyet Karşılaştırması (USD)</text>"
        + "".join(rects)
        + "</svg>"
    )


class FinOpsObservatoryPlugin:
    manifest = PluginManifest(
        plugin_id="finops_observatory",
        display_name="AI FinOps, Enerji/Karbon ROI & Bağlam Sıkıştırma Gözlemevi",
        description=(
            "Yerel GPU (Sovereign 506M / Ollama) ile bulut API (Claude, GPT, Gemini, DeepSeek, Groq) maliyet, "
            "elektrik (kWh), karbon ve gecikme ROI hesaplayıcısı; kod koruyucu yapısal prompt sıkıştırıcı."
        ),
        actions=(
            "status",
            "estimate_roi_and_energy",
            "compress_prompt_context",
            "recommend_routing_budget",
            "record_usage_event",
            "cost_breakdown_report",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    def _ledger_path(self) -> Path:
        return self._data_dir / "finops" / "usage_ledger.jsonl"

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "finops_observatory",
                "models_catalog": _MODEL_PRICING_PER_1M,
                "default_grid_carbon_kg_per_kwh": 0.42,
                "ledger_exists": self._ledger_path().is_file(),
            }

        if action == "estimate_roi_and_energy":
            return await run_thread(partial(self._estimate_roi_sync, payload), logger)

        if action == "compress_prompt_context":
            return await run_thread(partial(self._compress_context_sync, payload), logger)

        if action == "recommend_routing_budget":
            return await run_thread(partial(self._recommend_routing_sync, payload), logger)

        if action == "record_usage_event":
            if payload.get("approved") is not True:
                raise FinOpsApprovalRequired("FinOps kullanım kaydını deftere işlemek için approved=true gereklidir.")
            return await run_thread(partial(self._record_event_sync, payload), logger)

        if action == "cost_breakdown_report":
            return await run_thread(partial(self._cost_report_sync, payload), logger)

        raise ValueError(f"Unsupported finops_observatory action: {action}")

    def _estimate_roi_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _num(key: str, default: float) -> float:
            raw_v = payload.get(key)
            if raw_v is None or (isinstance(raw_v, str) and not raw_v.strip()):
                return default
            try:
                val = float(raw_v)
            except (TypeError, ValueError) as exc:
                raise FinOpsValidationError(f"{key} geçerli bir sayı olmalıdır ({raw_v!r}).") from exc
            if not math.isfinite(val):
                raise FinOpsValidationError(f"{key} sonlu bir sayı olmalıdır.")
            return val

        monthly_requests = int(_num("monthly_requests", 15000))
        avg_in_tok = int(_num("avg_input_tokens", 2400))
        avg_out_tok = int(_num("avg_output_tokens", 850))
        gpu_watts = _num("gpu_tdp_watts", 115.0)
        elec_rate = _num("electricity_usd_per_kwh", 0.11)
        ref_model = str(payload.get("reference_cloud_model") or "claude_sonnet_4_6").strip().lower()

        if monthly_requests <= 0 or avg_in_tok < 0 or avg_out_tok <= 0 or gpu_watts <= 0 or elec_rate < 0:
            raise FinOpsValidationError("İstek, token ve güç parametreleri pozitif olmalıdır.")
        if ref_model not in _MODEL_PRICING_PER_1M or _MODEL_PRICING_PER_1M[ref_model]["local"]:
            ref_model = "claude_sonnet_4_6"

        pricing = _MODEL_PRICING_PER_1M[ref_model]
        total_in_m = (monthly_requests * avg_in_tok) / 1_000_000.0
        total_out_m = (monthly_requests * avg_out_tok) / 1_000_000.0

        cloud_monthly_usd = round(total_in_m * pricing["in_usd"] + total_out_m * pricing["out_usd"], 2)

        # Local GPU active compute time at ~55 tok/sec effective generation + prefill
        total_gen_tokens = monthly_requests * (avg_out_tok + avg_in_tok * 0.08)
        gpu_active_hours = (total_gen_tokens / 55.0) / 3600.0
        local_kwh = round((gpu_watts * gpu_active_hours) / 1000.0, 3)
        local_elec_usd = round(local_kwh * elec_rate, 2)
        local_co2_kg = round(local_kwh * 0.42, 3)

        hybrid_monthly_usd = round(0.80 * local_elec_usd + 0.20 * cloud_monthly_usd, 2)
        monthly_savings_usd = round(max(0.0, cloud_monthly_usd - local_elec_usd), 2)
        annual_savings_usd = round(monthly_savings_usd * 12.0, 2)

        svg = _render_roi_svg(cloud_monthly_usd, hybrid_monthly_usd, local_elec_usd, pricing["label"])
        return {
            "reference_cloud_model": ref_model,
            "reference_cloud_label": pricing["label"],
            "monthly_requests": monthly_requests,
            "total_monthly_tokens": monthly_requests * (avg_in_tok + avg_out_tok),
            "cloud_only_monthly_usd": cloud_monthly_usd,
            "hybrid_80_20_monthly_usd": hybrid_monthly_usd,
            "local_deeppanda_electricity_usd": local_elec_usd,
            "local_gpu_active_hours": round(gpu_active_hours, 2),
            "local_energy_kwh": local_kwh,
            "local_carbon_kg_co2": local_co2_kg,
            "monthly_net_savings_usd": monthly_savings_usd,
            "annual_net_savings_usd": annual_savings_usd,
            "data_sovereignty_score": 100,
            "svg_chart": svg,
        }

    def _compress_context_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_text = str(payload.get("prompt_text") or "")
        if not raw_text.strip():
            raise FinOpsValidationError("prompt_text boş olamaz.")
        preserve_code = bool(payload.get("preserve_code_blocks", True))

        before_tokens = _estimate_tokens(raw_text)
        segments = _FENCE_SPLIT_RE.split(raw_text) if preserve_code else [raw_text]
        seen_paragraphs: set[str] = set()
        out_segments: list[str] = []
        deduped_blocks = 0

        for seg in segments:
            if preserve_code and seg.startswith("```") and seg.endswith("```"):
                out_segments.append(seg.strip())
                continue
            # Clean prose segment: strip banner lines (`====`, `----`), collapse whitespace, dedupe paragraphs
            cleaned_paras: list[str] = []
            for para in re.split(r"\n\s*\n+", seg):
                lines = []
                for line in para.splitlines():
                    s = line.strip()
                    if not s or re.match(r"^[-=_*#~]{5,}$", s):
                        continue
                    s = re.sub(r"[ \t]{2,}", " ", s)
                    lines.append(s)
                if not lines:
                    continue
                norm_para = "\n".join(lines)
                digest = hashlib.sha256(norm_para.casefold().encode("utf-8")).hexdigest()[:16]
                if len(norm_para) >= 40 and digest in seen_paragraphs:
                    deduped_blocks += 1
                    continue
                seen_paragraphs.add(digest)
                cleaned_paras.append(norm_para)
            if cleaned_paras:
                out_segments.append("\n\n".join(cleaned_paras))

        compressed = "\n\n".join(out_segments).strip()
        after_tokens = _estimate_tokens(compressed)
        saved = max(0, before_tokens - after_tokens)
        ratio = round((saved / max(1, before_tokens)) * 100.0, 2)
        # Savings per 1,000 calls at Claude Sonnet $3/1M input rate
        usd_saved_per_1k = round((saved * 1000 / 1_000_000.0) * 3.00, 4)

        return {
            "before_chars": len(raw_text),
            "after_chars": len(compressed),
            "before_tokens_est": before_tokens,
            "after_tokens_est": after_tokens,
            "tokens_saved": saved,
            "deduplicated_blocks": deduped_blocks,
            "compression_ratio_percent": ratio,
            "usd_saved_per_1k_claude_calls": usd_saved_per_1k,
            "compressed_text": compressed,
        }

    def _recommend_routing_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        budget_usd = float(payload.get("monthly_budget_usd") if payload.get("monthly_budget_usd") is not None else 0.0)
        vram_gb = float(payload.get("vram_gb") or 8.0)
        privacy = str(payload.get("privacy_tier") or "strict_offline").strip().lower()
        if budget_usd < 0 or vram_gb <= 0:
            raise FinOpsValidationError("monthly_budget_usd >= 0 ve vram_gb > 0 olmalıdır.")

        local_primary = (
            "qwen2.5-coder:14b + sovereign_506m" if vram_gb >= 12.0 else "sovereign_506m + qwen2.5-coder:7b"
        )
        if privacy == "strict_offline" or budget_usd == 0.0:
            policy = {
                "mode": "100_percent_sovereign_offline",
                "intent_and_fast_tools": "sovereign_506m_local",
                "code_and_debugging": local_primary,
                "rag_and_embeddings": "nomic-embed-text:latest (Qdrant Local)",
                "architecture_escalation": local_primary,
                "estimated_monthly_cloud_spend_usd": 0.0,
            }
        elif budget_usd <= 25.0:
            policy = {
                "mode": "frugal_hybrid_shield",
                "intent_and_fast_tools": "sovereign_506m_local",
                "code_and_debugging": local_primary,
                "rag_and_embeddings": "nomic-embed-text:latest (Qdrant Local)",
                "architecture_escalation": "gemini_2_5_flash / deepseek_v3 (yalnızca onaylı bulut yükseltmede)",
                "estimated_monthly_cloud_spend_usd": round(min(budget_usd, 12.5), 2),
            }
        else:
            policy = {
                "mode": "enterprise_hybrid_council",
                "intent_and_fast_tools": "sovereign_506m_local",
                "code_and_debugging": local_primary,
                "rag_and_embeddings": "nomic-embed-text:latest (Qdrant Local)",
                "architecture_escalation": "Ortak Hibrit Konsey (Claude Sonnet 4.6 + GPT-4.1 + Gemini 2.5)",
                "estimated_monthly_cloud_spend_usd": round(min(budget_usd, 65.0), 2),
            }

        return {
            "monthly_budget_usd": budget_usd,
            "vram_gb": vram_gb,
            "privacy_tier": privacy,
            "recommended_policy": policy,
        }

    def _record_event_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_id = str(payload.get("model_id") or "sovereign_506m_local").strip().lower()
        in_tok = max(0, int(payload.get("input_tokens") or 0))
        out_tok = max(0, int(payload.get("output_tokens") or 0))
        latency_ms = max(0.0, float(payload.get("latency_ms") or 0.0))

        pricing = _MODEL_PRICING_PER_1M.get(model_id, {"in_usd": 0.0, "out_usd": 0.0, "local": True})
        cost_usd = round((in_tok / 1e6) * pricing["in_usd"] + (out_tok / 1e6) * pricing["out_usd"], 6)
        avoided_claude_usd = (
            round((in_tok / 1e6) * 3.00 + (out_tok / 1e6) * 15.00, 6) if pricing.get("local") else 0.0
        )

        rec = {
            "ts": datetime.now(UTC).isoformat(),
            "model_id": model_id,
            "local": bool(pricing.get("local", True)),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "latency_ms": round(latency_ms, 2),
            "cost_usd": cost_usd,
            "avoided_cloud_usd": avoided_claude_usd,
        }
        lp = self._ledger_path()
        lp.parent.mkdir(parents=True, exist_ok=True)
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return {"recorded": True, "entry": rec}

    def _cost_report_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        _ = payload
        lp = self._ledger_path()
        entries: list[dict[str, Any]] = []
        if lp.is_file():
            for line in lp.read_text(encoding="utf-8").splitlines()[-5000:]:
                if line.strip():
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

        by_model: dict[str, dict[str, Any]] = {}
        total_spend = 0.0
        total_avoided = 0.0
        for item in entries:
            m = str(item.get("model_id") or "unknown")
            bucket = by_model.setdefault(
                m,
                {"calls": 0, "tokens": 0, "cost_usd": 0.0, "avoided_cloud_usd": 0.0, "avg_latency_ms": 0.0},
            )
            bucket["calls"] += 1
            bucket["tokens"] += int(item.get("input_tokens") or 0) + int(item.get("output_tokens") or 0)
            bucket["cost_usd"] = round(bucket["cost_usd"] + float(item.get("cost_usd") or 0.0), 6)
            bucket["avoided_cloud_usd"] = round(
                bucket["avoided_cloud_usd"] + float(item.get("avoided_cloud_usd") or 0.0), 6
            )
            bucket["avg_latency_ms"] = round(
                bucket["avg_latency_ms"] + (float(item.get("latency_ms") or 0.0) - bucket["avg_latency_ms"]) / bucket["calls"],
                2,
            )
            total_spend += float(item.get("cost_usd") or 0.0)
            total_avoided += float(item.get("avoided_cloud_usd") or 0.0)

        return {
            "total_events": len(entries),
            "total_spend_usd": round(total_spend, 6),
            "total_avoided_cloud_usd": round(total_avoided, 6),
            "by_model": by_model,
        }
