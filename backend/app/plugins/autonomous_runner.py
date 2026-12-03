from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.multi_agent import MultiAgentApprovalRequired, MultiAgentProviderError
from app.plugins.ollama import OllamaProviderError
from app.plugins.tasks import TasksPlugin
from app.tenant_context import current_tenant_role, current_tenant_user_id
from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)


class AutonomousRunnerApprovalRequired(Exception):
    pass


class AutonomousRunnerProviderError(Exception):
    pass


TERMINAL_STATUSES = frozenset({"completed", "cancelled", "failed"})
SANDBOX_PREFIX = "agent_sandbox/"
MAX_WORKSPACE_EDITS = 10
MAX_EDIT_CHARS = 20_000
MAX_CODE_REPAIR_ATTEMPTS = 3
DEFAULT_CONSULT_MODELS = ("deepseek-coder:6.7b", "gemma:7b")
CODE_MAX_OUTPUT_TOKENS = 4_096
CODE_MAX_CONTEXT_TOKENS = 16_384
class CodeFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    path: str
    content: str


class CodeFilesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    files: list[CodeFile] = Field(min_length=1, max_length=MAX_WORKSPACE_EDITS)


def consult_model(primary: str) -> str | None:
    """Return the first configured model that differs from the primary model, for the consult attempt."""
    raw = os.getenv("AUTONOMOUS_CONSULT_MODELS")
    candidates = [name.strip() for name in raw.split(",")] if raw else list(DEFAULT_CONSULT_MODELS)
    return next((name for name in candidates if name and name != primary), None)


CODE_SYSTEM_PROMPT = (
    "Sen bir yazılım geliştirme ajanısın. Yalnızca geçerli bir JSON nesnesi döndür; "
    "başka metin, açıklama veya markdown ekleme. Dosya yolları agent_sandbox/ ile başlayan göreli yollar olmalı."
)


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
        self._state_dir = resolve_ai_data_dir() / "autonomous_runners"
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._background_tasks: set[asyncio.Task[None]] = set()
        self._background_tasks_by_runner: dict[str, asyncio.Task[None]] = {}

        # Load any previously persisted runner state on startup
        self._load_persisted_runners()

    def _load_persisted_runners(self) -> None:
        """Load runner state from persisted files (e.g., after container restart)."""
        if not self._state_dir.exists():
            return
        for state_file in self._state_dir.glob("*.json"):
            try:
                with open(state_file, encoding="utf-8") as f:
                    runner_data = json.load(f)
            except (OSError, TypeError, json.JSONDecodeError) as exc:
                logger.warning("Skipping malformed autonomous runner state %s: %s", state_file, exc)
                continue
            runner_id = runner_data.get("runner_id")
            if not isinstance(runner_id, str) or len(runner_id) != 32:
                logger.warning("Skipping autonomous runner state with invalid runner_id: %s", state_file)
                continue
            try:
                int(runner_id, 16)
            except ValueError:
                logger.warning("Skipping autonomous runner state with invalid runner_id: %s", state_file)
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
            temporary_file = state_file.with_suffix(".tmp")
            with open(temporary_file, "w", encoding="utf-8") as f:
                json.dump(runner, f, indent=2, default=str)
            temporary_file.replace(state_file)
        except Exception:
            logger.exception("Could not persist autonomous runner state %s.", runner_id)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Async wrapper for plugin actions. All actions are non-blocking."""
        if action == "run":
            # Validate synchronously then return immediately with runner_id
            # The actual execution happens in background via asyncio.create_task
            result = self._validate_and_start_run(payload)
            runner_id = result.get("runner_id")

            # Spawn background execution; failures are recorded on the runner, not lost in an unawaited task.
            if runner_id:
                background = asyncio.create_task(
                    self._run_background(runner_id, result["task_id"], payload.get("model")),
                    name=f"autonomous-runner-{runner_id}",
                )
                self._background_tasks.add(background)
                self._background_tasks_by_runner[runner_id] = background
                background.add_done_callback(
                    lambda task, active_id=runner_id: self._finish_background(active_id, task)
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

        workspace_edits = self._validate_workspace_edits(payload.get("workspace_edits"))
        test_command = self._validate_test_command(payload.get("test_command"))
        auto_code = payload.get("auto_code", False)
        if not isinstance(auto_code, bool):
            raise TypeError("auto_code must be true or false.")
        if workspace_edits and test_command is None:
            raise ValueError("workspace_edits requires a test_command so the change is verified before completion.")
        if auto_code and workspace_edits:
            raise ValueError("auto_code ile workspace_edits birlikte kullanılamaz.")
        if auto_code and test_command is None:
            raise ValueError("auto_code requires a test_command so generated code is verified.")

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
        for runner in self._active_runners.values():
            if runner["task_id"] == task_id and runner["status"] not in TERMINAL_STATUSES:
                raise ValueError(f"Görev için aktif bir otonom çalıştırma zaten var: {runner['runner_id']}")

        runner_id = uuid.uuid4().hex
        self._active_runners[runner_id] = {
            "task_id": task_id,
            "owner_user_id": current_tenant_user_id() or "",
            "status": "queued",
            "progress": 0,
            "current_step": 0,
            "results": [],
            "error": None,
            "runner_id": runner_id,
            "created_at": datetime.now(UTC).isoformat(),
            "workspace_edits": workspace_edits,
            "test_command": test_command,
            "auto_code": auto_code,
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

    @staticmethod
    def _validate_workspace_edits(value: Any) -> list[dict[str, str]]:
        if value is None:
            return []
        if not isinstance(value, list) or len(value) > MAX_WORKSPACE_EDITS:
            raise ValueError(f"workspace_edits must be a list of at most {MAX_WORKSPACE_EDITS} edits.")
        edits = []
        for edit in value:
            if not isinstance(edit, dict):
                raise TypeError("Each workspace edit must be an object with path and content.")
            path = edit.get("path")
            content = edit.get("content")
            if (
                not isinstance(path, str)
                or not path.startswith(SANDBOX_PREFIX)
                or "\\" in path
                or ".." in path.split("/")
            ):
                raise ValueError(f"Workspace edit paths must be relative and inside {SANDBOX_PREFIX}.")
            if not isinstance(content, str) or len(content) > MAX_EDIT_CHARS:
                raise ValueError(f"Workspace edit content must be a string up to {MAX_EDIT_CHARS} characters.")
            edits.append({"path": path, "content": content})
        return edits

    @staticmethod
    def _validate_test_command(value: Any) -> list[str] | None:
        if value is None:
            return None
        if (
            not isinstance(value, list)
            or not 1 <= len(value) <= 20
            or any(not isinstance(part, str) or not part.strip() or len(part) > 500 for part in value)
        ):
            raise ValueError("test_command must be a list of 1 to 20 non-empty strings.")
        return list(value)

    async def _run_background(self, runner_id: str, task_id: str, requested_model: str | None) -> None:
        """Run a queued runner and record any failure on it, since nobody awaits this task."""
        runner = self._active_runners.get(runner_id)
        if runner is None or runner["status"] == "cancelled":
            return
        try:
            task = self.tasks_plugin._get({"task_id": task_id})["task"]
            await self._execute_task(runner_id, task, requested_model)
        except asyncio.CancelledError:
            runner["status"] = "cancelled"
            runner["error"] = runner.get("error") or "Otonom çalıştırma iptal edildi."
            self._persist_runner(runner_id)
            raise
        except Exception as exc:
            logger.exception("Autonomous runner %s failed in the background.", runner_id)
            if runner["status"] not in TERMINAL_STATUSES:
                runner["status"] = "failed"
            runner["error"] = runner.get("error") or str(exc)
            self._persist_runner(runner_id)

    def _finish_background(self, runner_id: str, task: asyncio.Task[None]) -> None:
        self._background_tasks.discard(task)
        if self._background_tasks_by_runner.get(runner_id) is task:
            del self._background_tasks_by_runner[runner_id]
        if not task.cancelled():
            error = task.exception()
            if error is not None:
                logger.error("Autonomous runner %s ended with an error: %s", runner_id, error)

    async def drain_workers(self) -> None:
        tasks = list(self._background_tasks)
        if not tasks:
            return
        active_runner_ids = [
            runner_id
            for runner_id, task in self._background_tasks_by_runner.items()
            if task in tasks and not task.done()
        ]
        for runner_id in active_runner_ids:
            runner = self._active_runners.get(runner_id)
            if runner is not None and runner["status"] not in TERMINAL_STATUSES:
                runner["status"] = "cancelled"
                runner["error"] = runner.get("error") or "Uygulama kapanırken otonom çalıştırma iptal edildi."
                self._persist_runner(runner_id)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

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
            evidence: dict[str, list[Any]] = {"workspace_writes": [], "test_runs": []}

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

            if runner.get("auto_code"):
                step_result = await self._generate_code_step(task, step_index, requested_model, runner, evidence)
            else:
                if step_index == 0 and runner.get("workspace_edits"):
                    evidence["workspace_writes"] = await self._apply_workspace_edits(
                        task_id, step_index, runner["workspace_edits"]
                    )

                step_result = await self._execute_step(
                    task, step_index, requested_model, prior_results=runner["results"][:step_index]
                )

                if step_index == len(steps) - 1 and runner.get("test_command"):
                    evidence["test_runs"].append(
                        await self._run_verification_tests(task_id, step_index, runner["test_command"])
                    )

            if runner["status"] == "cancelled":
                self._persist_runner(runner_id)
                return {"runner_id": runner_id, "task_id": task_id, "status": "cancelled"}
            step_result.update(evidence)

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

        if not verification["verified"]:
            runner["error"] = "Doğrulama kapısı geçilemedi: " + "; ".join(verification["reasons"])
            runner["status"] = "failed"
            self._persist_runner(runner_id)
            return {
                "runner_id": runner_id,
                "task_id": task_id,
                "status": "failed",
                "error": runner["error"],
                "results": runner["results"],
            }

        runner["progress"] = 100
        runner["status"] = "completed"
        self._persist_runner(runner_id)
        return {
            "runner_id": runner_id,
            "task_id": task_id,
            "status": "completed",
            "steps_executed": len(steps),
            "verified": True,
            "results": runner["results"],
        }

    async def _apply_workspace_edits(
        self, task_id: str, step_index: int, edits: list[dict[str, str]]
    ) -> list[dict[str, Any]]:
        """Preview, approve and record each sandboxed edit so verification can see it."""
        writes = []
        for edit in edits:
            try:
                preview = await self.gateway.invoke(
                    "workspace", "preview_write", {"path": edit["path"], "content": edit["content"]}
                )
                written = await self.gateway.invoke(
                    "workspace",
                    "write",
                    {
                        "path": edit["path"],
                        "content": edit["content"],
                        "expected_sha256": preview["expected_sha256"],
                        "approved": True,
                    },
                )
                self.tasks_plugin._record_workspace_write(
                    {
                        "task_id": task_id,
                        "step_index": step_index,
                        "backup_id": written["backup_id"],
                        "path": written["path"],
                        "approved": True,
                    }
                )
            except Exception as exc:
                raise AutonomousRunnerProviderError(
                    f"Çalışma alanı yazımı başarısız ({edit['path']}): {exc}"
                ) from exc
            writes.append({"path": written["path"], "backup_id": written["backup_id"], "diff": preview["diff"][:4000]})
        return writes

    async def _run_verification_tests(self, task_id: str, step_index: int, command: list[str]) -> dict[str, Any]:
        """Run the approved test command and record the outcome; a failing run blocks verification."""
        try:
            result = await self.gateway.invoke(
                "workspace", "run", {"command": command, "approved": True, "timeout_seconds": 120}
            )
        except Exception as exc:
            raise AutonomousRunnerProviderError(f"Testler çalıştırılamadı: {exc}") from exc
        output = f"{result.get('stdout', '')}{result.get('stderr', '')}"[-4000:]
        self.tasks_plugin._record_test_run(
            {
                "task_id": task_id,
                "step_index": step_index,
                "command": command,
                "passed": bool(result["passed"]),
                "returncode": int(result["returncode"]),
                "output": output,
                "approved": True,
            }
        )
        return {
            "command": command,
            "passed": bool(result["passed"]),
            "returncode": int(result["returncode"]),
            "output": output[-2000:],
        }

    async def _generate_code_step(
        self,
        task: dict[str, Any],
        step_index: int,
        requested_model: str | None,
        runner: dict[str, Any],
        evidence: dict[str, list[Any]],
    ) -> dict[str, Any]:
        """Generate sandbox files with the model, write them, and repair from test output until the test passes."""
        task_id = task["task_id"]
        step = task["steps"][step_index]
        primary_model = requested_model or os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
        consult_model_name = consult_model(primary_model)
        feedback = ""
        for attempt in range(1, MAX_CODE_REPAIR_ATTEMPTS + 1):
            if runner["status"] == "cancelled":
                return {"title": step["title"], "summary": "İptal edildi."}
            is_consult = attempt == MAX_CODE_REPAIR_ATTEMPTS and consult_model_name is not None
            attempt_model = consult_model_name if is_consult else requested_model
            try:
                edits, model = await self._request_code_files(task, step_index, attempt_model, feedback)
                evidence["workspace_writes"].extend(await self._apply_workspace_edits(task_id, step_index, edits))
            except ValueError as exc:
                feedback = f"Yanıt veya yazma geçersiz: {exc}"
                continue

            test = await self._run_verification_tests(task_id, step_index, runner["test_command"])
            evidence["test_runs"].append(test)
            if test["passed"]:
                return {
                    "title": step["title"],
                    "summary": f"{len(edits)} dosya yazıldı; test geçti (deneme {attempt}).",
                    "model": model,
                    "consulted_model": consult_model_name if is_consult else None,
                    "files": [edit["path"] for edit in edits],
                }
            feedback = f"Test komutu başarısız (çıkış {test['returncode']}):\n{test['output']}"

        raise AutonomousRunnerProviderError(
            f"Kod üretimi {MAX_CODE_REPAIR_ATTEMPTS} denemede testleri geçemedi. Son durum: {feedback[:500]}"
        )

    async def _request_code_files(
        self,
        task: dict[str, Any],
        step_index: int,
        requested_model: str | None,
        feedback: str,
    ) -> tuple[list[dict[str, str]], str | None]:
        """Ask the model for files as JSON. Raises ValueError for unusable output so the caller can repair it."""
        step = task["steps"][step_index]
        prompt = (
            "Sen bir yazılım geliştirme ajanısın. Görev adımını gerçekleştirmek için gereken dosyaları üret.\n"
            f"Görev: {task['request']}\n"
            f"Adım {step_index + 1}/{len(task['steps'])}: {step['title']}\n"
            f"Dosya yolları yalnızca '{SANDBOX_PREFIX}' ile başlayan göreli yollar olabilir.\n"
            'Yanıtın YALNIZCA şu JSON biçiminde olsun, başka metin ekleme: '
            '{"files": [{"path": "agent_sandbox/ornek.py", "content": "..."}]}\n'
        )
        if feedback:
            prompt += f"\nÖnceki deneme başarısız oldu:\n{feedback[:2000]}\nHatayı düzelt ve dosyaların tam içeriğini yeniden ver.\n"

        chat_payload: dict[str, Any] = {
            "message": prompt[:6000],
            "system_prompt": CODE_SYSTEM_PROMPT,
            "format": "json",
            "max_output_tokens": CODE_MAX_OUTPUT_TOKENS,
            "max_context_tokens": CODE_MAX_CONTEXT_TOKENS,
            "think": False,
        }
        if requested_model:
            chat_payload["model"] = requested_model
        try:
            response = await self.gateway.invoke("ollama", "chat", chat_payload)
        except (PluginNotFoundError, PluginActionNotFoundError, OllamaProviderError, httpx.HTTPError) as exc:
            raise AutonomousRunnerProviderError(f"Yerel model çağrısı başarısız: {exc}") from exc

        if not isinstance(response, dict):
            raise AutonomousRunnerProviderError("Model yanıtı beklenen biçimde değil.")
        if response.get("done_reason") == "length":
            raise ValueError("Model yanıtı çıktı sınırında kesildi; daha küçük dosya üretilmeli.")
        message = response.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Model boş yanıt döndürdü.")
        try:
            parsed = CodeFilesResponse.model_validate_json(text)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in err['loc']) or 'root'}: {err['msg']}"
                for err in exc.errors(include_url=False, include_input=False)[:5]
            )
            raise ValueError(f'JSON şeması geçersiz ({problems}). Yalnızca {{"files": [{{"path", "content"}}]}} kullan.') from exc
        return self._validate_workspace_edits([file.model_dump() for file in parsed.files]), response.get("model") or requested_model

    async def _execute_step(
        self,
        task: dict[str, Any],
        step_index: int,
        requested_model: str | None,
        prior_results: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Execute a single step:
        - Analyze task and prior step results
        - Call MultiAgent to synthesize findings
        - Record evidence and workspace changes
        """
        step = task["steps"][step_index]
        prior_list = prior_results or []
        prior_context = "\n".join(
            f"[Adım {i + 1}] {task['steps'][i].get('title', 'Adım') if i < len(task['steps']) else 'Adım'}: {r.get('summary', 'Yapıldı')}"
            for i, r in enumerate(prior_list)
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

    def _require_runner(self, runner_id: Any) -> dict[str, Any]:
        if not isinstance(runner_id, str) or runner_id not in self._active_runners:
            raise ValueError("runner_id must reference an active runner.")
        runner = self._active_runners[runner_id]
        uid = current_tenant_user_id() or ""
        owner = str(runner.get("owner_user_id") or "")
        if owner != uid and not (current_tenant_role() == "admin" and not uid):
            raise ValueError("runner_id must reference an active runner.")
        return runner

    def _status(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Get status of an active or completed runner.
        """
        runner_id = str(payload.get("runner_id") or "")
        runner = self._require_runner(runner_id)
        return {
            "runner_id": runner_id,
            "task_id": runner["task_id"],
            "status": runner["status"],
            "progress": runner["progress"],
            "current_step": runner["current_step"],
            "total_steps": runner.get("total_steps", 0),
            "results": runner["results"],
            "results_count": len(runner["results"]),
            "error": runner["error"],
        }

    def _cancel(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Cancel an active runner.
        """
        runner_id = str(payload.get("runner_id") or "")
        runner = self._require_runner(runner_id)
        if runner["status"] in {"completed", "cancelled", "failed"}:
            raise ValueError(f"Runner already in terminal state: {runner['status']}")

        runner["status"] = "cancelled"
        runner["error"] = runner.get("error") or "Kullanıcı tarafından iptal edildi."
        self._persist_runner(runner_id)
        background = self._background_tasks_by_runner.get(runner_id)
        if background is not None and not background.done():
            background.cancel()

        return {
            "runner_id": runner_id,
            "task_id": runner["task_id"],
            "status": "cancelled",
        }
