"""DeepPanda Native Brain & Sovereign Cortex Plugin (`deeppanda_native_brain`).

Puts the from-scratch ByteLevel BPE + Decoder-Only Transformer (`DeepPandaBrainCore`) in
executive command with:
- 7 cognitive task tags: `PLAN`, `CODE`, `PURECODE`, `QA`, `DECIDE`, `PREDICT`, `EXECUTIVE`
- `DP-PureCode` signature coding dialect (`purecode_transform`)
- Multi-AI Shadow Harvester (`observe_ai`) watching Ollama, GPT, Claude, Gemini & Council
- Local privacy-safe Developer Workflow Sensor & Next-Intent Predictor (`watch_workflow`, `predict_next`)
- Continuous Experience-Replay GPU Self-Evolution (`self_reflection`, `evolve_now`)
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import shutil
import subprocess  # nosec B404
import threading
from functools import partial
from pathlib import Path
from typing import Any

from app.ai_radar_and_curiosity import get_radar_and_curiosity_engine
from app.autonomous_engineer import AutonomousSoftwareEngineer
from app.autonomous_erp_and_doc_harvester import get_autonomous_erp_harvester
from app.cross_domain_synthesizer import get_cross_domain_synthesizer
from app.data_paths import (
    describe_native_brain_location,
    reset_native_brain_location_settings,
    save_native_brain_location_settings,
)
from app.deeppanda_omniscient_dataset import audit_prune_and_enrich_dataset
from app.disk_curiosity_explorer import get_disk_curiosity_explorer
from app.dream_subcortex import DreamSubcortexManager
from app.enterprise_polymath_curriculum import get_enterprise_polymath_engine
from app.github_dataset_harvester import get_github_dataset_harvester
from app.idle_dream_evolver import BELOW_NORMAL_PRIORITY_CLASS, get_idle_dream_evolver
from app.intel_igpu_coprocessor import (
    get_intel_igpu_dream_engine,
    probe_heterogeneous_gpus,
    probe_intel_xtu_and_silicon,
    start_background_igpu_warmup,
)
from app.native_brain_core import (
    MODEL_PROFILES,
    PIPELINE_SEQUENCE,
    _get_inprocess_brain,
    build_multitask_dataset,
    configure_gpu_accelerators,
    get_dataset_stats,
    measure_cleanroom_metrics,
    native_brain_data_dir,
    repo_root_dir,
    resolve_gpu_worker_python,
    run_native_pipeline_inprocess,
    torch_and_tokenizers_available,
    train_from_scratch_inprocess,
)
from app.phd_engineering_curriculum import get_phd_engineering_engine
from app.plugins.contracts import PluginManifest
from app.plugins.integration_errors import (
    IntegrationApprovalRequired,
    IntegrationUnavailableError,
)
from app.plugins.worker_lifecycle import run_thread
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    canonicalize_to_dp_purecode,
    execute_dp_purecode_sandbox,
    get_shadow_harvester,
    get_workflow_sensor,
    record_self_reflection,
    summarize_self_reflection,
)
from app.sovereign_system_one import (
    evaluate_system_one_decisions,
    get_pathway_atlas,
)
from app.systemcore_hardware_agent_curriculum import get_systemcore_hardware_engine

logger = logging.getLogger(__name__)

VALID_INFER_TASKS = frozenset(
    {"PLAN", "CODE", "PURECODE", "QA", "DECIDE", "PREDICT", "EXECUTIVE", "CHAT", "TOOL_CALL"}
)


class DeepPandaNativeBrainPlugin:
    manifest = PluginManifest(
        plugin_id="deeppanda_native_brain",
        display_name="DeepPanda Sovereign Cortex (Sıfırdan Yönetici Beyin)",
        description=(
            "Sıfırdan eğitilmiş BPE + Transformer yönetici beyni; kendine özgü DP-PureCode kod ekolü, "
            "başka yapay zekaları izleyip öğrenen gölge hasatçı, çalışma alışkanlığı tahmin sensörü, "
            "8 mikro ajanlı EXE hattı ve sürekli GPU öz-evrim döngüsü."
        ),
        actions=(
            "status",
            "get_brain_location",
            "set_brain_location",
            "reset_brain_location",
            "dataset_stats",
            "infer",
            "evaluate_step",
            "predict_next",
            "purecode_transform",
            "self_reflection",
            "scan_ai_radar",
            "curiosity_feed",
            "inspect_software",
            "idle_evolve_status",
            "disk_curiosity_status",
            "github_dataset_status",
            "harvest_github_datasets",
            "huggingface_dataset_status",
            "harvest_huggingface_datasets",
            "verify_purecode_sandbox",
            "audit_and_curate_dataset",
            "build_dataset",
            "train_scratch",
            "run_pipeline",
            "observe_ai",
            "watch_workflow",
            "autonomous_radar_daemon",
            "configure_idle_evolution",
            "explore_disk_curiosity",
            "evolve_now",
            "dream_subcortex_status",
            "interrogate_dream_subcortex",
            "human_gap_exam_and_evolve",
            "engineer_status",
            "engineer_project",
            "self_heal_project",
            "intel_igpu_status",
            "intel_igpu_embed",
            "offload_subcortex_to_intel_igpu",
            "benchmark_heterogeneous_gpus",
            "system_one_decide",
            "neural_expert_atlas",
            "phd_engineering_status",
            "harvest_phd_engineering",
            "run_phd_qualifying_exam",
            "enterprise_curriculum_status",
            "build_enterprise_curriculum",
            "run_enterprise_polymath_exam",
            "autonomous_erp_kb_status",
            "ingest_docs_to_qdrant_and_training",
            "search_qdrant_engineering_kb",
            "synthesize_autonomous_erp",
            "analyze_job_or_interview",
            "synthesis_engine_status",
            "build_synthesis_curriculum",
            "synthesize_cross_domain_system",
            "systemcore_hardware_status",
            "build_systemcore_curriculum",
            "synthesize_systemcore_v2_bundle",
            "device_pipeline_discover",
            "device_pipeline_build_exe",
            "generate_device_sft_dataset",
        ),
    )

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self._explicit_base_dir = Path(base_dir).resolve() if base_dir else None
        self.base_dir = self._explicit_base_dir or native_brain_data_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._harvester = get_shadow_harvester(self.base_dir)
        self._sensor = get_workflow_sensor(self.base_dir)
        self._radar = get_radar_and_curiosity_engine(self.base_dir)
        self._disk = get_disk_curiosity_explorer(self.base_dir)
        self._gh = get_github_dataset_harvester(self.base_dir)
        self._phd = get_phd_engineering_engine(self.base_dir)
        self._ent = get_enterprise_polymath_engine(self.base_dir)
        self._auto_erp = get_autonomous_erp_harvester(self.base_dir)
        self._syn = get_cross_domain_synthesizer(self.base_dir)
        self._sc = get_systemcore_hardware_engine(self.base_dir)
        self._dream_subcortex = DreamSubcortexManager(self.base_dir)
        self._dream = get_idle_dream_evolver(self.base_dir)
        self._dream.bind_evolve_callback(self._dream_subcortex_evolve_sync)
        self._engineer = AutonomousSoftwareEngineer(base_dir=self.base_dir)
        self._gpu_daemon_lock = threading.Lock()
        self._gpu_daemon_proc: subprocess.Popen[str] | None = None
        atexit.register(self._stop_gpu_daemon)

    def _rebind_base_dir(self, new_dir: Path) -> None:
        target = new_dir.resolve()
        target.mkdir(parents=True, exist_ok=True)
        if target == self.base_dir:
            return
        was_sensor = bool(self._sensor._daemon_thread and self._sensor._daemon_thread.is_alive())
        was_radar = bool(self._radar._daemon_thread and self._radar._daemon_thread.is_alive())
        was_dream = bool(self._dream._daemon_thread and self._dream._daemon_thread.is_alive())
        if was_sensor:
            self._sensor.stop_background_watcher()
        if was_radar:
            self._radar.stop_autonomous_daemon()
        if was_dream:
            self._dream.stop_daemon()
        self._explicit_base_dir = None
        self.base_dir = target
        self._harvester = get_shadow_harvester(self.base_dir)
        self._sensor = get_workflow_sensor(self.base_dir)
        self._radar = get_radar_and_curiosity_engine(self.base_dir)
        self._disk = get_disk_curiosity_explorer(self.base_dir)
        self._gh = get_github_dataset_harvester(self.base_dir)
        self._phd = get_phd_engineering_engine(self.base_dir)
        self._ent = get_enterprise_polymath_engine(self.base_dir)
        self._auto_erp = get_autonomous_erp_harvester(self.base_dir)
        self._syn = get_cross_domain_synthesizer(self.base_dir)
        self._sc = get_systemcore_hardware_engine(self.base_dir)
        self._dream_subcortex = DreamSubcortexManager(self.base_dir)
        self._dream = get_idle_dream_evolver(self.base_dir)
        self._dream.bind_evolve_callback(self._dream_subcortex_evolve_sync)
        if was_sensor:
            self._sensor.start_background_watcher(interval_seconds=30.0)
        if was_radar:
            self._radar.start_autonomous_daemon(interval_seconds=45.0)
        if was_dream:
            self._dream.start_daemon(check_interval_seconds=45.0)

    def _get_brain_location_sync(self) -> dict[str, Any]:
        loc = describe_native_brain_location(explicit=self._explicit_base_dir)
        stats = get_dataset_stats(self.base_dir)
        ckpt_path = self.base_dir / "deeppanda_brain_core.pt"
        ckpt_mb = round(ckpt_path.stat().st_size / (1024 * 1024), 2) if ckpt_path.is_file() else 0.0
        dream_st = self._dream.status()
        return {
            **loc,
            "active_brain_dir": str(self.base_dir),
            "checkpoint_exists": stats["checkpoint_exists"],
            "checkpoint_size_mb": ckpt_mb,
            "tokenizer_exists": stats["tokenizer_exists"],
            "live_telemetry_samples": stats["live_telemetry_samples"],
            "dream_cycles_completed": dream_st.get("total_dream_cycles", 0),
            "pending_unabsorbed_lessons": dream_st.get("pending_unabsorbed_lessons", 0),
            "trained_model_meta": stats["trained_model_meta"],
        }

    def _set_brain_location_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_dir = str(payload.get("brain_dir") or "").strip()
        raw_py = str(payload.get("gpu_python") or "").strip() or None
        copy_existing = bool(payload.get("copy_existing", False))
        old_dir = self.base_dir
        saved = save_native_brain_location_settings(raw_dir, raw_py)
        new_dir = Path(saved["custom_brain_dir"]).resolve()

        copied_files: list[str] = []
        if copy_existing and old_dir != new_dir and old_dir.is_dir():
            for fname in (
                "deeppanda_brain_core.pt",
                "tokenizer.json",
                "brain_config.json",
                "live_telemetry.jsonl",
                "idle_dream_state.json",
                "dream_consolidation_log.jsonl",
                "disk_curiosity_index.json",
                "disk_curiosity_discoveries.jsonl",
                "curiosity_discoveries.jsonl",
                "radar_known_state.json",
                "self_reflection_ledger.jsonl",
                "shadow_harvest_log.jsonl",
                "workflow_events.jsonl",
                "github_datasets/github_corpus.jsonl",
                "github_datasets/harvest_manifest.json",
                "huggingface_datasets/hf_corpus.jsonl",
                "huggingface_datasets/harvest_manifest.json",
                "omniscient_deeppanda_corpus.jsonl",
                "dataset_audit_report.json",
            ):
                src = old_dir / fname
                dst = new_dir / fname
                if src.is_file() and not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    copied_files.append(fname)

        self._rebind_base_dir(new_dir)
        info = self._get_brain_location_sync()
        return {
            **info,
            "status": "brain_location_updated",
            "previous_brain_dir": str(old_dir),
            "copied_files": copied_files,
            "copied_files_count": len(copied_files),
        }

    def _reset_brain_location_sync(self) -> dict[str, Any]:
        old_dir = self.base_dir
        res = reset_native_brain_location_settings()
        new_dir = Path(res["active_brain_dir"]).resolve()
        self._rebind_base_dir(new_dir)
        info = self._get_brain_location_sync()
        return {
            **info,
            "status": "brain_location_reset_to_default",
            "previous_brain_dir": str(old_dir),
            "had_custom_override": res["had_custom_override"],
        }

    def start_handsfree_daemons_sync(self) -> dict[str, Any]:
        w_st = self._sensor.start_background_watcher(interval_seconds=30.0)
        r_st = self._radar.start_autonomous_daemon(interval_seconds=45.0)
        d_st = self._dream.start_daemon(check_interval_seconds=45.0)
        start_background_igpu_warmup(self.base_dir / "dream_subcortex")
        return {
            "workflow_watcher": w_st,
            "ai_radar_daemon": r_st,
            "idle_dream_evolver": d_st,
            "intel_igpu_warmup_scheduled": True,
        }

    def _stop_gpu_daemon(self) -> None:
        with self._gpu_daemon_lock:
            proc = self._gpu_daemon_proc
            self._gpu_daemon_proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(json.dumps({"action": "shutdown", "payload": {}}) + "\n")
                proc.stdin.flush()
                proc.wait(timeout=2.0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("GPU daemon graceful shutdown skipped: %s", exc)
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:  # noqa: BLE001
                proc.kill()

    async def stop_daemon(self) -> None:
        self._sensor.stop_background_watcher()
        self._radar.stop_autonomous_daemon()
        self._dream.stop_daemon()
        self._stop_gpu_daemon()

    def _persistent_daemon_call(
        self,
        worker_py: Path,
        env: dict[str, str],
        action: str,
        req_body: dict[str, Any],
        timeout_s: float,
        *,
        low_prio: bool = False,
    ) -> dict[str, Any] | None:
        """Send `action` to a warm persistent GPU worker process; returns None if fallback needed."""
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.name == "nt" and low_prio:
            creationflags |= BELOW_NORMAL_PRIORITY_CLASS
        with self._gpu_daemon_lock:
            for _attempt in (1, 2):
                proc = self._gpu_daemon_proc
                if proc is None or proc.poll() is not None or proc.stdin is None or proc.stdout is None:
                    proc = subprocess.Popen(  # nosec B603
                        [str(worker_py), "-m", "app.native_brain_core", "--worker-action", "daemon"],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        env=env,
                        creationflags=creationflags,
                    )
                    self._gpu_daemon_proc = proc
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(json.dumps({"action": action, "payload": req_body}, ensure_ascii=False) + "\n")
                    proc.stdin.flush()
                    stdout_pipe = proc.stdout
                    line_box: list[str] = []

                    def _read_resp(pipe: Any = stdout_pipe, box: list[str] = line_box) -> None:
                        box.append(pipe.readline())

                    reader = threading.Thread(target=_read_resp, daemon=True)
                    reader.start()
                    reader.join(timeout=timeout_s)
                    if reader.is_alive():
                        proc.kill()
                        self._gpu_daemon_proc = None
                        raise IntegrationUnavailableError(
                            f"Native Brain GPU işçisi zaman aşımına uğradı ({timeout_s:.0f}s)."
                        )
                    raw_line = line_box[0].strip() if line_box else ""
                    if not raw_line:
                        self._gpu_daemon_proc = None
                        continue
                    parsed = json.loads(raw_line)
                    if isinstance(parsed, dict) and parsed.get("_worker_error"):
                        raise IntegrationUnavailableError(
                            f"Native Brain GPU işçisi hata döndürdü: {parsed['_worker_error']}"
                        )
                    if isinstance(parsed, dict):
                        return parsed
                except IntegrationUnavailableError:
                    raise
                except (OSError, ValueError):
                    if proc.poll() is None:
                        proc.kill()
                    self._gpu_daemon_proc = None
        return None

    def _dispatch_gpu_worker_sync(
        self, action: str, payload: dict[str, Any], timeout_s: float = 300.0
    ) -> dict[str, Any]:
        worker_py = resolve_gpu_worker_python(self.base_dir)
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
        low_prio = bool(req_body.pop("_low_priority", False))
        if action in {"infer", "evaluate_step", "status"} and (self.base_dir / "deeppanda_brain_core.pt").is_file():
            warm_res = self._persistent_daemon_call(
                worker_py, env, action, req_body, timeout_s, low_prio=low_prio
            )
            if warm_res is not None:
                return warm_res
        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt" and low_prio:
            popen_kwargs["creationflags"] = BELOW_NORMAL_PRIORITY_CLASS
        proc = subprocess.run(  # nosec B603
            [str(worker_py), "-m", "app.native_brain_core", "--worker-action", action],
            input=json.dumps(req_body, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_s,
            env=env,
            check=False,
            **popen_kwargs,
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

    def _try_neural_infer_quiet(self, task: str, inp: str, max_tok: int = 120) -> str | None:
        if not (self.base_dir / "deeppanda_brain_core.pt").is_file():
            return None
        try:
            res = self._infer_sync({"task": task, "input": inp, "max_new_tokens": max_tok})
            out = res.get("output")
            return str(out) if out else None
        except Exception:  # noqa: BLE001
            return None

    def _status_sync(self) -> dict[str, Any]:
        stats = get_dataset_stats(self.base_dir)
        reflection = summarize_self_reflection(self.base_dir)
        inproc = torch_and_tokenizers_available()
        worker_py = resolve_gpu_worker_python(self.base_dir)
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
            "version": "3.0.0",
            "architecture": "DeepPanda Sovereign Cortex (BPE + RoPE/SwiGLU/SDPA + DP-PureCode)",
            "qwen_dependency": False,
            "executive_chat_models": ["deeppanda-sovereign", "native-brain"],
            "supported_tasks": sorted(VALID_INFER_TASKS),
            "supported_engine_modes": ["zero_qwen", "hybrid_flywheel"],
            "supported_profiles": list(MODEL_PROFILES.keys()),
            "pipeline_agents": list(PIPELINE_SEQUENCE),
            "scorer_engine": "deeppanda_cleanroom_math_v1",
            "workflow_watcher_active": bool(
                self._sensor._daemon_thread and self._sensor._daemon_thread.is_alive()
            ),
            "autonomous_radar_active": bool(
                self._radar._daemon_thread and self._radar._daemon_thread.is_alive()
            ),
            "idle_dream_evolver": self._dream.status(),
            "dream_subcortex": self._dream_subcortex.status(),
            "disk_curiosity": self._disk.status(),
            "github_datasets": self._gh.status(),
            "huggingface_datasets": self._gh.hf_status(),
            "cataloged_binaries_count": len(self._radar._known.get("inspected_binaries", {})),
            **runtime_info,
            "data_dir": str(self.base_dir),
            "location_info": describe_native_brain_location(explicit=self._explicit_base_dir),
            "checkpoint_exists": stats["checkpoint_exists"],
            "trained_model_meta": stats["trained_model_meta"],
            "sovereign_telemetry": reflection,
        }

    def _infer_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        task = str(payload.get("task", "PURECODE")).strip().upper()
        if task not in VALID_INFER_TASKS:
            raise ValueError(f"task alanı şunlardan biri olmalıdır: {sorted(VALID_INFER_TASKS)}")
        inp = str(payload.get("input", "")).strip()
        if not inp:
            raise ValueError("input alanı boş olamaz.")
        max_tok = max(8, min(int(payload.get("max_new_tokens", 320)), 1200))
        temp = max(0.0, min(float(payload.get("temperature", 0.0)), 1.5))
        top_k = max(0, min(int(payload.get("top_k", 0)), 100))
        rep_pen = max(1.0, min(float(payload.get("repetition_penalty", 1.0)), 1.5))
        inc_think = bool(payload.get("include_thinking", False))
        effort = str(payload.get("reasoning_effort", "medium")).strip().lower()
        if effort not in {"low", "medium", "high"}:
            effort = "medium"
        clean_payload = {
            "task": task,
            "input": inp,
            "max_new_tokens": max_tok,
            "temperature": temp,
            "top_k": top_k,
            "repetition_penalty": rep_pen,
            "include_thinking": inc_think,
            "reasoning_effort": effort,
        }

        if torch_and_tokenizers_available():
            brain = _get_inprocess_brain(self.base_dir)
            loaded = brain.ensure_loaded()
            res = brain.generate_structured(
                task,
                inp,
                max_new_tokens=max_tok,
                temperature=temp,
                top_k=top_k,
                repetition_penalty=rep_pen,
                include_thinking=inc_think,
                reasoning_effort=effort,
            )
            return {
                "task": task,
                "input": inp,
                "output": res.get("output"),
                "thinking": res.get("thinking"),
                "confidence": res.get("confidence", 0.0),
                "avg_entropy_bits": res.get("avg_entropy_bits", 0.0),
                "generated_tokens": res.get("generated_tokens", 0),
                "reasoning_effort": res.get("reasoning_effort", effort),
                "candidates_evaluated": res.get("candidates_evaluated", 1),
                "model_loaded": loaded,
                "device": brain._device_str,
                "accelerators": configure_gpu_accelerators(),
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
        if (
            resolve_gpu_worker_python() is not None
            and (self.base_dir / "deeppanda_brain_core.pt").is_file()
        ):
            return self._dispatch_gpu_worker_sync("evaluate_step", payload, timeout_s=45.0)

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

    def _predict_next_sync(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        allow_gpu = bool((payload or {}).get("allow_gpu", True))
        return self._sensor.predict_next_user_action(
            neural_infer_fn=(lambda t, i: self._try_neural_infer_quiet(t, i, max_tok=64)) if allow_gpu else None
        )

    @staticmethod
    def _purecode_transform_sync(payload: dict[str, Any]) -> dict[str, Any]:
        raw_code = str(payload.get("code", "")).strip()
        if not raw_code:
            raise ValueError("Dönüştürülecek 'code' alanı boş olamaz.")
        task_hint = str(payload.get("task_hint", "custom_module")).strip()
        before_sig = analyze_dp_code_signature(raw_code)
        transformed = canonicalize_to_dp_purecode(raw_code, task_hint=task_hint)
        if transformed is None:
            return {
                "ok": False,
                "error": before_sig.get("error", "Kod geçerli Python AST yapısına sahip değil."),
                "before_signature": before_sig,
                "purecode": None,
            }
        after_sig = analyze_dp_code_signature(transformed)
        return {
            "ok": True,
            "before_signature": before_sig,
            "after_signature": after_sig,
            "purecode": transformed,
        }

    def _observe_ai_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        provider = str(payload.get("provider", "external_ai")).strip()[:60]
        model = str(payload.get("model", "unknown")).strip()[:120]
        user_prompt = str(payload.get("user_prompt", ""))
        assistant_reply = str(payload.get("assistant_reply", ""))
        native_pred = self._try_neural_infer_quiet(
            "PLAN", f"gorev={user_prompt[:120]}", max_tok=80
        )
        res = self._harvester.observe_turn(
            provider=provider,
            model=model,
            user_prompt=user_prompt,
            assistant_reply=assistant_reply,
            native_prediction=native_pred,
        )
        record_self_reflection(
            action=f"shadow_harvest:{provider}",
            succeeded=True,
            surprise_score=float(res.get("surprise_score", 0.0)),
            notes=f"harvested={res.get('harvested_count', 0)}",
            base_dir=self.base_dir,
        )
        return res

    def _watch_workflow_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = str(payload.get("mode", "snapshot")).strip().lower()
        if mode == "start":
            interval = float(payload.get("interval_seconds", 15.0))
            st = self._sensor.start_background_watcher(interval_seconds=interval)
            snap = self._sensor.record_observation()
            return {**st, "latest_observation": snap}
        if mode == "stop":
            return self._sensor.stop_background_watcher()
        if mode == "snapshot":
            custom_act = str(payload.get("custom_action", "")).strip()
            snap = self._sensor.record_observation(custom_action=custom_act)
            pred = self._predict_next_sync()
            return {"status": "snapshot_recorded", "observation": snap, "prediction": pred}
        raise ValueError("mode alanı 'snapshot', 'start' veya 'stop' olmalıdır.")

    def _train_scratch_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        profile = str(payload.get("profile", "balanced")).strip().lower()
        if profile not in MODEL_PROFILES:
            raise ValueError(
                f"Geçersiz profil '{profile}'. Seçenekler: {list(MODEL_PROFILES.keys())}"
            )
        epochs = max(1, min(int(payload.get("epochs", 14)), 80))
        batch_size = max(4, min(int(payload.get("batch_size", 32)), 128))
        lr = float(payload.get("lr", 4e-4))
        if not 1e-6 <= lr <= 5e-2:
            raise ValueError("Öğrenme oranı (lr) 1e-6 ile 0.05 arasında olmalıdır.")
        repeat_factor = max(1, min(int(payload.get("repeat_factor", 35)), 200))
        vocab_size = max(512, min(int(payload.get("vocab_size", 4096)), 16384))

        allow_downgrade = bool(payload.get("allow_downgrade", False))
        if not allow_downgrade and (self.base_dir / "deeppanda_brain_core.pt").is_file() and (self.base_dir / "brain_config.json").is_file():
            try:
                old_meta = json.loads((self.base_dir / "brain_config.json").read_text(encoding="utf-8"))
                old_mc = old_meta.get("model_config") if isinstance(old_meta.get("model_config"), dict) else {}
                prof = MODEL_PROFILES[profile]
                old_cap = int(old_mc.get("n_layers", 0)) * int(old_mc.get("d_model", 0)) ** 2
                new_cap = int(prof["n_layers"]) * int(prof["d_model"]) ** 2
                if old_cap > new_cap:
                    raise ValueError(
                        f"Anti-Downgrade Koruması: Mevcut '{old_meta.get('profile')}' ({old_meta.get('parameters')} parametre) "
                        f"beynin üzerine daha küçük '{profile}' modeli yazılamaz (allow_downgrade=true belirtilmedi)."
                    )
            except ValueError as exc:
                if "Anti-Downgrade" in str(exc):
                    raise

        clean_req = {
            "profile": profile,
            "epochs": epochs,
            "batch_size": batch_size,
            "lr": lr,
            "repeat_factor": repeat_factor,
            "vocab_size": vocab_size,
            "resume_weights": bool(payload.get("resume_weights", False)),
            "allow_downgrade": allow_downgrade,
            "offload_optimizer_to_ram": bool(payload.get("offload_optimizer_to_ram", False)),
        }
        if payload.get("max_seq_cap") is not None:
            clean_req["max_seq_cap"] = max(32, min(int(payload["max_seq_cap"]), 8192))
        if payload.get("_low_priority"):
            clean_req["_low_priority"] = True
        if torch_and_tokenizers_available():
            clean_req.pop("_low_priority", None)
            res = train_from_scratch_inprocess(base_dir=self.base_dir, **clean_req)
        else:
            res = self._dispatch_gpu_worker_sync("train_scratch", clean_req, timeout_s=1800.0)
        record_self_reflection(
            action=f"train_scratch:{profile}",
            succeeded=True,
            surprise_score=float(res.get("final_val_loss", 0.0)),
            notes=f"epochs={epochs} train_loss={res.get('final_train_loss')}",
            base_dir=self.base_dir,
        )
        return res

    def _evolve_now_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Experience-Replay GPU Evolution: consolidates harvested AI skills & workflow habits."""
        epochs = max(2, min(int(payload.get("epochs", 8)), 40))
        repeat_factor = max(5, min(int(payload.get("repeat_factor", 20)), 100))
        saved_meta = get_dataset_stats(self.base_dir).get("trained_model_meta") or {}
        saved_profile = str(saved_meta.get("profile") or "balanced")
        profile = str(payload.get("profile") or saved_profile).strip().lower()
        if profile not in MODEL_PROFILES:
            profile = "balanced"
        default_vocab = (
            8192
            if profile in {"sovereign_titan", "sovereign_500m"}
            else (6144 if profile == "sovereign_ultra" else 4096)
        )
        saved_vocab = int(saved_meta.get("vocab_size") or default_vocab)
        default_bs = 24 if profile in {"sovereign_ultra", "sovereign_titan", "sovereign_500m"} else 32
        before = summarize_self_reflection(self.base_dir)
        trained = self._train_scratch_sync(
            {
                "profile": profile,
                "epochs": epochs,
                "batch_size": int(payload.get("batch_size") or default_bs),
                "lr": float(payload.get("lr") or 0.00022),
                "repeat_factor": repeat_factor,
                "vocab_size": int(payload.get("vocab_size") or saved_vocab),
                "resume_weights": bool(payload.get("resume_weights", True)),
                "_low_priority": bool(payload.get("_low_priority", False)),
            }
        )
        return {
            "status": "sovereign_evolved",
            "harvested_lessons_absorbed": before["harvested_external_ai_lessons"],
            "workflow_observations_absorbed": before["workflow_observations_count"],
            "training_summary": trained,
        }

    def _dream_subcortex_evolve_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Sleep-consolidation callback: writes EXCLUSIVELY to Dream Subcortex, then Master Core interrogates it."""
        epochs = max(6, min(int(payload.get("epochs", 8)), 16))
        return self._dream_subcortex.run_isolated_dream_consolidation(epochs=epochs)

    def _run_pipeline_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        if torch_and_tokenizers_available():
            return run_native_pipeline_inprocess(payload, base_dir=self.base_dir)
        if resolve_gpu_worker_python() is not None:
            return self._dispatch_gpu_worker_sync("run_pipeline", payload, timeout_s=420.0)
        fallback_payload = {**payload, "build_exe": False}
        return run_native_pipeline_inprocess(fallback_payload, base_dir=self.base_dir)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = dict(payload or {})
        if action == "status":
            return await run_thread(self._status_sync, logger)
        if action == "get_brain_location":
            return await run_thread(self._get_brain_location_sync, logger)
        if action == "dataset_stats":
            return await run_thread(partial(get_dataset_stats, self.base_dir), logger)
        if action == "infer":
            return await run_thread(partial(self._infer_sync, data), logger)
        if action == "evaluate_step":
            return await run_thread(partial(self._evaluate_step_sync, data), logger)
        if action == "predict_next":
            return await run_thread(partial(self._predict_next_sync, data), logger)
        if action == "purecode_transform":
            return await run_thread(partial(self._purecode_transform_sync, data), logger)
        if action == "self_reflection":
            return await run_thread(partial(summarize_self_reflection, self.base_dir), logger)
        if action == "scan_ai_radar":
            max_cur = max(1, min(int(data.get("max_curiosity_inspections", 8)), 25))
            return await run_thread(
                partial(
                    self._radar.run_autonomous_scan_and_curiosity_pass,
                    max_curiosity_inspections=max_cur,
                ),
                logger,
            )
        if action == "curiosity_feed":
            limit = max(1, min(int(data.get("limit", 25)), 200))
            return await run_thread(
                partial(self._radar.recent_curiosity_discoveries, limit), logger
            )
        if action == "inspect_software":
            target = str(data.get("target", "")).strip()
            return await run_thread(
                partial(self._radar.inspect_specific_software, target), logger
            )
        if action == "idle_evolve_status":
            return await run_thread(self._dream.status, logger)
        if action == "dream_subcortex_status":
            return await run_thread(self._dream_subcortex.status, logger)
        if action == "engineer_status":
            return await run_thread(self._engineer.status, logger)
        if action == "intel_igpu_status":
            return await run_thread(self._intel_igpu_status_sync, logger)
        if action == "intel_igpu_embed":
            return await run_thread(partial(self._intel_igpu_embed_sync, data), logger)
        if action == "benchmark_heterogeneous_gpus":
            return await run_thread(partial(self._benchmark_heterogeneous_gpus_sync, data), logger)
        if action == "system_one_decide":
            return await run_thread(partial(evaluate_system_one_decisions, data, self.base_dir), logger)
        if action == "neural_expert_atlas":
            return await run_thread(get_pathway_atlas(self.base_dir).snapshot, logger)
        if action == "disk_curiosity_status":
            return await run_thread(self._disk.status, logger)
        if action == "github_dataset_status":
            return await run_thread(self._gh.status, logger)
        if action == "huggingface_dataset_status":
            return await run_thread(self._gh.hf_status, logger)
        if action == "phd_engineering_status":
            return await run_thread(self._phd.status, logger)
        if action == "enterprise_curriculum_status":
            return await run_thread(self._ent.status, logger)
        if action == "autonomous_erp_kb_status":
            return await run_thread(self._auto_erp.status, logger)
        if action == "search_qdrant_engineering_kb":
            q = str(data.get("query") or "").strip()
            lim = max(1, min(int(data.get("limit", 5)), 15))
            cat = str(data.get("category") or "").strip()
            return await run_thread(
                partial(self._auto_erp.search_qdrant_kb, q, limit=lim, category=cat),
                logger,
            )
        if action == "analyze_job_or_interview":
            txt = str(data.get("text") or data.get("prompt") or "").strip()
            return await run_thread(partial(self._auto_erp.analyze_job_or_interview, txt), logger)
        if action == "synthesis_engine_status":
            return await run_thread(self._syn.status, logger)
        if action == "systemcore_hardware_status":
            return await run_thread(self._sc.status, logger)
        if action == "device_pipeline_discover":
            from app.device_pipeline import (
                analyze_protocol_and_app,
                discover_environment,
            )

            hint = str(data.get("target_hint") or "").strip()
            log_sample = str(data.get("log_sample") or "").strip()

            def _discover_and_analyze() -> dict[str, Any]:
                disc = discover_environment(target_hint=hint)
                ana = analyze_protocol_and_app(disc, target_hint=hint, log_sample=log_sample)
                return {"discovery": disc, "analysis": ana}

            return await run_thread(_discover_and_analyze, logger)
        if action == "generate_device_sft_dataset":
            from app.device_pipeline import generate_device_sft_dataset

            return await run_thread(generate_device_sft_dataset, logger)
        if action == "verify_purecode_sandbox":
            raw_code = str(data.get("code") or "").strip()
            timeout_s = max(0.5, min(float(data.get("timeout_seconds", 2.5)), 8.0))
            return await run_thread(partial(execute_dp_purecode_sandbox, raw_code, timeout_s), logger)

        if (
            action
            in {
                "set_brain_location",
                "reset_brain_location",
                "harvest_github_datasets",
                "harvest_huggingface_datasets",
                "harvest_phd_engineering",
                "run_phd_qualifying_exam",
                "build_enterprise_curriculum",
                "run_enterprise_polymath_exam",
                "ingest_docs_to_qdrant_and_training",
                "synthesize_autonomous_erp",
                "build_synthesis_curriculum",
                "synthesize_cross_domain_system",
                "build_systemcore_curriculum",
                "synthesize_systemcore_v2_bundle",
                "device_pipeline_build_exe",
                "audit_and_curate_dataset",
                "build_dataset",
                "train_scratch",
                "run_pipeline",
                "observe_ai",
                "watch_workflow",
                "autonomous_radar_daemon",
                "configure_idle_evolution",
                "explore_disk_curiosity",
                "evolve_now",
                "interrogate_dream_subcortex",
                "human_gap_exam_and_evolve",
                "engineer_project",
                "self_heal_project",
                "offload_subcortex_to_intel_igpu",
            }
            and data.get("approved") is not True
        ):
            raise IntegrationApprovalRequired(
                f"'{action}' işlemi için açık kullanıcı onayı (approved=true) gereklidir."
            )

        if action == "set_brain_location":
            return await run_thread(partial(self._set_brain_location_sync, data), logger)
        if action == "reset_brain_location":
            return await run_thread(self._reset_brain_location_sync, logger)
        if action == "harvest_github_datasets":
            raw_sources = data.get("sources")
            src_list = [str(s).strip() for s in raw_sources] if isinstance(raw_sources, list) else None
            custom_repo = str(data.get("custom_repo") or "").strip()
            custom_jsonl = str(data.get("custom_jsonl_path") or "").strip()
            max_per = max(10, min(int(data.get("max_samples_per_source", 180)), 600))
            return await run_thread(
                partial(
                    self._gh.harvest,
                    sources=src_list,
                    custom_repo=custom_repo,
                    custom_jsonl_path=custom_jsonl,
                    max_samples_per_source=max_per,
                ),
                logger,
            )
        if action == "harvest_huggingface_datasets":
            raw_sources = data.get("sources")
            src_list = [str(s).strip() for s in raw_sources] if isinstance(raw_sources, list) else None
            custom_ds = str(data.get("custom_dataset") or "").strip()
            max_per = max(10, min(int(data.get("max_samples_per_source", 180)), 600))
            return await run_thread(
                partial(
                    self._gh.harvest_huggingface,
                    sources=src_list,
                    custom_dataset=custom_ds,
                    max_samples_per_source=max_per,
                ),
                logger,
            )

        if action == "explore_disk_curiosity":
            target_root = str(data.get("target_root", "")).strip() or None
            max_learn = max(1, min(int(data.get("max_items_to_learn", 20)), 80))
            max_walk = max(50, min(int(data.get("max_walk_files", 2500)), 15_000))
            if target_root and data.get("persist_root") is True:
                self._disk.configure_roots(
                    [target_root],
                    auto_explore_enabled=data.get("auto_explore_enabled", True) is not False,
                )
            return await run_thread(
                partial(
                    self._disk.explore_batch,
                    target_root=target_root,
                    max_items_to_learn=max_learn,
                    max_walk_files=max_walk,
                ),
                logger,
            )

        if action == "configure_idle_evolution":
            return await run_thread(partial(self._dream.configure, data), logger)

        if action == "autonomous_radar_daemon":
            mode = str(data.get("mode", "start")).strip().lower()
            if mode == "start":
                interval = float(data.get("interval_seconds", 30.0))
                return await run_thread(
                    partial(self._radar.start_autonomous_daemon, interval), logger
                )
            if mode == "stop":
                return await run_thread(self._radar.stop_autonomous_daemon, logger)
            raise ValueError("mode alanı 'start' veya 'stop' olmalıdır.")

        if action == "audit_and_curate_dataset":
            return await run_thread(partial(audit_prune_and_enrich_dataset, self.base_dir), logger)
        if action == "build_dataset":
            repeat = max(1, min(int(data.get("repeat_factor", 35)), 200))
            return await run_thread(
                partial(build_multitask_dataset, self.base_dir, repeat), logger
            )
        if action == "train_scratch":
            return await run_thread(partial(self._train_scratch_sync, data), logger)
        if action == "run_pipeline":
            return await run_thread(partial(self._run_pipeline_sync, data), logger)
        if action == "observe_ai":
            return await run_thread(partial(self._observe_ai_sync, data), logger)
        if action == "watch_workflow":
            return await run_thread(partial(self._watch_workflow_sync, data), logger)
        if action == "evolve_now":
            return await run_thread(partial(self._evolve_now_sync, data), logger)
        if action == "interrogate_dream_subcortex":
            auto_retrain = bool(data.get("auto_retrain_on_fail", True))
            return await run_thread(
                partial(self._dream_subcortex.interrogate_and_mentor, auto_retrain_on_fail=auto_retrain),
                logger,
            )
        if action == "human_gap_exam_and_evolve":
            epochs = max(6, min(int(data.get("epochs", 12)), 20))
            return await run_thread(
                partial(self._dream_subcortex.run_two_strike_human_gap_exam_and_evolve, epochs=epochs),
                logger,
            )
        if action == "engineer_project":
            return await run_thread(partial(self._engineer.engineer_project, data), logger)
        if action == "self_heal_project":
            return await run_thread(partial(self._engineer.self_heal_existing_project, data), logger)
        if action == "offload_subcortex_to_intel_igpu":
            return await run_thread(partial(self._offload_subcortex_to_intel_igpu_sync, data), logger)
        if action == "harvest_phd_engineering":
            fetch_online = data.get("fetch_online_literature", True) is not False
            return await run_thread(
                partial(self._phd.build_and_verify_phd_corpus, fetch_online_literature=fetch_online),
                logger,
            )
        if action == "run_phd_qualifying_exam":
            target = str(data.get("target") or "dream_subcortex").strip().lower()
            if target not in {"dream_subcortex", "master_core"}:
                raise ValueError("target alanı 'dream_subcortex' veya 'master_core' olmalıdır.")
            auto_evolve = bool(data.get("auto_evolve_on_gap", False))
            ev_epochs = max(6, min(int(data.get("evolve_epochs", 10)), 20))
            return await run_thread(
                partial(
                    self._phd.run_phd_qualifying_exam,
                    target=target,
                    auto_evolve_on_gap=auto_evolve,
                    evolve_epochs=ev_epochs,
                ),
                logger,
            )
        if action == "build_enterprise_curriculum":
            return await run_thread(self._ent.build_corpus_and_datasheet, logger)
        if action == "run_enterprise_polymath_exam":
            target = str(data.get("target") or "dream_subcortex").strip().lower()
            if target not in {"dream_subcortex", "master_core"}:
                raise ValueError("target alanı 'dream_subcortex' veya 'master_core' olmalıdır.")
            auto_evolve = bool(data.get("auto_evolve_on_gap", False))
            ev_epochs = max(5, min(int(data.get("evolve_epochs", 6)), 16))
            return await run_thread(
                partial(
                    self._ent.run_enterprise_polymath_exam,
                    target=target,
                    auto_evolve_on_gap=auto_evolve,
                    evolve_epochs=ev_epochs,
                ),
                logger,
            )
        if action == "ingest_docs_to_qdrant_and_training":
            fetch_web = data.get("fetch_live_web", True) is not False
            raw_urls = data.get("extra_urls")
            extra_urls = [str(u).strip() for u in raw_urls] if isinstance(raw_urls, list) else None
            raw_md = data.get("local_markdown_files")
            local_md = [str(p).strip() for p in raw_md] if isinstance(raw_md, list) else None
            return await run_thread(
                partial(
                    self._auto_erp.ingest_docs_to_qdrant_and_training,
                    fetch_live_web=fetch_web,
                    extra_urls=extra_urls,
                    local_markdown_files=local_md,
                ),
                logger,
            )
        if action == "synthesize_autonomous_erp":
            proj_name = str(data.get("project_name") or "sovereign_erp").strip()
            brief = str(
                data.get("business_brief")
                or "Cari, stok, siparis durum makinesi ve cift kayit muhasebeli kurumsal ERP"
            ).strip()
            mig_col = str(data.get("custom_migration_column") or "cost_center_code").strip()
            return await run_thread(
                partial(
                    self._auto_erp.synthesize_autonomous_erp,
                    project_name=proj_name,
                    business_brief=brief,
                    custom_migration_column=mig_col,
                ),
                logger,
            )
        if action == "build_synthesis_curriculum":
            return await run_thread(self._syn.build_synthesis_curriculum, logger)
        if action == "synthesize_cross_domain_system":
            proj = str(data.get("project_name") or "synthesized_system").strip()
            brief = str(data.get("brief") or "").strip()
            arch_id = str(data.get("archetype_id") or "").strip()
            return await run_thread(
                partial(
                    self._syn.synthesize_cross_domain_system,
                    project_name=proj,
                    brief=brief,
                    archetype_id=arch_id,
                ),
                logger,
            )
        if action == "build_systemcore_curriculum":
            return await run_thread(self._sc.build_systemcore_curriculum, logger)
        if action == "synthesize_systemcore_v2_bundle":
            return await run_thread(self._sc.synthesize_systemcore_v2_bundle, logger)
        if action == "device_pipeline_build_exe":
            from app.device_pipeline import build_with_self_correction

            hint = str(data.get("target_hint") or "DeepPanda3DController").strip()
            brief = str(data.get("brief") or "").strip()
            compile_exe = bool(data.get("compile_exe", True))
            inject_fault = bool(data.get("inject_fault_once", False))
            out_dir = str(data.get("output_dir") or "").strip() or None
            return await run_thread(
                partial(
                    build_with_self_correction,
                    output_dir=out_dir,
                    target_hint=hint,
                    brief=brief,
                    compile_exe=compile_exe,
                    inject_fault_once=inject_fault,
                ),
                logger,
            )

        raise ValueError(f"Desteklenmeyen deeppanda_native_brain eylemi: {action}")

    def _intel_igpu_status_sync(self) -> dict[str, Any]:
        eng = get_intel_igpu_dream_engine(self.base_dir / "dream_subcortex")
        xtu = probe_intel_xtu_and_silicon({"param_billions": 32.0})
        return {
            "topology": probe_heterogeneous_gpus(),
            "subcortex_igpu_engine": eng.status(),
            "sample_32b_hybrid_plan": xtu["heterogeneous_plan_32b"],
            "xtu_silicon_advisor": {k: v for k, v in xtu.items() if k != "svg_chart"},
            "svg_chart": xtu["svg_chart"],
        }

    def _intel_igpu_embed_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_in = payload.get("input") or payload.get("texts") or []
        texts = [raw_in] if isinstance(raw_in, str) else list(raw_in) if isinstance(raw_in, list) else []
        if not 1 <= len(texts) <= 64 or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise ValueError("input alanı 1 ile 64 arasında boş olmayan metin içermelidir.")
        eng = get_intel_igpu_dream_engine(self.base_dir / "dream_subcortex")
        return eng.embed_texts(texts, auto_export=False)

    def _offload_subcortex_to_intel_igpu_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        import time

        eng = get_intel_igpu_dream_engine(self.base_dir / "dream_subcortex")
        force = bool(payload.get("force_reexport", False))
        export_res = eng.export_to_onnx(force=force)
        if not export_res.get("ok"):
            return export_res
        t_comp = time.perf_counter()
        loaded = eng.ensure_loaded(auto_export=False, target_device="intel_igpu")
        compile_ms = round((time.perf_counter() - t_comp) * 1000.0, 1)
        if not loaded:
            return {"ok": False, "export": export_res, "error": "ONNX modeli Intel iGPU / OpenVINO üzerine yüklenemedi."}

        # Warmup + live verification query on Intel iGPU (`GPU.0`)
        t_inf = time.perf_counter()
        sample_out = eng.generate_text(
            "CHAT",
            "mesaj=ya usta selam nasilsin keyifler nasil",
            max_new_tokens=90,
            temperature=0.0,
            repetition_penalty=1.15,
        )
        infer_ms = round((time.perf_counter() - t_inf) * 1000.0, 1)
        return {
            "ok": True,
            "export": export_res,
            "compile_and_load_ms": compile_ms,
            "engine_status": eng.status(),
            "live_verification": {
                "query": "ya usta selam nasilsin keyifler nasil",
                "response": sample_out,
                "latency_ms": infer_ms,
                "nvidia_rtx_vram_consumed_mb": 0.0,
            },
        }

    def _benchmark_heterogeneous_gpus_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        import time

        eng = get_intel_igpu_dream_engine(self.base_dir / "dream_subcortex")
        if not eng.ensure_loaded(auto_export=False, target_device="intel_igpu"):
            return {
                "ok": False,
                "error": "DreamSubcortex henüz Intel iGPU ONNX formatına aktarılmamış; önce offload_subcortex_to_intel_igpu çalıştırın.",
            }

        probes = payload.get("probes") or [
            {"task": "CHAT", "input": "mesaj=ya usta selam nasilsin keyifler nasil", "max_tok": 90},
            {"task": "CHAT", "input": "mesaj=kvkk kapsaminda tc kimlik ve iban verilerini buluta gondermeden nasil maskeliyorsun", "max_tok": 110},
            {"task": "TOOL_CALL", "input": "istek=cyclonedx sbom uret", "max_tok": 60},
            {"task": "TOOL_CALL", "input": "istek=sistem donanimina cpu ram gpu vram durumuna bak", "max_tok": 60},
        ]

        # Warmup 1 short call so OpenCL queue is hot
        eng.generate_text("TOOL_CALL", "istek=cyclonedx sbom uret", max_new_tokens=32)

        t0 = time.perf_counter()
        igpu_outputs: list[str] = []
        for p in probes:
            out = eng.generate_text(
                str(p["task"]),
                str(p["input"]),
                max_new_tokens=int(p.get("max_tok", 90)),
                temperature=0.0,
                repetition_penalty=1.15,
            )
            igpu_outputs.append(str(out or ""))
        igpu_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        # Compare against cold/subprocess NVIDIA CUDA path (DP_DISABLE_INTEL_IGPU_OFFLOAD=1)
        prev_flag = os.environ.get("DP_DISABLE_INTEL_IGPU_OFFLOAD")
        os.environ["DP_DISABLE_INTEL_IGPU_OFFLOAD"] = "1"
        try:
            t1 = time.perf_counter()
            cuda_outputs = self._dream_subcortex._batch_infer_on_dir(
                self.base_dir / "dream_subcortex",
                [
                    {
                        "task": str(p["task"]),
                        "input": str(p["input"]),
                        "max_tok": int(p.get("max_tok", 90)),
                        "temperature": 0.0,
                        "repetition_penalty": 1.15,
                    }
                    for p in probes
                ],
            )
            cuda_subprocess_ms = round((time.perf_counter() - t1) * 1000.0, 1)
        finally:
            if prev_flag is None:
                os.environ.pop("DP_DISABLE_INTEL_IGPU_OFFLOAD", None)
            else:
                os.environ["DP_DISABLE_INTEL_IGPU_OFFLOAD"] = prev_flag

        comparisons = []
        exact_matches = 0
        for p, io, co in zip(probes, igpu_outputs, cuda_outputs, strict=True):
            matched = io.strip() == co.strip()
            if matched:
                exact_matches += 1
            comparisons.append(
                {
                    "task": p["task"],
                    "input": p["input"],
                    "intel_igpu_output": io[:180],
                    "nvidia_cuda_output": co[:180],
                    "exact_match": matched,
                }
            )

        return {
            "ok": True,
            "active_igpu_backend": eng.status()["active_backend"],
            "active_igpu_device": eng.status()["active_device"],
            "probe_count": len(probes),
            "intel_igpu_inprocess_total_ms": igpu_ms,
            "intel_igpu_avg_ms_per_query": round(igpu_ms / max(1, len(probes)), 1),
            "nvidia_cuda_worker_subprocess_total_ms": cuda_subprocess_ms,
            "end_to_end_speedup_vs_worker_spawn": round(cuda_subprocess_ms / max(1.0, igpu_ms), 2),
            "nvidia_rtx_4060_vram_used_by_igpu_path_mb": 0.0,
            "exact_output_parity_count": exact_matches,
            "exact_output_parity_rate": round(exact_matches / max(1, len(probes)), 4),
            "comparisons": comparisons,
        }
