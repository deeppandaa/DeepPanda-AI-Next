"""SRE Chaos Engineering, 3-State Circuit-Breaker Simulator & Google SRE Multi-Window SLO Burn-Rate Lab."""

from __future__ import annotations

import hashlib
import logging
import math
import random
import uuid
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class ChaosResilienceApprovalRequired(Exception):
    pass


class ChaosResilienceValidationError(Exception):
    pass


_STATE_COLORS = {"CLOSED": "#10b981", "OPEN": "#ef4444", "HALF_OPEN": "#f59e0b"}


def _render_cb_timeline_svg(latencies_ms: list[float], states: list[str], profile: str) -> str:
    width, height = 640, 220
    pad_l, pad_r, pad_t, pad_b = 46, 18, 28, 34
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = max(1, len(latencies_ms))
    max_lat = max(max(latencies_ms, default=100.0), 50.0)

    pts: list[str] = []
    bars: list[str] = []
    bar_w = max(2.0, plot_w / n)
    for idx, (lat, st) in enumerate(zip(latencies_ms, states, strict=True)):
        x = pad_l + (idx / max(1, n - 1)) * plot_w
        y = pad_t + plot_h - (min(lat, max_lat) / max_lat) * plot_h
        pts.append(f"{x:.1f},{y:.1f}")
        color = _STATE_COLORS.get(st, "#64748b")
        bars.append(
            f'<rect x="{pad_l + idx * (plot_w / n):.1f}" y="{height - 22}" width="{bar_w + 0.4:.1f}" height="8" fill="{color}"/>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" rx="10" fill="#0f172a"/>'
        f'<text x="{pad_l}" y="19" fill="#f8fafc" font-family="Segoe UI, sans-serif" font-size="12" font-weight="600">'
        f"Devre Kesici &amp; Gecikme Zaman Çizelgesi ({profile}) — Üst: {max_lat:.0f} ms</text>"
        f'<polyline fill="none" stroke="#38bdf8" stroke-width="2" points="{" ".join(pts)}"/>'
        + "".join(bars)
        + f'<text x="{pad_l}" y="{height - 4}" fill="#94a3b8" font-family="Segoe UI, sans-serif" font-size="10">'
        "Alt Durum Şeridi — Yeşil: CLOSED · Kırmızı: OPEN (Hızlı Ret) · Turuncu: HALF_OPEN</text></svg>"
    )


class ChaosResiliencePlugin:
    manifest = PluginManifest(
        plugin_id="chaos_resilience",
        display_name="SRE Kaos Dayanıklılık, Devre Kesici & SLO Hata Bütçesi Laboratuvarı",
        description=(
            "Deterministik hata enjeksiyonu, 3 durumlu Devre Kesici (CLOSED/OPEN/HALF_OPEN) zaman çizelgesi simülatörü, "
            "üstel geri çekilme + tam titreşim (Full-Jitter) fırtına kıyaslaması ve çok pencereli SLO hata bütçesi yanma hızı analizi."
        ),
        actions=(
            "status",
            "simulate_circuit_breaker",
            "benchmark_retry_strategies",
            "calculate_slo_burn_rate",
            "export_resilience_report",
            "design_event_driven_topology",
            "generate_observability_bundle",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "chaos_resilience",
                "fault_profiles": [
                    "downstream_503_outage",
                    "latency_brownout",
                    "rate_limit_429_storm",
                    "intermittent_flaky",
                ],
                "circuit_breaker_states": ["CLOSED", "OPEN", "HALF_OPEN"],
                "sre_burn_rate_windows": {"fast_page_1h": 14.4, "medium_page_6h": 6.0, "ticket_72h": 1.0},
            }

        if action == "simulate_circuit_breaker":
            return await run_thread(partial(self._simulate_cb_sync, payload), logger)

        if action == "benchmark_retry_strategies":
            return await run_thread(partial(self._benchmark_retries_sync, payload), logger)

        if action == "calculate_slo_burn_rate":
            return await run_thread(partial(self._calculate_slo_sync, payload), logger)

        if action == "export_resilience_report":
            if payload.get("approved") is not True:
                raise ChaosResilienceApprovalRequired("SRE kaos ve SLO dayanıklılık raporunu kaydetmek için approved=true gereklidir.")
            return await run_thread(partial(self._export_report_sync, payload), logger)

        if action == "design_event_driven_topology":
            return await run_thread(partial(self._design_event_topology_sync, payload), logger)

        if action == "generate_observability_bundle":
            return await run_thread(partial(self._generate_observability_sync, payload), logger)

        raise ValueError(f"Unsupported chaos_resilience action: {action}")

    def _simulate_cb_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        profile = str(payload.get("fault_profile") or "downstream_503_outage").strip().lower()
        total_reqs = min(max(int(payload.get("total_requests") or 60), 12), 400)
        fail_threshold = min(max(int(payload.get("failure_threshold") or 4), 1), 25)
        cooldown_ticks = min(max(int(payload.get("open_cooldown_ticks") or 8), 2), 80)
        half_open_probe_ok = min(max(int(payload.get("half_open_successes") or 2), 1), 10)

        rng = random.Random(20261207)  # nosec B311 - deterministic simulation seed
        state = "CLOSED"
        consec_failures = 0
        open_timer = 0
        half_open_ok = 0

        latencies: list[float] = []
        states_hist: list[str] = []
        transitions: list[dict[str, Any]] = []
        succeeded = 0
        upstream_failures = 0
        fast_rejected = 0
        saved_wait_ms = 0.0

        for tick in range(total_reqs):
            # Advance open cooldown
            if state == "OPEN":
                open_timer -= 1
                if open_timer <= 0:
                    state = "HALF_OPEN"
                    half_open_ok = 0
                    transitions.append({"tick": tick, "to": "HALF_OPEN", "reason": "cooldown_expired"})

            states_hist.append(state)
            in_fault_window = int(total_reqs * 0.22) <= tick <= int(total_reqs * 0.62)

            if state == "OPEN":
                fast_rejected += 1
                latencies.append(1.5)
                saved_wait_ms += 1800.0
                continue

            # Determine upstream outcome under chosen chaos fault profile
            failed = False
            lat_ms = 32.0 + rng.uniform(0.0, 14.0)
            if in_fault_window:
                if profile == "downstream_503_outage":
                    failed = True
                    lat_ms = 1850.0
                elif profile == "latency_brownout":
                    lat_ms = 2400.0
                    failed = lat_ms > 2000.0
                elif profile == "rate_limit_429_storm":
                    failed = (tick % 3) != 0
                    lat_ms = 420.0 if failed else 65.0
                else:
                    failed = rng.random() < 0.55
                    lat_ms = 950.0 if failed else 48.0

            latencies.append(round(lat_ms, 2))
            if failed:
                upstream_failures += 1
                consec_failures += 1
                if state == "HALF_OPEN" or consec_failures >= fail_threshold:
                    state = "OPEN"
                    open_timer = cooldown_ticks
                    transitions.append({"tick": tick, "to": "OPEN", "reason": f"failures={consec_failures}"})
            else:
                succeeded += 1
                consec_failures = 0
                if state == "HALF_OPEN":
                    half_open_ok += 1
                    if half_open_ok >= half_open_probe_ok:
                        state = "CLOSED"
                        transitions.append({"tick": tick, "to": "CLOSED", "reason": "probes_healthy"})

        svg = _render_cb_timeline_svg(latencies, states_hist, profile)
        return {
            "fault_profile": profile,
            "total_requests": total_reqs,
            "succeeded_requests": succeeded,
            "upstream_failures": upstream_failures,
            "fast_fail_protected_requests": fast_rejected,
            "thread_wait_time_saved_ms": round(saved_wait_ms, 1),
            "final_breaker_state": state,
            "transitions": transitions,
            "svg_chart": svg,
        }

    def _benchmark_retries_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        clients = min(max(int(payload.get("concurrent_clients") or 80), 5), 2000)
        max_retries = min(max(int(payload.get("max_retries") or 4), 1), 8)
        base_delay_ms = float(payload.get("base_delay_ms") or 100.0)
        if base_delay_ms <= 0:
            raise ChaosResilienceValidationError("base_delay_ms pozitif olmalıdır.")

        rng = random.Random(42)  # nosec B311 - deterministic benchmark seed
        # Measure peak requests landing in the same 50ms bucket across strategies
        def _peak_bucket_load(mode: str) -> tuple[int, int]:
            buckets: dict[int, int] = {}
            total_attempts = 0
            for _c in range(clients):
                t_ms = 0.0
                for attempt in range(max_retries + 1):
                    total_attempts += 1
                    b = int(t_ms // 50.0)
                    buckets[b] = buckets.get(b, 0) + 1
                    if mode == "immediate_no_backoff":
                        t_ms += 5.0
                    elif mode == "exponential_no_jitter":
                        t_ms += base_delay_ms * (2 ** attempt)
                    else:
                        cap = min(5000.0, base_delay_ms * (2 ** attempt))
                        t_ms += rng.uniform(5.0, cap)
            return max(buckets.values(), default=0), total_attempts

        imm_peak, total_att = _peak_bucket_load("immediate_no_backoff")
        exp_peak, _ = _peak_bucket_load("exponential_no_jitter")
        jit_peak, _ = _peak_bucket_load("exponential_full_jitter")
        reduction_pct = round((1.0 - jit_peak / max(1, imm_peak)) * 100.0, 2)

        return {
            "concurrent_clients": clients,
            "max_retries": max_retries,
            "total_attempts_under_outage": total_att,
            "peak_50ms_concurrency": {
                "immediate_thundering_herd": imm_peak,
                "exponential_synchronized": exp_peak,
                "exponential_full_jitter_recommended": jit_peak,
            },
            "peak_spike_reduction_percent": reduction_pct,
            "recommendation": "Üstel geri çekilme + Tam Titreşim (Full-Jitter) eşzamanlı yeniden deneme fırtınasını kırar.",
        }

    def _calculate_slo_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _num(key: str, default: float) -> float:
            raw_v = payload.get(key)
            if raw_v is None or (isinstance(raw_v, str) and not raw_v.strip()):
                return default
            try:
                val = float(raw_v)
            except (TypeError, ValueError) as exc:
                raise ChaosResilienceValidationError(f"{key} geçerli bir sayı olmalıdır ({raw_v!r}).") from exc
            if not math.isfinite(val):
                raise ChaosResilienceValidationError(f"{key} sonlu bir sayı olmalıdır.")
            return val

        slo_pct = _num("slo_target_percent", 99.9)
        window_days = int(_num("window_days", 30))
        err_rate_1h = _num("error_rate_1h", 0.0004)
        err_rate_6h = _num("error_rate_6h", 0.0003)
        err_rate_72h = _num("error_rate_72h", 0.0002)

        if not (90.0 <= slo_pct < 100.0) or window_days <= 0:
            raise ChaosResilienceValidationError("slo_target_percent [90, 100) aralığında ve window_days > 0 olmalıdır.")
        for rate in (err_rate_1h, err_rate_6h, err_rate_72h):
            if not (0.0 <= rate <= 1.0) or not math.isfinite(rate):
                raise ChaosResilienceValidationError("Hata oranları 0.0 ile 1.0 arasında olmalıdır.")

        allowed_err_fraction = (100.0 - slo_pct) / 100.0
        total_minutes = window_days * 24.0 * 60.0
        budget_minutes = round(total_minutes * allowed_err_fraction, 2)

        burn_1h = round(err_rate_1h / allowed_err_fraction, 2)
        burn_6h = round(err_rate_6h / allowed_err_fraction, 2)
        burn_72h = round(err_rate_72h / allowed_err_fraction, 2)

        if burn_1h >= 14.4:
            alert_tier = "critical_page_1h_burn"
        elif burn_6h >= 6.0:
            alert_tier = "high_page_6h_burn"
        elif burn_72h >= 1.0:
            alert_tier = "warning_ticket_72h_burn"
        else:
            alert_tier = "healthy_within_budget"

        hours_to_exhaustion = (
            round((window_days * 24.0) / burn_1h, 1) if burn_1h > 0 else float(window_days * 24)
        )
        return {
            "slo_target_percent": slo_pct,
            "window_days": window_days,
            "error_budget_minutes": budget_minutes,
            "burn_rates": {"1h": burn_1h, "6h": burn_6h, "72h": burn_72h},
            "projected_hours_to_exhaustion_at_1h_rate": hours_to_exhaustion,
            "alert_tier": alert_tier,
            "budget_healthy": alert_tier == "healthy_within_budget",
        }

    def _export_report_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        cb = self._simulate_cb_sync(payload)
        ret = self._benchmark_retries_sync(payload)
        slo = self._calculate_slo_sync(payload)

        rep_id = f"sre-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "chaos-resilience" / rep_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        svg_path = out_dir / "circuit_breaker_timeline.svg"
        svg_path.write_text(cb["svg_chart"], encoding="utf-8")

        md = (
            f"# DeepPanda SRE Kaos Dayanıklılık & SLO Raporu\n\n"
            f"- **Rapor Kimliği:** `{rep_id}`\n"
            f"- **Arıza Profili:** `{cb['fault_profile']}` → Korunan hızlı-ret çağrısı: `{cb['fast_fail_protected_requests']}`\n"
            f"- **Full-Jitter Fırtına Azaltımı:** `%{ret['peak_spike_reduction_percent']}`\n"
            f"- **SLO (`%{slo['slo_target_percent']}`) Hata Bütçesi:** `{slo['error_budget_minutes']} dk` (`{slo['alert_tier']}`)\n"
        )
        md_bytes = md.encode("utf-8")
        md_path = out_dir / "SRE_RESILIENCE_REPORT.md"
        md_path.write_bytes(md_bytes)
        return {
            "report_id": rep_id,
            "report_dir": str(out_dir),
            "markdown_path": str(md_path),
            "svg_path": str(svg_path),
            "report_sha256": hashlib.sha256(md_bytes).hexdigest(),
        }

    def _design_event_topology_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Design Kafka/SQS/RabbitMQ event-driven topology with Outbox, Idempotency & DLQ guarantees."""
        broker = str(payload.get("broker") or "kafka").strip().lower()
        if broker not in {"kafka", "sqs_eventbridge", "rabbitmq"}:
            raise ChaosResilienceValidationError("broker 'kafka', 'sqs_eventbridge' veya 'rabbitmq' olmalıdır.")
        domain = str(payload.get("domain") or "orders").strip().lower()[:40] or "orders"
        partitions = min(max(int(payload.get("partitions") or 12), 1), 256)
        max_retries = min(max(int(payload.get("max_retries") or 5), 1), 20)

        outbox_ddl = (
            f"CREATE TABLE IF NOT EXISTS {domain}_outbox (\n"
            "    event_id UUID PRIMARY KEY,\n"
            "    aggregate_id TEXT NOT NULL,\n"
            "    event_type TEXT NOT NULL,\n"
            "    idempotency_key TEXT NOT NULL UNIQUE,\n"
            "    payload JSONB NOT NULL,\n"
            "    traceparent TEXT NOT NULL,\n"
            "    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),\n"
            "    published_at TIMESTAMPTZ\n"
            ");"
        )
        return {
            "broker": broker,
            "domain": domain,
            "partitions_or_shards": partitions,
            "delivery_semantics": "at_least_once_with_idempotent_consumer",
            "idempotency": {
                "header": "Idempotency-Key",
                "dedupe_store": "postgresql_unique_or_redis_ttl",
                "ttl_hours": 24,
            },
            "retry_and_dlq": {
                "strategy": "exponential_backoff_full_jitter",
                "max_receive_count": max_retries,
                "dlq_topic_or_queue": f"{domain}.events.dlq",
                "consumer_lag_alarm_threshold": partitions * 250,
            },
            "trace_propagation": "W3C traceparent + OpenTelemetry span links",
            "outbox_ddl": outbox_ddl,
        }

    def _generate_observability_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Generate Prometheus alert rules, Grafana dashboard JSON & OpenTelemetry logging config."""
        svc = str(payload.get("service_name") or "deeppanda-backend").strip()[:60] or "deeppanda-backend"
        p95_ms = min(max(int(payload.get("p95_budget_ms") or 300), 20), 30_000)

        prom_rules = (
            "groups:\n"
            f"  - name: {svc}-sli-alerts\n"
            "    rules:\n"
            f"      - alert: HighP95Latency_{svc.replace('-', '_')}\n"
            f'        expr: histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{{service="{svc}"}}[5m])) by (le)) > {p95_ms / 1000:.3f}\n'
            "        for: 5m\n"
            "        labels:\n          severity: page\n"
            f"      - alert: High5xxBurnRate_{svc.replace('-', '_')}\n"
            f'        expr: sum(rate(http_requests_total{{service="{svc}",status=~"5.."}}[5m])) / clamp_min(sum(rate(http_requests_total{{service="{svc}"}}[5m])), 1) > 0.01\n'
            "        for: 5m\n"
            "        labels:\n          severity: critical\n"
        )
        grafana_dashboard = {
            "title": f"{svc} — Golden Signals (RED + Queue Lag)",
            "panels": [
                {"id": 1, "title": "RPS & 5xx Error Rate", "type": "timeseries"},
                {"id": 2, "title": f"p95 Latency (Budget {p95_ms} ms)", "type": "timeseries"},
                {"id": 3, "title": "Broker DLQ Depth & Consumer Lag", "type": "stat"},
            ],
        }
        otel_logging = {
            "service.name": svc,
            "structured_json_fields": ["timestamp_utc", "level", "trace_id", "span_id", "request_id", "duration_ms", "status_code"],
            "compatible_sinks": ["Prometheus/Grafana", "OpenTelemetry OTLP", "Datadog", "AWS CloudWatch", "New Relic"],
        }
        return {
            "service_name": svc,
            "prometheus_alert_rules_yaml": prom_rules,
            "grafana_dashboard_json": grafana_dashboard,
            "otel_structured_logging": otel_logging,
        }
