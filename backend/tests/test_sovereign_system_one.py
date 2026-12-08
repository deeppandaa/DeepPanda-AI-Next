"""Tests for Clean-Room `System-One` Zero-Generation Probabilistic Decision Gate & 64-Cell Expert Atlas."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from app.main import app
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.sovereign_system_one import (
    SovereignPathwayAtlas,
    evaluate_system_one_decisions,
    render_neural_expert_map_svg,
)
from fastapi.testclient import TestClient


def test_system_one_probabilistic_decisions_and_zero_generation() -> None:
    risky_res = evaluate_system_one_decisions(
        {
            "state": (
                "PR #482 modifies auth/payment_gateway.py using raw SQL string concatenation "
                "and eval(); no tests included, critical SQL injection vulnerability."
            ),
            "questions": {
                "review": {
                    "type": "choice",
                    "instructions": "What review action should be taken?",
                    "options": ["merge", "request_changes", "comment"],
                },
                "risky": {
                    "type": "noul",
                    "instructions": "Is this change risky for production?",
                },
                "severity": {
                    "type": "score",
                    "instructions": "Severity from 1 (low) to 5 (critical)?",
                    "options": ["1", "2", "3", "4", "5"],
                },
            },
        }
    )

    assert risky_res["mode"] == "system_one_zero_generation"
    assert risky_res["tokens_generated"] == 0
    assert risky_res["prompt_tokens_read"] > 0
    assert risky_res["svg_chart"].startswith("<svg")

    rev = risky_res["decisions"]["review"]
    assert rev["chosen"] == "request_changes"
    assert abs(sum(rev["probabilities"].values()) - 1.0) < 1e-2
    assert 0.0 <= rev["normalized_entropy"] <= 1.0
    assert 0.0 <= rev["confidence"] <= 1.0
    assert isinstance(rev["abstain_recommended"], bool)

    risky_q = risky_res["decisions"]["risky"]
    assert risky_q["chosen"] == "yes"
    assert risky_q["yes_probability"] > 0.5

    sev_q = risky_res["decisions"]["severity"]
    assert sev_q["expected_score"] > 3.0

    clean_res = evaluate_system_one_decisions(
        {
            "state": (
                "Release v2.1.0: all tests pass, 0 errors, signed MSIX verified, "
                "clean SBOM with no vulnerabilities."
            ),
            "questions": {
                "release_gate": {
                    "type": "choice",
                    "instructions": "Should we approve or block release?",
                    "options": ["approve", "block", "rollback"],
                },
                "risky": {
                    "type": "noul",
                    "instructions": "Is there any blocking defect?",
                },
            },
        }
    )
    assert clean_res["tokens_generated"] == 0
    assert clean_res["decisions"]["release_gate"]["chosen"] == "approve"
    assert clean_res["decisions"]["risky"]["chosen"] == "no"


def test_pathway_atlas_online_learning_persistence_and_xss_safe_svg(tmp_path: Path) -> None:
    atlas = SovereignPathwayAtlas(base_dir=tmp_path)
    recurring_pattern = [
        [0.95 if hi in {(li) % 8, (li + 1) % 8} else 0.05 for hi in range(8)]
        for li in range(8)
    ]

    first_snap = atlas.observe_turn_heat(recurring_pattern)
    last_snap = first_snap
    for _ in range(6):
        last_snap = atlas.observe_turn_heat(recurring_pattern)

    assert last_snap["total_turns_observed"] == 7
    assert last_snap["tier_distribution"] == {
        "HOT_VRAM_PINNED": 16,
        "WARM_IGPU_SHARED_47GB": 32,
        "COLD_NVME_STREAM": 16,
    }
    assert last_snap["router_lookahead_prefetch_accuracy"] > first_snap["router_lookahead_prefetch_accuracy"]
    assert last_snap["fast_memory_tier_hit_rate"] >= 0.75
    assert (tmp_path / "dp_pathway_atlas.json").is_file()

    # Reload from disk and verify persistence
    reloaded = SovereignPathwayAtlas(base_dir=tmp_path).snapshot()
    assert reloaded["total_turns_observed"] == 7

    # XSS escape test on SVG rendering
    malicious_svg = render_neural_expert_map_svg(
        last_snap,
        decision_summary={
            "headline": "<script>alert(1)</script>",
            "chosen": "<img onerror=1>",
            "probabilities": {"<img onerror=1>": 0.8, "safe": 0.2},
            "confidence": 0.75,
            "normalized_entropy": 0.25,
            "prompt_tokens_read": 24,
            "latency_ms": 12.4,
        },
    )
    assert "<script>" not in malicious_svg
    assert "&lt;script&gt;" in malicious_svg


def test_native_brain_plugin_and_v1_systemone_endpoint() -> None:
    plugin = DeepPandaNativeBrainPlugin()
    out = asyncio.run(
        plugin.invoke(
            "system_one_decide",
            {
                "state": "SCADA 4-20 mA sensor reads 1.8 mA (< 3.6 mA wire_break critical fault).",
                "question": "Select PLC interlock command",
                "options": ["normal_run", "alarm_trip"],
            },
        )
    )
    assert out["tokens_generated"] == 0
    assert out["decisions"]["decision"]["chosen"] == "alarm_trip"

    atlas_out = asyncio.run(plugin.invoke("neural_expert_atlas", {}))
    assert atlas_out["svg_chart"].startswith("<svg")
    assert atlas_out["tier_distribution"]["HOT_VRAM_PINNED"] == 16

    with TestClient(app) as client:
        resp = client.post(
            "/v1/systemone",
            json={
                "state": "All tests pass, 0 errors, clean signed artifact.",
                "questions": {
                    "gate": {
                        "type": "choice",
                        "options": ["merge", "request_changes"],
                    }
                },
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["tokens_generated"] == 0
        assert body["decisions"]["gate"]["chosen"] == "merge"

        plug_resp = client.post(
            "/api/plugins/deeppanda_native_brain/actions/system_one_decide",
            json={
                "payload": {
                    "state": "Untested PR with eval() and SQL injection.",
                    "options": ["approve", "request_changes"],
                }
            },
        )
        assert plug_resp.status_code == 200
        assert plug_resp.json()["decisions"]["decision"]["chosen"] == "request_changes"

        bad = client.post("/v1/systemone", json={"state": ""})
        assert bad.status_code == 422

    with pytest.raises(ValueError):
        evaluate_system_one_decisions({"state": "test", "options": ["only_one"]})
