from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any, ClassVar

from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway, PluginNotFoundError, PluginActionNotFoundError
from app.plugins.multi_agent import MultiAgentApprovalRequired, MultiAgentProviderError
from app.plugins.tasks import TasksPlugin, TaskApprovalRequired, TaskNotFoundError
from app.plugins.docker_volume_manager import DockerVolumeManager


class AutonomousRunnerApprovalRequired(Exception):
    pass


class AutonomousRunnerProviderError(Exception):
    pass


TERMINAL_STATUSES = frozenset({"completed", "cancelled", "failed"})


class AutonomousRunnerPlugin:
    manifest = PluginManifest(
        plugin_id="autonomous_runner",
        display_name="Otonom Görev Çalıştırıcı",
        description=(
            "Onaylanmış görev planlarını otonom olarak çalıştırır: her adımı işler, yerel modelle sentez yapar, "
            "başarılı tamamlanma veya hata raporlaması için doğrulama yapar."
        ),
        actions=("run", "status", "cancel"),
    )

    def __init__(self, gateway: PluginGateway, tasks_plugin: TasksPlugin | None = None) -> None:
        self.gateway = gateway
        self.tasks_plugin = tasks_plugin or TasksPlugin()
        self._active_runners: dict[str, dict[str, Any]] = {}
        
        # Persist runner state to disk for Docker/multi-process environments
        self._state_dir = Path(os.getenv("AI_DATA_DIR", "/data")) / "autonomous_runners"
        self._state_dir.mkdir(parents=True, exist_ok=True)
        
        # Docker volume integration for shared state across containers
        docker_data_path = os.getenv("AI_DATA_DIR", "/data")
        self.volume_manager = DockerVolumeManager(volume_base_path=docker_data_path)
        
        # Load any previously persisted runner state on startup
        self._load_persisted_runners()
    
    def _load_persisted_runners(self) -> None:
        """Load runner state from persisted files (e.g., after container restart)."""
        if not self._state_dir.exists():
            return
        for state_file in self._state_dir.glob("*.json"):
            try:
                with open(state_file) as f:
                    runner_data = json.load(f)
            except Exception:
                continue  # Skip malformed state files
            runner_id = runner_data.get("runner_id")
            if not runner_id:
                continue
            # Background execution does not survive a process restart, so an unfinished runner can never progress.
            if runner_data.get("status") not in TERMINAL_STATUSES:
                runner_data["status"] = "failed"
                runner_data["error"] = "Önceki süreç yeniden başladığı için çalıştırma durdu."
            self._active_runners[runner_id] = runner_data
            self._persist_runner(runner_id)
    
    def _persist_runner(self, runner_id: str) -> None:
        """Persist runner state to disk."""
        runner = self._active_runners.get(runner_id)
        if not runner:
            return
        state_file = self._state_dir / f"{runner_id}.json"
        try:
            with open(state_file, "w") as f:
                json.dump(runner, f, indent=2, default=str)
        except Exception:
            pass  # Best-effort persistence

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Async wrapper for plugin actions. All actions are non-blocking."""
        if action == "run":
            # Validate synchronously then return immediately with runner_id
            # The actual execution happens in background via asyncio.create_task
            result = self._validate_and_start_run(payload)
            runner_id = result.get("runner_id")
            
            # Spawn background execution; failures are recorded on the runner, not lost in an unawaited task.
            if runner_id:
                asyncio.create_task(
                    self._run_background(runner_id, result["task_id"], payload.get("model"))
                )
            
            return result
        
        if action == "status":
            return self._status(payload)
        if action == "cancel":
            return self._cancel(payload)
        raise ValueError(f"Unsupported autonomous_runner action: {action}")

    def _validate_and_start_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Validate task and start execution in background.
        Returns immediately with runner_id for polling.
        """
        if payload.get("approved") is not True:
            raise AutonomousRunnerApprovalRequired(
                "Otonom görev çalıştırması için açık onay gerekir."
            )

        task_id = payload.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id must be a non-empty string.")

        requested_model = payload.get("model")
        if requested_model is not None and (
            not isinstance(requested_model, str)
            or not requested_model.strip()
            or len(requested_model) > 200
        ):
            raise ValueError("model must name an installed local Ollama model or be null.")

        try:
            task_data = self.tasks_plugin._get({"task_id": task_id})
            task = task_data["task"]
        except Exception as exc:
            raise AutonomousRunnerProviderError(f"Görev bulunamadı: {task_id}") from exc

        if not task["approved"]:
            raise AutonomousRunnerApprovalRequired("Görev planı onaylanmalıdır.")

        if task["status"] in {"completed", "blocked"}:
            raise ValueError(
                f"Görev zaten {task['status']} durumundadır; tekrar çalıştırılamaz."
            )

        runner_id = uuid.uuid4().hex
        self._active_runners[runner_id] = {
            "task_id": task_id,
            "status": "queued",
            "progress": 0,
            "current_step": 0,
            "results": [],
            "error": None,
            "runner_id": runner_id,
            "created_at": str(Path(self._state_dir).stat().st_mtime),
        }
        
        # Persist runner state to disk
        self._persist_runner(runner_id)

        # Spawn background execution (would be async task in production)
        # For now, return queued status
        return {
            "runner_id": runner_id,
            "task_id": task_id,
            "status": "queued",
            "progress": 0,
            "message": "Otonom çalıştırma kuyruğa alındı. Status sorgusuyla ilerlemeyi izle.",
        }

    async def _run_background(self, runner_id: str, task_id: str, requested_model: str | None) -> None:
        """Run a queued runner and record any failure on it, since nobody awaits this task."""
        runner = self._active_runners[runner_id]
        try:
            task = self.tasks_plugin._get({"task_id": task_id})["task"]
            await self._execute_task(runner_id, task, requested_model)
        except Exception as exc:
            if runner["status"] not in TERMINAL_STATUSES:
                runner["status"] = "failed"
            runner["error"] = runner.get("error") or str(exc)
            self._persist_runner(runner_id)

    async def _execute_task(
        self, runner_id: str, task: dict[str, Any], requested_model: str | None
    ) -> dict[str, Any]:
        """
        Execute each step of the task plan sequentially.
        - Use MultiAgent for synthesis of findings
        - Record evidence (workspace writes, test runs)
        - Update task status in DB
        """
        task_id = task["task_id"]
        steps = task["steps"]
        runner = self._active_runners[runner_id]
        if runner["status"] == "queued":
            runner["status"] = "running"
        runner["total_steps"] = len(steps)

        for step_index, step in enumerate(steps):
            if runner["status"] == "cancelled":
                self._persist_runner(runner_id)
                return {"runner_id": runner_id, "task_id": task_id, "status": "cancelled"}

            runner["current_step"] = step_index
            runner["progress"] = int((step_index / len(steps)) * 100)

            try:
                self.tasks_plugin._update_step(
                    {
                        "task_id": task_id,
                        "step_index": step_index,
                        "status": "in_progress",
                        "evidence": f"Başlatıldı: {step['title']}",
                        "approved": True,
                    }
                )
            except Exception as exc:
                runner["error"] = f"Adım {step_index} güncellenemedi: {exc}"
                runner["status"] = "failed"
                self._persist_runner(runner_id)
                raise AutonomousRunnerProviderError(runner["error"]) from exc

            step_result = await self._execute_step(task, step_index, requested_model)

            if runner["status"] == "cancelled":
                self._persist_runner(runner_id)
                return {"runner_id": runner_id, "task_id": task_id, "status": "cancelled"}

            try:
                self.tasks_plugin._update_step(
                    {
                        "task_id": task_id,
                        "step_index": step_index,
                        "status": "completed",
                        "evidence": step_result.get("summary", "Tamamlandı."),
                        "approved": True,
                    }
                )
            except Exception as exc:
                runner["error"] = f"Adım {step_index} sonlandırılamadı: {exc}"
                runner["status"] = "failed"
                self._persist_runner(runner_id)
                raise AutonomousRunnerProviderError(runner["error"]) from exc

            runner["results"].append(step_result)
            self._persist_runner(runner_id)  # Save after each step

        try:
            verification = self.tasks_plugin._verify({"task_id": task_id})
        except Exception as exc:
            runner["error"] = f"Görev doğrulaması başarısız: {exc}"
            runner["status"] = "failed"
            self._persist_runner(runner_id)
            raise AutonomousRunnerProviderError(runner["error"]) from exc

        runner["progress"] = 100
        runner["status"] = "completed"
        self._persist_runner(runner_id)
        return {
            "runner_id": runner_id,
            "task_id": task_id,
            "status": "completed",
            "steps_executed": len(steps),
            "verified": verification["verified"],
            "results": runner["results"],
        }

    async def _execute_step(
        self, task: dict[str, Any], step_index: int, requested_model: str | None
    ) -> dict[str, Any]:
        """
        Execute a single step:
        - Analyze task and prior step results
        - Call MultiAgent to synthesize findings
        - Record evidence and workspace changes
        """
        step = task["steps"][step_index]
        prior_context = "\n".join(
            f"[Adım {i}] {r.get('title', 'Adım')}: {r.get('summary', 'Yapıldı')}"
            for i, r in enumerate(task["steps"][:step_index])
        )

        synthesis_request = (
            f"Görev: {task['request']}\n\n"
            f"Mevcut adım ({step_index + 1}/{len(task['steps'])}): {step['title']}\n\n"
        )
        if prior_context:
            synthesis_request += f"Önceki sonuçlar:\n{prior_context}\n\n"
        synthesis_request += (
            "Bu adım için yapılması gerekeni özetle, kanıt veya yapılan değişiklikleri bildir."
        )

        try:
            result = await self.gateway.invoke(
                "multi_agent",
                "run",
                {
                    "request": synthesis_request[:6000],
                    "model": requested_model,
                    "approved": True,
                },
            )
        except (PluginNotFoundError, PluginActionNotFoundError) as exc:
            raise AutonomousRunnerProviderError(
                f"MultiAgent eklentisi kullanılamıyor: {exc}"
            ) from exc
        except MultiAgentApprovalRequired as exc:
            raise AutonomousRunnerProviderError(f"MultiAgent onayı: {exc}") from exc
        except MultiAgentProviderError as exc:
            raise AutonomousRunnerProviderError(f"MultiAgent hatası: {exc}") from exc

        if isinstance(result, dict):
            answer = result.get("answer", "")
            models_by_role = result.get("models_by_role", {})
            return {
                "title": step["title"],
                "summary": answer[:12000] if isinstance(answer, str) else "Sentez başarısız",
                "model": result.get("model"),
                "models_by_role": models_by_role,
                "stage_count": len(result.get("stages", [])),
            }
        else:
            raise AutonomousRunnerProviderError(
                "MultiAgent sonucu beklenen format'ta değil."
            )

    def _status(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Get status of an active or completed runner.
        """
        runner_id = payload.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._active_runners:
            raise ValueError("runner_id must reference an active runner.")

        runner = self._active_runners[runner_id]
        return {
            "runner_id": runner_id,
            "task_id": runner["task_id"],
            "status": runner["status"],
            "progress": runner["progress"],
            "current_step": runner["current_step"],
            "total_steps": runner.get("total_steps", 0),
            "results_count": len(runner["results"]),
            "error": runner["error"],
        }

    def _cancel(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Cancel an active runner.
        """
        runner_id = payload.get("runner_id")
        if not isinstance(runner_id, str) or runner_id not in self._active_runners:
            raise ValueError("runner_id must reference an active runner.")

        runner = self._active_runners[runner_id]
        if runner["status"] in {"completed", "cancelled", "failed"}:
            raise ValueError(f"Runner already in terminal state: {runner['status']}")

        runner["status"] = "cancelled"
        self._persist_runner(runner_id)
        
        return {
            "runner_id": runner_id,
            "task_id": runner["task_id"],
            "status": "cancelled",
        }
