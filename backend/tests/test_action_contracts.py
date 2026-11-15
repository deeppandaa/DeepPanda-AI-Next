import pytest

from app.plugins.action_contracts import PluginPayloadError, validate_action_payload


def test_unknown_field_is_rejected_with_field_feedback() -> None:
    with pytest.raises(PluginPayloadError) as excinfo:
        validate_action_payload("autonomous_runner", "run", {"approved": True, "task_id": "t1", "modle": "x"})

    feedback = excinfo.value.feedback()
    assert feedback["plugin_id"] == "autonomous_runner"
    assert feedback["action"] == "run"
    assert any(item["loc"] == ["modle"] and item["type"] == "extra_forbidden" for item in feedback["errors"])


def test_wrong_scalar_type_is_rejected_without_coercion() -> None:
    with pytest.raises(PluginPayloadError) as excinfo:
        validate_action_payload("autonomous_runner", "run", {"approved": "yes", "task_id": "t1"})

    assert [item["loc"] for item in excinfo.value.errors] == [["approved"]]


def test_valid_payload_and_unregistered_action_pass_through() -> None:
    validate_action_payload("autonomous_runner", "run", {"approved": True, "task_id": "t1", "auto_code": True})
    validate_action_payload("tasks", "list", {"anything": object()})
