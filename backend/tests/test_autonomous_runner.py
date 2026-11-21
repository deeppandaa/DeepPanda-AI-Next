from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.plugins.autonomous_runner import (
    AutonomousRunnerApprovalRequired,
    AutonomousRunnerPlugin,
    AutonomousRunnerProviderError,
)
from app.plugins.gateway import PluginGateway
from app.plugins.tasks import TasksPlugin


@pytest.fixture
def gateway():
    return MagicMock(spec=PluginGateway)


@pytest.fixture
def tasks_plugin(tmp_path):
    return TasksPlugin(database_path=tmp_path / "tasks.db")


@pytest.fixture
def runner_plugin(gateway, tasks_plugin):
    return AutonomousRunnerPlugin(gateway=gateway, tasks_plugin=tasks_plugin)


def test_run_requires_approval(runner_plugin):
    """Test that invoke('run', ...) returns error for unapproved request."""
    with pytest.raises(AutonomousRunnerApprovalRequired):
        runner_plugin._validate_and_start_run({"task_id": "test-123"})


def test_run_with_missing_task(runner_plugin):
    """Test that invoke('run', ...) errors on missing task."""
    with pytest.raises(AutonomousRunnerProviderError, match="Görev bulunamadı"):
        runner_plugin._validate_and_start_run({"task_id": "missing-123", "approved": True})


def test_run_with_unapproved_task(runner_plugin, tasks_plugin):
    """Test that invoke('run', ...) errors if task plan not approved."""
    plan = tasks_plugin._create(
        {
            "request": "Test görev",
            "steps": ["Adım 1", "Adım 2"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]

    with pytest.raises(AutonomousRunnerApprovalRequired):
        runner_plugin._validate_and_start_run({"task_id": task_id, "approved": True})


def test_status_returns_runner_state(runner_plugin, tasks_plugin):
    """Test that status() returns runner state."""
    plan = tasks_plugin._create(
        {
            "request": "Test görev",
            "steps": ["Adım 1"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]
    tasks_plugin._approve({"task_id": task_id, "approved": True})

    runner_plugin._active_runners["test-runner"] = {
        "task_id": task_id,
        "status": "running",
        "progress": 50,
        "current_step": 0,
        "results": [],
        "error": None,
    }

    status = runner_plugin._status({"runner_id": "test-runner"})
    assert status["status"] == "running"
    assert status["task_id"] == task_id
    assert status["progress"] == 50


def test_cancel_running_runner(runner_plugin, tasks_plugin):
    """Test that cancel() stops a running runner."""
    plan = tasks_plugin._create(
        {
            "request": "Test",
            "steps": ["Adım 1"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]
    tasks_plugin._approve({"task_id": task_id, "approved": True})

    runner_plugin._active_runners["test-runner"] = {
        "task_id": task_id,
        "status": "running",
        "progress": 50,
        "current_step": 0,
        "results": [],
        "error": None,
    }

    result = runner_plugin._cancel({"runner_id": "test-runner"})
    assert result["status"] == "cancelled"
    assert runner_plugin._active_runners["test-runner"]["status"] == "cancelled"


def test_cancel_terminal_runner_fails(runner_plugin):
    """Test that cancel() fails on terminal state."""
    runner_plugin._active_runners["test-runner"] = {
        "task_id": "task-123",
        "status": "completed",
        "progress": 100,
        "current_step": 0,
        "results": [],
        "error": None,
    }

    with pytest.raises(ValueError, match="terminal state"):
        runner_plugin._cancel({"runner_id": "test-runner"})


def test_invoke_run_returns_queued_status(runner_plugin, tasks_plugin):
    """Test that invoke('run', ...) returns runner_id immediately (queued)."""
    plan = tasks_plugin._create(
        {
            "request": "Test görev",
            "steps": ["Adım 1"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]
    tasks_plugin._approve({"task_id": task_id, "approved": True})

    async def invoke_and_drain():
        result = await runner_plugin.invoke(
            "run",
            {
                "task_id": task_id,
                "approved": True,
            },
        )
        await runner_plugin.drain_workers()
        return result

    result = asyncio.run(invoke_and_drain())

    assert result["status"] == "queued"
    assert "runner_id" in result
    assert result["task_id"] == task_id
    assert result["runner_id"] in runner_plugin._active_runners


def _approved_task(tasks_plugin, steps=("Adım 1",)):
    plan = tasks_plugin._create({"request": "Test", "steps": list(steps), "intent": "testing"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    return plan["task_id"]


def test_background_provider_failure_marks_runner_failed(runner_plugin, tasks_plugin, gateway):
    """A background step error must end the runner as failed instead of leaving it running."""
    task_id = _approved_task(tasks_plugin)
    gateway.invoke = AsyncMock(return_value="not-a-dict")
    runner_id = runner_plugin._validate_and_start_run({"task_id": task_id, "approved": True})["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, task_id, None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "failed"
    assert "beklenen format" in runner["error"]


def test_cancelled_runner_does_not_execute_steps(runner_plugin, tasks_plugin, gateway):
    """Cancelling before background execution starts must prevent any MultiAgent call."""
    task_id = _approved_task(tasks_plugin)
    gateway.invoke = AsyncMock()
    runner_id = runner_plugin._validate_and_start_run({"task_id": task_id, "approved": True})["runner_id"]
    runner_plugin._cancel({"runner_id": runner_id})

    asyncio.run(runner_plugin._run_background(runner_id, task_id, None))

    gateway.invoke.assert_not_awaited()
    assert runner_plugin._active_runners[runner_id]["status"] == "cancelled"


def test_invoke_status_returns_state(runner_plugin, tasks_plugin):
    """Test that invoke('status', ...) returns runner state."""
    plan = tasks_plugin._create(
        {
            "request": "Test",
            "steps": ["Adım 1"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]
    tasks_plugin._approve({"task_id": task_id, "approved": True})

    runner_plugin._active_runners["test-runner"] = {
        "task_id": task_id,
        "status": "running",
        "progress": 75,
        "current_step": 1,
        "results": [],
        "error": None,
    }

    result = asyncio.run(
        runner_plugin.invoke("status", {"runner_id": "test-runner"})
    )

    assert result["status"] == "running"
    assert result["progress"] == 75


def test_invoke_cancel_stops_runner(runner_plugin, tasks_plugin):
    """Test that invoke('cancel', ...) cancels a running runner."""
    plan = tasks_plugin._create(
        {
            "request": "Test",
            "steps": ["Adım 1"],
            "intent": "testing",
        }
    )
    task_id = plan["task_id"]
    tasks_plugin._approve({"task_id": task_id, "approved": True})

    runner_plugin._active_runners["test-runner"] = {
        "task_id": task_id,
        "status": "running",
        "progress": 50,
        "current_step": 0,
        "results": [],
        "error": None,
    }

    result = asyncio.run(
        runner_plugin.invoke("cancel", {"runner_id": "test-runner"})
    )

    assert result["status"] == "cancelled"


def test_drain_workers_cancels_active_runner(runner_plugin, tasks_plugin, gateway):
    task_id = _approved_task(tasks_plugin)
    gateway.invoke = AsyncMock()

    async def start_and_drain():
        result = await runner_plugin.invoke("run", {"task_id": task_id, "approved": True})
        await runner_plugin.drain_workers()
        return result["runner_id"]

    runner_id = asyncio.run(start_and_drain())
    assert runner_plugin._active_runners[runner_id]["status"] == "cancelled"


def _fake_workspace_gateway(gateway, test_passed: bool):
    """Route multi_agent and workspace calls to fakes; the test outcome is controlled by test_passed."""

    async def invoke(plugin_id, action, payload=None):
        if plugin_id == "multi_agent":
            return {"answer": "tamam", "stages": [], "model": "m", "models_by_role": {}}
        if plugin_id == "workspace" and action == "preview_write":
            return {"path": payload["path"], "diff": "+print(1)", "status": "new", "expected_sha256": None}
        if plugin_id == "workspace" and action == "write":
            return {"path": payload["path"], "backup_id": uuid.uuid4().hex, "written": True}
        if plugin_id == "workspace" and action == "run":
            return {
                "passed": test_passed,
                "returncode": 0 if test_passed else 1,
                "command": payload["command"],
                "stdout": "",
                "stderr": "",
            }
        raise AssertionError(f"unexpected call {plugin_id}.{action}")

    gateway.invoke = AsyncMock(side_effect=invoke)


_CODING_EDIT = {
    "workspace_edits": [{"path": "agent_sandbox/hello.py", "content": "print(1)\n"}],
    "test_command": ["python", "-m", "py_compile", "agent_sandbox/hello.py"],
}


def test_verified_workspace_edit_completes_runner(runner_plugin, tasks_plugin, gateway):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    _fake_workspace_gateway(gateway, test_passed=True)
    runner_id = runner_plugin._validate_and_start_run(
        {"task_id": plan["task_id"], "approved": True, **_CODING_EDIT}
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert runner["results"][0]["workspace_writes"][0]["path"] == "agent_sandbox/hello.py"
    assert runner["results"][0]["test_runs"][0]["passed"] is True


def test_failing_test_blocks_completion(runner_plugin, tasks_plugin, gateway):
    """A failed test run must leave the runner failed, never completed."""
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    _fake_workspace_gateway(gateway, test_passed=False)
    runner_id = runner_plugin._validate_and_start_run(
        {"task_id": plan["task_id"], "approved": True, **_CODING_EDIT}
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "failed"
    assert "Doğrulama kapısı" in runner["error"]


def test_workspace_edits_require_test_command(runner_plugin, tasks_plugin):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})

    with pytest.raises(ValueError, match="test_command"):
        runner_plugin._validate_and_start_run(
            {"task_id": plan["task_id"], "approved": True, "workspace_edits": _CODING_EDIT["workspace_edits"]}
        )


@pytest.mark.parametrize("path", ["hello.py", "agent_sandbox/../app/main.py", "agent_sandbox\\x.py", "/etc/x"])
def test_workspace_edits_must_stay_in_sandbox(runner_plugin, tasks_plugin, path):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})

    with pytest.raises(ValueError, match="agent_sandbox"):
        runner_plugin._validate_and_start_run(
            {
                "task_id": plan["task_id"],
                "approved": True,
                "workspace_edits": [{"path": path, "content": "x"}],
                "test_command": ["python", "--version"],
            }
        )


def _fake_codegen_gateway(gateway, answers: list[str], test_results: list[bool]):
    """Serve scripted model answers and test outcomes in order; record the model prompts and requested models."""
    prompts: list[str] = []
    models: list[str | None] = []
    answers_iter = iter(answers)
    tests_iter = iter(test_results)

    async def invoke(plugin_id, action, payload=None):
        if plugin_id == "ollama" and action == "chat":
            prompts.append(payload["message"])
            models.append(payload.get("model"))
            reply = next(answers_iter)
            if isinstance(reply, str):
                reply = {"message": {"content": reply}, "done_reason": "stop"}
            return {**reply, "model": "m"}
        if plugin_id == "workspace" and action == "preview_write":
            return {"path": payload["path"], "diff": "+x", "status": "new", "expected_sha256": None}
        if plugin_id == "workspace" and action == "write":
            return {"path": payload["path"], "backup_id": uuid.uuid4().hex, "written": True}
        if plugin_id == "workspace" and action == "run":
            passed = next(tests_iter)
            return {
                "passed": passed,
                "returncode": 0 if passed else 1,
                "command": payload["command"],
                "stdout": "" if passed else "SyntaxError: boom",
                "stderr": "",
            }
        raise AssertionError(f"unexpected call {plugin_id}.{action}")

    gateway.invoke = AsyncMock(side_effect=invoke)
    return prompts, models


_CODE_JSON = '{"files": [{"path": "agent_sandbox/hello.py", "content": "print(1)\\n"}]}'


def test_auto_code_writes_model_files_and_completes(runner_plugin, tasks_plugin, gateway):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    _fake_codegen_gateway(gateway, [_CODE_JSON], [True])
    runner_id = runner_plugin._validate_and_start_run(
        {
            "task_id": plan["task_id"],
            "approved": True,
            "auto_code": True,
            "test_command": _CODING_EDIT["test_command"],
        }
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert runner["results"][0]["files"] == ["agent_sandbox/hello.py"]
    assert runner["results"][0]["workspace_writes"][0]["path"] == "agent_sandbox/hello.py"


def test_auto_code_repairs_from_failing_test_output(runner_plugin, tasks_plugin, gateway):
    """A failed test must be fed back to the model, and a second attempt that passes completes the runner."""
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    prompts, _ = _fake_codegen_gateway(gateway, [_CODE_JSON, _CODE_JSON], [False, True])
    runner_id = runner_plugin._validate_and_start_run(
        {
            "task_id": plan["task_id"],
            "approved": True,
            "auto_code": True,
            "test_command": _CODING_EDIT["test_command"],
        }
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert len(prompts) == 2
    assert "SyntaxError: boom" in prompts[1]
    assert [t["passed"] for t in runner["results"][0]["test_runs"]] == [False, True]


def test_auto_code_rejects_schema_violation_and_repairs(runner_plugin, tasks_plugin, gateway):
    """Strict schema: an extra key is rejected, reported back to the model, and the next valid answer completes."""
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    extra_key = '{"files": [{"path": "agent_sandbox/hello.py", "content": "x", "mode": "w"}]}'
    prompts, _ = _fake_codegen_gateway(gateway, [extra_key, _CODE_JSON], [True])
    runner_id = runner_plugin._validate_and_start_run(
        {"task_id": plan["task_id"], "approved": True, "auto_code": True, "test_command": _CODING_EDIT["test_command"]}
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert len(prompts) == 2
    assert "JSON şeması geçersiz" in prompts[1]
    assert "mode" in prompts[1]


def test_third_attempt_consults_a_different_model(runner_plugin, tasks_plugin, gateway, monkeypatch):
    """After two failed attempts on the primary model, the third attempt is routed to a different model."""
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
    monkeypatch.delenv("AUTONOMOUS_CONSULT_MODELS", raising=False)
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    _, models = _fake_codegen_gateway(gateway, [_CODE_JSON] * 3, [False, False, True])
    runner_id = runner_plugin._validate_and_start_run(
        {"task_id": plan["task_id"], "approved": True, "auto_code": True, "test_command": _CODING_EDIT["test_command"]}
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert models == [None, None, "deepseek-coder:6.7b"]
    assert runner["results"][0]["consulted_model"] == "deepseek-coder:6.7b"


def test_consult_model_never_equals_primary(monkeypatch):
    from app.plugins.autonomous_runner import consult_model

    monkeypatch.setenv("AUTONOMOUS_CONSULT_MODELS", "qwen2.5-coder:7b, gemma:7b")
    assert consult_model("qwen2.5-coder:7b") == "gemma:7b"


def test_auto_code_fails_after_exhausting_attempts(runner_plugin, tasks_plugin, gateway):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    _fake_codegen_gateway(gateway, ["JSON yok", "still no json", "nope"], [])
    runner_id = runner_plugin._validate_and_start_run(
        {
            "task_id": plan["task_id"],
            "approved": True,
            "auto_code": True,
            "test_command": _CODING_EDIT["test_command"],
        }
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "failed"
    assert "3 denemede" in runner["error"]


def test_auto_code_requires_test_command(runner_plugin, tasks_plugin):
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})

    with pytest.raises(ValueError, match="test_command"):
        runner_plugin._validate_and_start_run({"task_id": plan["task_id"], "approved": True, "auto_code": True})


def test_auto_code_repairs_truncated_model_output(runner_plugin, tasks_plugin, gateway):
    """A response cut off at the token limit is invalid JSON; it must trigger a repair, not a silent pass."""
    plan = tasks_plugin._create({"request": "Hello", "steps": ["Yaz"], "intent": "coding"})
    tasks_plugin._approve({"task_id": plan["task_id"], "approved": True})
    truncated = {"message": {"content": _CODE_JSON[:20]}, "done_reason": "length"}
    _fake_codegen_gateway(gateway, [truncated, _CODE_JSON], [True])
    runner_id = runner_plugin._validate_and_start_run(
        {"task_id": plan["task_id"], "approved": True, "auto_code": True, "test_command": _CODING_EDIT["test_command"]}
    )["runner_id"]

    asyncio.run(runner_plugin._run_background(runner_id, plan["task_id"], None))

    runner = runner_plugin._active_runners[runner_id]
    assert runner["status"] == "completed", runner["error"]
    assert runner["results"][0]["files"] == ["agent_sandbox/hello.py"]

