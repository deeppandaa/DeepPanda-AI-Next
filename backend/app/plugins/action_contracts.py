"""Strict payload contracts for plugin actions.

Each registered (plugin, action) pair is checked before dispatch. Unknown or
mistyped fields raise PluginPayloadError carrying machine-readable field errors,
so the caller (UI, agent, or model retry loop) can correct the request and retry.
Actions without a contract keep their previous behavior.
"""

from __future__ import annotations

from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
)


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


class RunnerCancelPayload(_StrictPayload):
    approved: StrictBool = False
    runner_id: StrictStr = Field(min_length=1, max_length=200)


class TaskCreatePayload(_StrictPayload):
    request: StrictStr = Field(min_length=1, max_length=20_000)
    steps: list[StrictStr] = Field(min_length=1)
    intent: StrictStr = Field(default="coding", max_length=80)


class TaskApprovePayload(_StrictPayload):
    approved: StrictBool = False
    task_id: StrictStr = Field(min_length=1, max_length=200)


class MultiAgentRunPayload(_StrictPayload):
    approved: StrictBool = False
    request: StrictStr = Field(min_length=1)
    model: StrictStr | None = Field(default=None, max_length=200)


class MultiAgentHybridRunPayload(_StrictPayload):
    approved: StrictBool = False
    request: StrictStr = Field(min_length=1, max_length=12_000)
    providers: list[StrictStr] | None = Field(default=None, max_length=8)
    save_project: StrictStr | None = Field(default=None, max_length=64)


class MultiAgentNexusRunPayload(_StrictPayload):
    approved: StrictBool = False
    request: StrictStr = Field(min_length=1, max_length=12_000)
    roster: StrictStr = Field(default="startup_mvp", min_length=1, max_length=80)
    max_revisions: StrictInt = Field(default=2, ge=0, le=3)
    require_code: StrictBool = False
    providers: list[StrictStr] | None = Field(default=None, max_length=8)
    model: StrictStr | None = Field(default=None, max_length=200)


class MultiAgentParallelOrchestratePayload(_StrictPayload):
    approved: StrictBool = False
    request: StrictStr = Field(min_length=1, max_length=12_000)
    model: StrictStr | None = Field(default=None, max_length=200)
    timeout_seconds: StrictInt = Field(default=90, ge=5, le=300)
    curate_memory: StrictBool = True


class TaskProposeChangePayload(_StrictPayload):
    approved: StrictBool = False
    task_id: StrictStr = Field(min_length=1, max_length=200)
    step_index: StrictInt = Field(ge=0)
    path: StrictStr = Field(min_length=1, max_length=500)
    context_paths: list[StrictStr] = Field(default_factory=list, max_length=10)
    instruction: StrictStr = Field(default="", max_length=2_000)
    model: StrictStr | None = Field(default=None, max_length=200)


class OllamaPullPayload(_StrictPayload):
    approved: StrictBool = False
    model: StrictStr = Field(min_length=1, max_length=232)


class OllamaEmbedPayload(_StrictPayload):
    model: StrictStr = Field(min_length=1, max_length=200)
    input: StrictStr | list[StrictStr] = Field(min_length=1)


class ShopifyConnectionPayload(_StrictPayload):
    approved: StrictBool = False
    shop_domain: StrictStr = Field(min_length=1, max_length=253)
    access_token: StrictStr | None = Field(default=None, min_length=8, max_length=512)
    webhook_secret: StrictStr | None = Field(default=None, max_length=512)
    api_version: StrictStr = Field(default="2026-10", min_length=7, max_length=16)
    webhook_base_url: StrictStr | None = Field(default=None, max_length=2048)


class ShopifyApprovalPayload(_StrictPayload):
    approved: StrictBool = False


class ShopifyListPayload(_StrictPayload):
    limit: StrictInt = Field(default=50, ge=1, le=250)
    status: StrictStr | None = Field(default=None, max_length=30)


class ShopifyOrderListPayload(_StrictPayload):
    limit: StrictInt = Field(default=50, ge=1, le=250)
    financial_status: StrictStr | None = Field(default=None, max_length=30)


class ShopifyPreviewProductPayload(_StrictPayload):
    product: dict[str, Any]


class ShopifyEventsPayload(_StrictPayload):
    limit: StrictInt = Field(default=50, ge=1, le=250)
    topic: StrictStr | None = Field(default=None, max_length=80)


class ShopifyProductPayload(ShopifyApprovalPayload):
    product: dict[str, Any]
    idempotency_key: StrictStr | None = Field(default=None, min_length=1, max_length=255)


class ShopifyUpdateProductPayload(ShopifyProductPayload):
    product_id: StrictInt = Field(gt=0)


class ShopifyInventoryPayload(ShopifyApprovalPayload):
    inventory_item_id: StrictInt = Field(gt=0)
    location_id: StrictInt = Field(gt=0)
    available: StrictInt = Field(ge=0, le=1_000_000)
    idempotency_key: StrictStr | None = Field(default=None, min_length=1, max_length=255)


class ShopifyWebhookRegistrationPayload(ShopifyApprovalPayload):
    topics: list[StrictStr] | None = Field(default=None, max_length=50)


class ShopifyWebhookPayload(_StrictPayload):
    raw_base64: StrictStr = Field(min_length=1)
    hmac_sha256: StrictStr = Field(min_length=1, max_length=255)
    topic: StrictStr = Field(min_length=1, max_length=80)
    webhook_id: StrictStr = Field(min_length=1, max_length=200)
    shop_domain: StrictStr = Field(min_length=1, max_length=253)

class ShopifySupplierPayload(_StrictPayload):
    approved: StrictBool = False
    name: StrictStr = Field(min_length=1, max_length=120)
    webhook_url: StrictStr = Field(min_length=1, max_length=2048)
    secret: StrictStr = Field(default="", max_length=512)


class ShopifyFeedPayload(_StrictPayload):
    approved: StrictBool = False
    rows: list[dict[str, Any]] | None = Field(default=None, min_length=1, max_length=50)
    feed_url: StrictStr | None = Field(default=None, max_length=2048)
    margin_percent: StrictInt | float = 40
    publish: StrictBool = False
    idempotency_prefix: StrictStr | None = Field(default=None, max_length=200)


class ShopifyDispatchPayload(_StrictPayload):
    approved: StrictBool = False
    limit: StrictInt = Field(default=20, ge=1, le=100)

class ShopierConnectionPayload(_StrictPayload):
    approved: StrictBool = False
    access_token: StrictStr = Field(min_length=8, max_length=512)
    webhook_token: StrictStr = Field(default="", max_length=512)


class ShopierListPayload(_StrictPayload):
    limit: StrictInt = Field(default=50, ge=1, le=100)
    page: StrictInt = Field(default=1, ge=1)
    fulfillmentStatus: StrictStr | None = Field(default=None, max_length=30)
    dateStart: StrictStr | None = Field(default=None, max_length=40)
    dateEnd: StrictStr | None = Field(default=None, max_length=40)
    customerEmail: StrictStr | None = Field(default=None, max_length=320)
    productId: StrictStr | None = Field(default=None, max_length=200)
    stockStatus: StrictStr | None = Field(default=None, max_length=30)


class ShopierOrderPayload(_StrictPayload):
    approved: StrictBool = False
    order_id: StrictStr = Field(min_length=1, max_length=200)


class ShopierIssueLicensePayload(_StrictPayload):
    approved: StrictBool = False
    order_id: StrictStr = Field(min_length=1, max_length=200)
    installation_id: StrictStr = Field(min_length=16, max_length=120)
    customer: StrictStr = Field(default="", max_length=200)
    plan: StrictStr = Field(default="annual", max_length=40)


class ShopierEventsPayload(_StrictPayload):
    limit: StrictInt = Field(default=50, ge=1, le=250)


class ShopierWebhookPayload(_StrictPayload):
    raw_base64: StrictStr = Field(min_length=1)
    signature: StrictStr = Field(min_length=1, max_length=512)
    event_type: StrictStr = Field(min_length=1, max_length=100)
    event_id: StrictStr = Field(min_length=1, max_length=200)


ACTION_CONTRACTS: dict[tuple[str, str], type[BaseModel]] = {
    ("autonomous_runner", "run"): RunnerRunPayload,
    ("autonomous_runner", "status"): RunnerIdPayload,
    ("autonomous_runner", "cancel"): RunnerCancelPayload,
    ("tasks", "create"): TaskCreatePayload,
    ("tasks", "approve"): TaskApprovePayload,
    ("multi_agent", "run"): MultiAgentRunPayload,
    ("multi_agent", "hybrid_run"): MultiAgentHybridRunPayload,
    ("multi_agent", "nexus_run"): MultiAgentNexusRunPayload,
    ("multi_agent", "parallel_orchestrate"): MultiAgentParallelOrchestratePayload,
    ("task_assistant", "propose_change"): TaskProposeChangePayload,
    ("ollama", "pull"): OllamaPullPayload,
    ("ollama", "embed"): OllamaEmbedPayload,
    ("shopify", "save_connection"): ShopifyConnectionPayload,
    ("shopify", "remove_connection"): ShopifyApprovalPayload,
    ("shopify", "list_products"): ShopifyListPayload,
    ("shopify", "list_orders"): ShopifyOrderListPayload,
    ("shopify", "preview_product"): ShopifyPreviewProductPayload,
    ("shopify", "create_product"): ShopifyProductPayload,
    ("shopify", "update_product"): ShopifyUpdateProductPayload,
    ("shopify", "sync_inventory"): ShopifyInventoryPayload,
    ("shopify", "register_webhooks"): ShopifyWebhookRegistrationPayload,
    ("shopify", "events"): ShopifyEventsPayload,
    ("shopify", "receive_webhook"): ShopifyWebhookPayload,
    ("shopify", "save_supplier"): ShopifySupplierPayload,
    ("shopify", "preview_supplier_feed"): ShopifyFeedPayload,
    ("shopify", "sync_supplier_feed"): ShopifyFeedPayload,
    ("shopify", "supplier_order_preview"): ShopifyDispatchPayload,
    ("shopify", "dispatch_supplier_orders"): ShopifyDispatchPayload,
    ("shopier", "save_connection"): ShopierConnectionPayload,
    ("shopier", "remove_connection"): ShopifyApprovalPayload,
    ("shopier", "products"): ShopierListPayload,
    ("shopier", "orders"): ShopierListPayload,
    ("shopier", "payouts"): ShopierListPayload,
    ("shopier", "order"): ShopierOrderPayload,
    ("shopier", "complete_order"): ShopierOrderPayload,
    ("shopier", "issue_license"): ShopierIssueLicensePayload,
    ("shopier", "events"): ShopierEventsPayload,
    ("shopier", "receive_webhook"): ShopierWebhookPayload,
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
