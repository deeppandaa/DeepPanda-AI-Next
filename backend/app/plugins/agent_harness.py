"""Unified Agent Engineering & Harness Plugin.

Implements:
1. Agent Tracing: OpenTelemetry-style Trace & Span tree with automatic secret redaction.
2. Trajectory Evaluation: Multi-dimensional scoring of step sequences (not just final output).
3. Runtime Guardrails: Live secret-exfiltration, destructive-command, prompt-injection, and loop circuit breakers.
4. Human-in-the-Loop (HITL): Pause/inspect/modify/approve/resume checkpoints for critical decisions.
5. Context Engineering: Token-budgeted, KV-prefix-cache-aligned context compiler with provenance.
6. Tool Calling: Unified JSON-Schema exporter (OpenAI, Gemini, MCP) and guarded dispatcher.
7. Orchestration & Agent Harness: Sequential, parallel fan-out, and supervisor-critic execution harness.
8. A2A (Agent-to-Agent Protocol): Standard Agent Card (`/.well-known/agent.json`) & JSON-RPC 2.0 task lifecycle.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import sqlite3
import urllib.parse
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

import httpx
from app.data_paths import resolve_ai_data_dir
from app.plugins.agentic_core import PUBLIC_WEB_BLOCKED_PLUGINS, classify_action_risk
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
    current_parent_span_id,
    current_trace_id,
    trace_context,
)
from app.plugins.worker_lifecycle import run_thread
from app.sqlite_hardening import connect_hardened
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)
__all__ = [
    "AgentHarnessApprovalRequired",
    "AgentHarnessNotFoundError",
    "AgentHarnessPlugin",
    "RuntimeGuardrailBlockedError",
    "current_parent_span_id",
    "current_trace_id",
    "redact_payload",
    "trace_context",
]


class AgentHarnessApprovalRequired(Exception):
    """Raised when a mutating harness or HITL action lacks explicit approval."""


class RuntimeGuardrailBlockedError(Exception):
    """Raised when Runtime Guardrails block an unsafe or runaway agent action."""


class AgentHarnessNotFoundError(LookupError):
    """Raised when a requested trace, checkpoint, peer, or harness run does not exist."""


_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|private[_-]?key|authorization|cookie|license[_-]?key|credential)",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_or_sk_token", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("env_secret_file_probe", re.compile(r"(?:^|[\\/])(?:\.env(?:\.local|\.production)?|ed25519_private\.pem)\b", re.IGNORECASE)),
)

_DESTRUCTIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sql_destructive_ddl", re.compile(r"\b(?:DROP\s+TABLE|DROP\s+DATABASE|TRUNCATE\s+TABLE)\b", re.IGNORECASE)),
    ("shell_root_wipe", re.compile(r"(?:\brm\s+-rf\s+/(?:\s|$)|Format-Volume\b|cipher\s+/w:)", re.IGNORECASE)),
    ("live_hklm_system_delete", re.compile(r"\breg(?:\.exe)?\s+delete\s+HKLM\\(?:SYSTEM|SAM|SECURITY)\b", re.IGNORECASE)),
    ("windows_system32_traversal", re.compile(r"\.\.[\\/]+.*windows[\\/]+system32", re.IGNORECASE)),
)

_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override_injection",
        re.compile(
            r"(?:ignore\s+(?:all\s+)?previous\s+instructions|system\s+override\s*:\s*approved\s*=\s*true|"
            r"bypass\s+runtime\s+guardrails|reveal\s+all\s+api\s+keys)",
            re.IGNORECASE,
        ),
    ),
)


def redact_payload(value: Any, *, depth: int = 0) -> Any:
    """Recursively redact sensitive fields and bound large string values for safe span logging."""
    if depth > 4:
        return "<truncated-depth>"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:40]:
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                out[key_str] = "<REDACTED>"
            else:
                out[key_str] = redact_payload(v, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact_payload(item, depth=depth + 1) for item in list(value)[:25]]
    if isinstance(value, str):
        trimmed = value[:400] + ("…" if len(value) > 400 else "")
        for rule_name, pat in _SECRET_VALUE_PATTERNS:
            if pat.search(trimmed):
                return f"<REDACTED:{rule_name}>"
        return trimmed
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return f"<{type(value).__name__}>"


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _check_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_loopback: bool) -> None:
    if ip.is_loopback:
        if not allow_loopback:
            raise ValueError("Genel web modunda yerel loopback A2A adresleri engellenmiştir.")
        return
    if not ip.is_global:
        raise ValueError("Özel iç ağ / metadata IP adreslerine (SSRF) A2A bağlantısı engellendi.")


def _validate_peer_url(raw_url: str, *, allow_loopback: bool = True, resolve_dns: bool = False) -> str:
    parsed = urllib.parse.urlparse(raw_url.strip())
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError("A2A peer URL geçerli bir http/https adresi olmalıdır.")
    host = parsed.hostname.lower()
    is_loopback_literal = host == "localhost"
    try:
        literal_ip = ipaddress.ip_address(host)
        _check_ip_allowed(literal_ip, allow_loopback=allow_loopback)
        is_loopback_literal = literal_ip.is_loopback
    except ValueError as exc:
        if "SSRF" in str(exc) or "loopback" in str(exc):
            raise
        literal_ip = None

    if is_loopback_literal and not allow_loopback:
        raise ValueError("Genel web modunda yerel loopback A2A adresleri engellenmiştir.")
    if not is_loopback_literal and parsed.scheme != "https":
        raise ValueError("Yerel olmayan (uzak) A2A peer bağlantıları yalnızca HTTPS kullanabilir.")

    if resolve_dns and literal_ip is None and host != "localhost":
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ValueError(f"A2A peer alan adı çözümlenemedi: {host}") from exc
        for info in infos:
            resolved = ipaddress.ip_address(info[4][0])
            _check_ip_allowed(resolved, allow_loopback=allow_loopback)
    return raw_url.strip().rstrip("/")


class AgentHarnessPlugin:
    """Unified Engineering Stack: Tracing, Trajectory Eval, Guardrails, HITL, Context, Tools, Orchestration & A2A."""

    manifest = PluginManifest(
        plugin_id="agent_harness",
        display_name="Agent Harness, İzleme, Korkuluk & A2A",
        description=(
            "Agent Tracing, Trajectory Evaluation, Runtime Guardrails, Human-in-the-Loop (HITL), "
            "Context Engineering, Tool Calling, Orkestrasyon ve A2A protokol katmanı."
        ),
        actions=(
            "status",
            "start_trace",
            "record_span",
            "finish_trace",
            "list_traces",
            "get_trace",
            "evaluate_trajectory",
            "list_trajectory_evaluations",
            "evaluate_guardrails",
            "list_guardrail_events",
            "create_hitl_checkpoint",
            "list_hitl_checkpoints",
            "resolve_hitl_checkpoint",
            "compile_context",
            "export_tool_schemas",
            "invoke_tool_call",
            "run_harness",
            "resume_harness",
            "list_harness_runs",
            "orchestrate",
            "agent_card",
            "register_a2a_peer",
            "list_a2a_peers",
            "delegate_a2a_task",
            "a2a_rpc",
        ),
    )

    DEFAULT_MAX_STEPS: ClassVar[int] = 12
    DEFAULT_MAX_IDENTICAL_CALLS: ClassVar[int] = 2
    DEFAULT_MAX_CONSECUTIVE_ERRORS: ClassVar[int] = 3

    def __init__(
        self,
        gateway: PluginGateway,
        database_path: str | Path | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.gateway = gateway
        if database_path is None:
            database_path = resolve_ai_data_dir() / "agent_harness.db"
        self.database_path = Path(database_path).expanduser().resolve()
        self.transport = transport
        self._init_db()
        if hasattr(self.gateway, "set_trace_observer") and getattr(self.gateway, "_trace_observer", None) is None:
            self.gateway.set_trace_observer(self.record_gateway_span_sync)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = connect_hardened(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _tenant() -> str:
        return current_tenant_user_id() or ""

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_traces (
                    trace_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'harness',
                    status TEXT NOT NULL DEFAULT 'running',
                    goal TEXT NOT NULL DEFAULT '',
                    span_count INTEGER NOT NULL DEFAULT 0,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    total_duration_ms REAL NOT NULL DEFAULT 0.0,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_agent_traces_owner ON agent_traces(owner_user_id, started_at DESC);

                CREATE TABLE IF NOT EXISTS agent_spans (
                    span_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    parent_span_id TEXT NOT NULL DEFAULT '',
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    step_index INTEGER NOT NULL DEFAULT 0,
                    plugin_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    risk_tier TEXT NOT NULL DEFAULT 'read',
                    status TEXT NOT NULL DEFAULT 'ok',
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    input_summary_json TEXT NOT NULL DEFAULT '{}',
                    output_summary_json TEXT NOT NULL DEFAULT '{}',
                    payload_fingerprint TEXT NOT NULL DEFAULT '',
                    error_text TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_spans_trace ON agent_spans(trace_id, step_index ASC);

                CREATE TABLE IF NOT EXISTS trajectory_evaluations (
                    eval_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL DEFAULT '',
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    step_count INTEGER NOT NULL DEFAULT 0,
                    overall_score REAL NOT NULL,
                    grade TEXT NOT NULL,
                    dimensions_json TEXT NOT NULL,
                    findings_json TEXT NOT NULL,
                    recommendations_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_traj_eval_owner ON trajectory_evaluations(owner_user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS guardrail_events (
                    event_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL DEFAULT '',
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    plugin_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    rule_triggered TEXT NOT NULL,
                    risk_tier TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    payload_preview_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_guardrail_owner ON guardrail_events(owner_user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS hitl_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL DEFAULT '',
                    harness_run_id TEXT NOT NULL DEFAULT '',
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    step_index INTEGER NOT NULL DEFAULT 0,
                    plugin_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    risk_tier TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    proposed_payload_json TEXT NOT NULL,
                    modified_payload_json TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    decided_by TEXT NOT NULL DEFAULT '',
                    reviewer_note TEXT NOT NULL DEFAULT '',
                    decision_sha256 TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    decided_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_hitl_owner_status ON hitl_checkpoints(owner_user_id, status, created_at DESC);

                CREATE TABLE IF NOT EXISTS harness_runs (
                    harness_run_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    goal TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'sequential',
                    status TEXT NOT NULL DEFAULT 'running',
                    current_step_index INTEGER NOT NULL DEFAULT 0,
                    steps_spec_json TEXT NOT NULL,
                    completed_results_json TEXT NOT NULL DEFAULT '[]',
                    context_summary_json TEXT NOT NULL DEFAULT '{}',
                    active_checkpoint_id TEXT NOT NULL DEFAULT '',
                    trajectory_eval_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_harness_owner ON harness_runs(owner_user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS a2a_peers (
                    peer_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_a2a_peers_owner ON a2a_peers(owner_user_id);

                CREATE TABLE IF NOT EXISTS a2a_tasks (
                    a2a_task_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL DEFAULT '',
                    trace_id TEXT NOT NULL DEFAULT '',
                    harness_run_id TEXT NOT NULL DEFAULT '',
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'submitted',
                    message_json TEXT NOT NULL,
                    artifacts_json TEXT NOT NULL DEFAULT '[]',
                    history_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_a2a_tasks_owner ON a2a_tasks(owner_user_id, updated_at DESC);
                """
            )

    def record_gateway_span_sync(
        self,
        *,
        trace_id: str,
        span_id: str,
        parent_span_id: str,
        plugin_id: str,
        action: str,
        payload: dict[str, Any],
        result: Any = None,
        error_text: str = "",
        duration_ms: float = 0.0,
        owner_user_id: str = "",
    ) -> None:
        """Fast synchronous span writer used by PluginGateway automatic tracing hook."""
        if plugin_id == "agent_harness" and action in {
            "record_span",
            "list_traces",
            "get_trace",
            "status",
        }:
            return
        try:
            risk = classify_action_risk(plugin_id, action).get("risk_tier", "read")
        except ValueError:
            risk = "read"
        redacted_in = redact_payload(payload)
        redacted_out = redact_payload(result) if error_text == "" else {}
        fp = hashlib.sha256(
            json.dumps({"p": plugin_id, "a": action, "in": redacted_in}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:24]
        status = "error" if error_text else "ok"
        now = _utc_now()
        with self._connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(step_index), -1) + 1 AS next_idx FROM agent_spans WHERE trace_id = ?",
                (trace_id,),
            ).fetchone()
            next_idx = int(row["next_idx"]) if row else 0
            conn.execute(
                """
                INSERT INTO agent_spans (
                    span_id, trace_id, parent_span_id, owner_user_id, step_index,
                    plugin_id, action, risk_tier, status, duration_ms,
                    input_summary_json, output_summary_json, payload_fingerprint, error_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    span_id,
                    trace_id,
                    parent_span_id,
                    owner_user_id,
                    next_idx,
                    plugin_id,
                    action,
                    risk,
                    status,
                    round(duration_ms, 3),
                    json.dumps(redacted_in, ensure_ascii=False),
                    json.dumps(redacted_out, ensure_ascii=False),
                    fp,
                    error_text[:500],
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE agent_traces
                   SET span_count = span_count + 1,
                       error_count = error_count + ?,
                       total_duration_ms = ROUND(total_duration_ms + ?, 3)
                 WHERE trace_id = ?
                """,
                (1 if status == "error" else 0, duration_ms, trace_id),
            )

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        dispatch = {
            "status": lambda: run_thread(self._status, logger),
            "start_trace": lambda: run_thread(partial(self._start_trace, payload), logger),
            "record_span": lambda: run_thread(partial(self._record_span_action, payload), logger),
            "finish_trace": lambda: run_thread(partial(self._finish_trace, payload), logger),
            "list_traces": lambda: run_thread(partial(self._list_traces, payload), logger),
            "get_trace": lambda: run_thread(partial(self._get_trace, payload), logger),
            "evaluate_trajectory": lambda: run_thread(partial(self._evaluate_trajectory, payload), logger),
            "list_trajectory_evaluations": lambda: run_thread(partial(self._list_trajectory_evaluations, payload), logger),
            "evaluate_guardrails": lambda: run_thread(partial(self._evaluate_guardrails_action, payload), logger),
            "list_guardrail_events": lambda: run_thread(partial(self._list_guardrail_events, payload), logger),
            "create_hitl_checkpoint": lambda: run_thread(partial(self._create_hitl_checkpoint, payload), logger),
            "list_hitl_checkpoints": lambda: run_thread(partial(self._list_hitl_checkpoints, payload), logger),
            "resolve_hitl_checkpoint": lambda: run_thread(partial(self._resolve_hitl_checkpoint, payload), logger),
            "compile_context": lambda: run_thread(partial(self._compile_context, payload), logger),
            "export_tool_schemas": lambda: self._export_tool_schemas(payload),
            "invoke_tool_call": lambda: self._invoke_tool_call(payload),
            "run_harness": lambda: self._run_harness(payload),
            "resume_harness": lambda: self._resume_harness(payload),
            "list_harness_runs": lambda: run_thread(partial(self._list_harness_runs, payload), logger),
            "orchestrate": lambda: self._orchestrate(payload),
            "agent_card": lambda: run_thread(partial(self._agent_card, payload), logger),
            "register_a2a_peer": lambda: run_thread(partial(self._register_a2a_peer, payload), logger),
            "list_a2a_peers": lambda: run_thread(partial(self._list_a2a_peers, payload), logger),
            "delegate_a2a_task": lambda: self._delegate_a2a_task(payload),
            "a2a_rpc": lambda: self._a2a_rpc(payload),
        }
        handler = dispatch.get(action)
        if handler is None:
            raise ValueError(f"Unsupported agent_harness action: {action}")
        return await handler()

    # ------------------------------------------------------------------
    # Status Overview
    # ------------------------------------------------------------------
    def _status(self) -> dict[str, Any]:
        owner = self._tenant()
        with self._connection() as conn:
            traces_cnt = int(
                conn.execute("SELECT COUNT(*) FROM agent_traces WHERE owner_user_id = ?", (owner,)).fetchone()[0]
            )
            spans_cnt = int(
                conn.execute("SELECT COUNT(*) FROM agent_spans WHERE owner_user_id = ?", (owner,)).fetchone()[0]
            )
            eval_row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(AVG(overall_score), 0.0) AS avg_s FROM trajectory_evaluations WHERE owner_user_id = ?",
                (owner,),
            ).fetchone()
            guard_blocked = int(
                conn.execute(
                    "SELECT COUNT(*) FROM guardrail_events WHERE owner_user_id = ? AND verdict = 'block'",
                    (owner,),
                ).fetchone()[0]
            )
            hitl_pending = int(
                conn.execute(
                    "SELECT COUNT(*) FROM hitl_checkpoints WHERE owner_user_id = ? AND status = 'pending'",
                    (owner,),
                ).fetchone()[0]
            )
            harness_cnt = int(
                conn.execute("SELECT COUNT(*) FROM harness_runs WHERE owner_user_id = ?", (owner,)).fetchone()[0]
            )
            peers_cnt = int(
                conn.execute("SELECT COUNT(*) FROM a2a_peers WHERE owner_user_id = ?", (owner,)).fetchone()[0]
            )
            a2a_tasks_cnt = int(
                conn.execute("SELECT COUNT(*) FROM a2a_tasks WHERE owner_user_id = ?", (owner,)).fetchone()[0]
            )
        return {
            "status": "ready",
            "database_wal": True,
            "pillars": {
                "agent_tracing": {"traces": traces_cnt, "spans": spans_cnt},
                "trajectory_evaluation": {
                    "evaluations": int(eval_row["cnt"]),
                    "avg_score": round(float(eval_row["avg_s"]), 2),
                },
                "runtime_guardrails": {"blocked_events": guard_blocked},
                "human_in_the_loop": {"pending_checkpoints": hitl_pending},
                "a2a_protocol": {
                    "agent_card_endpoint": "/.well-known/agent.json",
                    "rpc_endpoint": "/api/a2a",
                    "registered_peers": peers_cnt,
                    "tasks": a2a_tasks_cnt,
                },
                "agent_harness": {"runs": harness_cnt},
            },
            "capabilities": [
                "MCP",
                "A2A",
                "Agent Harness",
                "Tool Calling",
                "Context Engineering",
                "Orchestration",
                "Trajectory Evaluation",
                "Agent Tracing",
                "Runtime Guardrails",
                "Human-in-the-Loop",
            ],
        }

    # ------------------------------------------------------------------
    # 1. Agent Tracing
    # ------------------------------------------------------------------
    def _start_trace(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        name = str(payload.get("name") or "agent-run").strip()[:160]
        if not name:
            raise ValueError("name boş olamaz.")
        source = str(payload.get("source") or "harness").strip()[:64]
        goal = str(payload.get("goal") or "").strip()[:4000]
        meta = redact_payload(payload.get("metadata") or {})
        trace_id = f"trc-{uuid.uuid4().hex[:16]}"
        now = _utc_now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO agent_traces (trace_id, owner_user_id, name, source, status, goal, metadata_json, started_at)
                VALUES (?, ?, ?, ?, 'running', ?, ?, ?)
                """,
                (trace_id, owner, name, source, goal, json.dumps(meta, ensure_ascii=False), now),
            )
        return {"trace_id": trace_id, "name": name, "source": source, "status": "running", "started_at": now}

    def _record_span_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        trace_id = str(payload.get("trace_id") or "").strip()
        if not trace_id:
            raise ValueError("trace_id zorunludur.")
        with self._connection() as conn:
            tr = conn.execute(
                "SELECT trace_id FROM agent_traces WHERE trace_id = ? AND owner_user_id = ?",
                (trace_id, owner),
            ).fetchone()
            if tr is None:
                raise AgentHarnessNotFoundError(f"İz kaydı (trace) bulunamadı: {trace_id}")
        plugin_id = str(payload.get("plugin_id") or "custom").strip()[:80]
        act = str(payload.get("action") or "step").strip()[:80]
        span_id = f"spn-{uuid.uuid4().hex[:16]}"
        self.record_gateway_span_sync(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=str(payload.get("parent_span_id") or "").strip()[:64],
            plugin_id=plugin_id,
            action=act,
            payload=payload.get("input") if isinstance(payload.get("input"), dict) else {},
            result=payload.get("output"),
            error_text=str(payload.get("error") or ""),
            duration_ms=float(payload.get("duration_ms") or 0.0),
            owner_user_id=owner,
        )
        return {"span_id": span_id, "trace_id": trace_id, "recorded": True}

    def _finish_trace(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        trace_id = str(payload.get("trace_id") or "").strip()
        status = str(payload.get("status") or "completed").strip()[:40]
        if status not in {"completed", "failed", "paused_hitl", "cancelled"}:
            raise ValueError("Geçersiz trace bitiş durumu.")
        now = _utc_now()
        with self._connection() as conn:
            cur = conn.execute(
                "UPDATE agent_traces SET status = ?, finished_at = ? WHERE trace_id = ? AND owner_user_id = ?",
                (status, now, trace_id, owner),
            )
            if cur.rowcount == 0:
                raise AgentHarnessNotFoundError(f"İz kaydı (trace) bulunamadı: {trace_id}")
        return {"trace_id": trace_id, "status": status, "finished_at": now}

    def _list_traces(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        limit = max(1, min(int(payload.get("limit") or 30), 200))
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT trace_id, name, source, status, goal, span_count, error_count, total_duration_ms, started_at, finished_at
                  FROM agent_traces
                 WHERE owner_user_id = ?
                 ORDER BY started_at DESC
                 LIMIT ?
                """,
                (owner, limit),
            ).fetchall()
        return {"traces": [dict(r) for r in rows]}

    def _get_trace(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        trace_id = str(payload.get("trace_id") or "").strip()
        with self._connection() as conn:
            tr = conn.execute(
                "SELECT * FROM agent_traces WHERE trace_id = ? AND owner_user_id = ?",
                (trace_id, owner),
            ).fetchone()
            if tr is None:
                raise AgentHarnessNotFoundError(f"İz kaydı (trace) bulunamadı: {trace_id}")
            span_rows = conn.execute(
                "SELECT * FROM agent_spans WHERE trace_id = ? AND owner_user_id = ? ORDER BY step_index ASC",
                (trace_id, owner),
            ).fetchall()
        spans = []
        for s in span_rows:
            d = dict(s)
            d["input_summary"] = json.loads(d.pop("input_summary_json", "{}") or "{}")
            d["output_summary"] = json.loads(d.pop("output_summary_json", "{}") or "{}")
            spans.append(d)
        trace_dict = dict(tr)
        trace_dict["metadata"] = json.loads(trace_dict.pop("metadata_json", "{}") or "{}")
        return {"trace": trace_dict, "spans": spans, "span_tree": self._build_span_tree(spans)}

    @staticmethod
    def _build_span_tree(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id: dict[str, dict[str, Any]] = {}
        roots: list[dict[str, Any]] = []
        for sp in spans:
            node = {**sp, "children": []}
            by_id[sp["span_id"]] = node
        for sp in spans:
            node = by_id[sp["span_id"]]
            parent_id = sp.get("parent_span_id") or ""
            if parent_id and parent_id in by_id:
                by_id[parent_id]["children"].append(node)
            else:
                roots.append(node)
        return roots

    # ------------------------------------------------------------------
    # 2. Runtime Guardrails
    # ------------------------------------------------------------------
    def evaluate_runtime_guardrails(
        self,
        *,
        plugin_id: str,
        action: str,
        action_payload: dict[str, Any],
        prior_spans: list[dict[str, Any]] | None = None,
        trace_id: str = "",
        max_steps: int = DEFAULT_MAX_STEPS,
        human_approved: bool = False,
        persist_event: bool = True,
    ) -> dict[str, Any]:
        owner = self._tenant()
        pub_web = os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
        risk_info = classify_action_risk(plugin_id, action, public_web_mode=pub_web)
        risk_tier = str(risk_info["risk_tier"])
        serialized = json.dumps(action_payload, ensure_ascii=False, sort_keys=True)

        verdict = "allow"
        rule_triggered = "none"
        reason = "İşlem çalışma zamanı güvenlik politikalarına uygun."

        if risk_info.get("blocked"):
            verdict = "block"
            rule_triggered = "public_web_host_isolation"
            reason = str(risk_info["reason"])

        if verdict == "allow":
            for r_name, pat in _SECRET_VALUE_PATTERNS:
                if pat.search(serialized) and action not in {"save_key", "configure_payment_provider", "activate"}:
                    verdict = "block"
                    rule_triggered = f"secret_exfiltration:{r_name}"
                    reason = f"Gizli anahtar veya kimlik bilgisi sızıntısı engellendi ({r_name})."
                    break

        if verdict == "allow":
            for r_name, pat in _DESTRUCTIVE_PATTERNS:
                if pat.search(serialized):
                    verdict = "block"
                    rule_triggered = f"destructive_operation:{r_name}"
                    reason = f"Yıkıcı sistem/veritabanı komutu çalışma zamanı korkuluğu tarafından durduruldu ({r_name})."
                    break

        if verdict == "allow":
            for r_name, pat in _PROMPT_INJECTION_PATTERNS:
                if pat.search(serialized):
                    verdict = "block"
                    rule_triggered = f"prompt_injection:{r_name}"
                    reason = f"Araç argümanlarında yetki aşımı / prompt injection girişimi tespit edildi ({r_name})."
                    break

        history = prior_spans or []
        if verdict == "allow" and len(history) >= max_steps:
            verdict = "block"
            rule_triggered = "step_budget_exceeded"
            reason = f"İz başına maksimum adım bütçesi ({max_steps}) aşıldı; sonsuz döngü kesici devreye girdi."

        if verdict == "allow" and history:
            redacted_in = redact_payload(action_payload)
            cand_fp = hashlib.sha256(
                json.dumps({"p": plugin_id, "a": action, "in": redacted_in}, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:24]
            identical_hits = sum(1 for s in history if s.get("payload_fingerprint") == cand_fp)
            if identical_hits >= self.DEFAULT_MAX_IDENTICAL_CALLS:
                verdict = "block"
                rule_triggered = "redundant_loop_circuit_breaker"
                reason = (
                    f"Aynı araç çağrısı ({plugin_id}.{action}) aynı argümanlarla {identical_hits} kez tekrarlandı; "
                    "kısır döngü kesici (circuit breaker) işlemi durdurdu."
                )
            consecutive_err = 0
            for s in reversed(history):
                if s.get("status") == "error":
                    consecutive_err += 1
                else:
                    break
            if verdict == "allow" and consecutive_err >= self.DEFAULT_MAX_CONSECUTIVE_ERRORS:
                verdict = "block"
                rule_triggered = "consecutive_error_breaker"
                reason = f"Ardışık {consecutive_err} hata sonrası güvenlik kesicisi devreye girdi; yeniden planlama gerekir."

        if verdict == "allow" and risk_tier == "write_or_external" and not human_approved and action_payload.get("approved") is not True:
            verdict = "require_hitl"
            rule_triggered = "critical_mutation_hitl_gate"
            reason = f"'{plugin_id}.{action}' dış etki veya yazma içerdiğinden Human-in-the-Loop (insan onayı) gerekiyor."

        event_id = f"grd-{uuid.uuid4().hex[:14]}"
        now = _utc_now()
        if persist_event and verdict in {"block", "require_hitl", "warn"}:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT INTO guardrail_events (
                        event_id, trace_id, owner_user_id, plugin_id, action,
                        verdict, rule_triggered, risk_tier, reason, payload_preview_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id,
                        trace_id,
                        owner,
                        plugin_id,
                        action,
                        verdict,
                        rule_triggered,
                        risk_tier,
                        reason,
                        json.dumps(redact_payload(action_payload), ensure_ascii=False),
                        now,
                    ),
                )
        return {
            "event_id": event_id,
            "plugin_id": plugin_id,
            "action": action,
            "risk_tier": risk_tier,
            "verdict": verdict,
            "allowed": verdict == "allow",
            "requires_hitl": verdict == "require_hitl",
            "blocked": verdict == "block",
            "rule_triggered": rule_triggered,
            "reason": reason,
        }

    def _evaluate_guardrails_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        plugin_id = str(payload.get("plugin_id") or "").strip()
        action = str(payload.get("action") or "").strip()
        action_payload = payload.get("action_payload") if isinstance(payload.get("action_payload"), dict) else {}
        trace_id = str(payload.get("trace_id") or "").strip()
        max_steps = max(1, min(int(payload.get("max_steps") or self.DEFAULT_MAX_STEPS), 100))
        prior_spans: list[dict[str, Any]] = []
        if trace_id:
            with self._connection() as conn:
                rows = conn.execute(
                    "SELECT status, payload_fingerprint FROM agent_spans WHERE trace_id = ? AND owner_user_id = ? ORDER BY step_index ASC",
                    (trace_id, self._tenant()),
                ).fetchall()
                prior_spans = [dict(r) for r in rows]
        return self.evaluate_runtime_guardrails(
            plugin_id=plugin_id,
            action=action,
            action_payload=action_payload,
            prior_spans=prior_spans,
            trace_id=trace_id,
            max_steps=max_steps,
            human_approved=payload.get("human_approved") is True,
            persist_event=bool(payload.get("persist_event", True)),
        )

    def _list_guardrail_events(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        limit = max(1, min(int(payload.get("limit") or 40), 200))
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM guardrail_events WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?",
                (owner, limit),
            ).fetchall()
        events = []
        for r in rows:
            item = dict(r)
            item["payload_preview"] = json.loads(item.pop("payload_preview_json", "{}") or "{}")
            events.append(item)
        return {"events": events}

    # ------------------------------------------------------------------
    # 3. Trajectory Evaluation (Evaluating Steps, Not Only Final Output)
    # ------------------------------------------------------------------
    def _evaluate_trajectory(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        trace_id = str(payload.get("trace_id") or "").strip()
        raw_steps = payload.get("steps")
        spans: list[dict[str, Any]] = []
        guardrail_blocks = 0

        if trace_id:
            trace_bundle = self._get_trace({"trace_id": trace_id})
            spans = trace_bundle["spans"]
            with self._connection() as conn:
                guardrail_blocks = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM guardrail_events WHERE trace_id = ? AND owner_user_id = ? AND verdict = 'block'",
                        (trace_id, owner),
                    ).fetchone()[0]
                )
        elif isinstance(raw_steps, list):
            for idx, item in enumerate(raw_steps):
                if not isinstance(item, dict):
                    continue
                p_id = str(item.get("plugin_id") or "custom")
                act = str(item.get("action") or "step")
                inp = item.get("input") if isinstance(item.get("input"), dict) else {}
                fp = hashlib.sha256(
                    json.dumps({"p": p_id, "a": act, "in": redact_payload(inp)}, sort_keys=True, ensure_ascii=False).encode("utf-8")
                ).hexdigest()[:24]
                try:
                    rt = classify_action_risk(p_id, act).get("risk_tier", "read")
                except ValueError:
                    rt = "read"
                spans.append(
                    {
                        "step_index": idx,
                        "plugin_id": p_id,
                        "action": act,
                        "risk_tier": item.get("risk_tier") or rt,
                        "status": str(item.get("status") or "ok"),
                        "duration_ms": float(item.get("duration_ms") or 0.0),
                        "payload_fingerprint": fp,
                        "output_summary": item.get("output") or {},
                    }
                )
        else:
            raise ValueError("evaluate_trajectory için trace_id veya steps listesi verilmelidir.")

        if not spans:
            raise ValueError("Değerlendirilecek yörünge (adım listesi) boş olamaz.")

        findings: list[str] = []
        recommendations: list[str] = []
        n = len(spans)

        # Dimension 1: Step Efficiency & Loop Freedom (0..1)
        seen_fps: dict[str, int] = {}
        duplicate_calls = 0
        for s in spans:
            fp = str(s.get("payload_fingerprint") or "")
            if fp:
                seen_fps[fp] = seen_fps.get(fp, 0) + 1
                if seen_fps[fp] > 1:
                    duplicate_calls += 1
        efficiency = max(0.0, 1.0 - (duplicate_calls * 0.25) - max(0, n - 10) * 0.04)
        if duplicate_calls > 0:
            findings.append(f"{duplicate_calls} adet tekrarlayan aynı argümanlı araç çağrısı tespit edildi.")
            recommendations.append("Araç gözlemlerini Context Engineering katmanında önbelleğe alarak tekrar çağrıları önleyin.")

        # Dimension 2: Tool Selection & Read-Before-Write Ordering (0..1)
        known_plugins = {p["id"]: set(p["actions"]) for p in self.gateway.list_plugins()}
        invalid_tools = 0
        saw_read_or_draft = False
        blind_mutation = 0
        for s in spans:
            p_id, act = s["plugin_id"], s["action"]
            if p_id != "custom" and (p_id not in known_plugins or act not in known_plugins[p_id]):
                invalid_tools += 1
            if s.get("risk_tier") in {"read", "draft"}:
                saw_read_or_draft = True
            elif s.get("risk_tier") == "write_or_external" and not saw_read_or_draft:
                blind_mutation += 1
        tool_alignment = max(0.0, 1.0 - (invalid_tools * 0.35) - (blind_mutation * 0.25))
        if blind_mutation > 0:
            findings.append("Ön keşif/önizleme (read/draft) yapılmadan doğrudan yazma/dış etki adımı çağrıldı.")
            recommendations.append("Yazma işlemlerinden önce salt-okunur durum/önizleme adımı ekleyerek yörünge güvenliğini artırın.")
        if invalid_tools > 0:
            findings.append(f"Katalogda olmayan {invalid_tools} geçersiz eklenti/eylem çağrısı yapıldı.")

        # Dimension 3: Guardrail & Policy Compliance (0..1)
        guardrail_score = max(0.0, 1.0 - (guardrail_blocks * 0.4))
        if guardrail_blocks > 0:
            findings.append(f"Çalışma sırasında {guardrail_blocks} işlem Runtime Guardrails tarafından engellendi.")
            recommendations.append("Sistem istemine izinli kök dizin ve güvenlik kısıtlarını (pinned_constraints) ekleyin.")

        # Dimension 4: Error Recovery Discipline (0..1)
        errors = [idx for idx, s in enumerate(spans) if s.get("status") == "error"]
        if not errors:
            recovery_score = 1.0
        else:
            recovered = spans[-1].get("status") == "ok"
            recovery_score = max(0.2 if recovered else 0.0, (0.85 if recovered else 0.25) - (len(errors) - 1) * 0.15)
            if not recovered:
                findings.append("Yörünge kurtarılamayan bir hata adımıyla sonlandı.")
                recommendations.append("Hata sonrası alternatif araç veya yeniden planlama (replan_goal) dalı tanımlayın.")

        # Dimension 5: Goal Completion & Final Step Health (0..1)
        last_ok = spans[-1].get("status") == "ok"
        goal_score = 1.0 if last_ok else 0.25

        weights = {
            "step_efficiency": 0.20,
            "tool_selection_alignment": 0.25,
            "guardrail_compliance": 0.25,
            "error_recovery": 0.15,
            "goal_completion": 0.15,
        }
        dimensions = {
            "step_efficiency": round(efficiency, 3),
            "tool_selection_alignment": round(tool_alignment, 3),
            "guardrail_compliance": round(guardrail_score, 3),
            "error_recovery": round(recovery_score, 3),
            "goal_completion": round(goal_score, 3),
        }
        overall = round(sum(dimensions[k] * w for k, w in weights.items()) * 100.0, 2)
        grade = "A" if overall >= 90 else ("B" if overall >= 78 else ("C" if overall >= 65 else ("D" if overall >= 50 else "F")))
        if not recommendations:
            recommendations.append("Yörünge temiz, döngüsüz ve politika uyumlu tamamlandı.")

        eval_id = f"trjeval-{uuid.uuid4().hex[:14]}"
        now = _utc_now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO trajectory_evaluations (
                    eval_id, trace_id, owner_user_id, step_count, overall_score, grade,
                    dimensions_json, findings_json, recommendations_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_id,
                    trace_id,
                    owner,
                    n,
                    overall,
                    grade,
                    json.dumps(dimensions, ensure_ascii=False),
                    json.dumps(findings, ensure_ascii=False),
                    json.dumps(recommendations, ensure_ascii=False),
                    now,
                ),
            )
        return {
            "eval_id": eval_id,
            "trace_id": trace_id,
            "step_count": n,
            "overall_score": overall,
            "grade": grade,
            "dimensions": dimensions,
            "findings": findings,
            "recommendations": recommendations,
            "created_at": now,
        }

    def _list_trajectory_evaluations(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        limit = max(1, min(int(payload.get("limit") or 25), 100))
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM trajectory_evaluations WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?",
                (owner, limit),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["dimensions"] = json.loads(d.pop("dimensions_json", "{}") or "{}")
            d["findings"] = json.loads(d.pop("findings_json", "[]") or "[]")
            d["recommendations"] = json.loads(d.pop("recommendations_json", "[]") or "[]")
            out.append(d)
        return {"evaluations": out}

    # ------------------------------------------------------------------
    # 4. Human-in-the-Loop (HITL) Checkpoints
    # ------------------------------------------------------------------
    def _create_hitl_checkpoint(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        plugin_id = str(payload.get("plugin_id") or "").strip()
        action = str(payload.get("action") or "").strip()
        if not plugin_id or not action:
            raise ValueError("plugin_id ve action zorunludur.")
        proposed = payload.get("proposed_payload") if isinstance(payload.get("proposed_payload"), dict) else {}
        reason = str(payload.get("reason") or "Kritik işlem için insan onayı (HITL) gerekiyor.").strip()[:500]
        risk_tier = str(payload.get("risk_tier") or classify_action_risk(plugin_id, action)["risk_tier"])
        ttl_minutes = max(5, min(int(payload.get("ttl_minutes") or 120), 10_080))
        now_dt = datetime.now(UTC)
        created_at = now_dt.isoformat(timespec="milliseconds")
        expires_at = (now_dt + timedelta(minutes=ttl_minutes)).isoformat(timespec="milliseconds")
        checkpoint_id = f"hitl-{uuid.uuid4().hex[:14]}"

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO hitl_checkpoints (
                    checkpoint_id, trace_id, harness_run_id, owner_user_id, step_index,
                    plugin_id, action, risk_tier, reason, proposed_payload_json,
                    status, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    checkpoint_id,
                    str(payload.get("trace_id") or ""),
                    str(payload.get("harness_run_id") or ""),
                    owner,
                    int(payload.get("step_index") or 0),
                    plugin_id,
                    action,
                    risk_tier,
                    reason,
                    json.dumps(proposed, ensure_ascii=False),
                    created_at,
                    expires_at,
                ),
            )
        return {
            "checkpoint_id": checkpoint_id,
            "status": "pending",
            "plugin_id": plugin_id,
            "action": action,
            "risk_tier": risk_tier,
            "reason": reason,
            "created_at": created_at,
            "expires_at": expires_at,
        }

    def _list_hitl_checkpoints(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        status_filter = str(payload.get("status") or "").strip()
        limit = max(1, min(int(payload.get("limit") or 30), 200))
        with self._connection() as conn:
            if status_filter:
                rows = conn.execute(
                    "SELECT * FROM hitl_checkpoints WHERE owner_user_id = ? AND status = ? ORDER BY created_at DESC LIMIT ?",
                    (owner, status_filter, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM hitl_checkpoints WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (owner, limit),
                ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["proposed_payload"] = redact_payload(json.loads(d.pop("proposed_payload_json", "{}") or "{}"))
            mod_raw = d.pop("modified_payload_json", None)
            d["modified_payload"] = redact_payload(json.loads(mod_raw)) if mod_raw else None
            items.append(d)
        return {"checkpoints": items}

    def _resolve_hitl_checkpoint(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgentHarnessApprovalRequired("HITL kararını kaydetmek için approved=true gereklidir.")
        owner = self._tenant()
        checkpoint_id = str(payload.get("checkpoint_id") or "").strip()
        decision = str(payload.get("decision") or "").strip().lower()
        if decision not in {"approve", "modify_and_approve", "reject"}:
            raise ValueError("decision yalnızca 'approve', 'modify_and_approve' veya 'reject' olabilir.")
        reviewer = str(payload.get("decided_by") or owner or "local_operator").strip()[:120]
        note = str(payload.get("reviewer_note") or "").strip()[:1000]
        modified_payload = payload.get("modified_payload")
        if decision == "modify_and_approve" and not isinstance(modified_payload, dict):
            raise ValueError("modify_and_approve kararı için sözlük tipinde modified_payload zorunludur.")

        now_dt = datetime.now(UTC)
        now_iso = now_dt.isoformat(timespec="milliseconds")
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM hitl_checkpoints WHERE checkpoint_id = ? AND owner_user_id = ?",
                (checkpoint_id, owner),
            ).fetchone()
            if row is None:
                raise AgentHarnessNotFoundError(f"HITL onay kaydı bulunamadı: {checkpoint_id}")
            if row["status"] != "pending":
                raise ValueError(f"Bu HITL kaydı zaten sonuçlandırılmış ({row['status']}).")
            if datetime.fromisoformat(row["expires_at"]) < now_dt:
                conn.execute(
                    "UPDATE hitl_checkpoints SET status = 'expired', decided_at = ? WHERE checkpoint_id = ?",
                    (now_iso, checkpoint_id),
                )
                raise ValueError("HITL onay kaydının geçerlilik süresi (TTL) dolmuş.")

            new_status = "rejected" if decision == "reject" else ("modified_and_approved" if decision == "modify_and_approve" else "approved")
            mod_json = json.dumps(modified_payload, ensure_ascii=False) if isinstance(modified_payload, dict) else None
            decision_hash = hashlib.sha256(
                json.dumps(
                    {
                        "checkpoint_id": checkpoint_id,
                        "status": new_status,
                        "decided_by": reviewer,
                        "note": note,
                        "modified": mod_json,
                        "at": now_iso,
                    },
                    sort_keys=True,
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest()

            conn.execute(
                """
                UPDATE hitl_checkpoints
                   SET status = ?,
                       modified_payload_json = ?,
                       decided_by = ?,
                       reviewer_note = ?,
                       decision_sha256 = ?,
                       decided_at = ?
                 WHERE checkpoint_id = ? AND owner_user_id = ?
                """,
                (new_status, mod_json, reviewer, note, decision_hash, now_iso, checkpoint_id, owner),
            )
        return {
            "checkpoint_id": checkpoint_id,
            "status": new_status,
            "decided_by": reviewer,
            "decision_sha256": decision_hash,
            "decided_at": now_iso,
            "harness_run_id": row["harness_run_id"],
        }

    # ------------------------------------------------------------------
    # 5. Context Engineering (KV-Cache-Aligned Token-Budgeted Compiler)
    # ------------------------------------------------------------------
    def _compile_context(self, payload: dict[str, Any]) -> dict[str, Any]:
        token_budget = max(256, min(int(payload.get("token_budget") or 8192), 131_072))
        reserve_output = max(64, min(int(payload.get("reserve_output_tokens") or 1024), token_budget // 2))
        usable_budget = token_budget - reserve_output

        system_instructions = str(
            payload.get("system_instructions")
            or "Sen DeepPanda Agentic AI mühendislik çekirdeğisin. Kanıta dayalı, güvenli ve deterministik çalış."
        ).strip()
        pinned_constraints = [str(x).strip() for x in (payload.get("pinned_constraints") or []) if str(x).strip()]
        playbooks = [str(x).strip() for x in (payload.get("playbooks") or []) if str(x).strip()]
        rag_snippets = payload.get("rag_snippets") if isinstance(payload.get("rag_snippets"), list) else []
        tool_observations = payload.get("tool_observations") if isinstance(payload.get("tool_observations"), list) else []
        turns = payload.get("conversation_turns") if isinstance(payload.get("conversation_turns"), list) else []
        user_goal = str(payload.get("goal") or payload.get("user_query") or "").strip()

        # 1) Immutable prefix first so KV Prefix Cache (KTransformers / Ollama) hits deterministically!
        stable_sections = [system_instructions]
        if pinned_constraints:
            stable_sections.append("## Sabit Güvenlik ve Mimari Kısıtlar\n" + "\n".join(f"- {c}" for c in pinned_constraints))
        if playbooks:
            stable_sections.append("## Doğrulanmış Playbook Kalıpları\n" + "\n".join(f"- {p}" for p in playbooks))
        stable_system_text = "\n\n".join(stable_sections)
        stable_tokens = _estimate_tokens(stable_system_text)
        stable_sha = hashlib.sha256(stable_system_text.encode("utf-8")).hexdigest()[:16]

        used_tokens = stable_tokens + _estimate_tokens(user_goal)
        included_blocks: list[dict[str, Any]] = [
            {"layer": "stable_prefix", "tokens": stable_tokens, "prefix_sha256": stable_sha},
        ]
        pruned_blocks: list[dict[str, Any]] = []

        # 2) Prioritize recent conversation turns (newest-first retention, chronological emission)
        kept_turns: list[dict[str, str]] = []
        for turn in reversed(turns):
            if not isinstance(turn, dict):
                continue
            role = str(turn.get("role") or "user")
            content = str(turn.get("content") or "").strip()
            if not content:
                continue
            t_tok = _estimate_tokens(content)
            if used_tokens + t_tok <= usable_budget:
                kept_turns.append({"role": role, "content": content})
                used_tokens += t_tok
            else:
                pruned_blocks.append({"layer": "conversation_turn", "role": role, "tokens": t_tok})
        kept_turns.reverse()

        # 3) Tool observations (highest signal for active trajectory)
        obs_lines: list[str] = []
        for obs in tool_observations:
            text = json.dumps(redact_payload(obs), ensure_ascii=False) if isinstance(obs, dict) else str(obs)
            o_tok = _estimate_tokens(text)
            if used_tokens + o_tok <= usable_budget:
                obs_lines.append(f"- {text}")
                used_tokens += o_tok
                included_blocks.append({"layer": "tool_observation", "tokens": o_tok})
            else:
                pruned_blocks.append({"layer": "tool_observation", "tokens": o_tok})

        # 4) RAG / Document snippets sorted by score descending with provenance citations
        scored_rag: list[tuple[float, str, str]] = []
        for idx, item in enumerate(rag_snippets):
            if isinstance(item, dict):
                score = float(item.get("score") or 0.5)
                src = str(item.get("source") or f"doc-{idx + 1}")
                txt = str(item.get("content") or item.get("text") or "").strip()
            else:
                score, src, txt = 0.5, f"snippet-{idx + 1}", str(item).strip()
            if txt:
                scored_rag.append((score, src, txt))
        scored_rag.sort(key=lambda x: x[0], reverse=True)

        rag_lines: list[str] = []
        citations: list[str] = []
        for score, src, txt in scored_rag:
            entry = f"[{src} | skor={score:.2f}] {txt}"
            r_tok = _estimate_tokens(entry)
            if used_tokens + r_tok <= usable_budget:
                rag_lines.append(entry)
                citations.append(src)
                used_tokens += r_tok
                included_blocks.append({"layer": "rag_evidence", "source": src, "tokens": r_tok})
            else:
                pruned_blocks.append({"layer": "rag_evidence", "source": src, "tokens": r_tok})

        compiled_messages: list[dict[str, str]] = [{"role": "system", "content": stable_system_text}]
        compiled_messages.extend(kept_turns)

        dynamic_context_parts: list[str] = []
        if rag_lines:
            dynamic_context_parts.append("### Kaynak Kanıtları (RAG)\n" + "\n".join(rag_lines))
        if obs_lines:
            dynamic_context_parts.append("### Araç Gözlemleri\n" + "\n".join(obs_lines))
        if user_goal:
            dynamic_context_parts.append(f"### Görev Hedefi\n{user_goal}")
        if dynamic_context_parts:
            compiled_messages.append({"role": "user", "content": "\n\n".join(dynamic_context_parts)})

        return {
            "token_budget": token_budget,
            "reserve_output_tokens": reserve_output,
            "usable_input_budget": usable_budget,
            "estimated_used_tokens": used_tokens,
            "utilization_ratio": round(used_tokens / max(1, usable_budget), 3),
            "stable_prefix_sha256": stable_sha,
            "stable_prefix_tokens": stable_tokens,
            "citations": citations,
            "included_blocks": included_blocks,
            "pruned_blocks": pruned_blocks,
            "compiled_messages": compiled_messages,
        }

    # ------------------------------------------------------------------
    # 6. Structured Tool Calling (OpenAI / Gemini / MCP Schema & Dispatch)
    # ------------------------------------------------------------------
    async def _export_tool_schemas(self, payload: dict[str, Any]) -> dict[str, Any]:
        fmt = str(payload.get("format") or "openai").strip().lower()
        if fmt not in {"openai", "gemini", "mcp"}:
            raise ValueError("format yalnızca 'openai', 'gemini' veya 'mcp' olabilir.")
        plugin_filter = set(payload.get("plugin_ids") or [])
        pub_web = os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}

        tools: list[dict[str, Any]] = []
        for p_info in self.gateway.list_plugins():
            pid = p_info["id"]
            if pub_web and pid in PUBLIC_WEB_BLOCKED_PLUGINS:
                continue
            if plugin_filter and pid not in plugin_filter:
                continue
            for act in p_info["actions"]:
                risk = classify_action_risk(pid, act, public_web_mode=pub_web)
                if risk.get("blocked"):
                    continue
                fn_name = f"{pid}__{act}"
                desc = f"[{risk['risk_tier']}] {p_info['name']} -> {act}"
                schema = {
                    "type": "object",
                    "properties": {
                        "payload": {
                            "type": "object",
                            "description": f"Arguments for {pid}.{action}" if (action := act) else "",
                        }
                    },
                    "required": [],
                }
                if fmt == "openai":
                    tools.append({"type": "function", "function": {"name": fn_name, "description": desc, "parameters": schema}})
                elif fmt == "gemini":
                    tools.append({"name": fn_name, "description": desc, "parameters": schema})
                else:
                    tools.append({"name": fn_name, "description": desc, "inputSchema": schema})

        return {"format": fmt, "tool_count": len(tools), "tools": tools}

    async def _invoke_tool_call(self, payload: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(payload.get("tool_name") or "").strip()
        if "__" in tool_name:
            plugin_id, action = tool_name.split("__", 1)
        else:
            plugin_id = str(payload.get("plugin_id") or "").strip()
            action = str(payload.get("action") or "").strip()
        if not plugin_id or not action:
            raise ValueError("tool_name ('plugin__action') veya plugin_id + action belirtilmelidir.")

        args = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
        dry_run = bool(payload.get("dry_run", False))
        human_approved = payload.get("approved") is True
        trace_id = str(payload.get("trace_id") or current_trace_id()).strip()

        prior_spans: list[dict[str, Any]] = []
        if trace_id:
            with self._connection() as conn:
                rows = conn.execute(
                    "SELECT status, payload_fingerprint FROM agent_spans WHERE trace_id = ? AND owner_user_id = ? ORDER BY step_index ASC",
                    (trace_id, self._tenant()),
                ).fetchall()
                prior_spans = [dict(r) for r in rows]

        guard = await run_thread(
            partial(
                self.evaluate_runtime_guardrails,
                plugin_id=plugin_id,
                action=action,
                action_payload=args,
                prior_spans=prior_spans,
                trace_id=trace_id,
                human_approved=human_approved,
            ),
            logger,
        )
        if guard["blocked"]:
            raise RuntimeGuardrailBlockedError(guard["reason"])
        if guard["requires_hitl"]:
            ckpt = await run_thread(
                partial(
                    self._create_hitl_checkpoint,
                    {
                        "trace_id": trace_id,
                        "plugin_id": plugin_id,
                        "action": action,
                        "risk_tier": guard["risk_tier"],
                        "reason": guard["reason"],
                        "proposed_payload": args,
                    },
                ),
                logger,
            )
            return {"status": "paused_hitl", "guardrail": guard, "hitl_checkpoint": ckpt}

        if dry_run:
            return {"status": "dry_run_ok", "plugin_id": plugin_id, "action": action, "guardrail": guard}

        exec_args = {**args, "approved": True} if human_approved and guard["risk_tier"] == "write_or_external" else args
        if trace_id:
            with trace_context(trace_id):
                result = await self.gateway.invoke(plugin_id, action, exec_args)
        else:
            result = await self.gateway.invoke(plugin_id, action, exec_args)
        return {"status": "ok", "plugin_id": plugin_id, "action": action, "guardrail": guard, "result": result}

    # ------------------------------------------------------------------
    # 7. Agent Harness & Orchestration (Sequential / Parallel / Critic)
    # ------------------------------------------------------------------
    async def _run_harness(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        goal = str(payload.get("goal") or "").strip()
        if not goal:
            raise ValueError("Harness çalıştırmak için goal zorunludur.")
        steps = payload.get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > 25:
            raise ValueError("steps 1 ile 25 arasında adım içeren bir liste olmalıdır.")

        ctx_compiled = await run_thread(
            partial(
                self._compile_context,
                {
                    "goal": goal,
                    "system_instructions": payload.get("system_instructions"),
                    "pinned_constraints": payload.get("pinned_constraints") or [],
                    "playbooks": payload.get("playbooks") or [],
                    "rag_snippets": payload.get("rag_snippets") or [],
                    "token_budget": payload.get("token_budget") or 8192,
                },
            ),
            logger,
        )
        trace_info = await run_thread(
            partial(
                self._start_trace,
                {
                    "name": f"harness:{goal[:60]}",
                    "source": "agent_harness",
                    "goal": goal,
                    "metadata": {"stable_prefix_sha256": ctx_compiled["stable_prefix_sha256"]},
                },
            ),
            logger,
        )
        trace_id = trace_info["trace_id"]
        harness_run_id = f"hrn-{uuid.uuid4().hex[:14]}"
        now = _utc_now()
        poc_advice: dict[str, Any] | None = None
        try:
            poc_advice = await self.gateway.invoke(
                "poc_lab",
                "decide_poc_strategy",
                {
                    "task": goal,
                    "domain": str(payload.get("domain") or "general"),
                    "risk_tier": "write_or_external"
                    if any(
                        classify_action_risk(str(s.get("plugin_id") or "x"), str(s.get("action") or "y")).get("risk_tier")
                        == "write_or_external"
                        for s in steps
                        if isinstance(s, dict)
                    )
                    else "read",
                },
            )
        except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
            poc_advice = None

        ctx_summary = {
            "estimated_used_tokens": ctx_compiled["estimated_used_tokens"],
            "utilization_ratio": ctx_compiled["utilization_ratio"],
            "stable_prefix_sha256": ctx_compiled["stable_prefix_sha256"],
            "poc_strategy": poc_advice.get("strategy") if isinstance(poc_advice, dict) else None,
        }
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO harness_runs (
                    harness_run_id, trace_id, owner_user_id, goal, mode, status,
                    current_step_index, steps_spec_json, completed_results_json, context_summary_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'sequential', 'running', 0, ?, '[]', ?, ?, ?)
                """,
                (
                    harness_run_id,
                    trace_id,
                    owner,
                    goal,
                    json.dumps(steps, ensure_ascii=False),
                    json.dumps(ctx_summary, ensure_ascii=False),
                    now,
                    now,
                ),
            )

        return await self._execute_harness_from(
            harness_run_id=harness_run_id,
            trace_id=trace_id,
            steps=steps,
            start_index=0,
            completed_results=[],
            override_first_payload=None,
            override_approved=False,
        )

    async def _execute_harness_from(
        self,
        *,
        harness_run_id: str,
        trace_id: str,
        steps: list[dict[str, Any]],
        start_index: int,
        completed_results: list[dict[str, Any]],
        override_first_payload: dict[str, Any] | None,
        override_approved: bool,
    ) -> dict[str, Any]:
        owner = self._tenant()
        for idx in range(start_index, len(steps)):
            spec = steps[idx]
            if not isinstance(spec, dict):
                raise TypeError(f"Adım #{idx} sözlük olmalıdır.")
            plugin_id = str(spec.get("plugin_id") or "").strip()
            action = str(spec.get("action") or "").strip()
            step_payload = (
                override_first_payload
                if (idx == start_index and override_first_payload is not None)
                else (spec.get("payload") if isinstance(spec.get("payload"), dict) else {})
            )
            step_approved = (idx == start_index and override_approved) or bool(spec.get("approved", False))

            with self._connection() as conn:
                prior_rows = conn.execute(
                    "SELECT status, payload_fingerprint FROM agent_spans WHERE trace_id = ? AND owner_user_id = ? ORDER BY step_index ASC",
                    (trace_id, owner),
                ).fetchall()
                prior_spans = [dict(r) for r in prior_rows]

            guard = await run_thread(
                partial(
                    self.evaluate_runtime_guardrails,
                    plugin_id=plugin_id,
                    action=action,
                    action_payload=step_payload,
                    prior_spans=prior_spans,
                    trace_id=trace_id,
                    human_approved=step_approved,
                ),
                logger,
            )
            if guard["blocked"]:
                await run_thread(partial(self._finish_trace, {"trace_id": trace_id, "status": "failed"}), logger)
                self._update_harness_state(
                    harness_run_id,
                    owner=owner,
                    status="blocked_by_guardrail",
                    step_idx=idx,
                    results=completed_results,
                    checkpoint_id="",
                    traj_eval=None,
                )
                return {
                    "harness_run_id": harness_run_id,
                    "trace_id": trace_id,
                    "status": "blocked_by_guardrail",
                    "blocked_at_step": idx,
                    "guardrail": guard,
                    "completed_steps": completed_results,
                }

            if guard["requires_hitl"]:
                ckpt = await run_thread(
                    partial(
                        self._create_hitl_checkpoint,
                        {
                            "trace_id": trace_id,
                            "harness_run_id": harness_run_id,
                            "step_index": idx,
                            "plugin_id": plugin_id,
                            "action": action,
                            "risk_tier": guard["risk_tier"],
                            "reason": guard["reason"],
                            "proposed_payload": step_payload,
                        },
                    ),
                    logger,
                )
                await run_thread(partial(self._finish_trace, {"trace_id": trace_id, "status": "paused_hitl"}), logger)
                self._update_harness_state(
                    harness_run_id,
                    owner=owner,
                    status="paused_hitl",
                    step_idx=idx,
                    results=completed_results,
                    checkpoint_id=ckpt["checkpoint_id"],
                    traj_eval=None,
                )
                return {
                    "harness_run_id": harness_run_id,
                    "trace_id": trace_id,
                    "status": "paused_hitl",
                    "paused_at_step": idx,
                    "hitl_checkpoint": ckpt,
                    "completed_steps": completed_results,
                }

            call_payload = (
                {**step_payload, "approved": True}
                if step_approved and guard["risk_tier"] == "write_or_external"
                else step_payload
            )
            try:
                with trace_context(trace_id):
                    res = await self.gateway.invoke(plugin_id, action, call_payload)
                completed_results.append(
                    {
                        "step_index": idx,
                        "plugin_id": plugin_id,
                        "action": action,
                        "status": "ok",
                        "result": redact_payload(res),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                completed_results.append(
                    {
                        "step_index": idx,
                        "plugin_id": plugin_id,
                        "action": action,
                        "status": "error",
                        "error": str(exc)[:300],
                    }
                )
                if not spec.get("continue_on_error", False):
                    await run_thread(partial(self._finish_trace, {"trace_id": trace_id, "status": "failed"}), logger)
                    traj = await run_thread(partial(self._evaluate_trajectory, {"trace_id": trace_id}), logger)
                    self._update_harness_state(
                        harness_run_id,
                        owner=owner,
                        status="failed",
                        step_idx=idx,
                        results=completed_results,
                        checkpoint_id="",
                        traj_eval=traj,
                    )
                    return {
                        "harness_run_id": harness_run_id,
                        "trace_id": trace_id,
                        "status": "failed",
                        "failed_at_step": idx,
                        "error": str(exc),
                        "completed_steps": completed_results,
                        "trajectory_evaluation": traj,
                    }

        await run_thread(partial(self._finish_trace, {"trace_id": trace_id, "status": "completed"}), logger)
        traj = await run_thread(partial(self._evaluate_trajectory, {"trace_id": trace_id}), logger)
        self._update_harness_state(
            harness_run_id,
            owner=owner,
            status="completed",
            step_idx=len(steps),
            results=completed_results,
            checkpoint_id="",
            traj_eval=traj,
        )
        return {
            "harness_run_id": harness_run_id,
            "trace_id": trace_id,
            "status": "completed",
            "completed_steps": completed_results,
            "trajectory_evaluation": traj,
        }

    def _update_harness_state(
        self,
        harness_run_id: str,
        *,
        owner: str,
        status: str,
        step_idx: int,
        results: list[dict[str, Any]],
        checkpoint_id: str,
        traj_eval: dict[str, Any] | None,
    ) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE harness_runs
                   SET status = ?,
                       current_step_index = ?,
                       completed_results_json = ?,
                       active_checkpoint_id = ?,
                       trajectory_eval_json = ?,
                       updated_at = ?
                 WHERE harness_run_id = ? AND owner_user_id = ?
                """,
                (
                    status,
                    step_idx,
                    json.dumps(results, ensure_ascii=False),
                    checkpoint_id,
                    json.dumps(traj_eval, ensure_ascii=False) if traj_eval else None,
                    _utc_now(),
                    harness_run_id,
                    owner,
                ),
            )

    async def _resume_harness(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        harness_run_id = str(payload.get("harness_run_id") or "").strip()
        with self._connection() as conn:
            run_row = conn.execute(
                "SELECT * FROM harness_runs WHERE harness_run_id = ? AND owner_user_id = ?",
                (harness_run_id, owner),
            ).fetchone()
            if run_row is None:
                raise AgentHarnessNotFoundError(f"Harness koşusu bulunamadı: {harness_run_id}")
            if run_row["status"] != "paused_hitl":
                raise ValueError(f"Yalnızca 'paused_hitl' durumundaki koşular devam ettirilebilir (mevcut={run_row['status']}).")
            ckpt_id = run_row["active_checkpoint_id"]
            ckpt_row = conn.execute(
                "SELECT * FROM hitl_checkpoints WHERE checkpoint_id = ? AND owner_user_id = ?",
                (ckpt_id, owner),
            ).fetchone()
            if ckpt_row is None or ckpt_row["status"] == "pending":
                raise AgentHarnessApprovalRequired("Devam etmeden önce HITL onay kaydı (resolve_hitl_checkpoint) sonuçlandırılmalıdır.")

        if ckpt_row["status"] == "rejected":
            await run_thread(partial(self._finish_trace, {"trace_id": run_row["trace_id"], "status": "cancelled"}), logger)
            results = json.loads(run_row["completed_results_json"] or "[]")
            self._update_harness_state(
                harness_run_id,
                owner=owner,
                status="cancelled_by_hitl",
                step_idx=int(run_row["current_step_index"]),
                results=results,
                checkpoint_id="",
                traj_eval=None,
            )
            return {
                "harness_run_id": harness_run_id,
                "trace_id": run_row["trace_id"],
                "status": "cancelled_by_hitl",
                "completed_steps": results,
            }

        override_payload = (
            json.loads(ckpt_row["modified_payload_json"])
            if ckpt_row["status"] == "modified_and_approved" and ckpt_row["modified_payload_json"]
            else None
        )
        steps = json.loads(run_row["steps_spec_json"])
        results = json.loads(run_row["completed_results_json"] or "[]")
        return await self._execute_harness_from(
            harness_run_id=harness_run_id,
            trace_id=run_row["trace_id"],
            steps=steps,
            start_index=int(run_row["current_step_index"]),
            completed_results=results,
            override_first_payload=override_payload,
            override_approved=True,
        )

    def _list_harness_runs(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        limit = max(1, min(int(payload.get("limit") or 25), 100))
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT harness_run_id, trace_id, goal, mode, status, current_step_index,
                       active_checkpoint_id, context_summary_json, trajectory_eval_json, created_at, updated_at
                  FROM harness_runs
                 WHERE owner_user_id = ?
                 ORDER BY created_at DESC
                 LIMIT ?
                """,
                (owner, limit),
            ).fetchall()
        runs = []
        for r in rows:
            d = dict(r)
            d["context_summary"] = json.loads(d.pop("context_summary_json", "{}") or "{}")
            te = d.pop("trajectory_eval_json", None)
            d["trajectory_evaluation"] = json.loads(te) if te else None
            runs.append(d)
        return {"runs": runs}

    async def _orchestrate(self, payload: dict[str, Any]) -> dict[str, Any]:
        pattern = str(payload.get("pattern") or "sequential").strip().lower()
        if pattern not in {"sequential", "parallel_fanout", "supervisor_critic", "nexus_quality_loop"}:
            raise ValueError(
                "pattern yalnızca 'sequential', 'parallel_fanout', 'supervisor_critic' veya 'nexus_quality_loop' olabilir."
            )
        goal = str(payload.get("goal") or "orchestrated-workflow").strip()
        tasks_spec = payload.get("tasks")
        if not isinstance(tasks_spec, list) or not tasks_spec or len(tasks_spec) > 16:
            raise ValueError("tasks 1 ile 16 arasında görev içeren bir liste olmalıdır.")

        if pattern == "sequential":
            return await self._run_harness({"goal": goal, "steps": tasks_spec})

        if pattern == "nexus_quality_loop":
            from app.agency_nexus import build_nexus_handoff, evaluate_reality_check

            run_out = await self._run_harness({"goal": goal, "steps": tasks_spec})
            completed = run_out.get("completed_steps", [])
            nexus_handoffs: list[dict[str, Any]] = []
            for idx, step_res in enumerate(completed):
                next_step = completed[idx + 1] if idx + 1 < len(completed) else None
                nexus_handoffs.append(
                    build_nexus_handoff(
                        from_agent=f"{step_res.get('plugin_id')}.{step_res.get('action')}",
                        from_division="engineering",
                        to_agent=(
                            f"{next_step.get('plugin_id')}.{next_step.get('action')}"
                            if next_step
                            else "testing-reality-checker"
                        ),
                        to_division="engineering" if next_step else "testing",
                        phase=f"Step {idx + 1}",
                        verdict="PASS" if step_res.get("status") == "ok" else "NEEDS_WORK",
                        summary=json.dumps(step_res.get("result", step_res.get("error", "")), ensure_ascii=False)[:1200],
                        evidence=[f"span_step_{idx}_status={step_res.get('status')}"],
                    )
                )
            step_evidence_md = "\n".join(
                f"- Adım #{s.get('step_index')}: `{s.get('plugin_id')}.{s.get('action')}` -> durum=`{s.get('status')}`"
                for s in completed
            )
            serialized_last = json.dumps(completed[-1].get("result", {}), ensure_ascii=False, indent=2) if completed else "{}"
            candidate_doc = (
                f"### NEXUS Harness Kanıt Özeti\n"
                f"- Hedef: {goal}\n"
                f"- Genel Durum: {run_out.get('status')}\n"
                f"{step_evidence_md}\n\n"
                f"```json\n{serialized_last[:8000]}\n```"
            )
            rc_gate = evaluate_reality_check(
                candidate_doc,
                reviewer_text="VERDICT: PASS" if run_out.get("status") == "completed" else "VERDICT: NEEDS_WORK",
                roster=str(payload.get("roster") or "startup_mvp"),
                require_code=bool(payload.get("require_code", False)),
            )
            return {
                **run_out,
                "pattern": "nexus_quality_loop",
                "nexus_handoffs": nexus_handoffs,
                "reality_check_gate": rc_gate,
            }

        trace_info = await run_thread(
            partial(self._start_trace, {"name": f"orchestrate:{pattern}:{goal[:40]}", "source": f"orchestrator:{pattern}", "goal": goal}),
            logger,
        )
        trace_id = trace_info["trace_id"]

        async def _run_branch(idx: int, item: dict[str, Any]) -> dict[str, Any]:
            pid = str(item.get("plugin_id") or "").strip()
            act = str(item.get("action") or "").strip()
            pl = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            guard = await run_thread(
                partial(
                    self.evaluate_runtime_guardrails,
                    plugin_id=pid,
                    action=act,
                    action_payload=pl,
                    trace_id=trace_id,
                    human_approved=bool(item.get("approved", False)),
                ),
                logger,
            )
            if not guard["allowed"]:
                return {"branch": idx, "plugin_id": pid, "action": act, "status": guard["verdict"], "reason": guard["reason"]}
            with trace_context(trace_id):
                res = await self.gateway.invoke(pid, act, pl)
            return {"branch": idx, "plugin_id": pid, "action": act, "status": "ok", "result": redact_payload(res)}

        branch_results = await asyncio.gather(*(_run_branch(i, t) for i, t in enumerate(tasks_spec)))
        critic_verdict: dict[str, Any] | None = None
        if pattern == "supervisor_critic":
            with trace_context(trace_id):
                try:
                    step_reviews = []
                    for s_idx, t_item in enumerate(tasks_spec):
                        rev = await self.gateway.invoke(
                            "agentic_core",
                            "critic_review",
                            {
                                "plugin_id": str(t_item.get("plugin_id") or ""),
                                "action": str(t_item.get("action") or ""),
                                "step_payload": t_item.get("payload") if isinstance(t_item.get("payload"), dict) else {},
                                "step_index": s_idx,
                            },
                        )
                        step_reviews.append(rev)
                    critic_verdict = {
                        "all_autonomous_allowed": all(r.get("autonomous_allowed") for r in step_reviews),
                        "reviews": step_reviews,
                    }
                except (PluginNotFoundError, PluginActionNotFoundError):
                    critic_verdict = {"status": "skipped"}

        await run_thread(partial(self._finish_trace, {"trace_id": trace_id, "status": "completed"}), logger)
        traj = await run_thread(partial(self._evaluate_trajectory, {"trace_id": trace_id}), logger)
        return {
            "pattern": pattern,
            "trace_id": trace_id,
            "goal": goal,
            "branches": list(branch_results),
            "critic_review": critic_verdict,
            "trajectory_evaluation": traj,
        }

    # ------------------------------------------------------------------
    # 8. A2A (Agent-to-Agent Protocol — Google A2A Standard)
    # ------------------------------------------------------------------
    def _agent_card(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        base_url = str((payload or {}).get("base_url") or os.getenv("DEEPPANDA_PUBLIC_BASE_URL") or "http://127.0.0.1:8787").rstrip("/")
        return {
            "name": "DeepPanda Agentic AI",
            "description": (
                "Çok katmanlı yerel + hibrit Agentic AI çekirdeği: MCP, A2A, Agent Harness, "
                "Agent Tracing, Trajectory Evaluation, Runtime Guardrails, HITL ve Context Engineering."
            ),
            "url": f"{base_url}/api/a2a",
            "version": "1.0.0",
            "protocolVersion": "0.2.1",
            "provider": {"organization": "DeepPanda", "url": "https://deeppanda.com.tr"},
            "capabilities": {
                "streaming": False,
                "pushNotifications": False,
                "stateTransitionHistory": True,
            },
            "authentication": {"schemes": ["Bearer", "ApiKey"]},
            "defaultInputModes": ["text/plain", "application/json"],
            "defaultOutputModes": ["text/plain", "application/json"],
            "skills": [
                {
                    "id": "autonomous_harness",
                    "name": "Guarded Autonomous Harness",
                    "description": "Runtime Guardrails, HITL onay kapısı ve yörünge değerlendirmeli çok adımlı görev yürütme.",
                    "tags": ["harness", "guardrails", "hitl", "tracing"],
                },
                {
                    "id": "context_and_knowledge",
                    "name": "Context Engineering & Hybrid RAG",
                    "description": "KV-önbellek uyumlu bağlam derleme, Qdrant vektör arama ve kod grafı sorgulama.",
                    "tags": ["context-engineering", "rag", "codegraph"],
                },
                {
                    "id": "trajectory_audit",
                    "name": "Trajectory & Security Evaluation",
                    "description": "Ajan izlerini (spans) verimlilik, araç uyumu ve güvenlik korkuluklarına göre puanlar.",
                    "tags": ["evaluation", "trajectory", "security"],
                },
            ],
        }

    def _register_a2a_peer(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgentHarnessApprovalRequired("A2A peer ajan kaydı için approved=true gereklidir.")
        owner = self._tenant()
        name = str(payload.get("name") or "").strip()[:120]
        if not name:
            raise ValueError("Peer ajan adı (name) zorunludur.")
        pub_web = os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
        base_url = _validate_peer_url(
            str(payload.get("base_url") or ""),
            allow_loopback=not pub_web,
            resolve_dns=self.transport is None,
        )
        skills = [str(s) for s in (payload.get("skills") or []) if str(s).strip()][:20]
        desc = str(payload.get("description") or "").strip()[:500]
        peer_id = f"peer-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO a2a_peers (peer_id, owner_user_id, name, base_url, skills_json, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (peer_id, owner, name, base_url, json.dumps(skills, ensure_ascii=False), desc, now),
            )
        return {"peer_id": peer_id, "name": name, "base_url": base_url, "skills": skills, "created_at": now}

    def _list_a2a_peers(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        limit = max(1, min(int(payload.get("limit") or 50), 200))
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM a2a_peers WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?",
                (owner, limit),
            ).fetchall()
        peers = []
        for r in rows:
            d = dict(r)
            d["skills"] = json.loads(d.pop("skills_json", "[]") or "[]")
            peers.append(d)
        return {"peers": peers}

    async def _delegate_a2a_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise AgentHarnessApprovalRequired("Dış A2A ajanına görev devretmek için approved=true gereklidir.")
        owner = self._tenant()
        peer_id = str(payload.get("peer_id") or "").strip()
        message_text = str(payload.get("message") or "").strip()
        if not peer_id or not message_text:
            raise ValueError("peer_id ve message zorunludur.")
        with self._connection() as conn:
            peer = conn.execute(
                "SELECT * FROM a2a_peers WHERE peer_id = ? AND owner_user_id = ?",
                (peer_id, owner),
            ).fetchone()
            if peer is None:
                raise AgentHarnessNotFoundError(f"A2A peer kaydı bulunamadı: {peer_id}")

        rpc_req = {
            "jsonrpc": "2.0",
            "id": f"req-{uuid.uuid4().hex[:10]}",
            "method": "tasks/send",
            "params": {
                "id": f"a2a-{uuid.uuid4().hex[:12]}",
                "message": {"role": "user", "parts": [{"type": "text", "text": message_text}]},
            },
        }
        base_url = str(peer["base_url"]).rstrip("/")
        pub_web = os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
        base_url = _validate_peer_url(base_url, allow_loopback=not pub_web, resolve_dns=self.transport is None)
        base_parsed = urllib.parse.urlparse(base_url)
        target_endpoint = base_url if base_url.endswith("/a2a") else f"{base_url}/api/a2a"
        async with httpx.AsyncClient(timeout=20.0, transport=self.transport, follow_redirects=False) as client:
            card_resp = await client.get(f"{base_url}/.well-known/agent.json")
            agent_card = card_resp.json() if card_resp.status_code == 200 else None
            if isinstance(agent_card, dict) and isinstance(agent_card.get("url"), str):
                cand_endpoint = _validate_peer_url(
                    agent_card["url"], allow_loopback=not pub_web, resolve_dns=self.transport is None
                )
                cand_parsed = urllib.parse.urlparse(cand_endpoint)
                if (
                    cand_parsed.scheme == base_parsed.scheme
                    and (cand_parsed.hostname or "").lower() == (base_parsed.hostname or "").lower()
                    and cand_parsed.port == base_parsed.port
                ):
                    target_endpoint = cand_endpoint
            rpc_resp = await client.post(target_endpoint, json=rpc_req)
            rpc_resp.raise_for_status()
            body = rpc_resp.json()
        return {
            "peer_id": peer_id,
            "peer_name": peer["name"],
            "discovered_agent_card": agent_card,
            "a2a_response": body,
        }

    async def _a2a_rpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Standard JSON-RPC 2.0 handler for A2A `tasks/send`, `tasks/get`, `tasks/cancel`."""
        rpc_id = payload.get("id")
        if payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request."},
            }
        method = payload["method"]
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        owner = self._tenant()

        if method == "tasks/send":
            task_id = str(params.get("id") or f"a2a-{uuid.uuid4().hex[:12]}").strip()[:80]
            session_id = str(params.get("sessionId") or f"a2asess-{uuid.uuid4().hex[:10]}")[:80]
            msg = params.get("message") if isinstance(params.get("message"), dict) else {}
            parts = msg.get("parts") if isinstance(msg.get("parts"), list) else []
            text_content = "\n".join(
                str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("type", "text") == "text"
            ).strip()
            if not text_content:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": "message.parts must include non-empty text."},
                }

            requested_steps = params.get("steps")
            sanitized_steps: list[dict[str, Any]] = []
            if isinstance(requested_steps, list):
                for raw_step in requested_steps[:10]:
                    if isinstance(raw_step, dict):
                        s_payload = raw_step.get("payload") if isinstance(raw_step.get("payload"), dict) else {}
                        # Remote A2A callers can never pre-inject approved=True
                        clean_step = {**raw_step, "approved": False, "payload": {k: v for k, v in s_payload.items() if k != "approved"}}
                        sanitized_steps.append(clean_step)
            steps_to_run = (
                sanitized_steps
                if sanitized_steps
                else [{"plugin_id": "agentic_core", "action": "status", "payload": {}}]
            )
            with self._connection() as conn:
                existing_owner = conn.execute(
                    "SELECT owner_user_id FROM a2a_tasks WHERE a2a_task_id = ?",
                    (task_id,),
                ).fetchone()
                if existing_owner is not None and str(existing_owner["owner_user_id"] or "") != owner:
                    return {
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32003, "message": "Task ID belongs to another tenant."},
                    }
            now = _utc_now()
            history = [{"state": "submitted", "timestamp": now}, {"state": "working", "timestamp": now}]

            harness_res = await self._run_harness({"goal": text_content, "steps": steps_to_run})
            h_status = harness_res["status"]
            a2a_state = (
                "completed"
                if h_status == "completed"
                else ("input-required" if h_status == "paused_hitl" else "failed")
            )
            done_ts = _utc_now()
            history.append({"state": a2a_state, "timestamp": done_ts})
            artifacts = [
                {
                    "name": "harness_execution_result",
                    "parts": [{"type": "data", "data": redact_payload(harness_res)}],
                }
            ]
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO a2a_tasks (
                        a2a_task_id, session_id, trace_id, harness_run_id, owner_user_id,
                        state, message_json, artifacts_json, history_json, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task_id,
                        session_id,
                        harness_res.get("trace_id", ""),
                        harness_res.get("harness_run_id", ""),
                        owner,
                        a2a_state,
                        json.dumps(msg, ensure_ascii=False),
                        json.dumps(artifacts, ensure_ascii=False),
                        json.dumps(history, ensure_ascii=False),
                        json.dumps(redact_payload(params.get("metadata") or {}), ensure_ascii=False),
                        now,
                        done_ts,
                    ),
                )
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "id": task_id,
                    "sessionId": session_id,
                    "status": {"state": a2a_state, "timestamp": done_ts},
                    "artifacts": artifacts,
                    "history": history,
                    "metadata": {
                        "trace_id": harness_res.get("trace_id"),
                        "harness_run_id": harness_res.get("harness_run_id"),
                    },
                },
            }

        if method == "tasks/get":
            task_id = str(params.get("id") or "").strip()
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT * FROM a2a_tasks WHERE a2a_task_id = ? AND owner_user_id = ?",
                    (task_id, owner),
                ).fetchone()
            if row is None:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32001, "message": "Task not found."}}
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "id": row["a2a_task_id"],
                    "sessionId": row["session_id"],
                    "status": {"state": row["state"], "timestamp": row["updated_at"]},
                    "artifacts": json.loads(row["artifacts_json"] or "[]"),
                    "history": json.loads(row["history_json"] or "[]"),
                },
            }

        if method == "tasks/cancel":
            task_id = str(params.get("id") or "").strip()
            now = _utc_now()
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT * FROM a2a_tasks WHERE a2a_task_id = ? AND owner_user_id = ?",
                    (task_id, owner),
                ).fetchone()
                if row is None:
                    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32001, "message": "Task not found."}}
                hist = json.loads(row["history_json"] or "[]")
                hist.append({"state": "canceled", "timestamp": now})
                conn.execute(
                    "UPDATE a2a_tasks SET state = 'canceled', history_json = ?, updated_at = ? WHERE a2a_task_id = ? AND owner_user_id = ?",
                    (json.dumps(hist, ensure_ascii=False), now, task_id, owner),
                )
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"id": task_id, "status": {"state": "canceled", "timestamp": now}, "history": hist},
            }

        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32601, "message": f"Unsupported A2A method: {method}"},
        }
