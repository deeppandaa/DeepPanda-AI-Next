from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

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

    result = asyncio.run(
        runner_plugin.invoke(
            "run",
            {
                "task_id": task_id,
                "approved": True,
            },
        )
    )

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
