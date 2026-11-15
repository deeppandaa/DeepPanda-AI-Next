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


@pytest.mark.parametrize(
    ("plugin_id", "action", "payload", "bad_loc"),
    [
        ("task_assistant", "propose_change", {"task_id": "t", "step_index": "0", "path": "a.py"}, ["step_index"]),
        ("task_assistant", "propose_change", {"task_id": "t", "step_index": True, "path": "a.py"}, ["step_index"]),
        ("multi_agent", "run", {"approved": True, "request": "hi", "modle": "x"}, ["modle"]),
        ("ollama", "pull", {"approved": True, "model": ["llama3"]}, ["model"]),
        ("ollama", "embed", {"model": "nomic", "input": [1, 2]}, ["input"]),
    ],
)
def test_new_contracts_reject_wrong_types_and_unknown_fields(plugin_id, action, payload, bad_loc) -> None:
    with pytest.raises(PluginPayloadError) as excinfo:
        validate_action_payload(plugin_id, action, payload)

    assert any(item["loc"][: len(bad_loc)] == bad_loc for item in excinfo.value.errors)


def test_form_shaped_payloads_for_new_contracts_are_accepted() -> None:
    validate_action_payload(
        "task_assistant",
        "propose_change",
        {"approved": True, "task_id": "t1", "step_index": 0, "path": "app.py", "context_paths": ["util.py"], "instruction": "fix"},
    )
    validate_action_payload("ollama", "embed", {"model": "nomic-embed-text", "input": ["query"]})


def test_valid_payload_and_unregistered_action_pass_through() -> None:
    validate_action_payload("autonomous_runner", "run", {"approved": True, "task_id": "t1", "auto_code": True})
    validate_action_payload("tasks", "list", {"anything": object()})
