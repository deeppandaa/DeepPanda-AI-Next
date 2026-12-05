"""DeepPanda Native Brain Plugin (`deeppanda_native_brain`).

First-class PluginGateway integration for the from-scratch ByteLevel BPE +
Decoder-Only Transformer (`DeepPandaBrainCore`) and 8-Micro-Agent pipeline:
- Read-only actions: `status`, `dataset_stats`, `infer`, `evaluate_step`
- Approval-gated (`approved=true`) actions: `build_dataset`, `train_scratch`, `run_pipeline`
- Dual execution: runs directly in-process if `torch` + `tokenizers` are installed, or
  transparently dispatches GPU-heavy actions to `.venv-native-brain` (`CUDA`) so the core
  17 MB Windows/MSIX installer stays lightweight.
"""

from __future__ import annotations

from functools import partial
import json
import logging
import os
from pathlib import Path
import subprocess  # nosec B404
from typing import Any

from app.native_brain_core import (
    MODEL_PROFILES,
    PIPELINE_SEQUENCE,
    _get_inprocess_brain,
    build_multitask_dataset,
    get_dataset_stats,
    measure_cleanroom_metrics,
    native_brain_data_dir,
    repo_root_dir,
    resolve_gpu_worker_python,
    run_native_pipeline_inprocess,
    torch_and_tokenizers_available,
    train_from_scratch_inprocess,
)
from app.plugins.contracts import PluginManifest
from app.plugins.integration_errors import (
    IntegrationApprovalRequired,
    IntegrationUnavailableError,
)
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class DeepPandaNativeBrainPlugin:
    manifest = PluginManifest(
        plugin_id="deeppanda_native_brain",
        display_name="DeepPanda Native Brain (Sıfırdan Beyin & 8 Mikro Ajan)",
        description=(
            "Qwen/Ollama bağımlılığı olmadan sıfırdan eğitilmiş BPE + Decoder-Only Transformer "
            "çekirdeği ve isteğe bağlı Hibrit Öğretmen (Flywheel) ile 8 mikro ajanlı planlama, "
            "kod üretimi/onarımı, QA denetimi ve EXE paketleme."
        ),
        actions=(
            "status",
            "dataset_stats",
            "infer",
            "evaluate_step",
            "build_dataset",
            "train_scratch",
            "run_pipeline",
        ),
    )

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir else native_brain_data_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _dispatch_gpu_worker_sync(
        self, action: str, payload: dict[str, Any], timeout_s: float = 300.0
    ) -> dict[str, Any]:
        worker_py = resolve_gpu_worker_python()
        if worker_py is None:
            raise IntegrationUnavailableError(
                "PyTorch / Tokenizers ortamı bulunamadı. GPU eğitim/çıkarım ortamını hazırlamak için "
                "proje kökünde '.\\setup-native-brain.ps1' betiğini çalıştırın."
            )
        root = repo_root_dir()
        backend_dir = root / "backend"
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(backend_dir), str(root)]),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        req_body = {**payload, "_base_dir": str(self.base_dir)}
        proc = subprocess.run(  # nosec B603
            [str(worker_py), "-m", "app.native_brain_core", "--worker-action", action],
            input=json.dumps(req_body, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_s,
            env=env,
            check=False,
        )
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or "").strip()[-500:]
            raise IntegrationUnavailableError(
                f"Native Brain GPU işçisi hata döndürdü (kod {proc.returncode}): {err_tail}"
            )
        try:
            return json.loads(proc.stdout)
        except ValueError as exc:
            raise IntegrationUnavailableError(
                f"Native Brain GPU işçisinden geçersiz JSON yanıtı alındı: {exc}"
            ) from exc

    def _status_sync(self) -> dict[str, Any]:
        stats = get_dataset_stats(self.base_dir)
        inproc = torch_and_tokenizers_available()
        worker_py = resolve_gpu_worker_python()
        runtime_info: dict[str, Any] = {
            "execution_backend": "unavailable",
            "torch_available": False,
            "cuda_available": False,
            "device": "cpu",
            "device_name": "CPU",
            "scratch_core_loaded": stats["checkpoint_exists"] and stats["tokenizer_exists"],
        }
        if inproc:
            import torch

            brain = _get_inprocess_brain(self.base_dir)
            loaded = brain.ensure_loaded()
            runtime_info = {
                "execution_backend": "in_process",
                "torch_available": True,
                "torch_version": torch.__version__,
                "cuda_available": torch.cuda.is_available(),
                "device": "cuda" if torch.cuda.is_available() else "cpu",
                "device_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
                "scratch_core_loaded": loaded,
            }
        elif worker_py is not None:
            try:
                w_st = self._dispatch_gpu_worker_sync("status", {}, timeout_s=30.0)
                runtime_info = {
                    **w_st,
                    "execution_backend": "isolated_gpu_venv",
                    "worker_python": str(worker_py),
                }
            except IntegrationUnavailableError as exc:
                runtime_info["worker_error"] = str(exc)

        return {
            "plugin": self.manifest.plugin_id,
            "version": "2.1.0",
            "qwen_dependency": False,
            "supported_engine_modes": ["zero_qwen", "hybrid_flywheel"],
            "supported_profiles": list(MODEL_PROFILES.keys()),
            "pipeline_agents": list(PIPELINE_SEQUENCE),
            "scorer_engine": "deeppanda_cleanroom_math_v1",
            **runtime_info,
            "data_dir": str(self.base_dir),
            "checkpoint_exists": stats["checkpoint_exists"],
            "trained_model_meta": stats["trained_model_meta"],
        }

    def _infer_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        task = str(payload.get("task", "CODE")).strip().upper()
        if task not in {"PLAN", "CODE", "QA", "DECIDE"}:
            raise ValueError("task alanı PLAN, CODE, QA veya DECIDE olmalıdır.")
        inp = str(payload.get("input", "")).strip()
        if not inp:
            raise ValueError("input alanı boş olamaz.")
        max_tok = max(8, min(int(payload.get("max_new_tokens", 240)), 512))
        clean_payload = {"task": task, "input": inp, "max_new_tokens": max_tok}

        if torch_and_tokenizers_available():
            brain = _get_inprocess_brain(self.base_dir)
            loaded = brain.ensure_loaded()
            out = brain.generate_text(task, inp, max_new_tokens=max_tok)
            return {
                "task": task,
                "input": inp,
                "output": out,
                "model_loaded": loaded,
                "device": brain._device_str,
            }
        return self._dispatch_gpu_worker_sync("infer", clean_payload, timeout_s=60.0)

    def _evaluate_step_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        metrics = measure_cleanroom_metrics(payload)
        sender = str(payload.get("sender", "agent_04_test_runner")).strip()
        exit_code = int(payload.get("exit_code", 0))
        if torch_and_tokenizers_available():
            brain = _get_inprocess_brain(self.base_dir)
            loaded = brain.ensure_loaded()
            dec = brain.generate_text(
                "DECIDE",
                f"sender={sender} exit_code={exit_code} kl={metrics['kl_divergence']} shift={metrics['hidden_shift_score']}",
                max_new_tokens=24,
            )
            return {
                "sender": sender,
                "exit_code": exit_code,
                "metrics": metrics,
                "decision_output": dec,
                "model_loaded": loaded,
            }
        if resolve_gpu_worker_python() is not None and (self.base_dir / "deeppanda_brain_core.pt").is_file():
            return self._dispatch_gpu_worker_sync("evaluate_step", payload, timeout_s=45.0)

        # Deterministic rule fallback before first training run
        fallback_dec = (
            "<REJECT> next=done"
            if exit_code == 99 or metrics["kl_divergence"] > 1.5
            else (
                "<REVISE> next=agent_02_code_fixer"
                if exit_code != 0 or metrics["kl_divergence"] >= 0.30
                else "<APPROVE> next=continue"
            )
        )
        return {
            "sender": sender,
            "exit_code": exit_code,
            "metrics": metrics,
            "decision_output": fallback_dec,
            "model_loaded": False,
        }

    def _train_scratch_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        profile = str(payload.get("profile", "balanced")).strip().lower()
        if profile not in MODEL_PROFILES:
            raise ValueError(f"Geçersiz profil '{profile}'. Seçenekler: {list(MODEL_PROFILES.keys())}")
        epochs = max(1, min(int(payload.get("epochs", 14)), 80))
        batch_size = max(4, min(int(payload.get("batch_size", 32)), 128))
        lr = float(payload.get("lr", 4e-4))
        if not 1e-6 <= lr <= 5e-2:
            raise ValueError("Öğrenme oranı (lr) 1e-6 ile 0.05 arasında olmalıdır.")
        repeat_factor = max(1, min(int(payload.get("repeat_factor", 35)), 200))
        vocab_size = max(512, min(int(payload.get("vocab_size", 4096)), 16384))

        clean_req = {
            "profile": profile,
            "epochs": epochs,
            "batch_size": batch_size,
            "lr": lr,
            "repeat_factor": repeat_factor,
            "vocab_size": vocab_size,
        }
        if torch_and_tokenizers_available():
            return train_from_scratch_inprocess(base_dir=self.base_dir, **clean_req)
        return self._dispatch_gpu_worker_sync("train_scratch", clean_req, timeout_s=600.0)

    def _run_pipeline_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        if torch_and_tokenizers_available():
            return run_native_pipeline_inprocess(payload, base_dir=self.base_dir)
        if resolve_gpu_worker_python() is not None:
            return self._dispatch_gpu_worker_sync("run_pipeline", payload, timeout_s=420.0)
        # Even without PyTorch/worker, deterministic fallback can run `.py` stages (`build_exe=False`)
        fallback_payload = {**payload, "build_exe": False}
        return run_native_pipeline_inprocess(fallback_payload, base_dir=self.base_dir)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = dict(payload or {})
        if action == "status":
            return await run_thread(self._status_sync, logger)
        if action == "dataset_stats":
            return await run_thread(partial(get_dataset_stats, self.base_dir), logger)
        if action == "infer":
            return await run_thread(partial(self._infer_sync, data), logger)
        if action == "evaluate_step":
            return await run_thread(partial(self._evaluate_step_sync, data), logger)

        if action in {"build_dataset", "train_scratch", "run_pipeline"}:
            if data.get("approved") is not True:
                raise IntegrationApprovalRequired(
                    f"'{action}' işlemi için açık kullanıcı onayı (approved=true) gereklidir."
                )

        if action == "build_dataset":
            repeat = max(1, min(int(data.get("repeat_factor", 35)), 200))
            return await run_thread(
                partial(build_multitask_dataset, self.base_dir, repeat), logger
            )
        if action == "train_scratch":
            return await run_thread(partial(self._train_scratch_sync, data), logger)
        if action == "run_pipeline":
            return await run_thread(partial(self._run_pipeline_sync, data), logger)

        raise ValueError(f"Desteklenmeyen deeppanda_native_brain eylemi: {action}")
