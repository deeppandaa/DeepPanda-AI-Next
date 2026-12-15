from __future__ import annotations

import ctypes
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

import httpx
from app.data_paths import (
    _is_linux_container,
    describe_models_location,
    load_ai_routing_policy,
    reset_models_location_settings,
    resolve_ai_data_dir,
    resolve_ollama_models_dir,
    save_ai_routing_policy,
    save_models_location_settings,
)
from app.intel_igpu_coprocessor import (
    plan_heterogeneous_workload,
    probe_heterogeneous_gpus,
    probe_intel_xtu_and_silicon,
)
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.local_models import (
    image_model_path,
    models_dir,
    piper_model_path,
    runtimes_dir,
    video_model_path,
)
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class SystemApprovalRequired(Exception):
    pass


RUNTIME_PROFILE_CATALOG: dict[str, dict[str, Any]] = {
    "eco_8gb": {
        "id": "eco_8gb",
        "title": "Yerel Eko (8 GB VRAM · Tekil Model · Tam Gizlilik)",
        "min_ram_gb": 12,
        "min_vram_gb": 4,
        "context_window": 8_192,
        "privacy_strict": True,
        "cloud_escalation": False,
        "ktransformers_offload": False,
        "role_models": {
            "intent": "qwen2.5-coder:7b",
            "answer": "qwen2.5-coder:7b",
            "code_change": "qwen2.5-coder:7b",
            "vision": "qwen2.5vl:3b",
            "judge": "qwen2.5-coder:7b",
            "embedding": "nomic-embed-text:latest",
        },
        "summary": "Tek yüklü model politikasıyla VRAM taşmasını önler; buluta hiçbir istek göndermez.",
    },
    "balanced_hybrid": {
        "id": "balanced_hybrid",
        "title": "Dengeli Hibrit (8 GB GPU + 32+ GB RAM · Çoklu Qwen + Hakem)",
        "min_ram_gb": 24,
        "min_vram_gb": 6,
        "context_window": 12_288,
        "privacy_strict": True,
        "cloud_escalation": True,
        "ktransformers_offload": False,
        "role_models": {
            "intent": "qwen2.5-coder:7b",
            "answer": "qwen2.5-coder:7b",
            "code_change": "qwen3.6:latest",
            "vision": "qwen2.5vl:3b",
            "judge": "qwen3.8:latest",
            "embedding": "nomic-embed-text:latest",
        },
        "summary": "Hızlı niyet/sohbet için Qwen 2.5, kod için Qwen 3.6 ve yerel hakem denetimi için Qwen 3.8 kullanır.",
    },
    "turbo_moe": {
        "id": "turbo_moe",
        "title": "KTransformers Hibrit MoE (GPU Attention + 48+ GB RAM AVX2 Uzmanlar)",
        "min_ram_gb": 48,
        "min_vram_gb": 8,
        "context_window": 16_384,
        "privacy_strict": True,
        "cloud_escalation": False,
        "ktransformers_offload": True,
        "role_models": {
            "intent": "qwen2.5-coder:7b",
            "answer": "ktransformers:qwen3-30b-a3b",
            "code_change": "ktransformers:qwen3-30b-a3b",
            "vision": "qwen2.5vl:3b",
            "judge": "qwen3.8:latest",
            "embedding": "nomic-embed-text:latest",
        },
        "summary": "30B MoE uzmanlarını sistem RAM/CPU üzerinde, Attention/KV önbelleğini GPU VRAM üzerinde çalıştırır.",
    },
    "intel_igpu_coprocessor": {
        "id": "intel_igpu_coprocessor",
        "title": "Heterojen Çift-GPU (RTX 4060 Ana Beyin + Intel iGPU 47.7 GB Yardımcı İşlemci)",
        "min_ram_gb": 32,
        "min_vram_gb": 6,
        "context_window": 32_768,
        "privacy_strict": True,
        "cloud_escalation": False,
        "ktransformers_offload": False,
        "intel_igpu_offload": True,
        "role_models": {
            "intent": "intel_igpu_openvino:dream_subcortex_22m",
            "answer": "qwen2.5-coder:7b",
            "code_change": "qwen3.6:latest",
            "vision": "qwen2.5vl:3b",
            "judge": "qwen3.8:latest",
            "embedding": "intel-igpu-embed:768",
        },
        "summary": (
            "DreamSubcortex (22.72M FP16 IR + Statik KV-Cache), 768-D vektör arama ve QuickSync medya işlerini "
            "Intel dahili GPU + 47.7 GB paylaşılan havuza yıkar; RTX 4060 8 GB VRAM ana kodlama modeline kalır."
        ),
    },
    "cloud_burst": {
        "id": "cloud_burst",
        "title": "Ortak Hibrit Konsey (Yerel Bağlam Korumalı + Bulut Sıçrama)",
        "min_ram_gb": 8,
        "min_vram_gb": 0,
        "context_window": 16_384,
        "privacy_strict": False,
        "cloud_escalation": True,
        "ktransformers_offload": False,
        "role_models": {
            "intent": "qwen2.5-coder:7b",
            "answer": "cloud:auto",
            "code_change": "multi_agent:hybrid_council",
            "vision": "qwen2.5vl:3b",
            "judge": "cloud:gemini",
            "embedding": "nomic-embed-text:latest",
        },
        "summary": "Onaysız yerel dosya bağlamını yerelde tutarak karmaşık mühendislik görevlerini Claude+GPT+Gemini konseyine taşır.",
    },
}


class SystemPlugin:
    manifest = PluginManifest(
        plugin_id="system",
        display_name="System Readiness",
        description="Donanım, yerel model kataloğu, çalışma zamanı profilleri ve kurulum hazırlığını yönetir.",
        actions=(
            "hardware",
            "heterogeneous_gpu_plan",
            "xtu_tuning_advisor",
            "model_assets",
            "get_models_location",
            "set_models_location",
            "reset_models_location",
            "get_ai_routing_policy",
            "set_ai_routing_policy",
            "readiness",
            "runtime_profiles",
            "select_runtime_profile",
        ),
    )

    optional_modules: ClassVar[dict[str, str]] = {
        "reportlab": "PDF rapor",
        "pypdf": "PDF ekleme",
        "pytesseract": "OCR",
        "faster_whisper": "Konuşma tanıma",
        "piper": "Metinden sese",
        "torch": "Görsel/video üretimi",
        "diffusers": "Görsel/video üretimi",
        "cryptography": "Lisans doğrulama",
        "PIL": "Görsel düzenleme",
    }
    min_gguf_bytes: ClassVar[int] = 100 * 1024 * 1024
    max_catalog_entries: ClassVar[int] = 200

    def __init__(self, gateway: PluginGateway, data_dir: str | Path | None = None) -> None:
        self.gateway = gateway
        self.data_dir = resolve_ai_data_dir(data_dir)
        self.profile_path = self.data_dir / "runtime_profile.json"

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "hardware":
            return await run_thread(partial(self.hardware), logger)
        if action == "heterogeneous_gpu_plan":
            return await run_thread(partial(plan_heterogeneous_workload, payload), logger)
        if action == "xtu_tuning_advisor":
            return await run_thread(partial(probe_intel_xtu_and_silicon, payload), logger)
        if action == "model_assets":
            return await run_thread(partial(self.model_assets), logger)
        if action == "get_models_location":
            return await run_thread(partial(self.get_models_location), logger)
        if action == "set_models_location":
            return await run_thread(partial(self.set_models_location, payload), logger)
        if action == "reset_models_location":
            return await run_thread(partial(self.reset_models_location, payload), logger)
        if action == "get_ai_routing_policy":
            return await run_thread(partial(self.get_ai_routing_policy), logger)
        if action == "set_ai_routing_policy":
            return await run_thread(partial(self.set_ai_routing_policy, payload), logger)
        if action == "readiness":
            return await self.readiness()
        if action == "runtime_profiles":
            return await self.runtime_profiles(payload)
        if action == "select_runtime_profile":
            return await self.select_runtime_profile(payload)
        raise ValueError(f"Unsupported system action: {action}")

    def hardware(self) -> dict[str, Any]:
        total, available = self._memory()
        hetero = probe_heterogeneous_gpus()
        return {
            "platform": sys.platform,
            "cpu_count": os.cpu_count() or 0,
            "ram_total_mb": total // (1024 * 1024),
            "ram_available_mb": available // (1024 * 1024),
            "gpu": self._gpu(),
            "heterogeneous_gpus": hetero,
            "recommended_context": 16_384 if available >= 32 * 1024**3 else 8_192 if available >= 8 * 1024**3 else 4_096,
        }

    @staticmethod
    def _memory() -> tuple[int, int]:
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_: ClassVar[list[tuple[str, Any]]] = [
                    ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
                    ("available_extended", ctypes.c_ulonglong),
                ]

            memory = MemoryStatus()
            memory.length = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):  # type: ignore[attr-defined]
                return int(memory.total), int(memory.available)
            return 0, 0
        values: dict[str, int] = {}
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    values[key] = int(parts[0]) * 1024
        except OSError:
            return 0, 0
        return values.get("MemTotal", 0), values.get("MemAvailable", values.get("MemFree", 0))

    @staticmethod
    def _gpu() -> dict[str, Any]:
        nvidia = shutil.which("nvidia-smi")
        if not nvidia:
            return {"available": False, "name": "", "memory_mb": 0, "error": None}
        try:
            output = subprocess.run(
                [nvidia, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=True, shell=False,
            ).stdout.splitlines()[0]
            name, memory_mb = (part.strip() for part in output.split(",", 1))
            return {"available": True, "name": name, "memory_mb": int(memory_mb), "error": None}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
            logger.exception("Could not query NVIDIA GPU status.")
            return {
                "available": False,
                "name": "",
                "memory_mb": 0,
                "error": f"{type(exc).__name__}: {exc}"[:500],
            }

    def model_assets(self) -> dict[str, Any]:
        models_root = models_dir()
        runtimes_root = runtimes_dir()
        entries: list[dict[str, Any]] = []
        for root in (models_root, runtimes_root / "models"):
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*.gguf")):
                if len(entries) >= self.max_catalog_entries:
                    break
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                if size < self.min_gguf_bytes:
                    continue
                name = path.stem.lower().replace("_", "-")
                container_path = self._container_path(path)
                safe_name = re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,59}", name)
                safe_path = re.fullmatch(r"/(?:models|runtimes)/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+", container_path)
                if safe_name and safe_path:
                    modelfile = f"/tmp/deeppanda-{uuid.uuid4().hex}.Modelfile"
                    import_command = (
                        f"docker compose exec -T ollama sh -c \"set -C; printf 'FROM {container_path}\\n' "
                        f"> {modelfile} && ollama create {name} -f {modelfile} && rm {modelfile}\""
                    )
                    import_error = None
                else:
                    import_command = None
                    import_error = (
                        "Import command unavailable: the model name or path contains unsupported "
                        "characters, starts with a non-alphanumeric character, or exceeds 60 characters."
                    )
                entries.append({
                    "kind": "gguf", "name": path.name, "path": str(path), "size_mb": size // (1024 * 1024),
                    "ollama_import": import_command, "ollama_import_error": import_error,
                })
        for root in (models_root, runtimes_root / "models"):
            if not root.is_dir():
                continue
            for adapter in sorted(root.rglob("adapter_config.json")):
                if len(entries) >= self.max_catalog_entries:
                    break
                entries.append({"kind": "lora", "name": adapter.parent.name, "path": str(adapter.parent), "base_model": self._adapter_base(adapter)})
        if models_root.is_dir():
            for config in sorted(models_root.glob("*/config.json")) + sorted(models_root.glob("*/model_index.json")):
                if len(entries) >= self.max_catalog_entries:
                    break
                entries.append({"kind": "huggingface", "name": config.parent.name, "path": str(config.parent)})
        ollama_manifests: list[str] = []
        seen_manifests: set[str] = set()
        for ollama_store in (resolve_ollama_models_dir() / "manifests", runtimes_root / "OllamaModels" / "manifests"):
            if not ollama_store.is_dir():
                continue
            for manifest in sorted(ollama_store.rglob("*")):
                if manifest.is_file() and len(ollama_manifests) < self.max_catalog_entries:
                    relative = manifest.relative_to(ollama_store).parts
                    if len(relative) >= 2:
                        model = relative[-2]
                        namespace = relative[-3] if len(relative) >= 3 else ""
                        prefix = "" if namespace in {"", "library"} else f"{namespace}/"
                        tag = f"{prefix}{model}:{relative[-1]}"
                        if tag not in seen_manifests:
                            seen_manifests.add(tag)
                            ollama_manifests.append(tag)
        loc_info = describe_models_location()
        return {
            "models_dir": {"path": str(models_root), "present": models_root.is_dir()},
            "ollama_models_dir": {
                "path": loc_info["active_ollama_models_dir"],
                "present": Path(loc_info["active_ollama_models_dir"]).is_dir(),
            },
            "selected_model_file": loc_info["selected_model_file"],
            "runtimes_dir": {"path": str(runtimes_root), "present": runtimes_root.is_dir()},
            "specialized": {
                "piper_voice": {"path": str(piper_model_path()), "present": piper_model_path().is_file()},
                "image_model": {"path": str(image_model_path()), "present": image_model_path().is_dir()},
                "video_model": {"path": str(video_model_path()), "present": video_model_path().is_dir()},
            },
            "assets": entries,
            "ollama_store_models": ollama_manifests,
        }

    def get_models_location(self) -> dict[str, Any]:
        """Return active local models & Ollama storage location and asset summary."""
        loc = describe_models_location()
        assets = self.model_assets()
        return {
            **loc,
            "assets_count": len(assets.get("assets", [])),
            "ollama_store_models": assets.get("ollama_store_models", []),
        }

    def set_models_location(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist user-chosen models root, optional Ollama dir, and optional selected model file."""
        if payload.get("approved") is not True:
            raise SystemApprovalRequired("Changing the local models directory requires approved=true.")
        raw_models_dir = str(payload.get("models_dir") or "").strip()
        raw_ollama_dir = str(payload.get("ollama_models_dir") or "").strip() or None
        raw_model_file = str(payload.get("selected_model_file") or "").strip() or None
        saved = save_models_location_settings(
            raw_models_dir,
            ollama_models_dir=raw_ollama_dir,
            selected_model_file=raw_model_file,
        )
        resolved_ollama = saved["custom_ollama_models_dir"] or str(Path(saved["custom_models_dir"]) / "ollama")
        if not os.getenv("PYTEST_CURRENT_TEST"):
            if not _is_linux_container():
                os.environ.pop("DEEPPANDA_MODELS_DIR", None)
                os.environ.pop("MODELS_DIR", None)
            os.environ["OLLAMA_MODELS"] = resolved_ollama
            if bool(payload.get("sync_user_env")) and os.name == "nt":
                self._sync_windows_user_models_env(saved["custom_models_dir"], resolved_ollama)
        info = self.get_models_location()
        return {**info, "status": "models_location_updated"}

    def reset_models_location(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Reset custom models override back to the default models directory."""
        if payload.get("approved") is not True:
            raise SystemApprovalRequired("Resetting the local models directory requires approved=true.")
        res = reset_models_location_settings()
        if not os.getenv("PYTEST_CURRENT_TEST") and not _is_linux_container():
            os.environ.pop("DEEPPANDA_MODELS_DIR", None)
            os.environ.pop("MODELS_DIR", None)
        info = self.get_models_location()
        return {
            **info,
            "status": "models_location_reset_to_default",
            "had_custom_override": res["had_custom_override"],
        }

    def get_ai_routing_policy(self) -> dict[str, Any]:
        """Return active default model -> priority advisor -> automatic fallback routing settings."""
        return {"policy": load_ai_routing_policy()}

    def set_ai_routing_policy(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist AI routing policy & priority advisor selection (requires approved=true)."""
        if payload.get("approved") is not True:
            raise SystemApprovalRequired("Yapay zekâ entegrasyon politikasını kaydetmek için approved=true gereklidir.")
        saved = save_ai_routing_policy(payload)
        return {"status": "ai_routing_policy_updated", "policy": saved}

    @staticmethod
    def _sync_windows_user_models_env(models_root: str, ollama_root: str) -> None:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "DEEPPANDA_MODELS_DIR", 0, winreg.REG_SZ, models_root)
                winreg.SetValueEx(key, "OLLAMA_MODELS", 0, winreg.REG_SZ, ollama_root)
        except OSError:
            logger.warning("Could not persist user-level model environment variables.", exc_info=True)

    @staticmethod
    def _container_path(path: Path) -> str:
        try:
            return "/models/" + path.relative_to(models_dir()).as_posix()
        except ValueError:
            try:
                return "/runtimes/" + path.relative_to(runtimes_dir()).as_posix()
            except ValueError:
                return path.as_posix()

    @staticmethod
    def _adapter_base(path: Path) -> str:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(data.get("base_model_name_or_path", ""))[:300] if isinstance(data, dict) else ""

    async def readiness(self) -> dict[str, Any]:
        modules, binaries, features = await run_thread(partial(self._readiness_capabilities), logger)
        required = [
            os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b"),
            "nomic-embed-text:latest",
        ]
        installed: list[str] = []
        ollama_error = ""
        try:
            catalog = await self.gateway.invoke("ollama", "models", {})
            installed = [str(item.get("name", "")) for item in catalog.get("models", []) if isinstance(item, dict)]
        except (PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError) as exc:
            ollama_error = str(exc)[:300] or exc.__class__.__name__
        installed_set = set(installed)
        missing = [
            model for model in required
            if model not in installed_set and f"{model}:latest" not in installed_set and model.removesuffix(":latest") not in installed_set
        ]
        actions = [{"type": "ollama_pull", "model": model, "approval_required": True} for model in missing]
        return {
            "ready": not ollama_error and not missing,
            "ollama": {"available": not ollama_error, "error": ollama_error, "installed": installed, "required": required, "missing": missing},
            "modules": modules,
            "binaries": binaries,
            "features": features,
            "actions": actions,
        }

    @classmethod
    def _readiness_capabilities(cls) -> tuple[dict[str, bool], dict[str, bool], dict[str, bool]]:
        modules = {name: importlib.util.find_spec(name) is not None for name in cls.optional_modules}
        binaries = {name: shutil.which(name) is not None for name in ("ffmpeg", "tesseract", "nvidia-smi")}
        if os.getenv("TESSERACT_CMD"):
            binaries["tesseract"] = Path(os.environ["TESSERACT_CMD"]).is_file()
        features = {
            "pdf_reports": modules["reportlab"],
            "ocr": modules["pytesseract"] and binaries["tesseract"],
            "speech_to_text": modules["faster_whisper"] and binaries["ffmpeg"],
            "text_to_speech": modules["piper"] and piper_model_path().is_file(),
            "image_generation": modules["torch"] and modules["diffusers"] and image_model_path().is_dir(),
            "video_editing": binaries["ffmpeg"],
            "licensing": modules["cryptography"],
        }
        return modules, binaries, features

    def _read_saved_profile(self) -> dict[str, Any] | None:
        if not self.profile_path.is_file():
            return None
        try:
            loaded = json.loads(self.profile_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(loaded, dict) and loaded.get("profile_id") in RUNTIME_PROFILE_CATALOG:
            return loaded
        return None

    async def runtime_profiles(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        hw = await run_thread(partial(self.hardware), logger)
        ram_gb = round(float(payload.get("override_ram_gb") or (hw["ram_total_mb"] / 1024.0)), 1)
        vram_gb = round(
            float(
                payload.get("override_vram_gb")
                if payload.get("override_vram_gb") is not None
                else ((hw["gpu"].get("memory_mb") or 0) / 1024.0)
            ),
            1,
        )

        installed_models: set[str] = set()
        try:
            cat = await self.gateway.invoke("ollama", "models", {})
            installed_models = {
                str(item.get("name") or "")
                for item in (cat.get("models", []) if isinstance(cat, dict) else [])
                if isinstance(item, dict)
            }
        except Exception as exc:  # noqa: BLE001
            logger.debug("Ollama catalog unavailable during runtime profile probe: %s", exc)

        kt_reachable = False
        try:
            kt = await self.gateway.invoke("ktransformers", "status", {})
            kt_reachable = bool(isinstance(kt, dict) and kt.get("server_reachable"))
        except Exception as exc:  # noqa: BLE001
            logger.debug("KTransformers status unavailable during runtime profile probe: %s", exc)

        cloud_configured: list[str] = []
        try:
            cl = await self.gateway.invoke("cloud_providers", "catalog", {})
            providers_list = cl.get("providers", []) if isinstance(cl, dict) else []
            cloud_configured = [
                str(p["id"]) for p in providers_list if isinstance(p, dict) and p.get("configured")
            ]
        except Exception as exc:  # noqa: BLE001
            logger.debug("Cloud catalog unavailable during runtime profile probe: %s", exc)

        evaluations: list[dict[str, Any]] = []
        for pid, spec in RUNTIME_PROFILE_CATALOG.items():
            hw_fit = ram_gb >= spec["min_ram_gb"] and vram_gb >= spec["min_vram_gb"]
            score = 60 if hw_fit else 25
            reasons: list[str] = []

            if pid == "eco_8gb":
                if "qwen2.5-coder:7b" in installed_models:
                    score += 25
                if ram_gb < 24 or vram_gb < 6:
                    score += 15
                    reasons.append("Kısıtlı VRAM/RAM bütçesi için en güvenli tek-model profili.")
            elif pid == "balanced_hybrid":
                matched = sum(
                    1
                    for m in ("qwen2.5-coder:7b", "qwen3.6:latest", "qwen3.8:latest")
                    if m in installed_models
                )
                score += matched * 8
                if ram_gb >= 32 and vram_gb >= 7.5:
                    score += 10
                    reasons.append("8 GB GPU + yüksek sistem RAM ile yerel çoklu Qwen + Hakem dengesi ideal.")
            elif pid == "turbo_moe":
                if ram_gb >= 48 and vram_gb >= 7.5:
                    score += 20
                    reasons.append("48+ GB RAM ve 8 GB GPU, 30B MoE hibrit CPU+GPU paylaşımına uygun.")
                if kt_reachable:
                    score += 20
                    reasons.append("Canlı KTransformers sunucusu erişilebilir.")
                else:
                    score -= 15
                    reasons.append("KTransformers sunucusu şu an çevrimdışı (başlatıldığında tam kapasite çalışır).")
            elif pid == "intel_igpu_coprocessor":
                igpu_info = ((hw.get("heterogeneous_gpus") or {}).get("secondary_intel_igpu") or {})
                if igpu_info.get("available"):
                    score += 18
                    reasons.append(
                        f"Intel iGPU ({igpu_info.get('name')}) + {igpu_info.get('wddm_shared_gpu_memory_gb')} GB "
                        "paylaşılan bellek havuzu yardımcı işlemci olarak hazır."
                    )
                if payload.get("prefer_igpu_offload") is True and igpu_info.get("available"):
                    score += 20
            elif pid == "cloud_burst":
                if cloud_configured:
                    score += min(35, 15 + len(cloud_configured) * 8)
                    reasons.append(f"Yapılandırılmış bulut sağlayıcıları mevcut: {', '.join(cloud_configured)}.")
                else:
                    score -= 20
                    reasons.append("Henüz yapılandırılmış bulut sağlayıcı anahtarı yok.")

            # Resolve fallback concrete models based on actually installed Ollama models
            resolved_roles: dict[str, str] = {}
            fallback_local = (
                "qwen2.5-coder:7b"
                if "qwen2.5-coder:7b" in installed_models
                else (next(iter(sorted(installed_models)), "qwen2.5-coder:7b"))
            )
            for role, target_model in spec["role_models"].items():
                if target_model.startswith(("ktransformers:", "cloud:", "multi_agent:", "intel_igpu_openvino:", "intel-igpu-embed:")) or target_model in installed_models:
                    resolved_roles[role] = target_model
                else:
                    resolved_roles[role] = fallback_local

            evaluations.append({
                **spec,
                "hardware_compatible": hw_fit,
                "fit_score": max(0, min(100, score)),
                "resolved_role_models": resolved_roles,
                "notes": reasons,
            })

        evaluations.sort(key=lambda item: (-item["fit_score"], item["id"]))
        recommended_id = evaluations[0]["id"]
        saved = self._read_saved_profile()
        active_id = saved["profile_id"] if saved else recommended_id
        active_spec = next((e for e in evaluations if e["id"] == active_id), evaluations[0])

        return {
            "active_profile": active_id,
            "selection_mode": "manual_pinned" if saved else "auto_recommended",
            "recommended_profile": recommended_id,
            "active_configuration": active_spec,
            "telemetry": {
                "ram_gb": ram_gb,
                "vram_gb": vram_gb,
                "cpu_count": hw["cpu_count"],
                "installed_ollama_models": sorted(installed_models),
                "ktransformers_online": kt_reachable,
                "configured_cloud_providers": cloud_configured,
            },
            "profiles": evaluations,
        }

    async def select_runtime_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SystemApprovalRequired("Changing the runtime profile requires approved=true.")
        raw_id = str(payload.get("profile_id") or "").strip().lower()
        if raw_id == "auto":
            self.profile_path.unlink(missing_ok=True)
            report = await self.runtime_profiles({})
            return {"status": "auto_restored", **report}
        if raw_id not in RUNTIME_PROFILE_CATALOG:
            raise ValueError(
                f"Geçersiz çalışma profili: '{raw_id}'. Seçenekler: auto, {', '.join(RUNTIME_PROFILE_CATALOG)}"
            )
        record = {
            "profile_id": raw_id,
            "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self.data_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.data_dir), prefix=".rt-prof-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(json.dumps(record, indent=2).encode("utf-8"))
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.profile_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        report = await self.runtime_profiles({})
        return {"status": "selected", **report}
