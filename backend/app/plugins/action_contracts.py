"""Strict payload contracts for plugin actions.

Each registered (plugin, action) pair is checked before dispatch. Unknown or
mistyped fields raise PluginPayloadError carrying machine-readable field errors,
so the caller (UI, agent, or model retry loop) can correct the request and retry.
Actions without a contract keep their previous behavior.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError


class PluginPayloadError(ValueError):
    def __init__(self, plugin_id: str, action: str, errors: list[dict[str, Any]]) -> None:
        self.plugin_id = plugin_id
        self.action = action
        self.errors = errors
        summary = "; ".join(f"{'.'.join(str(part) for part in item['loc']) or '(payload)'}: {item['msg']}" for item in errors)
        super().__init__(f"{plugin_id}:{action} payload is invalid: {summary}")

    def feedback(self) -> dict[str, Any]:
        return {"plugin_id": self.plugin_id, "action": self.action, "errors": self.errors}


class _StrictPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RunnerRunPayload(_StrictPayload):
    approved: StrictBool = False
    task_id: StrictStr = Field(min_length=1, max_length=200)
    model: StrictStr | None = Field(default=None, max_length=200)
    auto_code: StrictBool = False
    workspace_edits: Any = None
    test_command: Any = None


class RunnerIdPayload(_StrictPayload):
    runner_id: StrictStr = Field(min_length=1, max_length=200)


class TaskCreatePayload(_StrictPayload):
    request: StrictStr = Field(min_length=1, max_length=20_000)
    steps: list[StrictStr] = Field(min_length=1)
    intent: StrictStr = Field(default="coding", max_length=80)


class TaskApprovePayload(_StrictPayload):
    approved: StrictBool = False
    task_id: StrictStr = Field(min_length=1, max_length=200)


ACTION_CONTRACTS: dict[tuple[str, str], type[BaseModel]] = {
    ("autonomous_runner", "run"): RunnerRunPayload,
    ("autonomous_runner", "status"): RunnerIdPayload,
    ("autonomous_runner", "cancel"): RunnerIdPayload,
    ("tasks", "create"): TaskCreatePayload,
    ("tasks", "approve"): TaskApprovePayload,
}


def validate_action_payload(plugin_id: str, action: str, payload: dict[str, Any]) -> None:
    contract = ACTION_CONTRACTS.get((plugin_id, action))
    if contract is None:
        return
    try:
        contract.model_validate(payload)
    except ValidationError as exc:
        errors = [
            {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
            for item in exc.errors(include_url=False, include_input=False)
        ]
        raise PluginPayloadError(plugin_id, action, errors) from None
