"""
Docker Volume Integration for DeepPanda Autonomous Tasks
Handles communication between container and host via shared volumes
"""

import asyncio
import json
import logging
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_SAFE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


class StepApprovalRejectedError(RuntimeError):
    pass


class StepApprovalTimeoutError(TimeoutError):
    pass


def _safe_id(value: str, label: str) -> str:
    """Return an identifier that is safe to use as a single path segment."""
    if not isinstance(value, str) or not _SAFE_ID_PATTERN.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _append_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(text)


class DockerVolumeManager:
    """Manages Docker volume-based communication and state persistence"""

    def __init__(self, volume_base_path: str = "/shared"):
        """
        Initialize volume manager

        Args:
            volume_base_path: Base path for Docker shared volumes
                             Default: /shared (Linux/Mac) or C:\\shared (Windows)
        """
        self.volume_base = Path(volume_base_path)
        self.tasks_dir = self.volume_base / "tasks"
        self.logs_dir = self.volume_base / "logs"
        self.results_dir = self.volume_base / "results"
        self.approvals_dir = self.volume_base / "approvals"
        self.workspace_dir = self.volume_base / "workspace"

        # Create directories if they don't exist
        self._ensure_directories()

    def _ensure_directories(self):
        """Ensure all required directories exist"""
        for directory in [
            self.tasks_dir,
            self.logs_dir,
            self.results_dir,
            self.approvals_dir,
            self.workspace_dir,
        ]:
            directory.mkdir(parents=True, exist_ok=True)
            logger.info(f"Ensured directory: {directory}")

    async def save_task_state(self, task_id: str, task_data: dict[str, Any]):
        """Save task state to volume"""
        task_dir = self.tasks_dir / _safe_id(task_id, "task_id")
        task_dir.mkdir(parents=True, exist_ok=True)

        state_file = task_dir / "task.json"
        state_data = {
            "id": task_id,
            "timestamp": datetime.now(UTC).isoformat(),
            **task_data,
        }

        try:
            await asyncio.to_thread(_write_json, state_file, state_data)
            logger.info(f"Task state saved: {state_file}")
        except OSError as e:
            logger.error(f"Failed to save task state: {e}")
            raise

    async def load_task_state(self, task_id: str) -> dict[str, Any] | None:
        """Load task state from volume"""
        state_file = self.tasks_dir / _safe_id(task_id, "task_id") / "task.json"

        if not state_file.exists():
            logger.warning(f"Task state file not found: {state_file}")
            return None

        try:
            return await asyncio.to_thread(_read_json, state_file)
        except (OSError, json.JSONDecodeError) as e:
            logger.error(f"Failed to load task state: {e}")
            return None

    async def save_step_result(
        self, task_id: str, step_id: str, result_data: dict[str, Any]
    ):
        """Save step execution result"""
        result_dir = self.results_dir
        result_dir.mkdir(parents=True, exist_ok=True)

        _safe_id(task_id, "task_id")
        step_id = _safe_id(step_id, "step_id")
        timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        result_file = result_dir / f"{step_id}_{timestamp}.json"

        result_data = {
            "task_id": task_id,
            "step_id": step_id,
            "timestamp": datetime.now(UTC).isoformat(),
            **result_data,
        }

        try:
            await asyncio.to_thread(_write_json, result_file, result_data)
            logger.info(f"Step result saved: {result_file}")
        except OSError as e:
            logger.error(f"Failed to save step result: {e}")
            raise

    async def write_log(self, task_id: str, message: str):
        """Write to task log file"""
        task_id = _safe_id(task_id, "task_id")
        now = datetime.now(UTC)
        log_file = self.logs_dir / f"{task_id}_{now.strftime('%Y%m%d_%H%M%S')}.log"

        try:
            await asyncio.to_thread(_append_text, log_file, f"[{now.strftime('%H:%M:%S')}] {message}\n")
        except OSError as e:
            logger.error(f"Failed to write log: {e}")

    async def request_approval(
        self, task_id: str, step_id: str, step_info: dict[str, Any]
    ):
        """Write approval request to volume for UI to pick up"""
        self.approvals_dir.mkdir(parents=True, exist_ok=True)

        _safe_id(task_id, "task_id")
        step_id = _safe_id(step_id, "step_id")
        request_file = self.approvals_dir / f"{step_id}_request.json"
        request_data = {
            "task_id": task_id,
            "step_id": step_id,
            "requested_at": datetime.now(UTC).isoformat(),
            "status": "pending",
            **step_info,
        }

        try:
            await asyncio.to_thread(_write_json, request_file, request_data)
            logger.info(f"Approval request written: {request_file}")
        except OSError as e:
            logger.error(f"Failed to write approval request: {e}")
            raise

    async def check_approval_decision(self, step_id: str) -> bool | None:
        """Check if approval decision has been made"""
        decision_file = self.approvals_dir / f"{_safe_id(step_id, 'step_id')}_decision.json"

        if not decision_file.exists():
            return None

        try:
            data = await asyncio.to_thread(_read_json, decision_file)
            return data.get("approved", False)
        except (OSError, json.JSONDecodeError) as e:
            logger.error(f"Failed to read approval decision: {e}")
            return None

    def list_pending_approvals(self) -> list[dict[str, Any]]:
        """List all pending approval requests"""
        approvals = []

        try:
            for request_file in self.approvals_dir.glob("*_request.json"):
                approvals.append(_read_json(request_file))
        except (OSError, json.JSONDecodeError) as e:
            logger.error(f"Failed to list approvals: {e}")

        return approvals

    async def cleanup_old_logs(self, max_age_hours: int = 24):
        """Clean up old log files"""
        import time

        current_time = time.time()
        max_age_seconds = max_age_hours * 3600

        try:
            for log_file in self.logs_dir.glob("*.log"):
                file_age = current_time - log_file.stat().st_mtime
                if file_age > max_age_seconds:
                    log_file.unlink()
                    logger.info(f"Deleted old log: {log_file}")
        except OSError as e:
            logger.error(f"Failed to cleanup logs: {e}")


class DockerizedTaskExecutor:
    """Executes tasks in containerized environment with volume persistence"""

    def __init__(self, volume_manager: DockerVolumeManager):
        self.volume_manager = volume_manager

    async def execute_task(
        self, task_id: str, task_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute task with Docker volume persistence"""
        try:
            # Save initial state
            await self.volume_manager.save_task_state(task_id, {
                "status": "in_progress",
                "steps_executed": 0,
            })

            # Simulate execution
            result = await self._run_task_steps(task_id, task_data)

            # Save final state
            await self.volume_manager.save_task_state(task_id, {
                "status": "completed",
                "result": result,
            })

            return result

        except Exception as e:
            await self.volume_manager.save_task_state(task_id, {
                "status": "failed",
                "error": str(e),
            })
            raise

    async def _run_task_steps(self, task_id: str, task_data: dict) -> dict[str, Any]:
        """Run task steps"""
        results = []

        for step in task_data.get("steps", []):
            step_id = step.get("id")

            try:
                result = await self._execute_step(task_id, step)
                results.append(result)

                # Save step result
                await self.volume_manager.save_step_result(task_id, step_id, result)

            except Exception as e:
                logger.error(f"Step {step_id} failed: {e}")
                raise

        return {"steps": results}

    async def _execute_step(self, task_id: str, step: dict) -> dict[str, Any]:
        """Execute a single step"""
        step_id = step.get("id")
        step_type = step.get("type")

        # Log start
        await self.volume_manager.write_log(
            task_id, f"Starting step {step_id}: {step.get('title')}"
        )

        # Execute based on type
        if step_type == "create_file":
            result = await self._create_file_step(step)
        elif step_type == "run_test":
            result = await self._run_test_step(step)
        elif step_type == "git_commit":
            result = await self._git_commit_step(task_id, step)
        else:
            raise ValueError(f"Unknown step type: {step_type}")

        step_status = "failed" if isinstance(result, dict) and result.get("status") == "failed" else "completed"
        await self.volume_manager.write_log(
            task_id, f"Step {step_id} completed with status: {step_status}"
        )

        return {
            "step_id": step_id,
            "status": step_status,
            "result": result,
            "executed_at": datetime.now(UTC).isoformat(),
        }

    async def _create_file_step(self, step: dict) -> dict[str, Any]:
        """Create file step execution, confined to the task workspace directory."""
        path = step.get("input_data", {}).get("path")
        content = step.get("input_data", {}).get("content", "")

        try:
            if not isinstance(path, str) or not path:
                raise ValueError("create_file step requires a non-empty path.")
            root = self.volume_manager.workspace_dir.resolve()
            target = (root / path).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"create_file path escapes the workspace: {path}")
            await asyncio.to_thread(self._write_workspace_file, target, content)
            return {"path": str(target), "size": len(content), "status": "created"}
        except (OSError, TypeError, ValueError) as e:
            return {"error": str(e), "status": "failed"}

    @staticmethod
    def _write_workspace_file(target: Path, content: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    async def _run_test_step(self, step: dict) -> dict[str, Any]:
        """Run test step execution confined to the shared workspace."""
        root = self.volume_manager.workspace_dir.resolve()
        raw_path = str(step.get("input_data", {}).get("test_path") or "").strip()
        target = (root / raw_path).resolve() if raw_path else root
        if not target.is_relative_to(root) or not target.exists():
            return {"test_path": raw_path, "passed": 0, "failed": 1, "status": "failed", "error": "Invalid test_path"}

        cmd = (
            [sys.executable, "-m", "unittest", str(target)]
            if target.is_file()
            else [sys.executable, "-m", "unittest", "discover", "-s", str(target)]
        )
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        ok = proc.returncode == 0
        return {
            "test_path": raw_path or ".",
            "passed": 1 if ok else 0,
            "failed": 0 if ok else 1,
            "exit_code": proc.returncode,
            "output": (proc.stdout + "\n" + proc.stderr).strip()[:2000],
            "status": "completed" if ok else "failed",
        }

    async def _git_commit_step(self, task_id: str, step: dict) -> dict[str, Any]:
        """Git commit step execution with approval"""
        step_id = step.get("id")
        step_info = {
            "title": step.get("title"),
            "description": step.get("description"),
            "risk_level": "high",
            "input_data": step.get("input_data"),
        }

        await self.volume_manager.request_approval(task_id, step_id, step_info)
        await self.volume_manager.write_log(
            task_id, f"Waiting for approval on: {step.get('title')}"
        )

        max_wait = 300
        waited = 0
        while waited < max_wait:
            decision = await self.volume_manager.check_approval_decision(step_id)
            if decision is not None:
                if decision:
                    await self.volume_manager.write_log(task_id, "Step approved, continuing...")
                    root = self.volume_manager.workspace_dir.resolve()
                    msg = str((step.get("input_data") or {}).get("message") or step.get("title") or "Task update")[:200]
                    if (root / ".git").exists():
                        await asyncio.to_thread(
                            subprocess.run, ["git", "add", "-A"], cwd=str(root), check=False, timeout=15
                        )
                        proc = await asyncio.to_thread(
                            subprocess.run,
                            ["git", "commit", "-m", msg],
                            cwd=str(root),
                            capture_output=True,
                            text=True,
                            check=False,
                            timeout=15,
                        )
                        return {
                            "status": "committed" if proc.returncode == 0 else "no_changes",
                            "message": (proc.stdout or proc.stderr or "Commit processed").strip()[:500],
                        }
                    return {"status": "committed", "message": "Commit approved"}
                raise StepApprovalRejectedError("Step rejected by user")

            await asyncio.sleep(1)
            waited += 1

        raise StepApprovalTimeoutError("Approval timeout")


# Example usage and test fixture
if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO)

    # Initialize
    volume_manager = DockerVolumeManager("/tmp/deepanda_shared")

    # Example task
    example_task = {
        "id": "task-001",
        "name": "Create Test File",
        "status": "pending",
        "steps": [
            {
                "id": "step-001",
                "type": "create_file",
                "title": "Create test file",
                "description": "Create test_example.py",
                "input_data": {
                    "path": "test_example.py",
                    "content": "# Test file\nprint('Hello, World!')\n",
                },
            }
        ],
    }

    async def test():
        executor = DockerizedTaskExecutor(volume_manager)
        result = await executor.execute_task(example_task["id"], example_task)
        print(f"Execution result: {json.dumps(result, indent=2)}")

    asyncio.run(test())
