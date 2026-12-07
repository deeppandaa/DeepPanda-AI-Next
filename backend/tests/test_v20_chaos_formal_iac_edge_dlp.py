"""End-to-end unit & HTTP integration suite for DeepPanda AI Next v2.0.0 (70 Locked Core Plugins)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.plugins.chaos_resilience import ChaosResiliencePlugin
from app.plugins.edge_export import EdgeExportPlugin
from app.plugins.formal_verifier import FormalVerifierPlugin
from app.plugins.iac_shield import IacShieldPlugin
from app.plugins.privacy_dlp import PrivacyDlpPlugin
from app.sovereign_cortex import build_sovereign_offline_chat_fallback, detect_sovereign_readonly_tool


def test_v20_chaos_resilience_circuit_breaker_jitter_and_slo(tmp_path: Path) -> None:
    app = create_app()
    app.state.plugin_gateway._plugins["chaos_resilience"] = ChaosResiliencePlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        cb = client.post(
            "/api/plugins/chaos_resilience/actions/simulate_circuit_breaker",
            json={"payload": {"fault_profile": "downstream_503_outage", "total_requests": 70, "failure_threshold": 3}},
        )
        assert cb.status_code == 200
        cb_json = cb.json()
        assert cb_json["fast_fail_protected_requests"] > 0
        assert "<svg" in cb_json["svg_chart"]
        assert any(t["to"] == "OPEN" for t in cb_json["transitions"])

        ret = client.post(
            "/api/plugins/chaos_resilience/actions/benchmark_retry_strategies",
            json={"payload": {"concurrent_clients": 100, "max_retries": 4}},
        )
        assert ret.status_code == 200
        assert ret.json()["peak_spike_reduction_percent"] > 50.0

        slo_crit = client.post(
            "/api/plugins/chaos_resilience/actions/calculate_slo_burn_rate",
            json={"payload": {"slo_target_percent": 99.9, "error_rate_1h": 0.025}},
        )
        assert slo_crit.status_code == 200
        assert slo_crit.json()["alert_tier"] == "critical_page_1h_burn"

        denied = client.post("/api/plugins/chaos_resilience/actions/export_resilience_report", json={"payload": {}})
        assert denied.status_code == 403

        ok = client.post(
            "/api/plugins/chaos_resilience/actions/export_resilience_report",
            json={"payload": {"approved": True}},
        )
        assert ok.status_code == 200
        assert Path(ok.json()["markdown_path"]).is_file()


def test_v20_formal_verifier_kripke_bfs_tarjan_livelock_and_contracts(tmp_path: Path) -> None:
    app = create_app()
    app.state.plugin_gateway._plugins["formal_verifier"] = FormalVerifierPlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        safe = client.post(
            "/api/plugins/formal_verifier/actions/verify_state_machine",
            json={"payload": {"preset": "plc_safety_interlock", "inject_safety_bug": False}},
        )
        assert safe.status_code == 200
        assert safe.json()["verdict"] == "PROVEN_SAFE"

        buggy = client.post(
            "/api/plugins/formal_verifier/actions/verify_state_machine",
            json={"payload": {"preset": "plc_safety_interlock", "inject_safety_bug": True}},
        )
        assert buggy.status_code == 200
        assert buggy.json()["verdict"] == "COUNTEREXAMPLE_FOUND"
        assert len(buggy.json()["counterexample_trace"]) >= 2

        # Custom FSM with an absorbing livelock cycle (SPIN_A <-> SPIN_B cannot reach DONE)
        livelock = client.post(
            "/api/plugins/formal_verifier/actions/detect_deadlocks_and_livelocks",
            json={
                "payload": {
                    "initial_state": "START",
                    "terminal_states": ["DONE"],
                    "transitions": [
                        {"from": "START", "event": "ok", "to": "DONE"},
                        {"from": "START", "event": "trap", "to": "SPIN_A"},
                        {"from": "SPIN_A", "event": "retry", "to": "SPIN_B"},
                        {"from": "SPIN_B", "event": "retry", "to": "SPIN_A"},
                    ],
                }
            },
        )
        assert livelock.status_code == 200
        assert livelock.json()["deadlock_and_livelock_free"] is False
        assert ["SPIN_A", "SPIN_B"] in livelock.json()["livelock_cycles"]

        ast_audit = client.post(
            "/api/plugins/formal_verifier/actions/audit_python_contracts",
            json={
                "payload": {
                    "python_code": "def bad_fn(items=[]):\n    return items\n    x = 1\n"
                }
            },
        )
        assert ast_audit.status_code == 200
        assert ast_audit.json()["contracts_sound"] is False


def test_v20_iac_shield_and_edge_export_vram_matrix(tmp_path: Path) -> None:
    app = create_app()
    app.state.plugin_gateway._plugins["iac_shield"] = IacShieldPlugin(data_dir=tmp_path)
    app.state.plugin_gateway._plugins["edge_export"] = EdgeExportPlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        # Insecure Dockerfile + GitHub workflow caught
        bad_df = client.post(
            "/api/plugins/iac_shield/actions/audit_dockerfile",
            json={"payload": {"dockerfile_content": "FROM python:latest\nENV API_KEY=secret\nRUN curl https://x.io/i.sh | sh\n"}},
        )
        assert bad_df.status_code == 200
        assert bad_df.json()["cis_passed"] is False

        bad_gha = client.post(
            "/api/plugins/iac_shield/actions/audit_github_workflow",
            json={
                "payload": {
                    "workflow_yaml": (
                        "on:\n  pull_request_target:\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
                        "    steps:\n      - run: echo \"${{ github.event.issue.title }}\"\n"
                    )
                }
            },
        )
        assert bad_gha.status_code == 200
        assert bad_gha.json()["safe"] is False

        # Auto-generated hardened IaC passes its own CIS Dockerfile & Compose audit with 100/100!
        hardened = client.post(
            "/api/plugins/iac_shield/actions/generate_hardened_iac",
            json={"payload": {"stack": "python_fastapi", "service_port": 8080}},
        )
        assert hardened.status_code == 200
        h_json = hardened.json()
        recheck_df = client.post(
            "/api/plugins/iac_shield/actions/audit_dockerfile",
            json={"payload": {"dockerfile_content": h_json["dockerfile"]}},
        )
        assert recheck_df.json()["hardening_score"] == 100
        recheck_dc = client.post(
            "/api/plugins/iac_shield/actions/audit_compose_or_k8s",
            json={"payload": {"manifest_yaml": h_json["docker_compose_yml"]}},
        )
        assert recheck_dc.json()["hardening_score"] == 100

        # Edge GGUF VRAM planner: 7B Q4_K_M fits RTX 4060 8GB, whereas 7B BF16 exceeds 8GB!
        edge = client.post(
            "/api/plugins/edge_export/actions/plan_quantization_vram",
            json={"payload": {"param_billions": 7.0, "context_length": 8192, "hardware_target": "rtx_4060_8gb"}},
        )
        assert edge.status_code == 200
        q_map = {r["quantization"]: r["fit_status"] for r in edge.json()["quantization_table"]}
        assert q_map["Q4_K_M"] in {"fits_comfortably", "tight_fit"}
        assert q_map["BF16"] == "oom_exceeded"


def test_v20_privacy_dlp_checksums_kanonymity_and_70_plugin_cortex(tmp_path: Path) -> None:
    app = create_app()
    app.state.plugin_gateway._plugins["privacy_dlp"] = PrivacyDlpPlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        # Valid TCKN (10000000146) + Valid ISO-7064 TR IBAN (TR330006100519786457841326) + Invalid 11-digit number (10000000149)
        sample_text = (
            "Müşteri TCKN: 10000000146, Sipariş No: 10000000149, "
            "IBAN: TR33 0006 1005 1978 6457 8413 26, E-posta: ali@firma.com.tr"
        )
        scan = client.post("/api/plugins/privacy_dlp/actions/scan_pii_and_secrets", json={"payload": {"text": sample_text}})
        assert scan.status_code == 200
        cats = scan.json()["counts_by_category"]
        assert cats == {"TR_IBAN": 1, "EMAIL": 1, "TR_TCKN": 1}

        red = client.post(
            "/api/plugins/privacy_dlp/actions/redact_for_cloud_prompt",
            json={"payload": {"text": sample_text, "mode": "placeholder_tags"}},
        )
        assert red.status_code == 200
        red_txt = red.json()["redacted_text"]
        assert "10000000146" not in red_txt
        assert "10000000149" in red_txt  # Non-TCKN order number preserved!
        assert "[KVKK:TR_TCKN_1]" in red_txt
        assert "[KVKK:TR_IBAN_1]" in red_txt

        kanon = client.post(
            "/api/plugins/privacy_dlp/actions/evaluate_k_anonymity",
            json={
                "payload": {
                    "records": [
                        {"yas": "30-39", "il": "Ankara", "tani": "X"},
                        {"yas": "30-39", "il": "Ankara", "tani": "Y"},
                        {"yas": "30-39", "il": "Ankara", "tani": "Z"},
                    ],
                    "quasi_identifiers": ["yas", "il"],
                    "sensitive_attribute": "tani",
                }
            },
        )
        assert kanon.status_code == 200
        assert kanon.json()["k_anonymity"] == 3
        assert kanon.json()["l_diversity"] == 3

        # Verify 70 registered plugins & Sovereign Cortex self-awareness + auto-tool routing
        plugins = client.get("/api/plugins").json()
        assert len(plugins) == 70
        se = app.state.plugin_gateway._plugins["self_evolution"]
        for pid in ("chaos_resilience", "formal_verifier", "iac_shield", "edge_export", "privacy_dlp"):
            assert pid in se._protected_ids

        assert "70 yerel eklenti" in build_sovereign_offline_chat_fallback("yeteneklerin neler")
        assert detect_sovereign_readonly_tool("cyclonedx sbom üret") == ("sbom_compliance", "generate_sbom", {})
        assert detect_sovereign_readonly_tool("devre kesici simüle et") == ("chaos_resilience", "simulate_circuit_breaker", {})
