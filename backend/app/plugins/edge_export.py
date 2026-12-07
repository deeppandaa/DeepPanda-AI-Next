"""Edge AI & GGUF / INT8 / NF4 Quantization VRAM + KV-Cache Planner & Ollama Modelfile Packager (`edge_export`)."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
import hashlib
import logging
from pathlib import Path
import re
from typing import Any
import uuid

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class EdgeExportApprovalRequired(Exception):
    pass


class EdgeExportValidationError(Exception):
    pass


# Effective bits per parameter including block-scale overhead
_QUANT_BITS: dict[str, float] = {
    "BF16": 16.0,
    "Q8_0": 8.5,
    "Q6_K": 6.56,
    "Q5_K_M": 5.69,
    "Q4_K_M": 4.85,
    "IQ3_XS": 3.30,
}

_HARDWARE_TARGETS: dict[str, dict[str, Any]] = {
    "rtx_4060_8gb": {"title": "NVIDIA RTX 4060 Laptop/Desktop (8 GB VRAM)", "vram_gb": 8.0, "bw_gb_s": 272.0},
    "rtx4060_plus_intel_igpu_47gb": {
        "title": "NVIDIA RTX 4060 (8 GB) + Intel iGPU Paylaşılan Havuz (47.7 GB Hibrit)",
        "vram_gb": 51.7,
        "bw_gb_s": 108.0,
    },
    "rtx_4090_24gb": {"title": "NVIDIA RTX 4090 (24 GB VRAM)", "vram_gb": 24.0, "bw_gb_s": 1008.0},
    "jetson_orin_nano_8gb": {"title": "NVIDIA Jetson Orin Nano Edge (8 GB Paylaşımlı)", "vram_gb": 6.4, "bw_gb_s": 68.0},
    "apple_m3_16gb": {"title": "Apple Silicon M3 Unified (16 GB Birleşik Bellek)", "vram_gb": 12.5, "bw_gb_s": 100.0},
    "cpu_avx2_ddr5_32gb": {"title": "x86-64 AVX2 Sunucu/PC (32 GB DDR5 RAM)", "vram_gb": 26.0, "bw_gb_s": 64.0},
}


class EdgeExportPlugin:
    manifest = PluginManifest(
        plugin_id="edge_export",
        display_name="Edge AI, GGUF Kuantizasyon VRAM/KV-Cache Planlayıcı & Modelfile Üretici",
        description=(
            "GGUF (Q4_K_M..Q8_0) ve BF16 kuantizasyon formatları için GQA KV-Cache + VRAM sığma matrisi, "
            "bellek bant genişliği (tok/sn) kestirimi ve üretime hazır Ollama Modelfile + llama-quantize reçetesi."
        ),
        actions=(
            "status",
            "plan_quantization_vram",
            "hardware_fit_matrix",
            "generate_ollama_modelfile",
            "save_deployment_recipe",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "edge_export",
                "quantization_formats": list(_QUANT_BITS.keys()),
                "hardware_targets": {k: v["title"] for k, v in _HARDWARE_TARGETS.items()},
            }

        if action == "plan_quantization_vram":
            return await run_thread(partial(self._plan_vram_sync, payload), logger)

        if action == "hardware_fit_matrix":
            return await run_thread(partial(self._fit_matrix_sync, payload), logger)

        if action == "generate_ollama_modelfile":
            return await run_thread(partial(self._generate_modelfile_sync, payload), logger)

        if action == "save_deployment_recipe":
            if payload.get("approved") is not True:
                raise EdgeExportApprovalRequired("Edge GGUF ve Ollama dağıtım reçetesini diske kaydetmek için approved=true gereklidir.")
            return await run_thread(partial(self._save_recipe_sync, payload), logger)

        raise ValueError(f"Unsupported edge_export action: {action}")

    def _estimate_single(
        self,
        param_b: float,
        ctx_len: int,
        gqa_ratio: int,
        quant: str,
        hw_vram_gb: float,
        hw_bw_gb_s: float,
    ) -> dict[str, Any]:
        bits = _QUANT_BITS[quant]
        weights_gb = (param_b * 1e9 * (bits / 8.0)) / (1024 ** 3)
        # Approximate Transformer layers & hidden dim from parameter scale
        layers = max(12, int(round(28 * ((param_b / 0.5) ** 0.22))))
        d_model = max(1024, int(round(1280 * ((param_b / 0.5) ** 0.34))))
        kv_dim = max(256, d_model // max(1, gqa_ratio))
        # FP16 KV-Cache (2 bytes K + 2 bytes V) or Q8_0 KV-Cache (50% when quant != BF16)
        kv_bytes_per_elem = 2.0 if quant == "BF16" else 1.0
        kv_cache_gb = (2.0 * layers * kv_dim * ctx_len * kv_bytes_per_elem) / (1024 ** 3)
        runtime_overhead_gb = 0.45 + 0.04 * weights_gb
        total_gb = round(weights_gb + kv_cache_gb + runtime_overhead_gb, 3)

        if total_gb <= hw_vram_gb * 0.85:
            fit = "fits_comfortably"
        elif total_gb <= hw_vram_gb:
            fit = "tight_fit"
        else:
            fit = "oom_exceeded"

        est_tok_s = round((hw_bw_gb_s * 0.68) / max(weights_gb, 0.15), 1) if fit != "oom_exceeded" else 0.0
        return {
            "quantization": quant,
            "bits_per_weight": bits,
            "weights_gb": round(weights_gb, 3),
            "kv_cache_gb": round(kv_cache_gb, 3),
            "total_vram_gb": total_gb,
            "fit_status": fit,
            "estimated_tokens_per_sec": est_tok_s,
        }

    def _plan_vram_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        param_b = float(payload.get("param_billions") or 7.0)
        ctx_len = int(payload.get("context_length") or 8192)
        gqa_ratio = min(max(int(payload.get("gqa_ratio") or 4), 1), 16)
        hw_key = str(payload.get("hardware_target") or "rtx_4060_8gb").strip().lower()
        if param_b <= 0 or ctx_len < 256:
            raise EdgeExportValidationError("param_billions > 0 ve context_length >= 256 olmalıdır.")

        hw = _HARDWARE_TARGETS.get(hw_key, _HARDWARE_TARGETS["rtx_4060_8gb"])
        table = [
            self._estimate_single(param_b, ctx_len, gqa_ratio, q, hw["vram_gb"], hw["bw_gb_s"])
            for q in _QUANT_BITS
        ]
        recommended = next((row for row in table if row["fit_status"] == "fits_comfortably"), None)
        if recommended is None:
            recommended = next((row for row in table if row["fit_status"] == "tight_fit"), None)

        return {
            "param_billions": param_b,
            "context_length": ctx_len,
            "gqa_ratio": gqa_ratio,
            "hardware_target": hw_key,
            "hardware_title": hw["title"],
            "available_vram_gb": hw["vram_gb"],
            "recommended_quantization": recommended["quantization"] if recommended else "OFFLOAD_REQUIRED",
            "quantization_table": table,
        }

    def _fit_matrix_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        param_b = float(payload.get("param_billions") or 7.0)
        ctx_len = int(payload.get("context_length") or 8192)
        quant = str(payload.get("quantization") or "Q4_K_M").strip().upper()
        if quant not in _QUANT_BITS:
            raise EdgeExportValidationError(f"Desteklenmeyen kuantizasyon: {quant}. Geçerli: {list(_QUANT_BITS)}")
        if param_b <= 0 or ctx_len < 256:
            raise EdgeExportValidationError("param_billions > 0 ve context_length >= 256 olmalıdır.")

        matrix: list[dict[str, Any]] = []
        for hw_id, hw in _HARDWARE_TARGETS.items():
            est = self._estimate_single(param_b, ctx_len, 4, quant, hw["vram_gb"], hw["bw_gb_s"])
            matrix.append(
                {
                    "hardware_id": hw_id,
                    "hardware_title": hw["title"],
                    "available_vram_gb": hw["vram_gb"],
                    **est,
                }
            )
        return {"param_billions": param_b, "quantization": quant, "context_length": ctx_len, "devices": matrix}

    def _generate_modelfile_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_name = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(payload.get("model_name") or "deeppanda-edge-coder").strip())[:60]
        gguf_file = str(payload.get("gguf_filename") or f"{model_name}.Q4_K_M.gguf").strip()
        quant = str(payload.get("quantization") or "Q4_K_M").strip().upper()
        if quant not in _QUANT_BITS:
            quant = "Q4_K_M"
        num_ctx = min(max(int(payload.get("context_length") or 8192), 512), 131072)
        temp = float(payload.get("temperature") if payload.get("temperature") is not None else 0.15)

        modelfile = (
            f"# DeepPanda Edge Export — Auto-Generated Ollama Modelfile ({quant})\n"
            f"FROM ./{gguf_file}\n\n"
            f"PARAMETER num_ctx {num_ctx}\n"
            f"PARAMETER temperature {temp:.2f}\n"
            "PARAMETER top_p 0.90\n"
            "PARAMETER repeat_penalty 1.08\n"
            'PARAMETER stop "<|im_end|>"\n'
            'PARAMETER stop "<|endoftext|>"\n\n'
            'SYSTEM """Sen DeepPanda AI yerel mühendislik asistanısın. '
            "Yanıtlarını açık, deterministik, tip güvenli DP-PureCode ilkeleriyle ve Türkçe üret.\"\"\"\n"
        )
        quantize_cmd = f"llama-quantize ./{model_name}-bf16.gguf ./{gguf_file} {quant}"
        ollama_cmd = f"ollama create {model_name}:latest -f ./Modelfile"
        return {
            "model_name": model_name,
            "quantization": quant,
            "modelfile": modelfile,
            "llama_cpp_quantize_command": quantize_cmd,
            "ollama_create_command": ollama_cmd,
            "modelfile_sha256": hashlib.sha256(modelfile.encode("utf-8")).hexdigest(),
        }

    def _save_recipe_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        mf = self._generate_modelfile_sync(payload)
        plan = self._plan_vram_sync(payload)

        rid = f"edge-{mf['model_name']}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "edge-deployments" / rid).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        mf_path = out_dir / "Modelfile"
        mf_path.write_text(mf["modelfile"], encoding="utf-8")
        guide_md = (
            f"# DeepPanda Edge AI Dağıtım Reçetesi — `{mf['model_name']}`\n\n"
            f"- **Hedef Donanım:** `{plan['hardware_title']}` (`{plan['available_vram_gb']} GB`)\n"
            f"- **Önerilen Kuantizasyon:** `{plan['recommended_quantization']}`\n"
            f"- **GGUF Dönüşüm Komutu:** `{mf['llama_cpp_quantize_command']}`\n"
            f"- **Ollama Kayıt Komutu:** `{mf['ollama_create_command']}`\n"
        )
        guide_path = out_dir / "EDGE_DEPLOY_PLAN.md"
        guide_path.write_text(guide_md, encoding="utf-8")
        return {
            "recipe_dir": str(out_dir),
            "modelfile_path": str(mf_path),
            "guide_path": str(guide_path),
            "recommended_quantization": plan["recommended_quantization"],
            "modelfile_sha256": mf["modelfile_sha256"],
        }
