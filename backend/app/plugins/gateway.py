from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from app.plugins.action_contracts import validate_action_payload
from app.plugins.contracts import Plugin, WorkerPlugin
from app.tenant_context import current_tenant_role, current_tenant_user_id

logger = logging.getLogger(__name__)

ADMIN_ONLY_PLUGINS: frozenset[str] = frozenset({
    "database",
    "cleanup",
    "self_evolution",
    "windows_host",
    "windows_watchdog",
    "repair_capsules",
    "docker_volume_manager",
    "gemini_cli",
    "mcp",
    "autonomous_runner",
    "shopier",
    "venture_factory",
    "redteam_eval",
    "lora_studio",
    "worker_bridge",
})

ADMIN_ONLY_ACTIONS: frozenset[tuple[str, str]] = frozenset({
    ("saas_platform", "configure_payment_provider"),
    ("saas_platform", "set_user_role"),
    ("agentic_core", "configure_scheduler_daemon"),
    ("notifications", "configure_channel"),
    ("jobs", "recover_stale"),
    ("jobs", "auto_recover_expired_leases"),
    ("jobs", "dequeue_next"),
    ("jobs", "queue_status"),
    ("jobs", "recovery_candidates"),
    ("workspace", "write"),
    ("workspace", "run"),
    ("workspace", "rollback"),
    ("cloud_providers", "save_key"),
    ("cloud_providers", "remove_key"),
    ("licensing", "activate"),
    ("licensing", "activate_file"),
    ("licensing", "deactivate"),
    ("licensing", "consume_quota"),
    ("agent_harness", "register_a2a_peer"),
    ("agent_harness", "delegate_a2a_task"),
    ("agent_harness", "resolve_hitl_checkpoint"),
    ("poc_lab", "run_poc"),
    ("poc_lab", "compare_approaches"),
    ("poc_lab", "run_property_fuzz"),
    ("skills", "install"),
    ("shopify", "save_connection"),
    ("shopify", "remove_connection"),
    ("shopify", "save_supplier"),
    ("shopify_cj", "save_cj_config"),
    ("binary_analysis", "save_yara_rule"),
    ("binary_analysis", "clone_software"),
    ("repo_watch", "configure_polling"),
    ("scada_studio", "poll_modbus_tcp"),
    ("scada_studio", "stage_project"),
    ("scada_studio", "flash_card"),
    ("scada_studio", "detect_hardware"),
    ("scada_studio", "live_modbus_roundtrip"),
    ("updater", "configure"),
    ("updater", "verify_installer_file"),
    ("updater", "download_and_stage_update"),
    ("updater", "download_public_update"),
    ("updater", "apply_staged_update"),
    ("deeppanda_native_brain", "engineer_project"),
    ("deeppanda_native_brain", "self_heal_project"),
    ("deeppanda_native_brain", "human_gap_exam_and_evolve"),
    ("deeppanda_native_brain", "interrogate_dream_subcortex"),
    ("deeppanda_native_brain", "offload_subcortex_to_intel_igpu"),
    ("deeppanda_native_brain", "harvest_phd_engineering"),
    ("deeppanda_native_brain", "run_phd_qualifying_exam"),
    ("deeppanda_native_brain", "build_enterprise_curriculum"),
    ("deeppanda_native_brain", "run_enterprise_polymath_exam"),
    ("deeppanda_native_brain", "ingest_docs_to_qdrant_and_training"),
    ("deeppanda_native_brain", "synthesize_autonomous_erp"),
    ("deeppanda_native_brain", "build_synthesis_curriculum"),
    ("deeppanda_native_brain", "synthesize_cross_domain_system"),
    ("deeppanda_native_brain", "build_systemcore_curriculum"),
    ("deeppanda_native_brain", "synthesize_systemcore_v2_bundle"),
    ("sbom_compliance", "export_compliance_bundle"),
    ("api_forge", "save_api_bundle"),
    ("digital_twin_sim", "export_twin_report"),
    ("finops_observatory", "record_usage_event"),
    ("chaos_resilience", "export_resilience_report"),
    ("formal_verifier", "export_proof_certificate"),
    ("iac_shield", "generate_hardened_iac"),
    ("edge_export", "save_deployment_recipe"),
    ("privacy_dlp", "export_dlp_audit_log"),
})

_active_trace_id: contextvars.ContextVar[str] = contextvars.ContextVar("dp_active_trace_id", default="")
_active_parent_span_id: contextvars.ContextVar[str] = contextvars.ContextVar("dp_active_parent_span_id", default="")


def current_trace_id() -> str:
    return _active_trace_id.get()


def current_parent_span_id() -> str:
    return _active_parent_span_id.get()


@contextmanager
def trace_context(trace_id: str, parent_span_id: str = "") -> Iterator[None]:
    tok_trace = _active_trace_id.set(trace_id)
    tok_span = _active_parent_span_id.set(parent_span_id)
    try:
        yield
    finally:
        _active_trace_id.reset(tok_trace)
        _active_parent_span_id.reset(tok_span)


class PluginError(Exception):
    pass


class PluginNotFoundError(PluginError):
    pass


class PluginActionNotFoundError(PluginError):
    pass


class PluginShuttingDownError(PluginError, RuntimeError):
    pass


class PluginPermissionDeniedError(PluginError):
    pass


async def drain_tasks(tasks: Iterable[Awaitable[None]]) -> None:
    results = await asyncio.gather(*tasks, return_exceptions=True)
    errors = [result for result in results if isinstance(result, BaseException)]
    if errors:
        raise BaseExceptionGroup("Background worker drain failed.", errors)


class PluginGateway:
    """The only dispatch point between application services and plugins."""

    _work_actions: ClassVar[dict[str, frozenset[str]]] = {
        "media": frozenset({"start_video", "resume_job", "generate_image", "edit_image", "edit_video", "analyze"}),
        "evaluation": frozenset({"run", "resume_job"}),
        "speech": frozenset({"synthesize", "transcribe"}),
        "ocr": frozenset({"status", "extract"}),
        "system": frozenset({"hardware", "model_assets", "readiness"}),
        "codegraph": frozenset({"build"}),
        "diagnostics": frozenset({"scan"}),
        "workspace": frozenset({"run"}),
        "research": frozenset({"start", "start_github", "resume_job"}),
        "jobs": frozenset({"create", "retry"}),
        "prompt_library": frozenset({"sync", "local_search", "online_search", "online_get"}),
        "legacy_history": frozenset({"candidates", "list", "detail"}),
        "memory": frozenset({"legacy_list", "legacy_get"}),
        "autonomous_runner": frozenset({"run"}),
    }

    def __init__(self) -> None:
        self._plugins: dict[str, Plugin] = {}
        self._closing = False
        self._starting: dict[asyncio.Task[Any], int] = {}
        self._starts_drained = asyncio.Event()
        self._starts_drained.set()
        self._shutdown_task: asyncio.Task[None] | None = None
        self._trace_observer: Callable[..., None] | None = None

    def set_trace_observer(self, observer: Callable[..., None] | None) -> None:
        self._trace_observer = observer

    def begin_shutdown(self) -> None:
        self._closing = True

    async def shutdown(self) -> None:
        self.begin_shutdown()
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(self._drain(), name="plugin-worker-drain")
        cancelled: asyncio.CancelledError | None = None
        while True:
            try:
                await asyncio.shield(self._shutdown_task)
                break
            except asyncio.CancelledError as exc:
                if self._shutdown_task.cancelled():
                    raise
                # Defer caller cancellation until workers have persisted results and cleaned files.
                cancelled = exc
        if cancelled is not None:
            raise cancelled

    async def _drain(self) -> None:
        await self._starts_drained.wait()
        await drain_tasks(
            plugin.drain_workers() for plugin in self._plugins.values() if isinstance(plugin, WorkerPlugin)
        )

    def register(self, plugin: Plugin) -> None:
        plugin_id = plugin.manifest.plugin_id
        if plugin_id in self._plugins:
            raise ValueError(f"Plugin already registered: {plugin_id}")
        self._plugins[plugin_id] = plugin

    def register_or_replace(self, plugin: Plugin) -> None:
        plugin_id = plugin.manifest.plugin_id
        self._plugins[plugin_id] = plugin

    def unregister(self, plugin_id: str) -> bool:
        return self._plugins.pop(plugin_id, None) is not None

    def has_plugin(self, plugin_id: str) -> bool:
        return plugin_id in self._plugins

    def list_plugins(self) -> list[dict[str, Any]]:
        return [
            {
                "id": plugin.manifest.plugin_id,
                "name": plugin.manifest.display_name,
                "description": plugin.manifest.description,
                "actions": list(plugin.manifest.actions),
            }
            for plugin in self._plugins.values()
        ]

    async def _dispatch_with_trace(self, plugin: Plugin, plugin_id: str, action: str, payload: dict[str, Any]) -> Any:
        tid = current_trace_id()
        observer = self._trace_observer
        if not tid or observer is None:
            return await plugin.invoke(action, payload)
        parent_sid = current_parent_span_id()
        span_id = f"spn-{uuid.uuid4().hex[:16]}"
        owner = current_tenant_user_id() or ""
        t0 = time.perf_counter()
        err_text = ""
        result: Any = None
        try:
            with trace_context(tid, span_id):
                result = await plugin.invoke(action, payload)
            return result
        except asyncio.CancelledError:
            err_text = "CancelledError"
            raise
        except Exception as exc:
            err_text = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            dur_ms = (time.perf_counter() - t0) * 1000.0
            if err_text != "CancelledError":
                try:
                    await asyncio.to_thread(
                        observer,
                        trace_id=tid,
                        span_id=span_id,
                        parent_span_id=parent_sid,
                        plugin_id=plugin_id,
                        action=action,
                        payload=payload,
                        result=result,
                        error_text=err_text,
                        duration_ms=dur_ms,
                        owner_user_id=owner,
                    )
                except Exception:
                    logger.warning("Trace observer failed for %s:%s", plugin_id, action, exc_info=True)

    async def invoke(self, plugin_id: str, action: str, payload: dict[str, Any] | None = None) -> Any:
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            raise PluginNotFoundError(plugin_id)
        if action not in plugin.manifest.actions:
            raise PluginActionNotFoundError(f"{plugin_id}:{action}")
        actual_payload = payload or {}
        if current_tenant_role() != "admin" and (
            plugin_id in ADMIN_ONLY_PLUGINS
            or (plugin_id, action) in ADMIN_ONLY_ACTIONS
            or (plugin_id == "multi_agent" and action == "hybrid_run" and bool(actual_payload.get("save_project")))
        ):
            raise PluginPermissionDeniedError(
                "Bu işlem yönetici (admin) yetkisi gerektirir (Server-Side RBAC)."
            )
        if os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
            from app.plugins.agentic_core import classify_action_risk

            risk = classify_action_risk(plugin_id, action, public_web_mode=True)
            if risk.get("blocked") or (
                plugin_id == "multi_agent" and action == "hybrid_run" and bool(actual_payload.get("save_project"))
            ):
                raise PluginPermissionDeniedError(
                    str(risk.get("reason") or "Genel web (multi-tenant) modunda yerel sunucu erişimi kapatılmıştır.")
                )
        validate_action_payload(plugin_id, action, actual_payload)
        if action not in self._work_actions.get(plugin_id, frozenset()):
            return await self._dispatch_with_trace(plugin, plugin_id, action, actual_payload)
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("Plugin work requires an asyncio task.")
        # Nested dispatch belongs to the already admitted starter, not to new workers.
        if self._closing and task not in self._starting:
            raise PluginShuttingDownError("Application is shutting down; new work is not accepted.")
        self._starting[task] = self._starting.get(task, 0) + 1
        self._starts_drained.clear()
        try:
            return await self._dispatch_with_trace(plugin, plugin_id, action, actual_payload)
        finally:
            self._starting[task] -= 1
            if self._starting[task] == 0:
                del self._starting[task]
            if not self._starting:
                self._starts_drained.set()