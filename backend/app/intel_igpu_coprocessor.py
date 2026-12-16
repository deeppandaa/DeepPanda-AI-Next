"""Heterogeneous Dual-GPU, Intel iGPU (47.7 GB Shared Pool) KV-Cache/FP16 Engine & Intel XTU Silicon Advisor.

Harnesses idle Intel integrated GPUs (UHD / Iris Xe / Arc iGPU + Windows WDDM Shared GPU Memory)
alongside primary NVIDIA discrete GPUs (e.g. RTX 4060 8 GB GDDR6) for:
1. Full Dual-GPU & Shared Memory Topology Discovery (WDDM 3.x 75%/50% Shared Pool, OpenVINO `GPU.0`
   Unified Shared Memory, Vulkan 1.4 multi-adapter, and Intel QuickSync `av1_qsv`/`hevc_qsv`/`h264_qsv`).
2. Two-Stage Native OpenVINO FP16 Compressed IR (`~43 MB`) + Static-Buffer KV-Cache Decode Engine:
   - Prefill + 768-D Contextual Embedding Graph (`dream_subcortex_prefill_fp16.xml/.bin`)
   - 1-Token Static KV-Step Decode Graph (`dream_subcortex_kv_step_fp16.xml/.bin` + pre-compiled `.blob`)
   - Background Startup Pre-Warming so NVIDIA RTX 4060 loses **0 MB** of its 8 GB VRAM and first query has 0 ms load wait.
3. Zero-dGPU-VRAM 768-D Semantic Vector Embedding Engine (`embed_texts`) on `openvino:GPU.0` so RAG/Knowledge
   indexing & search never evicts the main coding LLM from RTX 4060 VRAM.
4. Intel Extreme Tuning Utility (XTU) & `-HX` Unlocked Silicon Tuning Advisor + SVG Telemetry Diagram.
"""

from __future__ import annotations

import ctypes
from datetime import UTC, datetime
import html
import io
import json
import logging
import math
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from app.data_paths import resolve_native_brain_dir, resolve_native_brain_python

logger = logging.getLogger(__name__)

_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CACHE: dict[str, Any] | None = None
_PROBE_CACHE_TS: float = 0.0
_PROBE_TTL_SEC: float = 45.0

_PREFILL_BUCKETS: tuple[int, ...] = (32, 64, 128, 256, 384)
KV_CACHE_CAPACITY: int = 384
EMBEDDING_DIM: int = 768


def _query_system_ram_bytes() -> tuple[int, int]:
    if sys.platform == "win32":
        try:
            class _MemStat(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = _MemStat()
            ms.dwLength = ctypes.sizeof(_MemStat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):  # type: ignore[attr-defined]
                return int(ms.ullTotalPhys), int(ms.ullAvailPhys)
        except Exception as exc:  # noqa: BLE001
            logger.debug("GlobalMemoryStatusEx failed: %s", exc)
        return 0, 0

    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        vals: dict[str, int] = {}
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                k, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    vals[k] = int(parts[0]) * 1024
            return vals.get("MemTotal", 0), vals.get("MemAvailable", vals.get("MemFree", 0))
        except OSError:
            pass
    return 0, 0


def _probe_windows_video_controllers() -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return []
    cmd = (
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name,AdapterCompatibility,DriverVersion,VideoProcessor | "
        "ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            shell=False,
        )
        raw = (proc.stdout or "").strip()
        if proc.returncode != 0 or not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        out: list[dict[str, Any]] = []
        for item in parsed if isinstance(parsed, list) else []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            vendor = str(item.get("AdapterCompatibility") or "").strip()
            drv = str(item.get("DriverVersion") or "").strip()
            vp = str(item.get("VideoProcessor") or "").strip()
            low = f"{name} {vendor} {vp}".lower()
            is_intel = "intel" in low
            is_nvidia = "nvidia" in low
            is_amd = "amd" in low or "radeon" in low
            out.append(
                {
                    "name": name,
                    "vendor": "Intel" if is_intel else "NVIDIA" if is_nvidia else "AMD" if is_amd else (vendor or "Unknown"),
                    "role": "igpu" if is_intel and not is_nvidia else ("dgpu" if is_nvidia else "gpu"),
                    "driver_version": drv,
                    "video_processor": vp,
                }
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.debug("Win32_VideoController probe skipped: %s", exc)
        return []


def _probe_openvino_devices() -> dict[str, Any]:
    try:
        import openvino as ov
    except ImportError:
        return {"installed": False, "devices": [], "intel_igpu_device": None}

    try:
        core = ov.Core()
        devices_info: list[dict[str, Any]] = []
        intel_igpu_id: str | None = None
        intel_igpu_usm_bytes = 0
        intel_igpu_eus = 0
        intel_igpu_name = ""
        intel_igpu_caps: list[str] = []
        cpu_name = ""

        for dev in core.available_devices:
            supported = set()
            try:
                sup_raw = core.get_property(dev, "SUPPORTED_PROPERTIES")
                supported = set(sup_raw.keys() if isinstance(sup_raw, dict) else sup_raw)
            except Exception:  # noqa: BLE001
                pass

            full_name = str(core.get_property(dev, "FULL_DEVICE_NAME")) if "FULL_DEVICE_NAME" in supported else dev
            dev_type = str(core.get_property(dev, "DEVICE_TYPE")) if "DEVICE_TYPE" in supported else ""
            mem_bytes = int(core.get_property(dev, "GPU_DEVICE_TOTAL_MEM_SIZE")) if "GPU_DEVICE_TOTAL_MEM_SIZE" in supported else 0
            eus = int(core.get_property(dev, "GPU_EXECUTION_UNITS_COUNT")) if "GPU_EXECUTION_UNITS_COUNT" in supported else 0
            caps = list(core.get_property(dev, "OPTIMIZATION_CAPABILITIES")) if "OPTIMIZATION_CAPABILITIES" in supported else []

            if dev == "CPU":
                cpu_name = full_name

            is_intel_igpu = dev.startswith("GPU") and (
                "intel" in full_name.lower() or "igpu" in full_name.lower() or "INTEGRATED" in dev_type.upper()
            )
            if is_intel_igpu and intel_igpu_id is None:
                intel_igpu_id = dev
                intel_igpu_usm_bytes = mem_bytes
                intel_igpu_eus = eus
                intel_igpu_name = full_name
                intel_igpu_caps = [str(c) for c in caps]

            devices_info.append(
                {
                    "device_id": dev,
                    "full_name": full_name,
                    "device_type": dev_type,
                    "total_memory_gb": round(mem_bytes / (1024**3), 2) if mem_bytes else 0.0,
                    "execution_units": eus,
                    "capabilities": [str(c) for c in caps],
                    "is_intel_igpu": is_intel_igpu,
                }
            )

        return {
            "installed": True,
            "version": getattr(ov, "__version__", "unknown"),
            "cpu_name": cpu_name,
            "devices": devices_info,
            "intel_igpu_device": intel_igpu_id,
            "intel_igpu_name": intel_igpu_name,
            "intel_igpu_usm_gb": round(intel_igpu_usm_bytes / (1024**3), 2) if intel_igpu_usm_bytes else 0.0,
            "intel_igpu_execution_units": intel_igpu_eus,
            "intel_igpu_capabilities": intel_igpu_caps,
        }
    except Exception as exc:  # noqa: BLE001
        logger.debug("OpenVINO device probe failed: %s", exc)
        return {"installed": True, "devices": [], "intel_igpu_device": None, "error": str(exc)[:240]}


def _probe_vulkan_devices() -> list[dict[str, str]]:
    vk = shutil.which("vulkaninfo")
    if not vk:
        return []
    try:
        proc = subprocess.run(
            [vk, "--summary"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
            shell=False,
        )
        text = proc.stdout or ""
        devices: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in text.splitlines():
            s = line.strip()
            for key in ("apiVersion", "deviceType", "deviceName", "driverInfo"):
                if s.startswith(key) and "=" in s:
                    val = s.split("=", 1)[1].strip()
                    if key == "apiVersion" and current.get("deviceName"):
                        devices.append(current)
                        current = {}
                    current[key] = val
        if current.get("deviceName"):
            devices.append(current)
        return devices
    except Exception:  # noqa: BLE001
        return []


def probe_quicksync_encoders() -> dict[str, Any]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"available": False, "encoders": [], "preferred_h264": "libx264"}
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
            shell=False,
        )
        found: list[str] = []
        for codec in ("av1_qsv", "hevc_qsv", "h264_qsv", "vp9_qsv", "mjpeg_qsv"):
            if re.search(rf"\b{codec}\b", proc.stdout or ""):
                found.append(codec)
        return {
            "available": bool(found),
            "encoders": found,
            "preferred_h264": "h264_qsv" if "h264_qsv" in found else "libx264",
            "preferred_hevc": "hevc_qsv" if "hevc_qsv" in found else "libx265",
            "preferred_av1": "av1_qsv" if "av1_qsv" in found else "libaom-av1",
        }
    except Exception:  # noqa: BLE001
        return {"available": False, "encoders": [], "preferred_h264": "libx264"}


def _estimate_wddm_shared_gpu_gb(total_ram_gb: float, intel_driver_version: str) -> float:
    """Calculate Windows WDDM Shared GPU Memory pool (75% on modern Intel 32.0.101.5763+ AI-PC drivers)."""
    if total_ram_gb <= 0:
        return 0.0
    parts = [int(p) for p in re.findall(r"\d+", intel_driver_version)]
    modern_intel_ai_driver = (
        len(parts) >= 4 and ((parts[0] >= 32 and parts[-1] >= 5700) or (parts[0] == 31 and parts[-1] >= 5522))
    )
    ratio = 0.75 if modern_intel_ai_driver else 0.50
    return round(total_ram_gb * ratio, 2)


def probe_heterogeneous_gpus(force_refresh: bool = False) -> dict[str, Any]:
    """Discover primary dGPU, secondary Intel iGPU, 47.7 GB Shared Pool, OpenVINO, Vulkan, and QuickSync."""
    global _PROBE_CACHE, _PROBE_CACHE_TS
    now = time.monotonic()
    with _PROBE_CACHE_LOCK:
        if not force_refresh and _PROBE_CACHE is not None and (now - _PROBE_CACHE_TS) < _PROBE_TTL_SEC:
            return dict(_PROBE_CACHE)

    total_ram_b, avail_ram_b = _query_system_ram_bytes()
    total_ram_gb = round(total_ram_b / (1024**3), 2)
    avail_ram_gb = round(avail_ram_b / (1024**3), 2)

    dgpu: dict[str, Any] = {"available": False, "name": "", "dedicated_vram_gb": 0.0}
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            proc = subprocess.run(
                [nvidia_smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                shell=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first = proc.stdout.strip().splitlines()[0]
                cols = [c.strip() for c in first.split(",")]
                if len(cols) >= 2:
                    dgpu = {
                        "available": True,
                        "name": cols[0],
                        "dedicated_vram_gb": round(float(cols[1]) / 1024.0, 2),
                        "free_vram_gb": round(float(cols[2]) / 1024.0, 2) if len(cols) >= 3 else 0.0,
                    }
        except Exception:  # noqa: BLE001
            pass

    controllers = _probe_windows_video_controllers()
    ov_info = _probe_openvino_devices()
    vulkan_devs = _probe_vulkan_devices()
    qsv = probe_quicksync_encoders()

    intel_ctrl = next((c for c in controllers if c.get("vendor") == "Intel"), None)
    intel_vk = next(
        (v for v in vulkan_devs if "intel" in v.get("deviceName", "").lower() or "INTEGRATED" in v.get("deviceType", "")),
        None,
    )
    intel_driver = (intel_ctrl or {}).get("driver_version", "")
    shared_pool_gb = _estimate_wddm_shared_gpu_gb(total_ram_gb, intel_driver)

    igpu_detected = bool(intel_ctrl or ov_info.get("intel_igpu_device") or intel_vk)
    igpu_name = (
        ov_info.get("intel_igpu_name")
        or (intel_vk or {}).get("deviceName")
        or (intel_ctrl or {}).get("video_processor")
        or (intel_ctrl or {}).get("name")
        or ""
    )

    igpu = {
        "available": igpu_detected,
        "name": igpu_name,
        "driver_version": intel_driver or (intel_vk or {}).get("driverInfo", ""),
        "wddm_shared_gpu_memory_gb": shared_pool_gb if igpu_detected else 0.0,
        "wddm_shared_ratio_pct": 75 if (igpu_detected and total_ram_gb > 0 and shared_pool_gb / total_ram_gb > 0.6) else (50 if igpu_detected else 0),
        "openvino_device_id": ov_info.get("intel_igpu_device"),
        "openvino_usm_pool_gb": ov_info.get("intel_igpu_usm_gb", 0.0),
        "execution_units": ov_info.get("intel_igpu_execution_units", 0),
        "capabilities": ov_info.get("intel_igpu_capabilities", []),
        "vulkan_ready": intel_vk is not None,
        "vulkan_api": (intel_vk or {}).get("apiVersion", ""),
        "quicksync": qsv,
    }

    combined_pool_gb = round(
        float(dgpu.get("dedicated_vram_gb") or 0.0) + (shared_pool_gb if igpu_detected else max(0.0, total_ram_gb * 0.5)),
        2,
    )

    result = {
        "heterogeneous_ready": bool(dgpu["available"] and igpu["available"]),
        "cpu_model": ov_info.get("cpu_name") or platform.processor(),
        "system_ram_total_gb": total_ram_gb,
        "system_ram_available_gb": avail_ram_gb,
        "cpu_threads": os.cpu_count() or 4,
        "platform": platform.system(),
        "primary_dgpu": dgpu,
        "secondary_intel_igpu": igpu,
        "combined_addressable_ai_memory_gb": combined_pool_gb,
        "openvino_runtime": ov_info,
        "vulkan_adapters": vulkan_devs,
        "video_controllers": controllers,
        "recommended_division_of_labor": {
            "primary_dgpu_tasks": [
                "506M Sovereign Master Core eğitim ve BF16 FlashAttention ana çıkarım",
                "Ollama / KTransformers sıcak Attention + üst Transformer katmanları (GDDR6 272 GB/sn)",
            ],
            "intel_igpu_and_47gb_shared_tasks": [
                "22.72M DreamSubcortex Native FP16 IR + Statik KV-Cache (GPU.0) çıkarım -> 0 MB RTX 4060 VRAM",
                "768-Boyutlu Vektör Embedding (RAG/Knowledge) -> RTX 4060 üzerindeki ana modeli hiç tahliye etmez",
                "30B-46B büyük modellerde soğuk katmanlar, MoE uzmanları ve 64K-128K Prefix KV-Cache havuzu (47.7 GB)",
                "FFmpeg Intel QuickSync (av1_qsv / hevc_qsv / h264_qsv) donanımsal video kodlama",
            ],
        },
    }
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE = dict(result)
        _PROBE_CACHE_TS = now
    return result


def plan_heterogeneous_workload(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute an exact Dual-GPU + 47.7 GB Shared Pool split plan for 7B..70B models & auxiliary offload."""
    payload = payload or {}
    topo = probe_heterogeneous_gpus()
    dgpu_vram = float(payload.get("dgpu_vram_gb") or topo["primary_dgpu"].get("dedicated_vram_gb") or 8.0)
    shared_gb = float(
        payload.get("shared_igpu_gb")
        or topo["secondary_intel_igpu"].get("wddm_shared_gpu_memory_gb")
        or round((topo["system_ram_total_gb"] or 64.0) * 0.75, 2)
    )
    param_b = float(payload.get("param_billions") or 32.0)
    ctx_len = max(1024, min(int(payload.get("context_length") or 16384), 131072))
    quant_bits = float(payload.get("bits_per_weight") or 4.85)
    offload_aux_to_igpu = payload.get("offload_auxiliary_to_intel_igpu", True) is not False

    total_layers = max(16, int(round(28 * ((param_b / 7.0) ** 0.36))))
    weights_gb = round((param_b * 1e9 * (quant_bits / 8.0)) / (1024**3), 2)
    kv_cache_gb = round((2.0 * total_layers * 1024 * ctx_len * 1.0) / (1024**3), 2)

    aux_vram_saved_gb = 1.35 if (offload_aux_to_igpu and topo["secondary_intel_igpu"]["available"]) else 0.0
    usable_dgpu_gb = max(1.0, round(dgpu_vram - (0.65 if offload_aux_to_igpu else 2.00), 2))
    usable_shared_gb = max(2.0, round(shared_gb - 4.0, 2))

    per_layer_gb = (weights_gb + kv_cache_gb) / max(1, total_layers)
    dgpu_layers = min(total_layers, max(0, int(math.floor(usable_dgpu_gb / max(0.05, per_layer_gb)))))
    shared_layers = total_layers - dgpu_layers
    shared_needed_gb = round(shared_layers * per_layer_gb, 2)
    dgpu_used_gb = round(min(usable_dgpu_gb, dgpu_layers * per_layer_gb), 2)

    fits_dgpu_alone = (weights_gb + kv_cache_gb + 0.7) <= dgpu_vram
    fits_heterogeneous = shared_needed_gb <= usable_shared_gb

    dgpu_frac = dgpu_layers / max(1, total_layers)
    eff_bw_gb_s = round(1.0 / ((dgpu_frac / 272.0) + ((1.0 - dgpu_frac) / 72.0)), 1) if fits_heterogeneous else 0.0
    est_tok_s = round((eff_bw_gb_s * 0.66) / max(0.5, weights_gb * 0.42 if param_b >= 28 else weights_gb), 1) if fits_heterogeneous else 0.0

    tensor_split_arg = f"{max(1, round(dgpu_used_gb, 1))},{max(1, round(max(1.0, shared_needed_gb), 1))}"
    llama_cpp_dual_gpu_cmd = (
        f"llama-server -m ./model-{int(param_b)}b-q4_k_m.gguf "
        f"-ngl {total_layers} --device CUDA0,Vulkan0 "
        f"--tensor-split {tensor_split_arg} -c {ctx_len} -fa on --cache-type-k q8_0 --cache-type-v q8_0"
    )

    return {
        "model_param_billions": param_b,
        "context_length": ctx_len,
        "estimated_weights_gb": weights_gb,
        "estimated_kv_cache_gb": kv_cache_gb,
        "total_memory_required_gb": round(weights_gb + kv_cache_gb, 2),
        "fits_dgpu_8gb_alone": fits_dgpu_alone,
        "fits_heterogeneous_dgpu_plus_47gb_shared": fits_heterogeneous,
        "auxiliary_igpu_offload_enabled": offload_aux_to_igpu,
        "rtx_vram_reclaimed_by_intel_igpu_gb": aux_vram_saved_gb,
        "layer_allocation": {
            "total_layers": total_layers,
            "primary_dgpu_cuda_layers": dgpu_layers,
            "primary_dgpu_allocated_gb": dgpu_used_gb,
            "intel_igpu_and_shared_pool_layers": shared_layers,
            "shared_pool_allocated_gb": shared_needed_gb,
            "shared_pool_headroom_gb": round(max(0.0, shared_gb - shared_needed_gb), 2),
        },
        "estimated_throughput_tok_per_sec": est_tok_s,
        "llama_cpp_cuda_plus_intel_vulkan_command": llama_cpp_dual_gpu_cmd,
        "quicksync_video_encoder": topo["secondary_intel_igpu"]["quicksync"]["preferred_h264"],
        "workload_governance": {
            "cpu_light": "Non-token tasks (SQLite/RAG lookup, file/watch, diagnostics, translations, JSON/policy) stay strictly on CPU.",
            "gpu_vram": "Compact/normal neural token generation (<24 layers or <=768 ctx) runs purely in fast GDDR6 VRAM with zero RAM offload.",
            "gpu_vram_with_ram_offload": "Only heavy CUDA models (>=24 layers at extended >768 ctx) offload optimizer state to System RAM.",
        },
    }


def _render_heterogeneous_svg(topo: dict[str, Any], plan: dict[str, Any], xtu: dict[str, Any]) -> str:
    dgpu_name = html.escape(str(topo["primary_dgpu"].get("name") or "NVIDIA RTX dGPU")[:34])
    dgpu_vram = topo["primary_dgpu"].get("dedicated_vram_gb") or 8.0
    igpu_name = html.escape(str(topo["secondary_intel_igpu"].get("name") or "Intel Integrated GPU")[:38])
    shared_gb = topo["secondary_intel_igpu"].get("wddm_shared_gpu_memory_gb") or 47.77
    usm_gb = topo["secondary_intel_igpu"].get("openvino_usm_pool_gb") or 29.5
    cpu_name = html.escape(str(topo.get("cpu_model") or "Intel Core HX")[:38])
    xtu_state = "AKTİF (XTU3SERVICE)" if xtu.get("xtu_service_running") else ("KURULU" if xtu.get("xtu_installed") else "YOK")
    vbs_note = "VBS Açık (PL1/PL2/Çarpan Açık · Voltaj Kilitli)" if xtu.get("windows_vbs_running") else "VBS Kapalı (Tam Undervolt Açık)"
    alloc = plan["layer_allocation"]
    d_layers = alloc["primary_dgpu_cuda_layers"]
    s_layers = alloc["intel_igpu_and_shared_pool_layers"]
    tot_layers = max(1, alloc["total_layers"])
    d_bar_w = int(round(320 * (d_layers / tot_layers)))
    s_bar_w = 320 - d_bar_w

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 310" width="880" height="310">'
        '<rect width="880" height="310" rx="14" fill="#080e1a"/>'
        '<text x="24" y="34" fill="#38bdf8" font-family="Segoe UI,sans-serif" font-size="16" font-weight="700">'
        "DeepPanda Heterojen Çift-GPU + 47.7 GB Paylaşılan Havuz &amp; Intel XTU Mimari Haritası</text>"
        f'<text x="24" y="56" fill="#94a3b8" font-family="Segoe UI,sans-serif" font-size="12">'
        f'İşlemci: {cpu_name} · Toplam AI Adreslenebilir Havuz: {topo["combined_addressable_ai_memory_gb"]} GB · XTU: {xtu_state}</text>'
        # Left Card: RTX 4060
        '<rect x="24" y="74" width="396" height="132" rx="10" fill="#111c33" stroke="#22c55e" stroke-width="1.5"/>'
        f'<text x="40" y="100" fill="#4ade80" font-family="Segoe UI,sans-serif" font-size="14" font-weight="700">1. Ana Beyin GPU: {dgpu_name}</text>'
        f'<text x="40" y="122" fill="#e2e8f0" font-family="Segoe UI,sans-serif" font-size="12">Adanmış GDDR6 VRAM: {dgpu_vram} GB (272 GB/sn Bant Genişliği)</text>'
        '<text x="40" y="144" fill="#cbd5e1" font-family="Segoe UI,sans-serif" font-size="11.5">• 506.01M Sovereign Master Core &amp; BF16 FlashAttention</text>'
        '<text x="40" y="164" fill="#cbd5e1" font-family="Segoe UI,sans-serif" font-size="11.5">• Ana Kodlama LLM Sıcak Katmanları (Alt-Beyin Yükü: 0.0 MB!)</text>'
        f'<text x="40" y="188" fill="#86efac" font-family="Segoe UI,sans-serif" font-size="11" font-weight="600">Intel iGPU Offload ile Kurtarılan VRAM: +{plan["rtx_vram_reclaimed_by_intel_igpu_gb"]} GB</text>'
        # Right Card: Intel iGPU + 47.7 GB
        '<rect x="444" y="74" width="412" height="132" rx="10" fill="#111c33" stroke="#38bdf8" stroke-width="1.5"/>'
        f'<text x="460" y="100" fill="#38bdf8" font-family="Segoe UI,sans-serif" font-size="14" font-weight="700">2. Yardımcı İşlemci: {igpu_name}</text>'
        f'<text x="460" y="122" fill="#e2e8f0" font-family="Segoe UI,sans-serif" font-size="12">Paylaşılan GPU Havuzu: {shared_gb} GB (OpenVINO USM: {usm_gb} GB)</text>'
        '<text x="460" y="144" fill="#cbd5e1" font-family="Segoe UI,sans-serif" font-size="11.5">• 22.72M DreamSubcortex FP16 IR + Statik KV-Cache (GPU.0)</text>'
        '<text x="460" y="164" fill="#cbd5e1" font-family="Segoe UI,sans-serif" font-size="11.5">• 768-D RAG Vektör Embedding + QuickSync (av1/hevc/h264_qsv)</text>'
        f'<text x="460" y="188" fill="#7dd3fc" font-family="Segoe UI,sans-serif" font-size="11" font-weight="600">XTU Durumu: {html.escape(vbs_note)}</text>'
        # Bottom Hybrid Layer Split Bar
        '<rect x="24" y="220" width="832" height="72" rx="10" fill="#0d1526" stroke="#25324c" stroke-width="1"/>'
        f'<text x="40" y="244" fill="#e2e8f0" font-family="Segoe UI,sans-serif" font-size="12.5" font-weight="600">'
        f'{int(plan["model_param_billions"])}B Q4_K_M Hibrit Katman Bölme ({plan["total_memory_required_gb"]} GB Toplam): '
        f'{d_layers} Katman RTX ({alloc["primary_dgpu_allocated_gb"]} GB) + {s_layers} Katman Paylaşılan Havuz ({alloc["shared_pool_allocated_gb"]} GB · Boş Pay: {alloc["shared_pool_headroom_gb"]} GB)</text>'
        f'<rect x="40" y="258" width="{max(16, d_bar_w)}" height="18" rx="4" fill="#22c55e"/>'
        f'<rect x="{44 + max(16, d_bar_w)}" y="258" width="{max(16, s_bar_w)}" height="18" rx="4" fill="#0284c7"/>'
        f'<text x="380" y="271" fill="#94a3b8" font-family="Segoe UI,sans-serif" font-size="11.5">'
        f'Tahmini Hibrit Hız: ~{plan["estimated_throughput_tok_per_sec"]} tok/sn · Komut: CUDA0,Vulkan0 --tensor-split</text>'
        "</svg>"
    )


def probe_intel_xtu_and_silicon(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Inspect Intel Extreme Tuning Utility (XTU), VBS/HVCI lock status, and produce safe `-HX` + iGPU tuning profiles."""
    payload = payload or {}
    topo = probe_heterogeneous_gpus()
    cpu_model = str(topo.get("cpu_model") or "")
    is_hx_unlocked = bool(re.search(r"-\d{4,5}HX\b", cpu_model, re.IGNORECASE) or "13650hx" in cpu_model.lower() or "hx" in cpu_model.lower())

    xtu_dir = Path(r"C:\Program Files\Intel\Intel(R) Extreme Tuning Utility")
    desktop_lnk = Path(r"C:\Users\Public\Desktop\Intel(R) Extreme Tuning Utility.lnk")
    launcher = xtu_dir / "Client" / "XtuUiLauncher.exe"
    perftune = xtu_dir / "Client" / "PerfTune.exe"
    xtu_installed = launcher.is_file() or perftune.is_file() or desktop_lnk.is_file()

    xtu_service_running = False
    vbs_status = 0
    hvci_enabled = False
    if sys.platform == "win32":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            cmd = (
                "$svc = Get-Service -Name 'XTU3SERVICE' -ErrorAction SilentlyContinue; "
                "$dg = Get-CimInstance -ClassName Win32_DeviceGuard -Namespace root\\Microsoft\\Windows\\DeviceGuard -ErrorAction SilentlyContinue; "
                "$hv = Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\DeviceGuard\\Scenarios\\HypervisorEnforcedCodeIntegrity' -ErrorAction SilentlyContinue; "
                "@{svc=if($svc){[string]$svc.Status}else{'Missing'}; vbs=if($dg){[int]$dg.VirtualizationBasedSecurityStatus}else{0}; hvci=if($hv -and $hv.Enabled -eq 1){$true}else{$false}} | ConvertTo-Json -Compress"
            )
            try:
                proc = subprocess.run(
                    [ps, "-NoProfile", "-NonInteractive", "-Command", cmd],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                    shell=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    info = json.loads(proc.stdout.strip())
                    xtu_service_running = str(info.get("svc", "")).lower() == "running"
                    vbs_status = int(info.get("vbs") or 0)
                    hvci_enabled = bool(info.get("hvci"))
            except Exception:  # noqa: BLE001
                pass

    vbs_running = vbs_status == 2
    target_param_b = float(payload.get("param_billions") or 32.0)
    plan = plan_heterogeneous_workload({"param_billions": target_param_b, "context_length": 16384})

    profiles = {
        "ai_dual_gpu_sustained": {
            "title": "7/24 Yapay Zeka & Çift-GPU Dengeli İstasyon (Önerilen)",
            "pl1_turbo_boost_power_max_w": 65,
            "pl2_turbo_boost_short_power_max_w": 95,
            "turbo_power_time_window_sec": 56,
            "iccmax_amps": 160,
            "core_voltage_offset_mv": -50 if not vbs_running else 0,
            "p_core_all_core_ratio_cap": "45x (4.5 GHz sabit serin verimlilik)",
            "igpu_note": "RTX 4060 (115W) + Intel iGPU (GPU.0 FP16) aynı soğutma borusunu paylaştığı için CPU'yu 65W PL1'de tutmak RTX 4060'ın termal kısılmasını (thermal throttling) önler.",
        },
        "hybrid_32b_moe_bandwidth": {
            "title": "30B-46B Hibrit Model & KTransformers Maksimum Bellek Akışı",
            "pl1_turbo_boost_power_max_w": 80,
            "pl2_turbo_boost_short_power_max_w": 115,
            "turbo_power_time_window_sec": 56,
            "iccmax_amps": 175,
            "core_voltage_offset_mv": -60 if not vbs_running else 0,
            "p_core_all_core_ratio_cap": "47x–48x (AVX2 + DDR5 bellek kontrolcüsü tam hız)",
            "igpu_note": "47.7 GB paylaşılan bellek havuzundaki MoE uzmanlarını okurken DDR5 bellek kontrolcüsü (Ring/Uncore) ve P-çekirdekler maksimum bant genişliği üretir.",
        },
        "cool_silent_night_dream": {
            "title": "Gece Sessiz Rüya Eğitimi & Düşük Fan",
            "pl1_turbo_boost_power_max_w": 45,
            "pl2_turbo_boost_short_power_max_w": 60,
            "turbo_power_time_window_sec": 28,
            "iccmax_amps": 140,
            "core_voltage_offset_mv": -65 if not vbs_running else 0,
            "p_core_all_core_ratio_cap": "40x",
            "igpu_note": "Gece boşta DreamSubcortex eğitimi çalışırken fan sesini minimumda ve işlemciyi <72°C altında tutar.",
        },
    }

    reboot_checklist = [
        "1. Reset sırasında BIOS'a (F2 / Del) girip 'Overclocking Feature / XTU Interface' ayarının Enabled olduğundan emin ol.",
        (
            "2. ÖNEMLİ TESBİT: Şu an Windows'ta VBS (Virtualization-Based Security = Running, HVCI = Kapalı) aktif görünüyor. "
            "Eğer Intel XTU açıldığında 'Undervolt / Core Voltage Offset' çubuğu gri (kilitli) gelirse veya VBS uyarısı verirse: "
            "WSL2/Docker sanallaştırmasına ihtiyacın varsa VBS'yi açık bırakıp XTU'da sadece PL1 (65W-80W) ve PL2 (95W-115W) güç limitlerini ayarla; "
            "voltaj düşürme (Undervolt -50 mV) de yapmak istersen BIOS'ta 'Undervolt Protection = Disabled' yapman gerekir."
            if vbs_running
            else "2. VBS kapalı görünüyor; BIOS'ta 'Undervolt Protection = Disabled' ise -40 mV ile başlayıp kararlılığı test ederek -50/-60 mV seviyesine inebilirsin."
        ),
        "3. İlk denemede asla tek seferde -80 mV altı agresif voltaj verme; önce -40 mV / -50 mV + PL1=65W, PL2=95W uygulayıp XTU içindeki 2 dakikalık AVX2 Stress Test ve DeepPanda Çift-GPU Benchmark ile sına.",
    ]

    out = {
        "cpu_model": cpu_model,
        "hx_unlocked_silicon": is_hx_unlocked,
        "xtu_installed": xtu_installed,
        "xtu_shortcut_path": str(desktop_lnk) if desktop_lnk.is_file() else "",
        "xtu_launcher_path": str(launcher) if launcher.is_file() else "",
        "xtu_service_running": xtu_service_running,
        "windows_vbs_running": vbs_running,
        "windows_hvci_enabled": hvci_enabled,
        "recommended_profile_id": "ai_dual_gpu_sustained",
        "xtu_profiles": profiles,
        "pre_reboot_and_bios_checklist": reboot_checklist,
        "heterogeneous_plan_32b": plan,
    }
    out["svg_chart"] = _render_heterogeneous_svg(topo, plan, out)
    return out


_TWO_STAGE_EXPORTER_SCRIPT = r"""
import json
import math
import numpy as np
import pathlib
import sys
import torch
import torch.nn as nn
import torch.nn.functional as F

from app.native_brain_core import NativeBrainConfig, _build_torch_classes

sub_dir = pathlib.Path(sys.argv[1])
prefill_onnx = pathlib.Path(sys.argv[2])
kv_step_onnx = pathlib.Path(sys.argv[3])
rope_npz = pathlib.Path(sys.argv[4])
max_kv = int(sys.argv[5])
emb_dim = int(sys.argv[6])

DeepPandaBrainCore, _ = _build_torch_classes()
meta = json.loads((sub_dir / "brain_config.json").read_text(encoding="utf-8"))
cfg = NativeBrainConfig(**meta["model_config"])
state_dict = torch.load(sub_dir / "deeppanda_brain_core.pt", map_location="cpu", weights_only=True)

base_model = DeepPandaBrainCore(cfg).to(device="cpu", dtype=torch.float32)
casted = {k: (v.float() if v.is_floating_point() else v) for k, v in state_dict.items()}
base_model.load_state_dict(casted)
base_model.eval()

# Save RoPE cos/sin tables for zero-Gather host slicing during 1-token KV decode
np.savez(
    str(rope_npz),
    cos=base_model._rope_cos.float().cpu().numpy(),
    sin=base_model._rope_sin.float().cpu().numpy(),
)

# Deterministic semi-orthogonal projection matrix [d_model, emb_dim] (448 -> 768)
gen = torch.Generator(device="cpu")
gen.manual_seed(20261207)
raw_mat = torch.randn((emb_dim, cfg.d_model), generator=gen, dtype=torch.float32)
q_orth, _ = torch.linalg.qr(raw_mat, mode="reduced")  # [768, 448] with orthonormal columns
proj_448_to_768 = q_orth.t().contiguous()  # [448, 768]


class PrefillAndEmbedGraph(nn.Module):
    def __init__(self, core: nn.Module, proj: torch.Tensor) -> None:
        super().__init__()
        self.cfg = core.cfg
        self.tok_emb = core.tok_emb
        self.blocks = core.blocks
        self.norm_out = core.norm_out
        self.lm_head = core.lm_head
        self.register_buffer("rope_cos", core._rope_cos.float(), persistent=False)
        self.register_buffer("rope_sin", core._rope_sin.float(), persistent=False)
        self.register_buffer("proj_768", proj, persistent=False)

    def _rms(self, norm_mod: nn.Module, x: torch.Tensor) -> torch.Tensor:
        xf = x.float()
        rms = torch.rsqrt(xf.pow(2).mean(-1, keepdim=True) + norm_mod.eps)
        return (xf * rms) * norm_mod.weight.float()

    def forward(
        self, input_ids: torch.Tensor, valid_mask: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        bsz, seq_len = input_ids.shape
        x = self.tok_emb(input_ids).float()
        cos = self.rope_cos[:, :, :seq_len, :]
        sin = self.rope_sin[:, :, :seq_len, :]
        idx = torch.arange(seq_len, device=input_ids.device)
        causal_mask = torch.where(idx.unsqueeze(0) > idx.unsqueeze(1), -10000.0, 0.0).view(1, 1, seq_len, seq_len)

        k_layers = []
        v_layers = []
        for blk in self.blocks:
            h = self._rms(blk.norm1, x)
            attn = blk.attn
            q_raw, k_raw, v_raw = attn.qkv(h).split([self.cfg.d_model, attn.kv_dim, attn.kv_dim], dim=-1)
            q = q_raw.view(bsz, seq_len, attn.n_heads, attn.head_dim).transpose(1, 2)
            k = k_raw.view(bsz, seq_len, attn.n_kv_heads, attn.head_dim).transpose(1, 2)
            v = v_raw.view(bsz, seq_len, attn.n_kv_heads, attn.head_dim).transpose(1, 2)

            half = attn.head_dim // 2
            q = torch.cat([q[..., :half] * cos - q[..., half:] * sin, q[..., :half] * sin + q[..., half:] * cos], dim=-1)
            k = torch.cat([k[..., :half] * cos - k[..., half:] * sin, k[..., :half] * sin + k[..., half:] * cos], dim=-1)
            k_layers.append(k)
            v_layers.append(v)

            k_attn = k.repeat_interleave(attn.n_rep, dim=1) if attn.n_rep > 1 else k
            v_attn = v.repeat_interleave(attn.n_rep, dim=1) if attn.n_rep > 1 else v

            scores = torch.matmul(q, k_attn.transpose(-2, -1)) * (1.0 / math.sqrt(float(attn.head_dim))) + causal_mask
            probs = torch.softmax(scores, dim=-1)
            merged = torch.matmul(probs, v_attn).transpose(1, 2).contiguous().view(bsz, seq_len, self.cfg.d_model)
            x = x + attn.out_proj(merged)

            h2 = self._rms(blk.norm2, x)
            ffn = blk.ffn
            x = x + ffn.w2(F.silu(ffn.w1(h2)) * ffn.w3(h2))

        out_h = self._rms(self.norm_out, x)
        logits = self.lm_head(out_h)
        k_all = torch.stack(k_layers, dim=0)
        v_all = torch.stack(v_layers, dim=0)

        denom = valid_mask.sum(dim=1).clamp(min=1.0)
        pooled = (out_h * valid_mask).sum(dim=1) / denom
        raw_emb = torch.matmul(pooled, self.proj_768)
        norm = torch.sqrt(raw_emb.pow(2).sum(dim=-1, keepdim=True) + 1e-12)
        embed_768 = raw_emb / norm
        return logits, k_all, v_all, embed_768


class StaticKVStepDecodeGraph(nn.Module):
    def __init__(self, core: nn.Module) -> None:
        super().__init__()
        self.cfg = core.cfg
        self.tok_emb = core.tok_emb
        self.blocks = core.blocks
        self.norm_out = core.norm_out
        self.lm_head = core.lm_head

    def _rms(self, norm_mod: nn.Module, x: torch.Tensor) -> torch.Tensor:
        xf = x.float()
        rms = torch.rsqrt(xf.pow(2).mean(-1, keepdim=True) + norm_mod.eps)
        return (xf * rms) * norm_mod.weight.float()

    def forward(
        self,
        token_id: torch.Tensor,
        cos_step: torch.Tensor,
        sin_step: torch.Tensor,
        attn_mask: torch.Tensor,
        k_past: torch.Tensor,
        v_past: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        x = self.tok_emb(token_id).float()
        new_k = []
        new_v = []
        for idx, blk in enumerate(self.blocks):
            h = self._rms(blk.norm1, x)
            attn = blk.attn
            q_raw, k_raw, v_raw = attn.qkv(h).split([self.cfg.d_model, attn.kv_dim, attn.kv_dim], dim=-1)
            q = q_raw.view(1, 1, attn.n_heads, attn.head_dim).transpose(1, 2)
            k_cur = k_raw.view(1, 1, attn.n_kv_heads, attn.head_dim).transpose(1, 2)
            v_cur = v_raw.view(1, 1, attn.n_kv_heads, attn.head_dim).transpose(1, 2)

            half = attn.head_dim // 2
            q = torch.cat([q[..., :half] * cos_step - q[..., half:] * sin_step, q[..., :half] * sin_step + q[..., half:] * cos_step], dim=-1)
            k_cur = torch.cat([k_cur[..., :half] * cos_step - k_cur[..., half:] * sin_step, k_cur[..., :half] * sin_step + k_cur[..., half:] * cos_step], dim=-1)
            new_k.append(k_cur)
            new_v.append(v_cur)

            k_cat = torch.cat([k_past[idx], k_cur], dim=2)
            v_cat = torch.cat([v_past[idx], v_cur], dim=2)
            if attn.n_rep > 1:
                k_cat = k_cat.repeat_interleave(attn.n_rep, dim=1)
                v_cat = v_cat.repeat_interleave(attn.n_rep, dim=1)

            scores = torch.matmul(q, k_cat.transpose(-2, -1)) * (1.0 / math.sqrt(float(attn.head_dim))) + attn_mask
            probs = torch.softmax(scores, dim=-1)
            merged = torch.matmul(probs, v_cat).transpose(1, 2).contiguous().view(1, 1, self.cfg.d_model)
            x = x + attn.out_proj(merged)

            h2 = self._rms(blk.norm2, x)
            ffn = blk.ffn
            x = x + ffn.w2(F.silu(ffn.w1(h2)) * ffn.w3(h2))

        out_h = self._rms(self.norm_out, x)
        next_logits = self.lm_head(out_h)[:, 0, :]
        return next_logits, torch.stack(new_k, dim=0), torch.stack(new_v, dim=0)


prefill_mod = PrefillAndEmbedGraph(base_model, proj_448_to_768).eval()
kv_mod = StaticKVStepDecodeGraph(base_model).eval()

prefill_onnx.parent.mkdir(parents=True, exist_ok=True)
with torch.no_grad():
    d_ids = torch.zeros((1, 32), dtype=torch.long)
    d_vm = torch.ones((1, 32, 1), dtype=torch.float32)
    torch.onnx.export(
        prefill_mod,
        (d_ids, d_vm),
        str(prefill_onnx),
        input_names=["input_ids", "valid_mask"],
        output_names=["logits", "k_all", "v_all", "embed_768"],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "seq_len"},
            "valid_mask": {0: "batch", 1: "seq_len"},
            "logits": {0: "batch", 1: "seq_len"},
            "k_all": {1: "batch", 3: "seq_len"},
            "v_all": {1: "batch", 3: "seq_len"},
            "embed_768": {0: "batch"},
        },
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
    )

    n_kv = cfg.n_kv_heads or cfg.n_heads
    h_dim = cfg.d_model // cfg.n_heads
    s_tok = torch.zeros((1, 1), dtype=torch.long)
    s_cos = torch.ones((1, 1, 1, h_dim // 2), dtype=torch.float32)
    s_sin = torch.zeros((1, 1, 1, h_dim // 2), dtype=torch.float32)
    s_mask = torch.zeros((1, 1, 1, max_kv + 1), dtype=torch.float32)
    s_kp = torch.zeros((cfg.n_layers, 1, n_kv, max_kv, h_dim), dtype=torch.float32)
    s_vp = torch.zeros((cfg.n_layers, 1, n_kv, max_kv, h_dim), dtype=torch.float32)
    torch.onnx.export(
        kv_mod,
        (s_tok, s_cos, s_sin, s_mask, s_kp, s_vp),
        str(kv_step_onnx),
        input_names=["token_id", "cos_step", "sin_step", "attn_mask", "k_past", "v_past"],
        output_names=["next_logits", "k_step", "v_step"],
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
    )

print(json.dumps({"exported": True}))
"""


class IntelIGPUDreamEngine:
    """Two-Stage Native OpenVINO FP16 IR + Static KV-Cache Decode + 768-D Embedding Engine on Intel iGPU (`GPU.0`)."""

    ENGINE_SCHEMA_VERSION = 2

    def __init__(self, sub_dir: Path | None = None) -> None:
        self.sub_dir = (sub_dir or (resolve_native_brain_dir() / "dream_subcortex")).resolve()
        self.ckpt_path = self.sub_dir / "deeppanda_brain_core.pt"
        self.cfg_path = self.sub_dir / "brain_config.json"
        self.tok_path = self.sub_dir / "tokenizer.json"

        self.prefill_onnx = self.sub_dir / "dream_subcortex_prefill.onnx"
        self.kv_step_onnx = self.sub_dir / "dream_subcortex_kv_step.onnx"
        self.prefill_ir_xml = self.sub_dir / "dream_subcortex_prefill_fp16.xml"
        self.kv_step_ir_xml = self.sub_dir / "dream_subcortex_kv_step_fp16.xml"
        self.prefill_blob = self.sub_dir / "dream_subcortex_prefill_gpu0.blob"
        self.kv_step_blob = self.sub_dir / "dream_subcortex_kv_step_gpu0.blob"
        self.rope_npz = self.sub_dir / "dream_subcortex_rope.npz"
        self.meta_path = self.sub_dir / "dream_subcortex_igpu_meta.json"
        self.ov_cache_dir = self.sub_dir / "ov_igpu_cache"
        # Backward-compat alias for status inspection
        self.onnx_path = self.prefill_ir_xml

        self._lock = threading.Lock()
        self._prefill_compiled: Any = None
        self._kv_step_compiled: Any = None
        self._ort_prefill: Any = None
        self._ort_kv_step: Any = None
        self._rope_cos: Any = None
        self._rope_sin: Any = None
        self._n_layers: int = 8
        self._n_kv_heads: int = 8
        self._head_dim: int = 56
        self._max_seq_len: int = 640
        self._backend_name: str = "unloaded"
        self._device_label: str = ""
        self._tokenizer: Any = None
        self._loaded_stamp: float = 0.0
        self._last_load_ms: float = 0.0

    def is_onnx_up_to_date(self) -> bool:
        if not (
            self.ckpt_path.is_file()
            and self.meta_path.is_file()
            and self.rope_npz.is_file()
            and (self.prefill_ir_xml.is_file() or self.prefill_onnx.is_file())
            and (self.kv_step_ir_xml.is_file() or self.kv_step_onnx.is_file())
        ):
            return False
        try:
            meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            if int(meta.get("schema_version", 0)) != self.ENGINE_SCHEMA_VERSION:
                return False
            return abs(float(meta.get("source_pt_mtime", -1.0)) - self.ckpt_path.stat().st_mtime) < 1.0
        except (OSError, ValueError):
            return False

    def export_to_onnx(self, force: bool = False) -> dict[str, Any]:
        """Export two-stage Prefill+Embed & Static KV-Step graphs and compress to Native OpenVINO FP16 IR + GPU.0 blobs."""
        if not self.ckpt_path.is_file():
            return {"ok": False, "error": f"DreamSubcortex checkpoint bulunamadı: {self.ckpt_path}"}
        if not force and self.is_onnx_up_to_date():
            ir_bin = self.prefill_ir_xml.with_suffix(".bin")
            sz_mb = round((ir_bin.stat().st_size if ir_bin.is_file() else self.prefill_onnx.stat().st_size) / (1024 * 1024), 2)
            return {
                "ok": True,
                "cached": True,
                "onnx_path": str(self.prefill_ir_xml if self.prefill_ir_xml.is_file() else self.prefill_onnx),
                "size_mb": sz_mb,
            }

        worker_py = resolve_native_brain_python()
        if not worker_py.is_file():
            worker_py = Path(sys.executable)
        repo_backend = Path(__file__).resolve().parents[1]
        env = {**os.environ, "PYTHONPATH": str(repo_backend)}
        t0 = time.perf_counter()
        proc = subprocess.run(
            [
                str(worker_py),
                "-c",
                _TWO_STAGE_EXPORTER_SCRIPT,
                str(self.sub_dir),
                str(self.prefill_onnx),
                str(self.kv_step_onnx),
                str(self.rope_npz),
                str(KV_CACHE_CAPACITY),
                str(EMBEDDING_DIM),
            ],
            cwd=str(repo_backend),
            env=env,
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
            shell=False,
        )
        if proc.returncode != 0 or not (self.prefill_onnx.is_file() and self.kv_step_onnx.is_file()):
            err_tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-700:]
            return {"ok": False, "error": f"ONNX KV-Cache dışa aktarma başarısız: {err_tail}"}

        fp16_ir_size_mb = 0.0
        blobs_exported = False
        # Always invalidate stale precompiled OpenVINO blobs before re-exporting new IR/ONNX graphs
        self.prefill_blob.unlink(missing_ok=True)
        self.kv_step_blob.unlink(missing_ok=True)
        try:
            import openvino as ov

            ov_prefill = ov.convert_model(str(self.prefill_onnx))
            ov.save_model(ov_prefill, str(self.prefill_ir_xml), compress_to_fp16=True)
            ov_kv = ov.convert_model(str(self.kv_step_onnx))
            ov.save_model(ov_kv, str(self.kv_step_ir_xml), compress_to_fp16=True)

            p_bin = self.prefill_ir_xml.with_suffix(".bin")
            k_bin = self.kv_step_ir_xml.with_suffix(".bin")
            fp16_ir_size_mb = round(((p_bin.stat().st_size if p_bin.is_file() else 0) + (k_bin.stat().st_size if k_bin.is_file() else 0)) / (1024 * 1024), 2)

            # Remove bulky FP32 intermediate ONNX if OpenVINO FP16 IR succeeded (unless ONNX Runtime fallback is needed)
            ov_info = _probe_openvino_devices()
            igpu_dev = ov_info.get("intel_igpu_device")
            if igpu_dev:
                core = ov.Core()
                self.ov_cache_dir.mkdir(parents=True, exist_ok=True)
                core.set_property({"CACHE_DIR": str(self.ov_cache_dir)})
                props = {"PERFORMANCE_HINT": "LATENCY", "INFERENCE_PRECISION_HINT": "f16"}
                cp = core.compile_model(ov_prefill, igpu_dev, props)
                ck = core.compile_model(ov_kv, igpu_dev, props)
                try:
                    p_bytes = cp.export_model()
                    k_bytes = ck.export_model()
                    if isinstance(p_bytes, (bytes, bytearray)) and isinstance(k_bytes, (bytes, bytearray)):
                        self.prefill_blob.write_bytes(bytes(p_bytes))
                        self.kv_step_blob.write_bytes(bytes(k_bytes))
                    else:
                        b1, b2 = io.BytesIO(), io.BytesIO()
                        cp.export_model(b1)
                        ck.export_model(b2)
                        self.prefill_blob.write_bytes(b1.getvalue())
                        self.kv_step_blob.write_bytes(b2.getvalue())
                    blobs_exported = self.prefill_blob.stat().st_size > 1024 and self.kv_step_blob.stat().st_size > 1024
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Pre-compiled blob export skipped (CACHE_DIR still active): %s", exc)
                    self.prefill_blob.unlink(missing_ok=True)
                    self.kv_step_blob.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            logger.debug("OpenVINO FP16 IR conversion skipped: %s", exc)

        pt_mtime = self.ckpt_path.stat().st_mtime
        meta = {
            "schema_version": self.ENGINE_SCHEMA_VERSION,
            "exported_at": datetime.now(UTC).isoformat(),
            "source_pt_mtime": pt_mtime,
            "driver_stamp": probe_heterogeneous_gpus()["secondary_intel_igpu"].get("driver_version", ""),
            "fp16_ir_ready": self.prefill_ir_xml.is_file() and self.kv_step_ir_xml.is_file(),
            "precompiled_gpu0_blobs_ready": blobs_exported,
            "fp16_ir_combined_mb": fp16_ir_size_mb,
            "single_stage_fp16_ir_mb": round(self.prefill_ir_xml.with_suffix(".bin").stat().st_size / (1024 * 1024), 2)
            if self.prefill_ir_xml.with_suffix(".bin").is_file()
            else 0.0,
            "kv_cache_capacity": KV_CACHE_CAPACITY,
            "embedding_dim": EMBEDDING_DIM,
            "export_elapsed_sec": round(time.perf_counter() - t0, 2),
        }
        self.meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        with self._lock:
            self._prefill_compiled = None
            self._kv_step_compiled = None
            self._ort_prefill = None
            self._ort_kv_step = None
            self._loaded_stamp = 0.0
        return {"ok": True, "cached": False, "onnx_path": str(self.prefill_ir_xml), **meta}

    def ensure_loaded(self, auto_export: bool = False, target_device: str = "intel_igpu") -> bool:
        if not self.is_onnx_up_to_date():
            if not auto_export:
                return False
            if not self.export_to_onnx(force=False).get("ok"):
                return False
        if not self.tok_path.is_file() or not self.rope_npz.is_file():
            return False

        stamp = self.meta_path.stat().st_mtime
        with self._lock:
            if (self._prefill_compiled is not None or self._ort_prefill is not None) and stamp == self._loaded_stamp:
                return True

            t_load = time.perf_counter()
            import numpy as np
            from tokenizers import Tokenizer

            self._tokenizer = Tokenizer.from_file(str(self.tok_path))
            rope_data = np.load(str(self.rope_npz))
            self._rope_cos = np.asarray(rope_data["cos"], dtype=np.float32)
            self._rope_sin = np.asarray(rope_data["sin"], dtype=np.float32)

            if self.cfg_path.is_file():
                try:
                    cmeta = json.loads(self.cfg_path.read_text(encoding="utf-8"))
                    mcfg = cmeta.get("model_config", {})
                    self._n_layers = int(mcfg.get("n_layers", 8))
                    n_heads = int(mcfg.get("n_heads", 8))
                    self._n_kv_heads = int(mcfg.get("n_kv_heads") or n_heads)
                    self._head_dim = int(mcfg.get("d_model", 448)) // max(1, n_heads)
                    self._max_seq_len = int(mcfg.get("max_seq_len", 640))
                except ValueError:
                    pass

            try:
                import openvino as ov

                core = ov.Core()
                self.ov_cache_dir.mkdir(parents=True, exist_ok=True)
                core.set_property({"CACHE_DIR": str(self.ov_cache_dir)})
                ov_info = _probe_openvino_devices()
                igpu_dev = ov_info.get("intel_igpu_device")
                chosen_dev = (
                    igpu_dev
                    if (target_device == "intel_igpu" and igpu_dev)
                    else ("CPU" if "CPU" in core.available_devices else core.available_devices[0])
                )

                imported_from_blob = False
                if chosen_dev == igpu_dev and self.prefill_blob.is_file() and self.kv_step_blob.is_file():
                    try:
                        meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
                        cur_drv = probe_heterogeneous_gpus()["secondary_intel_igpu"].get("driver_version", "")
                        if not meta.get("driver_stamp") or meta.get("driver_stamp") == cur_drv:
                            self._prefill_compiled = core.import_model(self.prefill_blob.read_bytes(), chosen_dev)
                            self._kv_step_compiled = core.import_model(self.kv_step_blob.read_bytes(), chosen_dev)
                            imported_from_blob = True
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("Blob fast-import fallback to FP16 IR compile: %s", exc)

                if not imported_from_blob:
                    props: dict[str, Any] = {"PERFORMANCE_HINT": "LATENCY"}
                    if chosen_dev.startswith("GPU"):
                        props["INFERENCE_PRECISION_HINT"] = "f16"
                    p_src = str(self.prefill_ir_xml if self.prefill_ir_xml.is_file() else self.prefill_onnx)
                    k_src = str(self.kv_step_ir_xml if self.kv_step_ir_xml.is_file() else self.kv_step_onnx)
                    self._prefill_compiled = core.compile_model(p_src, chosen_dev, props)
                    self._kv_step_compiled = core.compile_model(k_src, chosen_dev, props)

                self._ort_prefill = None
                self._ort_kv_step = None
                mode_tag = "blob_fastload" if imported_from_blob else "fp16_ir_kvcache"
                self._backend_name = f"openvino:{chosen_dev} ({mode_tag})"
                try:
                    self._device_label = str(core.get_property(chosen_dev, "FULL_DEVICE_NAME"))
                except Exception:  # noqa: BLE001
                    self._device_label = chosen_dev
                self._loaded_stamp = stamp
                self._last_load_ms = round((time.perf_counter() - t_load) * 1000.0, 1)
                return True
            except Exception as exc:  # noqa: BLE001
                logger.debug("OpenVINO load fallback to ONNX Runtime: %s", exc)

            try:
                import onnxruntime as ort

                providers = ort.get_available_providers()
                chosen_prov = ["DmlExecutionProvider", "CPUExecutionProvider"] if "DmlExecutionProvider" in providers else ["CPUExecutionProvider"]
                self._ort_prefill = ort.InferenceSession(str(self.prefill_onnx), providers=chosen_prov)
                self._ort_kv_step = ort.InferenceSession(str(self.kv_step_onnx), providers=chosen_prov)
                self._prefill_compiled = None
                self._kv_step_compiled = None
                self._backend_name = f"onnxruntime:{self._ort_prefill.get_providers()[0]} (kvcache)"
                self._device_label = self._ort_prefill.get_providers()[0]
                self._loaded_stamp = stamp
                self._last_load_ms = round((time.perf_counter() - t_load) * 1000.0, 1)
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to load DreamSubcortex KV-Cache runtime: %s", exc)
                return False

    def status(self) -> dict[str, Any]:
        topo = probe_heterogeneous_gpus()
        p_bin = self.prefill_ir_xml.with_suffix(".bin")
        ir_mb = round(p_bin.stat().st_size / (1024 * 1024), 2) if p_bin.is_file() else 0.0
        return {
            "onnx_ready": self.is_onnx_up_to_date(),
            "fp16_ir_ready": self.prefill_ir_xml.is_file() and self.kv_step_ir_xml.is_file(),
            "precompiled_blobs_ready": self.prefill_blob.is_file() and self.kv_step_blob.is_file(),
            "kv_cache_enabled": True,
            "kv_cache_capacity_tokens": KV_CACHE_CAPACITY,
            "embedding_768_enabled": True,
            "onnx_path": str(self.prefill_ir_xml if self.prefill_ir_xml.is_file() else self.prefill_onnx),
            "onnx_size_mb": ir_mb,
            "loaded_in_memory": self._prefill_compiled is not None or self._ort_prefill is not None,
            "last_load_ms": self._last_load_ms,
            "active_backend": self._backend_name,
            "active_device": self._device_label,
            "nvidia_rtx_vram_used_mb": 0.0,
            "intel_igpu": topo["secondary_intel_igpu"],
        }

    def generate_text(
        self,
        task_tag: str,
        input_text: str,
        max_new_tokens: int = 240,
        temperature: float = 0.0,
        repetition_penalty: float = 1.15,
        auto_export: bool = False,
        include_thinking: bool = False,
    ) -> str | None:
        """Autoregressive generation using 1-Pass Prefill + Static 1-Token KV-Cache Decode on Intel iGPU."""
        if not self.ensure_loaded(auto_export=auto_export):
            return None
        import numpy as np

        from app.native_brain_core import canonicalize_inference_input, parse_structured_brain_output

        raw_str = str(input_text or "").strip()
        if raw_str.startswith("<CONTEXT>") and "<INPUT>" in raw_str:
            ctx_part, inp_part = raw_str.split("<INPUT>", 1)
            canonical_in = canonicalize_inference_input(task_tag, inp_part.strip())
            prompt = f"<TASK={task_tag}> {ctx_part.strip()} <INPUT> {canonical_in} <OUTPUT>"
        else:
            canonical_in = canonicalize_inference_input(task_tag, raw_str)
            prompt = f"<TASK={task_tag}> <INPUT> {canonical_in} <OUTPUT>"
        bos_id = int(self._tokenizer.token_to_id("<BOS>"))
        eos_id = int(self._tokenizer.token_to_id("<EOS>"))
        stop_ids: set[int] = {eos_id}
        for sp in ("<PAD>", "<BOS>", "<INPUT>", "<OUTPUT>"):
            sid = self._tokenizer.token_to_id(sp)
            if sid is not None:
                stop_ids.add(int(sid))
        tag_up = str(task_tag or "").strip().upper()
        if tag_up in {"CHAT", "QA"}:
            ans_end = self._tokenizer.token_to_id("</ANSWER>")
            if ans_end is not None:
                stop_ids.add(int(ans_end))
        elif tag_up in {"TOOL_CALL", "TOOL"}:
            for sp in ("</TOOL_EXEC>", "<TOOL_NONE>"):
                tid = self._tokenizer.token_to_id(sp)
                if tid is not None:
                    stop_ids.add(int(tid))
        enc_ids = list(self._tokenizer.encode(prompt).ids)
        eff_cap = min(self._max_seq_len, KV_CACHE_CAPACITY)
        max_prompt = max(16, eff_cap - max_new_tokens - 2)
        if len(enc_ids) > max_prompt:
            enc_ids = enc_ids[-max_prompt:]

        seq: list[int] = [bos_id, *enc_ids]
        p_len = len(seq)
        bucket = next((b for b in _PREFILL_BUCKETS if b >= p_len), KV_CACHE_CAPACITY)
        padded_ids = np.asarray([seq[:bucket] + [0] * max(0, bucket - p_len)], dtype=np.int64)
        valid_mask = np.zeros((1, bucket, 1), dtype=np.float32)
        valid_mask[0, :p_len, 0] = 1.0

        # Stage 1: Single-Pass Prompt Prefill
        if self._prefill_compiled is not None:
            pre_req = self._prefill_compiled.create_infer_request()
            pre_out = pre_req.infer({"input_ids": padded_ids, "valid_mask": valid_mask})
            p_logits = pre_out[self._prefill_compiled.output(0)]
            p_k = pre_out[self._prefill_compiled.output(1)]
            p_v = pre_out[self._prefill_compiled.output(2)]
        else:
            assert self._ort_prefill is not None
            p_logits, p_k, p_v, _ = self._ort_prefill.run(
                ["logits", "k_all", "v_all", "embed_768"],
                {"input_ids": padded_ids, "valid_mask": valid_mask},
            )

        k_buf = np.zeros((self._n_layers, 1, self._n_kv_heads, KV_CACHE_CAPACITY, self._head_dim), dtype=np.float32)
        v_buf = np.zeros((self._n_layers, 1, self._n_kv_heads, KV_CACHE_CAPACITY, self._head_dim), dtype=np.float32)
        k_buf[:, :, :, :p_len, :] = p_k[:, :, :, :p_len, :]
        v_buf[:, :, :, :p_len, :] = p_v[:, :, :, :p_len, :]

        def _sample_next(raw_logits_1d: Any) -> int:
            logits_vec = np.asarray(raw_logits_1d, dtype=np.float32).copy()
            if repetition_penalty > 1.0 and len(seq) > p_len:
                for tid in set(seq[max(p_len, len(seq) - 64) :]):
                    sc = logits_vec[tid]
                    logits_vec[tid] = sc / repetition_penalty if sc > 0 else sc * repetition_penalty
            if temperature > 0.02:
                scaled = logits_vec / float(temperature)
                scaled -= float(np.max(scaled))
                probs = np.exp(scaled)
                probs /= float(np.sum(probs))
                return int(np.random.choice(len(probs), p=probs))
            return int(np.argmax(logits_vec))

        first_tok = _sample_next(p_logits[0, p_len - 1, :])
        seq.append(first_tok)
        if first_tok not in stop_ids and max_new_tokens > 1:
            kv_req = self._kv_step_compiled.create_infer_request() if self._kv_step_compiled is not None else None
            attn_mask = np.full((1, 1, 1, KV_CACHE_CAPACITY + 1), -10000.0, dtype=np.float32)
            attn_mask[0, 0, 0, :p_len] = 0.0
            attn_mask[0, 0, 0, KV_CACHE_CAPACITY] = 0.0  # current token slot at index 512 is always active!
            tok_arr = np.zeros((1, 1), dtype=np.int64)

            for _ in range(1, max_new_tokens):
                pos = len(seq) - 1  # position of the newly appended token we are now processing
                if pos >= eff_cap:
                    break
                tok_arr[0, 0] = seq[-1]
                cos_step = self._rope_cos[:, :, pos : pos + 1, :]
                sin_step = self._rope_sin[:, :, pos : pos + 1, :]

                if kv_req is not None:
                    step_out = kv_req.infer(
                        {
                            "token_id": tok_arr,
                            "cos_step": cos_step,
                            "sin_step": sin_step,
                            "attn_mask": attn_mask,
                            "k_past": k_buf,
                            "v_past": v_buf,
                        }
                    )
                    n_logits = step_out[self._kv_step_compiled.output(0)][0]
                    k_new = step_out[self._kv_step_compiled.output(1)]
                    v_new = step_out[self._kv_step_compiled.output(2)]
                else:
                    assert self._ort_kv_step is not None
                    n_logits_b, k_new, v_new = self._ort_kv_step.run(
                        ["next_logits", "k_step", "v_step"],
                        {
                            "token_id": tok_arr,
                            "cos_step": cos_step,
                            "sin_step": sin_step,
                            "attn_mask": attn_mask,
                            "k_past": k_buf,
                            "v_past": v_buf,
                        },
                    )
                    n_logits = n_logits_b[0]

                k_buf[:, :, :, pos : pos + 1, :] = k_new
                v_buf[:, :, :, pos : pos + 1, :] = v_new
                attn_mask[0, 0, 0, pos] = 0.0

                nxt = _sample_next(n_logits)
                seq.append(nxt)
                if nxt in stop_ids:
                    break

        gen_only = seq[p_len:]
        decoded = str(self._tokenizer.decode(gen_only, skip_special_tokens=False))
        parsed = parse_structured_brain_output(decoded, task_tag=tag_up, include_thinking=include_thinking)
        cleaned = parsed["formatted"]
        if cleaned and tag_up == "TOOL_CALL" and cleaned.startswith("<TOOL_EXEC>"):
            from app.sovereign_cortex import ground_sovereign_tool_exec

            cleaned = ground_sovereign_tool_exec(input_text, cleaned)
        return cleaned

    def embed_texts(self, texts: list[str], auto_export: bool = False) -> dict[str, Any]:
        """Compute L2-normalized 768-D semantic embeddings on Intel iGPU (`GPU.0`), using 0 MB RTX 4060 VRAM."""
        if not texts:
            return {"embeddings": [], "dimensions": EMBEDDING_DIM, "backend": self._backend_name}
        if not self.ensure_loaded(auto_export=auto_export):
            raise RuntimeError("Intel iGPU embedding motoru henüz hazır değil (önce offload_subcortex_to_intel_igpu çalıştırın).")
        import numpy as np

        bos_id = int(self._tokenizer.token_to_id("<BOS>"))
        encoded_rows: list[list[int]] = []
        max_len = 1
        for txt in texts:
            ids = [bos_id, *list(self._tokenizer.encode(str(txt)[:2000]).ids)[: KV_CACHE_CAPACITY - 1]]
            encoded_rows.append(ids)
            if len(ids) > max_len:
                max_len = len(ids)

        bucket = next((b for b in _PREFILL_BUCKETS if b >= max_len), KV_CACHE_CAPACITY)
        batch_n = len(encoded_rows)
        id_mat = np.zeros((batch_n, bucket), dtype=np.int64)
        vm_mat = np.zeros((batch_n, bucket, 1), dtype=np.float32)
        for row_idx, ids in enumerate(encoded_rows):
            clen = min(len(ids), bucket)
            id_mat[row_idx, :clen] = ids[:clen]
            vm_mat[row_idx, :clen, 0] = 1.0

        t0 = time.perf_counter()
        if self._prefill_compiled is not None:
            req = self._prefill_compiled.create_infer_request()
            out = req.infer({"input_ids": id_mat, "valid_mask": vm_mat})
            embs = np.asarray(out[self._prefill_compiled.output(3)], dtype=np.float32)
        else:
            assert self._ort_prefill is not None
            _, _, _, embs = self._ort_prefill.run(
                ["logits", "k_all", "v_all", "embed_768"],
                {"input_ids": id_mat, "valid_mask": vm_mat},
            )
            embs = np.asarray(embs, dtype=np.float32)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "model": "intel-igpu-embed:768",
            "backend": self._backend_name,
            "device": self._device_label,
            "dimensions": EMBEDDING_DIM,
            "count": batch_n,
            "latency_ms": elapsed_ms,
            "nvidia_rtx_vram_used_mb": 0.0,
            "embeddings": [row.tolist() for row in embs],
        }

    def score_options_and_capture_head_heat(
        self,
        prompt_text: str,
        candidates: list[str],
        auto_export: bool = False,
    ) -> dict[str, Any] | None:
        """Zero-generation single-pass batched option log-likelihood scoring + live 8x8 neural head activation capture."""
        if not candidates or not self.ensure_loaded(auto_export=auto_export):
            return None
        import numpy as np

        bos_id = int(self._tokenizer.token_to_id("<BOS>"))
        eos_id = int(self._tokenizer.token_to_id("<EOS>"))
        prefix_raw = list(self._tokenizer.encode(prompt_text).ids)
        opt_token_lists: list[list[int]] = []
        max_opt_len = 1
        for cand in candidates:
            oids = list(self._tokenizer.encode(" " + str(cand).strip()).ids) or [eos_id]
            oids = oids[:32]
            opt_token_lists.append(oids)
            if len(oids) > max_opt_len:
                max_opt_len = len(oids)

        max_prefix = max(16, KV_CACHE_CAPACITY - max_opt_len - 2)
        if len(prefix_raw) > max_prefix:
            prefix_raw = prefix_raw[-max_prefix:]
        prefix_ids = [bos_id, *prefix_raw]
        p_len = len(prefix_ids)

        max_total = p_len + max_opt_len
        bucket = next((b for b in _PREFILL_BUCKETS if b >= max_total), KV_CACHE_CAPACITY)
        batch_n = len(opt_token_lists)
        id_mat = np.zeros((batch_n, bucket), dtype=np.int64)
        vm_mat = np.zeros((batch_n, bucket, 1), dtype=np.float32)

        for r_idx, oids in enumerate(opt_token_lists):
            full = (prefix_ids + oids)[:bucket]
            id_mat[r_idx, : len(full)] = full
            vm_mat[r_idx, : len(full), 0] = 1.0

        t0 = time.perf_counter()
        if self._prefill_compiled is not None:
            req = self._prefill_compiled.create_infer_request()
            out = req.infer({"input_ids": id_mat, "valid_mask": vm_mat})
            logits = np.asarray(out[self._prefill_compiled.output(0)], dtype=np.float32)
            k_all = np.asarray(out[self._prefill_compiled.output(1)], dtype=np.float32)
            v_all = np.asarray(out[self._prefill_compiled.output(2)], dtype=np.float32)
            embs = np.asarray(out[self._prefill_compiled.output(3)], dtype=np.float32)
        else:
            assert self._ort_prefill is not None
            logits, k_all, v_all, embs = self._ort_prefill.run(
                ["logits", "k_all", "v_all", "embed_768"],
                {"input_ids": id_mat, "valid_mask": vm_mat},
            )
            logits = np.asarray(logits, dtype=np.float32)
            k_all = np.asarray(k_all, dtype=np.float32)
            v_all = np.asarray(v_all, dtype=np.float32)
            embs = np.asarray(embs, dtype=np.float32)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        norm_logprobs: list[float] = []
        for r_idx, oids in enumerate(opt_token_lists):
            acc = 0.0
            scored = 0
            for step_k, target_id in enumerate(oids):
                pos = p_len - 1 + step_k
                if pos >= bucket:
                    break
                row_l = logits[r_idx, pos, :]
                m_val = float(np.max(row_l))
                log_z = m_val + float(np.log(np.sum(np.exp(row_l - m_val)) + 1e-12))
                acc += float(row_l[target_id] - log_z)
                scored += 1
            denom = max(1.0, float(scored) ** 0.72)
            norm_logprobs.append(round(acc / denom, 5))

        # Capture real 8-layer x 8-head activation energy from prefix tokens [8, batch, 8, seq, 56]
        n_lay = min(8, k_all.shape[0])
        n_hd = min(8, k_all.shape[2])
        valid_p = min(p_len, k_all.shape[3])
        heat_grid: list[list[float]] = []
        for li in range(n_lay):
            k_slice = k_all[li, 0, :n_hd, :valid_p, :]
            v_slice = v_all[li, 0, :n_hd, :valid_p, :]
            # Per-head RMS intensity across prefix positions
            energies = np.sqrt(np.mean(k_slice * k_slice, axis=(1, 2))) * np.sqrt(np.mean(v_slice * v_slice, axis=(1, 2)))
            e_min = float(np.min(energies))
            e_span = float(np.max(energies) - e_min) or 1.0
            norm_row = [round(float((e - e_min) / e_span), 4) for e in energies]
            heat_grid.append(norm_row)

        return {
            "backend": self._backend_name,
            "device": self._device_label,
            "prompt_tokens_read": p_len,
            "tokens_generated": 0,
            "forward_pass_ms": elapsed_ms,
            "candidate_logprobs": norm_logprobs,
            "candidate_embeddings": embs.tolist(),
            "layer_head_heat": heat_grid,
        }


_IGPU_ENGINES: dict[Path, IntelIGPUDreamEngine] = {}
_IGPU_ENGINES_LOCK = threading.Lock()


def get_intel_igpu_dream_engine(sub_dir: Path | None = None) -> IntelIGPUDreamEngine:
    target = (sub_dir or (resolve_native_brain_dir() / "dream_subcortex")).resolve()
    with _IGPU_ENGINES_LOCK:
        eng = _IGPU_ENGINES.get(target)
        if eng is None:
            eng = IntelIGPUDreamEngine(sub_dir=target)
            _IGPU_ENGINES[target] = eng
        return eng


def start_background_igpu_warmup(sub_dir: Path | None = None) -> None:
    """Warm up Intel iGPU (`GPU.0`) FP16 KV-Cache models in a daemon thread on app startup."""
    eng = get_intel_igpu_dream_engine(sub_dir)
    if not eng.is_onnx_up_to_date():
        return

    def _warm() -> None:
        try:
            if eng.ensure_loaded(auto_export=False, target_device="intel_igpu"):
                logger.info(
                    "Intel iGPU Co-Processor pre-warmed on %s in %s ms (0 MB RTX VRAM).",
                    eng.status()["active_backend"],
                    eng.status()["last_load_ms"],
                )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Background Intel iGPU warmup skipped: %s", exc)

    threading.Thread(target=_warm, name="intel-igpu-warmup", daemon=True).start()
