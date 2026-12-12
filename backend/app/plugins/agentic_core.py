from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    ADMIN_ONLY_ACTIONS,
    ADMIN_ONLY_PLUGINS,
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
    PluginPermissionDeniedError,
)
from app.plugins.memory import memory_rejection_reason
from app.plugins.worker_lifecycle import run_thread
from app.sql_join_guard import execute_guarded_join_query
from app.tenant_context import current_tenant_role, current_tenant_user_id, tenant_scope

logger = logging.getLogger(__name__)


class AgenticApprovalRequired(Exception):
    pass


class AgenticPolicyViolation(Exception):
    pass


class AgenticNotFoundError(Exception):
    pass


READ_ONLY_ACTIONS: frozenset[str] = frozenset({
    "status", "list", "read", "get", "search", "semantic_search", "timeline", "taxonomy",
    "catalog", "models", "roles", "hybrid_status", "incidents", "list_ventures",
    "list_products", "list_orders", "events", "proposals", "list_playbooks",
    "match_playbook", "list_triggers", "list_schedules", "vector_status", "hardware_plan",
    "prefix_cache_benchmark", "event_log", "policy_matrix", "evaluate_policy", "list_alerts",
    "check_stock", "automation_report", "hardware", "summary", "query", "neighbors",
    "shortest_path", "report", "scan",
    "list_yara_rules", "list_capsules", "verify_capsule",
    "list_eval_artifacts", "verify_artifact_provenance",
    "list_decision_cards", "arc_primitives", "arc_analyze_grid",
    "runtime_profiles", "queue_status", "rich_preview",
    "agent_card", "export_tool_schemas",
    "board_profiles", "validate_list", "audit_joins", "list_join_repairs",
    "score_slop", "list_parquet_exports", "ast_search", "ast_security_scan",
    "convert_markdown", "query_temporal_facts", "temporal_history",
    "rosters", "divisions", "project_list",
    "engineer_status", "onboarding_status",
    "cost_breakdown_report",
})

DRAFT_ACTIONS: frozenset[str] = frozenset({
    "plan_task", "decompose_goal", "replan_goal", "critic_review", "evaluate_pricing",
    "prepare_listing_draft", "preview_product", "preview_supplier_feed",
    "supplier_order_preview", "preview_source", "propose", "onboarding",
    "reengineer_spec", "benchmark_similar",
    "preflight_capsule", "validate_dataset", "generate_training_plan",
    "arc_transform", "arc_solve",
    "compile_context", "evaluate_trajectory", "evaluate_guardrails",
    "decide_poc_strategy",
    "validate_io_map", "generate_firmware", "simulate_scan_cycle", "modbus_frame",
    "simulate_live_telemetry", "generate_engineering_report",
    "vision_to_ui", "voice_command_preview",
    "generate_sbom", "audit_licenses", "scan_supply_chain_risks", "cra_kvkk_assessment",
    "design_openapi_spec", "lint_api_security", "generate_typed_sdk", "generate_contract_tests", "generate_service_scaffold",
    "tune_pid_controller", "simulate_plant_twin", "analyze_vibration_bearing", "estimate_rul",
    "estimate_roi_and_energy", "compress_prompt_context", "recommend_routing_budget",
    "simulate_circuit_breaker", "benchmark_retry_strategies", "calculate_slo_burn_rate",
    "design_event_driven_topology", "generate_observability_bundle",
    "verify_state_machine", "detect_deadlocks_and_livelocks", "audit_python_contracts",
    "audit_dockerfile", "audit_compose_or_k8s", "audit_github_workflow", "generate_hardened_iac",
    "audit_cloud_iac_and_serverless", "generate_cloud_iac_blueprint",
    "plan_quantization_vram", "hardware_fit_matrix", "generate_ollama_modelfile",
    "scan_pii_and_secrets", "redact_for_cloud_prompt", "evaluate_k_anonymity",
    "rewrite_sql", "analytics_query", "audit_postgres_ddl_and_queries", "generate_renode_emulation",
    "ast_rewrite_preview",
    "reality_check", "nexus_readiness", "audit_multi_agent_isolation",
})

PUBLIC_WEB_BLOCKED_PLUGINS: frozenset[str] = frozenset({
    "windows_host", "windows_watchdog", "self_evolution", "gemini_cli", "ktransformers",
    "repair_capsules", "poc_lab", "autonomous_runner", "venture_factory", "mcp",
    "workspace", "graphify", "cleanup", "database", "lora_studio", "redteam_eval",
    "task_assistant", "docker_volume_manager", "worker_bridge",
})

PUBLIC_WEB_BLOCKED_WORKSPACE_ACTIONS: frozenset[str] = frozenset({
    "write_file", "apply_patch", "run_command", "delete_file", "rollback",
})

SUPPORTED_EVENT_TYPES: frozenset[str] = frozenset({
    "order_received",
    "test_broken",
    "stock_or_price_changed",
    "job_failed",
    "quota_low",
    "webhook_invalid",
    "custom_signal",
})


def classify_action_risk(plugin_id: str, action: str, *, public_web_mode: bool = False) -> dict[str, Any]:
    p_id = str(plugin_id or "").strip()
    act = str(action or "").strip()
    if not p_id or not act:
        raise ValueError("plugin_id ve action boş olamaz.")

    if public_web_mode and (
        p_id in PUBLIC_WEB_BLOCKED_PLUGINS
        or p_id == "workspace"
        or (
            p_id == "scada_studio"
            and act in {"detect_hardware", "stage_project", "flash_card", "poll_modbus_tcp", "live_modbus_roundtrip"}
        )
    ):
        return {
            "plugin_id": p_id,
            "action": act,
            "risk_tier": "blocked_in_public_web",
            "autonomous_allowed": False,
            "requires_user_approval": True,
            "blocked": True,
            "reason": "Genel web (multi-tenant) modunda yerel sunucu/donanım erişimi kapatılmıştır.",
        }

    if act in READ_ONLY_ACTIONS or act.startswith(("list_", "get_", "check_")):
        return {
            "plugin_id": p_id,
            "action": act,
            "risk_tier": "read",
            "autonomous_allowed": True,
            "requires_user_approval": False,
            "blocked": False,
            "reason": "Salt okunur sorgu; yan etkisi yoktur.",
        }

    if act in DRAFT_ACTIONS or act.startswith("preview_"):
        return {
            "plugin_id": p_id,
            "action": act,
            "risk_tier": "draft",
            "autonomous_allowed": True,
            "requires_user_approval": False,
            "blocked": False,
            "reason": "Taslak/analiz/önizleme adımı; dış sistem veya dosya değiştirmez.",
        }

    return {
        "plugin_id": p_id,
        "action": act,
        "risk_tier": "write_or_external",
        "autonomous_allowed": False,
        "requires_user_approval": True,
        "blocked": False,
        "reason": "Yazma, dış servis veya ticari etki içerir; açık kullanıcı onayı (approved=true) şarttır.",
    }


class AgenticCorePlugin:
    """Event-driven autonomous loop, Policy Engine, Supervisor/Critic, and Goal Re-planning."""

    manifest = PluginManifest(
        plugin_id="agentic_core",
        display_name="Agentic AI Çekirdeği",
        description=(
            "Olay tetikli otonom döngü, üç katmanlı İzin Politikası Motoru (read/draft/write_or_external), "
            "Denetçi (Critic) doğrulaması ve Playbook destekli dinamik yeniden planlama."
        ),
        actions=(
            "status",
            "policy_matrix",
            "evaluate_policy",
            "critic_review",
            "register_trigger",
            "list_triggers",
            "delete_trigger",
            "emit_event",
            "event_log",
            "approve_queued_action",
            "reject_queued_action",
            "decompose_goal",
            "replan_goal",
            "register_schedule",
            "list_schedules",
            "toggle_schedule",
            "delete_schedule",
            "run_due_schedules",
            "configure_scheduler_daemon",
        ),
    )

    max_replans: ClassVar[int] = 3
    max_triggers: ClassVar[int] = 100
    max_schedules: ClassVar[int] = 100

    def __init__(
        self,
        gateway: PluginGateway,
        database_path: str | Path | None = None,
    ) -> None:
        self.gateway = gateway
        if database_path is None:
            data_root = resolve_ai_data_dir()
            database_path = data_root / "agentic_core.db"
        self.database_path = Path(database_path).expanduser().resolve()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._scheduler_tick_seconds: int = 30

    def _public_web_mode(self) -> bool:
        return os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agentic_triggers (
                trigger_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                target_plugin TEXT NOT NULL,
                target_action TEXT NOT NULL,
                static_payload_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agentic_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                source TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                dispatched_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agentic_approval_queue (
                queue_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                trigger_id TEXT NOT NULL,
                target_plugin TEXT NOT NULL,
                target_action TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT NOT NULL DEFAULT 'null',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agentic_goals (
                goal_id TEXT PRIMARY KEY,
                goal_text TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                replan_count INTEGER NOT NULL DEFAULT 0,
                failure_signatures_json TEXT NOT NULL DEFAULT '[]',
                playbook_used TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agentic_schedules (
                schedule_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                interval_seconds INTEGER NOT NULL,
                target_plugin TEXT NOT NULL,
                target_action TEXT NOT NULL,
                static_payload_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_run_at TEXT NOT NULL DEFAULT '',
                next_run_at TEXT NOT NULL,
                run_count INTEGER NOT NULL DEFAULT 0,
                last_status TEXT NOT NULL DEFAULT 'idle',
                created_at TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT '',
                owner_role TEXT NOT NULL DEFAULT 'admin'
            )
            """
        )
        for tbl in (
            "agentic_triggers",
            "agentic_events",
            "agentic_approval_queue",
            "agentic_goals",
            "agentic_schedules",
        ):
            cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            if "owner_user_id" not in cols:
                conn.execute(f"ALTER TABLE \"{tbl}\" ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''")
            if "owner_role" not in cols:
                conn.execute(f"ALTER TABLE \"{tbl}\" ADD COLUMN owner_role TEXT NOT NULL DEFAULT 'admin'")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "emit_event":
            return await self._emit_event(payload)
        if action == "approve_queued_action":
            return await self._approve_queued_action(payload)
        if action == "decompose_goal":
            return await self._decompose_goal(payload)
        if action == "replan_goal":
            return await self._replan_goal(payload)
        if action == "run_due_schedules":
            return await self._run_due_schedules(payload)
        if action == "configure_scheduler_daemon":
            return await self._configure_scheduler_daemon(payload)

        sync_handlers = {
            "status": self._status,
            "policy_matrix": self._policy_matrix,
            "evaluate_policy": partial(self._evaluate_policy, payload),
            "critic_review": partial(self._critic_review, payload),
            "register_trigger": partial(self._register_trigger, payload),
            "list_triggers": self._list_triggers,
            "delete_trigger": partial(self._delete_trigger, payload),
            "event_log": partial(self._event_log, payload),
            "reject_queued_action": partial(self._reject_queued_action, payload),
            "register_schedule": partial(self._register_schedule, payload),
            "list_schedules": self._list_schedules,
            "toggle_schedule": partial(self._toggle_schedule, payload),
            "delete_schedule": partial(self._delete_schedule, payload),
        }
        handler = sync_handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported agentic_core action: {action}")
        return await run_thread(handler, logger)

    def _status(self) -> dict[str, Any]:
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            trigger_count = conn.execute(
                "SELECT COUNT(*) FROM agentic_triggers WHERE enabled=1 AND owner_user_id=?", (uid,)
            ).fetchone()[0]
            schedule_count = conn.execute(
                "SELECT COUNT(*) FROM agentic_schedules WHERE enabled=1 AND owner_user_id=?", (uid,)
            ).fetchone()[0]
            event_count = conn.execute(
                "SELECT COUNT(*) FROM agentic_events WHERE owner_user_id=?", (uid,)
            ).fetchone()[0]
            pending_count = conn.execute(
                "SELECT COUNT(*) FROM agentic_approval_queue WHERE status='pending' AND owner_user_id=?", (uid,)
            ).fetchone()[0]
            goal_count = conn.execute(
                "SELECT COUNT(*) FROM agentic_goals WHERE owner_user_id=?", (uid,)
            ).fetchone()[0]
        return {
            "status": "ready",
            "public_web_mode": self._public_web_mode(),
            "active_triggers": trigger_count,
            "active_schedules": schedule_count,
            "scheduler_daemon_running": bool(self._scheduler_task and not self._scheduler_task.done()),
            "scheduler_tick_seconds": self._scheduler_tick_seconds,
            "recorded_events": event_count,
            "pending_approvals": pending_count,
            "tracked_goals": goal_count,
            "supported_events": sorted(SUPPORTED_EVENT_TYPES),
            "risk_tiers": ["read", "draft", "write_or_external"],
        }

    def _policy_matrix(self) -> dict[str, Any]:
        pub = self._public_web_mode()
        matrix: list[dict[str, Any]] = []
        for plugin in self.gateway.list_plugins():
            pid = plugin["id"]
            tiers: dict[str, list[str]] = {"read": [], "draft": [], "write_or_external": [], "blocked": []}
            for act in plugin.get("actions", []):
                verdict = classify_action_risk(pid, act, public_web_mode=pub)
                bucket = "blocked" if verdict["blocked"] else verdict["risk_tier"]
                tiers[bucket].append(act)
            matrix.append({"plugin_id": pid, "tiers": tiers})
        return {"public_web_mode": pub, "plugins": matrix}

    def _evaluate_policy(self, payload: dict[str, Any]) -> dict[str, Any]:
        plugin_id = str(payload.get("plugin_id") or "").strip()
        action = str(payload.get("action") or "").strip()
        pub_override = payload.get("public_web_mode")
        pub = bool(pub_override) if isinstance(pub_override, bool) else self._public_web_mode()
        return classify_action_risk(plugin_id, action, public_web_mode=pub)

    def _critic_review(self, payload: dict[str, Any]) -> dict[str, Any]:
        plugin_id = str(payload.get("plugin_id") or "").strip()
        action = str(payload.get("action") or "").strip()
        step_payload = payload.get("step_payload") if isinstance(payload.get("step_payload"), dict) else {}
        replan_count = payload.get("replan_count", 0)
        budget_limit = payload.get("budget_limit", 8)
        step_index = payload.get("step_index", 0)

        if any(isinstance(v, bool) or not isinstance(v, int) for v in (replan_count, budget_limit, step_index)):
            raise ValueError("replan_count, budget_limit ve step_index tam sayı olmalıdır.")

        policy = classify_action_risk(plugin_id, action, public_web_mode=self._public_web_mode())
        reasons: list[str] = []
        blocked = bool(policy["blocked"])

        # Model self-approval guard: executor cannot inject approved=True on its own!
        if step_payload.get("approved") is True and payload.get("human_confirmed") is not True:
            blocked = True
            reasons.append("Model kendi kendine approved=true yetkisi veremez (self-approval engellendi).")

        serialized = json.dumps(step_payload, ensure_ascii=False)
        leak = memory_rejection_reason(serialized)
        if leak == "credential_like_content" and action not in {"save_key", "save_connection", "save_cj_config"}:
            blocked = True
            reasons.append("Adım verisinde ham parola/API anahtarı deseni tespit edildi.")

        if replan_count > self.max_replans:
            blocked = True
            reasons.append(f"Maksimum yeniden planlama sınırı ({self.max_replans}) aşıldı.")

        if step_index >= max(1, budget_limit):
            blocked = True
            reasons.append(f"Adım bütçesi ({budget_limit}) doldu.")

        if blocked:
            verdict = "blocked"
        elif policy["requires_user_approval"]:
            verdict = "requires_human_approval"
            reasons.append(policy["reason"])
        else:
            verdict = "approved_for_auto"
            reasons.append(policy["reason"])

        return {
            "verdict": verdict,
            "risk_tier": policy["risk_tier"],
            "autonomous_allowed": verdict == "approved_for_auto",
            "requires_human_approval": verdict == "requires_human_approval",
            "reasons": reasons,
        }

    def _register_trigger(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Olay tetikleyicisi kaydetmek için approved=true gereklidir.")
        name = str(payload.get("name") or "").strip()
        if not 1 <= len(name) <= 120:
            raise ValueError("name 1-120 karakter arasında olmalıdır.")
        event_type = str(payload.get("event_type") or "").strip()
        if event_type not in SUPPORTED_EVENT_TYPES:
            raise ValueError(f"Desteklenmeyen event_type. Seçenekler: {', '.join(sorted(SUPPORTED_EVENT_TYPES))}")
        target_plugin = str(payload.get("target_plugin") or "").strip()
        target_action = str(payload.get("target_action") or "").strip()
        if target_plugin == "agentic_core" and target_action == "emit_event":
            raise ValueError("Sonsuz döngüyü önlemek için emit_event doğrudan hedef olamaz.")
        plugins = {p["id"]: p["actions"] for p in self.gateway.list_plugins()}
        if target_plugin not in plugins or target_action not in plugins[target_plugin]:
            raise ValueError(f"Hedef eklenti/eylem bulunamadı: {target_plugin}.{target_action}")
        role = current_tenant_role()
        if role != "admin" and (
            target_plugin in ADMIN_ONLY_PLUGINS or (target_plugin, target_action) in ADMIN_ONLY_ACTIONS
        ):
            raise PluginPermissionDeniedError("Bu hedef eylem yönetici (admin) yetkisi gerektirir.")

        static_payload = payload.get("static_payload") or {}
        if not isinstance(static_payload, dict):
            raise TypeError("static_payload bir JSON nesnesi olmalıdır.")
        # Never persist pre-baked approved=True inside an automated trigger
        sanitized_payload = {k: v for k, v in static_payload.items() if k != "approved"}
        policy = classify_action_risk(target_plugin, target_action, public_web_mode=self._public_web_mode())
        if policy["blocked"]:
            raise AgenticPolicyViolation(policy["reason"])
        trigger_id = f"trg-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        uid = current_tenant_user_id() or ""

        with self._connection() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM agentic_triggers WHERE owner_user_id=?", (uid,)
            ).fetchone()[0]
            if total >= self.max_triggers:
                raise ValueError(f"En fazla {self.max_triggers} tetikleyici tanımlanabilir.")
            conn.execute(
                "INSERT INTO agentic_triggers "
                "(trigger_id, name, event_type, target_plugin, target_action, static_payload_json, enabled, created_at, owner_user_id, owner_role) "
                "VALUES(?,?,?,?,?,?,1,?,?,?)",
                (
                    trigger_id,
                    name,
                    event_type,
                    target_plugin,
                    target_action,
                    json.dumps(sanitized_payload, ensure_ascii=False),
                    now,
                    uid,
                    role,
                ),
            )
        return {
            "status": "registered",
            "trigger_id": trigger_id,
            "event_type": event_type,
            "target": f"{target_plugin}.{target_action}",
            "risk_tier": policy["risk_tier"],
            "will_require_approval_on_fire": policy["requires_user_approval"],
        }

    def _list_triggers(self) -> dict[str, Any]:
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM agentic_triggers WHERE owner_user_id=? ORDER BY created_at DESC",
                (uid,),
            ).fetchall()
            pending, _diag = execute_guarded_join_query(
                conn,
                "SELECT q.*, t.name AS trigger_name "
                "FROM agentic_approval_queue q "
                "LEFT JOIN agentic_triggers t ON t.trigger_id = q.trigger_id "
                "WHERE q.status='pending' AND q.owner_user_id=? ORDER BY q.created_at DESC LIMIT 50",
                (uid,),
                context_label="agentic_core.list_triggers",
            )
        return {
            "triggers": [
                {
                    "trigger_id": r["trigger_id"],
                    "name": r["name"],
                    "event_type": r["event_type"],
                    "target_plugin": r["target_plugin"],
                    "target_action": r["target_action"],
                    "static_payload": json.loads(r["static_payload_json"]),
                    "enabled": bool(r["enabled"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ],
            "pending_approvals": [
                {
                    "queue_id": q["queue_id"],
                    "event_id": q["event_id"],
                    "trigger_id": q["trigger_id"],
                    "trigger_name": q["trigger_name"] or "(silinmiş tetikleyici)",
                    "trigger_missing": q["trigger_name"] is None,
                    "target": f"{q['target_plugin']}.{q['target_action']}",
                    "payload": json.loads(q["payload_json"]),
                    "created_at": q["created_at"],
                }
                for q in pending
            ],
        }

    def _delete_trigger(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Tetikleyici silmek için approved=true gereklidir.")
        trigger_id = str(payload.get("trigger_id") or "").strip()
        uid = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            deleted = conn.execute(
                "DELETE FROM agentic_triggers WHERE trigger_id=? AND owner_user_id=?",
                (trigger_id, uid),
            ).rowcount
            if deleted:
                conn.execute(
                    "UPDATE agentic_approval_queue SET status='cancelled_trigger_deleted', updated_at=? "
                    "WHERE trigger_id=? AND owner_user_id=? AND status='pending'",
                    (now, trigger_id, uid),
                )
        if not deleted:
            raise AgenticNotFoundError("Tetikleyici bulunamadı.")
        return {"status": "deleted", "trigger_id": trigger_id}

    async def _emit_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        event_type = str(payload.get("event_type") or "").strip()
        if event_type not in SUPPORTED_EVENT_TYPES:
            raise ValueError(f"Desteklenmeyen event_type: {event_type}")
        source = str(payload.get("source") or "system").strip()[:120]
        event_data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        encoded_data = json.dumps(event_data, ensure_ascii=False)
        if len(encoded_data) > 32_000:
            raise ValueError("Olay verisi 32 KB sınırını aşıyor.")

        uid = current_tenant_user_id() or ""
        role = current_tenant_role()

        def fetch_triggers() -> list[dict[str, Any]]:
            with self._connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM agentic_triggers WHERE event_type=? AND enabled=1 AND owner_user_id=?",
                    (event_type, uid),
                ).fetchall()
                return [dict(r) for r in rows]

        matching = await run_thread(fetch_triggers, logger)
        event_id = f"evt-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        dispatched: list[dict[str, Any]] = []

        for trig in matching:
            target_plugin = trig["target_plugin"]
            target_action = trig["target_action"]
            merged_payload = {**event_data, **json.loads(trig["static_payload_json"])}
            merged_payload.pop("approved", None)
            policy = classify_action_risk(target_plugin, target_action, public_web_mode=self._public_web_mode())

            job_id = ""
            try:
                job = await self.gateway.invoke(
                    "jobs",
                    "create",
                    {
                        "approved": True,
                        "kind": "agentic_event",
                        "input": {
                            "event_id": event_id,
                            "event_type": event_type,
                            "trigger_id": trig["trigger_id"],
                            "target": f"{target_plugin}.{target_action}",
                            "risk_tier": policy["risk_tier"],
                        },
                    },
                )
                job_id = str(job.get("job_id") or "")
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                job_id = ""

            if policy["blocked"]:
                dispatched.append({
                    "trigger_id": trig["trigger_id"],
                    "target": f"{target_plugin}.{target_action}",
                    "status": "blocked_by_policy",
                    "job_id": job_id,
                    "reason": policy["reason"],
                })
                continue

            if policy["requires_user_approval"]:
                queue_id = f"apq-{uuid.uuid4().hex[:12]}"

                def enqueue_approval(
                    qid: str = queue_id,
                    tid: str = trig["trigger_id"],
                    tp: str = target_plugin,
                    ta: str = target_action,
                    mp: dict[str, Any] = merged_payload,
                ) -> None:
                    with self._connection() as conn:
                        conn.execute(
                            "INSERT INTO agentic_approval_queue "
                            "(queue_id, event_id, trigger_id, target_plugin, target_action, payload_json, status, result_json, created_at, updated_at, owner_user_id, owner_role) "
                            "VALUES(?,?,?,?,?,?,'pending','null',?,?,?,?)",
                            (qid, event_id, tid, tp, ta, json.dumps(mp, ensure_ascii=False), now, now, uid, role),
                        )

                await run_thread(enqueue_approval, logger)
                dispatched.append({
                    "trigger_id": trig["trigger_id"],
                    "target": f"{target_plugin}.{target_action}",
                    "status": "queued_for_approval",
                    "queue_id": queue_id,
                    "job_id": job_id,
                    "risk_tier": policy["risk_tier"],
                })
            else:
                try:
                    result = await self.gateway.invoke(target_plugin, target_action, merged_payload)
                    if job_id:
                        await self.gateway.invoke("jobs", "claim", {"job_id": job_id, "worker_id": "agentic_core"})
                        await self.gateway.invoke(
                            "jobs",
                            "complete",
                            {"job_id": job_id, "worker_id": "agentic_core", "result": {"summary": "auto_completed"}},
                        )
                    dispatched.append({
                        "trigger_id": trig["trigger_id"],
                        "target": f"{target_plugin}.{target_action}",
                        "status": "executed_readonly",
                        "job_id": job_id,
                        "result_preview": str(result)[:400],
                    })
                except Exception as exc:  # noqa: BLE001
                    if job_id:
                        try:
                            await self.gateway.invoke("jobs", "claim", {"job_id": job_id, "worker_id": "agentic_core"})
                            await self.gateway.invoke(
                                "jobs", "fail", {"job_id": job_id, "worker_id": "agentic_core", "error": str(exc)[:300]}
                            )
                        except Exception:  # noqa: BLE001
                            logger.debug("Could not mark agentic event job failed: %s", job_id)
                    dispatched.append({
                        "trigger_id": trig["trigger_id"],
                        "target": f"{target_plugin}.{target_action}",
                        "status": "failed",
                        "job_id": job_id,
                        "error": str(exc)[:300],
                    })

        def save_event() -> None:
            with self._connection() as conn:
                conn.execute(
                    "INSERT INTO agentic_events "
                    "(event_id, event_type, source, payload_json, dispatched_json, created_at, owner_user_id, owner_role) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (
                        event_id,
                        event_type,
                        source,
                        encoded_data,
                        json.dumps(dispatched, ensure_ascii=False),
                        now,
                        uid,
                        role,
                    ),
                )

        await run_thread(save_event, logger)
        return {
            "event_id": event_id,
            "event_type": event_type,
            "matched_triggers": len(matching),
            "dispatched": dispatched,
        }

    async def _approve_queued_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Kuyruktaki yüksek riskli eylemi çalıştırmak için approved=true gereklidir.")
        queue_id = str(payload.get("queue_id") or "").strip()
        uid = current_tenant_user_id() or ""

        def load_item() -> dict[str, Any]:
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT * FROM agentic_approval_queue WHERE queue_id=? AND owner_user_id=?",
                    (queue_id, uid),
                ).fetchone()
                if row is None:
                    raise AgenticNotFoundError("Onay kuyruğu kaydı bulunamadı.")
                return dict(row)

        item = await run_thread(load_item, logger)
        if item["status"] != "pending":
            return {"status": "already_processed", "queue_id": queue_id, "prior_status": item["status"]}

        policy = classify_action_risk(item["target_plugin"], item["target_action"], public_web_mode=self._public_web_mode())
        if policy["blocked"]:
            raise AgenticPolicyViolation(policy["reason"])
        action_payload = json.loads(item["payload_json"])
        action_payload["approved"] = True
        result = await self.gateway.invoke(item["target_plugin"], item["target_action"], action_payload)
        now = datetime.now(UTC).isoformat(timespec="seconds")

        def mark_done() -> None:
            with self._connection() as conn:
                conn.execute(
                    "UPDATE agentic_approval_queue SET status='executed', result_json=?, updated_at=? WHERE queue_id=?",
                    (json.dumps(result, ensure_ascii=False)[:20_000], now, queue_id),
                )

        await run_thread(mark_done, logger)
        return {
            "status": "executed",
            "queue_id": queue_id,
            "target": f"{item['target_plugin']}.{item['target_action']}",
            "result": result,
        }

    def _event_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = payload.get("limit", 25)
        if isinstance(limit, bool) or not isinstance(limit, int):
            limit = 25
        limit = max(1, min(limit, 100))
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM agentic_events WHERE owner_user_id=? ORDER BY created_at DESC LIMIT ?",
                (uid, limit),
            ).fetchall()
        return {
            "events": [
                {
                    "event_id": r["event_id"],
                    "event_type": r["event_type"],
                    "source": r["source"],
                    "data": json.loads(r["payload_json"]),
                    "dispatched": json.loads(r["dispatched_json"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        }

    async def _decompose_goal(self, payload: dict[str, Any]) -> dict[str, Any]:
        goal = str(payload.get("goal") or "").strip()
        if not 5 <= len(goal) <= 4_000:
            raise ValueError("goal 5 ile 4000 karakter arasında olmalıdır.")

        matched_playbook: dict[str, Any] | None = None
        try:
            pb_res = await self.gateway.invoke("memory", "match_playbook", {"scenario": goal, "limit": 1})
            matches = pb_res.get("matches", [])
            if matches and matches[0].get("score", 0.0) >= 0.22:
                matched_playbook = matches[0]
        except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
            matched_playbook = None

        steps: list[dict[str, Any]] = []
        if matched_playbook:
            for idx, pb_step in enumerate(matched_playbook.get("steps", [])[:10], start=1):
                steps.append({
                    "step_id": f"step-{idx}",
                    "title": str(pb_step),
                    "risk_tier": "read" if idx == 1 else ("draft" if idx < len(matched_playbook["steps"]) else "write_or_external"),
                    "source": f"playbook:{matched_playbook['playbook_id']}",
                })
        else:
            # Deterministic domain-aware decomposition so planning works even when local LLM is offline
            lower = goal.casefold()
            if any(k in lower for k in ("sipariş", "stok", "fiyat", "shopify", "cj", "kur", "marj")):
                raw_steps = [
                    ("Mevcut mağaza ve CJ stok/sipariş durumunu salt okunur sorgula", "shopify_cj", "check_stock"),
                    ("Kur, maliyet ve minimum kâr marjı kurallarını deterministik hesapla", "shopify_cj", "evaluate_pricing"),
                    ("Uyumsuzluk ve aksiyon taslağını Denetçi (Critic) kontrolünden geçir", "agentic_core", "critic_review"),
                    ("Kullanıcı onayıyla sipariş/stok senkronizasyonunu uygula ve kanıt kaydet", "shopify_cj", "sync_orders"),
                ]
            elif any(k in lower for k in ("test", "hata", "onar", "kod", "klon", "proje")):
                raw_steps = [
                    ("Çalışma alanı ve hata/test geçmişini salt okunur tara", "diagnostics", "scan"),
                    ("Benzer çözüm reçetelerini (playbook) ve semantik belleği ara", "memory", "semantic_search"),
                    ("Değişiklik ve test planını taslak olarak çıkar", "agentic_core", "critic_review"),
                    ("Onaylı düzeltmeyi uygula ve birim testleriyle doğrula", "workspace", "write"),
                ]
            else:
                parts = [p.strip() for p in re.split(r"[.;\n]+|\bve ardından\b|\bsonra\b", goal) if len(p.strip()) >= 4]
                if len(parts) >= 2:
                    raw_steps = [
                        (p[:180], "memory" if i == 0 else "tasks", "search" if i == 0 else "create")
                        for i, p in enumerate(parts[:8])
                    ]
                else:
                    raw_steps = [
                        ("Mevcut sistem/veri bağlamını salt okunur topla", "system", "status"),
                        (f"Hedef için taslak analiz oluştur: {goal[:120]}", "memory", "semantic_search"),
                        ("Önerilen eylemi Denetçi (Critic) risk kontrolünden geçir", "agentic_core", "critic_review"),
                        ("Gerekliyse açık kullanıcı onayıyla nihai işlemi yürüt", "tasks", "create"),
                    ]
            for idx, (title, p_hint, a_hint) in enumerate(raw_steps, start=1):
                pol = classify_action_risk(p_hint, a_hint, public_web_mode=self._public_web_mode())
                steps.append({
                    "step_id": f"step-{idx}",
                    "title": title,
                    "plugin_hint": p_hint,
                    "action_hint": a_hint,
                    "risk_tier": pol["risk_tier"],
                    "requires_approval": pol["requires_user_approval"],
                })

        goal_id = f"goal-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        pb_id = str(matched_playbook["playbook_id"]) if matched_playbook else ""
        uid = current_tenant_user_id() or ""
        role = current_tenant_role()

        def persist_goal() -> None:
            with self._connection() as conn:
                conn.execute(
                    "INSERT INTO agentic_goals "
                    "(goal_id, goal_text, steps_json, replan_count, failure_signatures_json, playbook_used, created_at, updated_at, owner_user_id, owner_role) "
                    "VALUES(?,?,?,0,'[]',?,?,?,?,?)",
                    (goal_id, goal, json.dumps(steps, ensure_ascii=False), pb_id, now, now, uid, role),
                )

        await run_thread(persist_goal, logger)
        return {
            "goal_id": goal_id,
            "goal": goal,
            "playbook_matched": matched_playbook["title"] if matched_playbook else None,
            "replan_count": 0,
            "max_replans": self.max_replans,
            "steps": steps,
        }

    async def _replan_goal(self, payload: dict[str, Any]) -> dict[str, Any]:
        goal_id = str(payload.get("goal_id") or "").strip()
        failed_step_id = str(payload.get("failed_step_id") or "").strip()
        failure_evidence = str(payload.get("failure_evidence") or "").strip()
        if not goal_id or not failure_evidence or len(failure_evidence) > 4_000:
            raise ValueError("goal_id ve failure_evidence (en fazla 4000 karakter) zorunludur.")

        uid = current_tenant_user_id() or ""

        def load_goal() -> dict[str, Any]:
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT * FROM agentic_goals WHERE goal_id=? AND owner_user_id=?",
                    (goal_id, uid),
                ).fetchone()
                if row is None:
                    raise AgenticNotFoundError("Hedef kaydı bulunamadı.")
                return dict(row)

        record = await run_thread(load_goal, logger)
        replan_count = int(record["replan_count"])
        if replan_count >= self.max_replans:
            raise AgenticPolicyViolation(
                f"Döngü koruması: Maksimum yeniden planlama sınırına ({self.max_replans}) ulaşıldı; insan müdahalesi gerekli."
            )

        prior_signatures: list[str] = json.loads(record["failure_signatures_json"])
        normalized_sig = " ".join(failure_evidence.casefold().split())[:200]
        if normalized_sig in prior_signatures:
            raise AgenticPolicyViolation(
                "Döngü koruması: Aynı hata imzası tekrarlandı; körü körüne aynı yaklaşıma dönülmesi engellendi."
            )

        playbook_hint = None
        try:
            pb = await self.gateway.invoke("memory", "match_playbook", {"scenario": failure_evidence, "limit": 1})
            matches = pb.get("matches", [])
            if matches and matches[0].get("score", 0.0) >= 0.18:
                playbook_hint = matches[0]
        except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
            playbook_hint = None

        prior_steps: list[dict[str, Any]] = json.loads(record["steps_json"])
        revised_steps: list[dict[str, Any]] = []
        replan_num = replan_count + 1
        inserted_recovery = False
        for step in prior_steps:
            if step.get("step_id") == failed_step_id and not inserted_recovery:
                inserted_recovery = True
                recovery_title = (
                    f"Playbook telafi adımı ({playbook_hint['title']}): {playbook_hint['steps'][0]}"
                    if playbook_hint and playbook_hint.get("steps")
                    else f"Hata kanıtına göre ön koşul/veri doğrulaması ({failure_evidence[:90]})"
                )
                revised_steps.append({
                    "step_id": f"{failed_step_id}-diag-{replan_num}",
                    "title": recovery_title,
                    "risk_tier": "read",
                    "requires_approval": False,
                    "revised": True,
                })
                revised_steps.append({
                    **step,
                    "step_id": f"{failed_step_id}-retry-{replan_num}",
                    "title": f"[Revize #{replan_num}] {step.get('title', '')}",
                    "revised": True,
                })
            else:
                revised_steps.append(step)

        if not inserted_recovery:
            revised_steps.insert(
                0,
                {
                    "step_id": f"replan-{replan_num}-diag",
                    "title": f"Hata kanıtı analizi: {failure_evidence[:100]}",
                    "risk_tier": "read",
                    "requires_approval": False,
                    "revised": True,
                },
            )

        prior_signatures.append(normalized_sig)
        now = datetime.now(UTC).isoformat(timespec="seconds")

        def update_goal() -> None:
            with self._connection() as conn:
                conn.execute(
                    "UPDATE agentic_goals SET steps_json=?, replan_count=?, failure_signatures_json=?, updated_at=? WHERE goal_id=?",
                    (
                        json.dumps(revised_steps, ensure_ascii=False),
                        replan_num,
                        json.dumps(prior_signatures, ensure_ascii=False),
                        now,
                        goal_id,
                    ),
                )

        await run_thread(update_goal, logger)
        return {
            "goal_id": goal_id,
            "replan_count": replan_num,
            "max_replans": self.max_replans,
            "playbook_applied": playbook_hint["title"] if playbook_hint else None,
            "steps": revised_steps,
        }

    def _reject_queued_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Kuyruktaki eylemi reddetmek için approved=true gereklidir.")
        queue_id = str(payload.get("queue_id") or "").strip()
        reason = str(payload.get("reason") or "Kullanıcı tarafından reddedildi.").strip()[:500]
        if not queue_id:
            raise ValueError("queue_id zorunludur.")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            row = conn.execute(
                "SELECT status, target_plugin, target_action FROM agentic_approval_queue WHERE queue_id=? AND owner_user_id=?",
                (queue_id, uid),
            ).fetchone()
            if row is None:
                raise AgenticNotFoundError("Onay kuyruğu kaydı bulunamadı.")
            if row["status"] != "pending":
                return {"status": "already_processed", "queue_id": queue_id, "prior_status": row["status"]}
            conn.execute(
                "UPDATE agentic_approval_queue SET status='rejected', result_json=?, updated_at=? WHERE queue_id=? AND owner_user_id=?",
                (json.dumps({"rejected_reason": reason}, ensure_ascii=False), now, queue_id, uid),
            )
        return {
            "status": "rejected",
            "queue_id": queue_id,
            "target": f"{row['target_plugin']}.{row['target_action']}",
            "reason": reason,
        }

    def _register_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Zamanlanmış otonom görev eklemek için approved=true gereklidir.")
        name = str(payload.get("name") or "").strip()
        if not 1 <= len(name) <= 120:
            raise ValueError("name 1-120 karakter arasında olmalıdır.")
        interval_raw = payload.get("interval_seconds", 1800)
        if isinstance(interval_raw, bool) or not isinstance(interval_raw, int) or not 30 <= interval_raw <= 604_800:
            raise ValueError("interval_seconds 30 ile 604800 saniye arasında bir tam sayı olmalıdır.")
        target_plugin = str(payload.get("target_plugin") or "").strip()
        target_action = str(payload.get("target_action") or "").strip()
        if target_plugin == "agentic_core" and target_action in {"emit_event", "run_due_schedules"}:
            raise ValueError("Özyinelemeli döngüyü önlemek için bu eylem doğrudan zamanlanamaz.")
        plugins = {p["id"]: p["actions"] for p in self.gateway.list_plugins()}
        if target_plugin not in plugins or target_action not in plugins[target_plugin]:
            raise ValueError(f"Hedef eklenti/eylem bulunamadı: {target_plugin}.{target_action}")
        role = current_tenant_role()
        if role != "admin" and (
            target_plugin in ADMIN_ONLY_PLUGINS or (target_plugin, target_action) in ADMIN_ONLY_ACTIONS
        ):
            raise PluginPermissionDeniedError("Bu hedef eylem yönetici (admin) yetkisi gerektirir.")

        static_payload = payload.get("static_payload") or {}
        if not isinstance(static_payload, dict):
            raise TypeError("static_payload bir JSON nesnesi olmalıdır.")
        sanitized_payload = {k: v for k, v in static_payload.items() if k != "approved"}
        policy = classify_action_risk(target_plugin, target_action, public_web_mode=self._public_web_mode())
        if policy["blocked"]:
            raise AgenticPolicyViolation(policy["reason"])
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat(timespec="seconds")
        run_immediately = bool(payload.get("run_immediately", False))
        next_run = (now_dt if run_immediately else now_dt + timedelta(seconds=interval_raw)).isoformat(
            timespec="seconds"
        )
        schedule_id = f"sch-{uuid.uuid4().hex[:12]}"
        uid = current_tenant_user_id() or ""

        with self._connection() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM agentic_schedules WHERE owner_user_id=?", (uid,)
            ).fetchone()[0]
            if total >= self.max_schedules:
                raise ValueError(f"En fazla {self.max_schedules} zamanlanmış görev tanımlanabilir.")
            conn.execute(
                "INSERT INTO agentic_schedules "
                "(schedule_id, name, interval_seconds, target_plugin, target_action, static_payload_json, enabled, last_run_at, next_run_at, run_count, last_status, created_at, owner_user_id, owner_role) "
                "VALUES(?,?,?,?,?,?,1,'',?,0,'idle',?,?,?)",
                (
                    schedule_id,
                    name,
                    interval_raw,
                    target_plugin,
                    target_action,
                    json.dumps(sanitized_payload, ensure_ascii=False),
                    next_run,
                    now,
                    uid,
                    role,
                ),
            )
        return {
            "status": "registered",
            "schedule_id": schedule_id,
            "name": name,
            "interval_seconds": interval_raw,
            "target": f"{target_plugin}.{target_action}",
            "risk_tier": policy["risk_tier"],
            "will_require_approval_on_fire": policy["requires_user_approval"],
            "next_run_at": next_run,
        }

    def _list_schedules(self) -> dict[str, Any]:
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM agentic_schedules WHERE owner_user_id=? ORDER BY created_at DESC",
                (uid,),
            ).fetchall()
        return {
            "schedules": [
                {
                    "schedule_id": r["schedule_id"],
                    "name": r["name"],
                    "interval_seconds": r["interval_seconds"],
                    "target_plugin": r["target_plugin"],
                    "target_action": r["target_action"],
                    "static_payload": json.loads(r["static_payload_json"]),
                    "enabled": bool(r["enabled"]),
                    "last_run_at": r["last_run_at"],
                    "next_run_at": r["next_run_at"],
                    "run_count": r["run_count"],
                    "last_status": r["last_status"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        }

    def _toggle_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Zamanlanmış görevi değiştirmek için approved=true gereklidir.")
        schedule_id = str(payload.get("schedule_id") or "").strip()
        enabled = bool(payload.get("enabled", True))
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            updated = conn.execute(
                "UPDATE agentic_schedules SET enabled=? WHERE schedule_id=? AND owner_user_id=?",
                (1 if enabled else 0, schedule_id, uid),
            ).rowcount
        if not updated:
            raise AgenticNotFoundError("Zamanlanmış görev bulunamadı.")
        return {"status": "updated", "schedule_id": schedule_id, "enabled": enabled}

    def _delete_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Zamanlanmış görevi silmek için approved=true gereklidir.")
        schedule_id = str(payload.get("schedule_id") or "").strip()
        uid = current_tenant_user_id() or ""
        with self._connection() as conn:
            deleted = conn.execute(
                "DELETE FROM agentic_schedules WHERE schedule_id=? AND owner_user_id=?",
                (schedule_id, uid),
            ).rowcount
        if not deleted:
            raise AgenticNotFoundError("Zamanlanmış görev bulunamadı.")
        return {"status": "deleted", "schedule_id": schedule_id}

    async def _run_due_schedules(self, payload: dict[str, Any]) -> dict[str, Any]:
        force_id = str(payload.get("force_schedule_id") or "").strip()
        if force_id and payload.get("approved") is not True:
            raise AgenticApprovalRequired("Belirli bir zamanlanmış görevi zorla çalıştırmak için approved=true gereklidir.")
        caller_uid = current_tenant_user_id() or ""
        caller_role = current_tenant_role()
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat(timespec="seconds")

        def claim_due() -> list[dict[str, Any]]:
            with self._connection() as conn:
                if force_id:
                    rows = conn.execute(
                        "SELECT * FROM agentic_schedules WHERE schedule_id=? AND owner_user_id=?",
                        (force_id, caller_uid),
                    ).fetchall()
                    if not rows:
                        raise AgenticNotFoundError("Zamanlanmış görev bulunamadı.")
                elif caller_uid or caller_role != "admin":
                    rows = conn.execute(
                        "SELECT * FROM agentic_schedules WHERE enabled=1 AND next_run_at<=? AND owner_user_id=? ORDER BY next_run_at ASC LIMIT 25",
                        (now, caller_uid),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM agentic_schedules WHERE enabled=1 AND next_run_at<=? ORDER BY next_run_at ASC LIMIT 25",
                        (now,),
                    ).fetchall()
                claimed: list[dict[str, Any]] = []
                for r in rows:
                    nxt = (now_dt + timedelta(seconds=int(r["interval_seconds"]))).isoformat(timespec="seconds")
                    conn.execute(
                        "UPDATE agentic_schedules SET last_run_at=?, next_run_at=?, run_count=run_count+1, last_status='running' WHERE schedule_id=?",
                        (now, nxt, r["schedule_id"]),
                    )
                    claimed.append({**dict(r), "next_run_at": nxt})
                return claimed

        due_items = await run_thread(claim_due, logger)
        executed: list[dict[str, Any]] = []

        for item in due_items:
            sid = item["schedule_id"]
            tp = item["target_plugin"]
            ta = item["target_action"]
            act_payload = json.loads(item["static_payload_json"])
            act_payload.pop("approved", None)
            policy = classify_action_risk(tp, ta, public_web_mode=self._public_web_mode())
            status_label = "executed_auto"
            queue_id = ""

            if policy["blocked"]:
                status_label = "blocked_by_policy"
            elif policy["requires_user_approval"]:
                status_label = "queued_for_approval"
                queue_id = f"apq-{uuid.uuid4().hex[:12]}"

                def enqueue_sched(
                    qid: str = queue_id,
                    sched_id: str = sid,
                    p_id: str = tp,
                    a_id: str = ta,
                    pl: dict[str, Any] = act_payload,
                    o_uid: str = str(item.get("owner_user_id") or ""),
                    o_role: str = str(item.get("owner_role") or "admin"),
                ) -> None:
                    with self._connection() as conn:
                        conn.execute(
                            "INSERT INTO agentic_approval_queue "
                            "(queue_id, event_id, trigger_id, target_plugin, target_action, payload_json, status, result_json, created_at, updated_at, owner_user_id, owner_role) "
                            "VALUES(?,?,?,?,?,?,'pending','null',?,?,?,?)",
                            (
                                qid,
                                f"sched-{sched_id}",
                                sched_id,
                                p_id,
                                a_id,
                                json.dumps(pl, ensure_ascii=False),
                                now,
                                now,
                                o_uid,
                                o_role,
                            ),
                        )

                await run_thread(enqueue_sched, logger)
            else:
                try:
                    o_uid = str(item.get("owner_user_id") or "")
                    o_role = str(item.get("owner_role") or "admin")
                    if o_uid or o_role != "admin":
                        with tenant_scope(o_uid, role=o_role):
                            await self.gateway.invoke(tp, ta, act_payload)
                    else:
                        await self.gateway.invoke(tp, ta, act_payload)
                    status_label = "executed_auto"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Scheduled autonomous action %s.%s failed: %s", tp, ta, exc)
                    status_label = "failed"

            def persist_sched_status(sched_id: str = sid, st: str = status_label) -> None:
                with self._connection() as conn:
                    conn.execute("UPDATE agentic_schedules SET last_status=? WHERE schedule_id=?", (st, sched_id))

            await run_thread(persist_sched_status, logger)
            entry: dict[str, Any] = {
                "schedule_id": sid,
                "name": item["name"],
                "target": f"{tp}.{ta}",
                "status": status_label,
                "next_run_at": item["next_run_at"],
            }
            if queue_id:
                entry["queue_id"] = queue_id
            executed.append(entry)

        return {"checked_at": now, "due_count": len(executed), "results": executed}

    async def _scheduler_loop(self) -> None:
        while True:
            await asyncio.sleep(self._scheduler_tick_seconds)
            try:
                await self._run_due_schedules({})
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.debug("Agentic scheduler daemon tick error: %s", exc)

    async def _configure_scheduler_daemon(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgenticApprovalRequired("Zamanlayıcı arka plan servisini değiştirmek için approved=true gereklidir.")
        enabled = bool(payload.get("enabled", True))
        tick_raw = payload.get("tick_seconds", 30)
        if isinstance(tick_raw, bool) or not isinstance(tick_raw, int) or not 5 <= tick_raw <= 3600:
            raise ValueError("tick_seconds 5 ile 3600 saniye arasında olmalıdır.")
        self._scheduler_tick_seconds = tick_raw
        await self.stop_daemon()
        if enabled:
            self._scheduler_task = asyncio.create_task(self._scheduler_loop(), name="agentic-scheduler-daemon")
        return {
            "status": "running" if enabled else "stopped",
            "scheduler_daemon_running": bool(self._scheduler_task and not self._scheduler_task.done()),
            "tick_seconds": self._scheduler_tick_seconds,
        }

    async def stop_daemon(self) -> None:
        task = self._scheduler_task
        self._scheduler_task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
