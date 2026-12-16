"""Symbolic Finite-State-Machine Model Checker (BFS Reachability + Tarjan SCC Livelock) & Python Contract Prover."""

from __future__ import annotations

import ast
import hashlib
import logging
import uuid
from collections import deque
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class FormalVerifierApprovalRequired(Exception):
    pass


class FormalVerifierValidationError(Exception):
    pass


_BUILT_IN_MACHINES: dict[str, dict[str, Any]] = {
    "plc_safety_interlock": {
        "title": "Endüstriyel PLC Basınç Valfi & E-Stop Kilidi",
        "initial_state": "IDLE_SAFE",
        "terminal_states": ["SAFE_SHUTDOWN"],
        "forbidden_states": ["HAZARD_VALVE_OPEN_DURING_ESTOP"],
        "transitions": [
            {"from": "IDLE_SAFE", "event": "arm_system", "to": "ARMED"},
            {"from": "ARMED", "event": "open_valve", "to": "RUNNING_VALVE_OPEN"},
            {"from": "RUNNING_VALVE_OPEN", "event": "close_valve", "to": "ARMED"},
            {"from": "RUNNING_VALVE_OPEN", "event": "press_estop", "to": "ESTOP_LOCKED_VALVE_CLOSED"},
            {"from": "ARMED", "event": "press_estop", "to": "ESTOP_LOCKED_VALVE_CLOSED"},
            {"from": "ESTOP_LOCKED_VALVE_CLOSED", "event": "manual_reset", "to": "IDLE_SAFE"},
            {"from": "ESTOP_LOCKED_VALVE_CLOSED", "event": "power_down", "to": "SAFE_SHUTDOWN"},
            {"from": "IDLE_SAFE", "event": "power_down", "to": "SAFE_SHUTDOWN"},
        ],
    },
    "escrow_payment_settlement": {
        "title": "Atomik Emanet (Escrow) Ödeme Mutabakat Makinesi",
        "initial_state": "CREATED",
        "terminal_states": ["SETTLED", "REFUNDED", "CANCELLED"],
        "forbidden_states": ["DOUBLE_SPEND_SETTLED_AND_REFUNDED"],
        "transitions": [
            {"from": "CREATED", "event": "authorize_funds", "to": "FUNDS_LOCKED"},
            {"from": "CREATED", "event": "cancel", "to": "CANCELLED"},
            {"from": "FUNDS_LOCKED", "event": "confirm_delivery", "to": "SETTLED"},
            {"from": "FUNDS_LOCKED", "event": "dispute_refund", "to": "REFUNDED"},
        ],
    },
    "zero_trust_auth_session": {
        "title": "Sıfır Güven (Zero-Trust) MFA Oturum Durum Makinesi",
        "initial_state": "UNAUTHENTICATED",
        "terminal_states": ["REVOKED"],
        "forbidden_states": ["ADMIN_GRANTED_WITHOUT_MFA"],
        "transitions": [
            {"from": "UNAUTHENTICATED", "event": "password_ok", "to": "AWAITING_MFA"},
            {"from": "AWAITING_MFA", "event": "mfa_totp_ok", "to": "AUTHENTICATED_MFA"},
            {"from": "AWAITING_MFA", "event": "mfa_fail_lock", "to": "REVOKED"},
            {"from": "AUTHENTICATED_MFA", "event": "elevate_admin", "to": "ADMIN_ACTIVE"},
            {"from": "ADMIN_ACTIVE", "event": "logout", "to": "REVOKED"},
            {"from": "AUTHENTICATED_MFA", "event": "logout", "to": "REVOKED"},
        ],
    },
}


class FormalVerifierPlugin:
    manifest = PluginManifest(
        plugin_id="formal_verifier",
        display_name="Biçimsel Durum Makinesi Model Denetçisi & Sözleşme İspatlayıcı",
        description=(
            "Kripke durum uzayı BFS erişilebilirlik ispatı, karşı-örnek (counterexample) izi sentezi, "
            "Tarjan SCC kilitlenme/canlı-kilitlenme (deadlock/livelock) dedektörü ve Python Design-by-Contract AST denetçisi."
        ),
        actions=(
            "status",
            "verify_state_machine",
            "detect_deadlocks_and_livelocks",
            "audit_python_contracts",
            "export_proof_certificate",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "formal_verifier",
                "preset_machines": {k: v["title"] for k, v in _BUILT_IN_MACHINES.items()},
                "algorithms": ["BFS_Kripke_Safety_Reachability", "Tarjan_SCC_Livelock", "AST_Design_By_Contract"],
            }

        if action == "verify_state_machine":
            return await run_thread(partial(self._verify_fsm_sync, payload), logger)

        if action == "detect_deadlocks_and_livelocks":
            return await run_thread(partial(self._detect_deadlocks_sync, payload), logger)

        if action == "audit_python_contracts":
            return await run_thread(partial(self._audit_contracts_sync, payload), logger)

        if action == "export_proof_certificate":
            if payload.get("approved") is not True:
                raise FormalVerifierApprovalRequired("Biçimsel doğrulama sertifikasını kaydetmek için approved=true gereklidir.")
            return await run_thread(partial(self._export_certificate_sync, payload), logger)

        raise ValueError(f"Unsupported formal_verifier action: {action}")

    def _resolve_machine(self, payload: dict[str, Any]) -> dict[str, Any]:
        custom_trans = payload.get("transitions")
        if isinstance(custom_trans, list) and custom_trans:
            init = str(payload.get("initial_state") or "").strip()
            if not init:
                raise FormalVerifierValidationError("Özel transitions verildiğinde initial_state zorunludur.")
            return {
                "title": str(payload.get("title") or "Custom State Machine"),
                "initial_state": init,
                "terminal_states": [str(s) for s in (payload.get("terminal_states") or [])],
                "forbidden_states": [str(s) for s in (payload.get("forbidden_states") or [])],
                "transitions": [
                    {"from": str(t["from"]), "event": str(t.get("event", "step")), "to": str(t["to"])}
                    for t in custom_trans
                    if isinstance(t, dict) and "from" in t and "to" in t
                ],
            }

        preset_key = str(payload.get("preset") or "plc_safety_interlock").strip().lower()
        base = _BUILT_IN_MACHINES.get(preset_key, _BUILT_IN_MACHINES["plc_safety_interlock"])
        machine = {
            "title": base["title"],
            "initial_state": base["initial_state"],
            "terminal_states": list(base["terminal_states"]),
            "forbidden_states": list(base["forbidden_states"]),
            "transitions": [dict(t) for t in base["transitions"]],
        }
        if bool(payload.get("inject_safety_bug", False)):
            # Inject an unsafe transition to verify counterexample trace discovery
            bad_target = machine["forbidden_states"][0]
            first_to = machine["transitions"][0]["to"]
            machine["transitions"].append({"from": first_to, "event": "unsafe_bypass_override", "to": bad_target})
        return machine

    def _verify_fsm_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        machine = self._resolve_machine(payload)
        init = machine["initial_state"]
        forbidden = set(machine["forbidden_states"])
        adj: dict[str, list[tuple[str, str]]] = {}
        all_states: set[str] = {init, *forbidden, *machine["terminal_states"]}
        for tr in machine["transitions"]:
            s_from, ev, s_to = tr["from"], tr["event"], tr["to"]
            adj.setdefault(s_from, []).append((ev, s_to))
            all_states.add(s_from)
            all_states.add(s_to)

        visited: set[str] = {init}
        parent: dict[str, tuple[str, str]] = {}
        queue: deque[str] = deque([init])
        counterexample: list[str] | None = None

        while queue:
            curr = queue.popleft()
            if curr in forbidden:
                trace: list[str] = [curr]
                walk = curr
                while walk in parent:
                    prev_s, ev = parent[walk]
                    trace.append(f"{prev_s} --[{ev}]-->")
                    walk = prev_s
                trace.reverse()
                counterexample = trace
                break

            for ev, nxt in adj.get(curr, []):
                if nxt not in visited:
                    visited.add(nxt)
                    parent[nxt] = (curr, ev)
                    queue.append(nxt)

        holds = counterexample is None
        return {
            "title": machine["title"],
            "initial_state": init,
            "reachable_state_count": len(visited),
            "declared_state_count": len(all_states),
            "transition_count": len(machine["transitions"]),
            "safety_invariant_holds": holds,
            "violated_forbidden_states": [s for s in forbidden if s in visited],
            "counterexample_trace": counterexample or [],
            "verdict": "PROVEN_SAFE" if holds else "COUNTEREXAMPLE_FOUND",
        }

    def _detect_deadlocks_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        machine = self._resolve_machine(payload)
        init = machine["initial_state"]
        terminals = set(machine["terminal_states"])
        adj: dict[str, list[str]] = {}
        rev_adj: dict[str, list[str]] = {}
        nodes: set[str] = {init, *terminals}
        for tr in machine["transitions"]:
            u, v = tr["from"], tr["to"]
            adj.setdefault(u, []).append(v)
            rev_adj.setdefault(v, []).append(u)
            nodes.update((u, v))

        # Reachable from initial
        reachable: set[str] = {init}
        q: deque[str] = deque([init])
        while q:
            u = q.popleft()
            for v in adj.get(u, []):
                if v not in reachable:
                    reachable.add(v)
                    q.append(v)

        # Unexpected deadlocks: reachable states with out-degree 0 that are NOT declared terminal_states
        deadlocks = sorted(s for s in reachable if not adj.get(s) and s not in terminals)

        # States that can reach at least one declared terminal state
        can_terminate: set[str] = set(terminals & reachable)
        rq: deque[str] = deque(can_terminate)
        while rq:
            u = rq.popleft()
            for prev in rev_adj.get(u, []):
                if prev in reachable and prev not in can_terminate:
                    can_terminate.add(prev)
                    rq.append(prev)

        # Tarjan SCC on reachable subgraph to isolate livelock cycles (SCC with cycle & no path to terminal)
        index_counter = 0
        indices: dict[str, int] = {}
        lowlink: dict[str, int] = {}
        stack: list[str] = []
        on_stack: set[str] = set()
        livelock_sccs: list[list[str]] = []

        def _strongconnect(v: str) -> None:
            nonlocal index_counter
            indices[v] = index_counter
            lowlink[v] = index_counter
            index_counter += 1
            stack.append(v)
            on_stack.add(v)

            for w in adj.get(v, []):
                if w not in reachable:
                    continue
                if w not in indices:
                    _strongconnect(w)
                    lowlink[v] = min(lowlink[v], lowlink[w])
                elif w in on_stack:
                    lowlink[v] = min(lowlink[v], indices[w])

            if lowlink[v] == indices[v]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.remove(w)
                    comp.append(w)
                    if w == v:
                        break
                has_cycle = len(comp) > 1 or (comp[0] in adj.get(comp[0], []))
                if has_cycle and terminals and not any(s in can_terminate for s in comp):
                    livelock_sccs.append(sorted(comp))

        for node in sorted(reachable):
            if node not in indices:
                _strongconnect(node)

        free = not deadlocks and not livelock_sccs
        return {
            "title": machine["title"],
            "reachable_states": sorted(reachable),
            "unexpected_deadlocks": deadlocks,
            "livelock_cycles": livelock_sccs,
            "deadlock_and_livelock_free": free,
        }

    def _audit_contracts_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(payload.get("python_code") or "")
        if not code.strip():
            raise FormalVerifierValidationError("python_code boş olamaz.")
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            raise FormalVerifierValidationError(f"Python sözdizimi hatası (satır {exc.lineno}): {exc.msg}") from exc

        issues: list[dict[str, Any]] = []
        checked_functions = 0

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                checked_functions += 1
                # 1) Mutable default argument hazard (`def f(items=[])`)
                for default_expr in (*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)):
                    if isinstance(default_expr, (ast.List, ast.Dict, ast.Set)):
                        issues.append(
                            {
                                "severity": "high",
                                "rule": "mutable_default_argument",
                                "function": node.name,
                                "line": node.lineno,
                                "detail": f"`{node.name}` fonksiyonunda değişken varsayılan argüman (`[]`/`{{}}`) paylaşılan durum bozulmasına yol açar.",
                            }
                        )
                # 2) Unreachable statements right after return/raise
                for idx, stmt in enumerate(node.body[:-1]):
                    if isinstance(stmt, (ast.Return, ast.Raise)):
                        issues.append(
                            {
                                "severity": "medium",
                                "rule": "unreachable_code_after_exit",
                                "function": node.name,
                                "line": node.body[idx + 1].lineno,
                                "detail": f"`{node.name}` içinde `return`/`raise` sonrası ulaşılamayan ölü kod satırı tespit edildi.",
                            }
                        )
                        break
                # 3) Public function precondition check presence
                if not node.name.startswith("_") and node.args.args:
                    has_guard = any(
                        isinstance(sub, (ast.Assert, ast.Raise))
                        for sub in ast.walk(node)
                    )
                    if not has_guard:
                        issues.append(
                            {
                                "severity": "low",
                                "rule": "missing_precondition_guard",
                                "function": node.name,
                                "line": node.lineno,
                                "detail": f"Açık `{node.name}` fonksiyonunda açık ön-koşul (`ValueError` / `assert`) bekçisi bulunmuyor.",
                            }
                        )

        high_c = sum(1 for i in issues if i["severity"] == "high")
        med_c = sum(1 for i in issues if i["severity"] == "medium")
        score = max(0, 100 - high_c * 30 - med_c * 15 - (len(issues) - high_c - med_c) * 5)
        return {
            "checked_functions": checked_functions,
            "contract_score": score,
            "high_severity_count": high_c,
            "issues": issues,
            "contracts_sound": high_c == 0 and med_c == 0,
        }

    def _export_certificate_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        fsm = self._verify_fsm_sync(payload)
        dl = self._detect_deadlocks_sync(payload)

        cert_id = f"proof-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "formal-proofs" / cert_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        md = (
            f"# DeepPanda Biçimsel Doğrulama (Formal Verification) İspat Sertifikası\n\n"
            f"- **Sertifika Kimliği:** `{cert_id}`\n"
            f"- **Model:** `{fsm['title']}`\n"
            f"- **Taranan Durum / Geçiş:** `{fsm['reachable_state_count']} durum / {fsm['transition_count']} geçiş`\n"
            f"- **Güvenlik Değişmezi (Safety Invariant):** `{fsm['verdict']}`\n"
            f"- **Deadlock & Livelock Özgürlüğü:** `{dl['deadlock_and_livelock_free']}`\n"
        )
        md_bytes = md.encode("utf-8")
        cert_path = out_dir / "FORMAL_PROOF_CERTIFICATE.md"
        cert_path.write_bytes(md_bytes)
        return {
            "certificate_id": cert_id,
            "certificate_path": str(cert_path),
            "certificate_sha256": hashlib.sha256(md_bytes).hexdigest(),
            "verdict": fsm["verdict"],
            "deadlock_free": dl["deadlock_and_livelock_free"],
        }
