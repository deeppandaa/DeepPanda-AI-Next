from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from app.dynamic_shapes import (
    ShapeRecompilationTracker,
    analyze_sequence_dynamicity,
    compute_sequence_buckets,
    scan_python_dynamic_ops,
    snap_image_resolution_bucket,
    snap_ollama_ctx_bucket,
)
from app.plugins.lora_studio import LoraStudioApprovalRequired, LoraStudioPlugin
from app.plugins.ollama import OllamaPlugin


def test_sequence_dynamicity_and_64_aligned_percentile_bucketing() -> None:
    # Simulate highly variable text lengths (like SQuAD / agent SFT trajectories)
    lengths = [60 + ((i * 137) % 1400) for i in range(95)]  # 95 is not divisible by batch_size=4
    dyn = analyze_sequence_dynamicity(lengths, batch_size=4, drop_last=False)
    assert dyn["tail_batch_causes_extra_shape"] is True
    assert dyn["unique_shape_count"] > 10
    assert dyn["dynamicity_level"] == "high"
    assert dyn["naive_static_max_pad_waste_ratio"] > 0.35

    bucketed = compute_sequence_buckets(lengths, num_buckets=4, align_to=64, batch_size=4, drop_last=True)
    assert all(b % 64 == 0 for b in bucketed["buckets"])
    assert bucketed["after_unique_shapes"] <= 4
    assert bucketed["after_unique_shapes"] < bucketed["before_unique_shapes"]
    assert bucketed["recompilation_reduction_pct"] > 60.0
    assert bucketed["bucketed_pad_waste_ratio"] < bucketed["naive_static_pad_waste_ratio"]


def test_static_ast_scanner_detects_dynamic_ops_and_accepts_static_torch_where() -> None:
    dynamic_code = """
import torch
from torch.utils.data import DataLoader

class InnerNet(torch.nn.Module):
    def forward(self, x):
        idx = torch.nonzero(x)
        if x.sum().item() > 0:
            x = x[x > 0]
        return x.sum(), idx

dl = DataLoader([1, 2, 3], batch_size=7)
"""
    report = scan_python_dynamic_ops(dynamic_code, filename="dyn_ops.py")
    assert report["static_graph_ready"] is False
    kinds = {f["kind"] for f in report["findings"]}
    assert "boolean_mask_indexing" in kinds
    assert "dynamic_op_nonzero" in kinds
    assert "host_sync_in_forward_item" in kinds
    assert "dataloader_missing_drop_last" in kinds

    static_code = """
import torch
from torch.utils.data import DataLoader

class InnerNetStatic(torch.nn.Module):
    def forward(self, x):
        x = torch.where(x > 0, x, torch.zeros_like(x))
        return x.sum()

dl = DataLoader([1, 2, 3], batch_size=7, drop_last=True)
"""
    clean_report = scan_python_dynamic_ops(static_code, filename="dyn_ops_static.py")
    assert clean_report["finding_count"] == 0
    assert clean_report["static_graph_ready"] is True


def test_shape_recompilation_tracker_distinguishes_input_change_vs_dynamic_op() -> None:
    tracker = ShapeRecompilationTracker()

    # Step 0: initial shape (20, 400) -> (20, 400) (Recompiled due to new input shape)
    ev0 = tracker.record_step("Net/0/ReLU", (20, 400), (20, 400), step=0)
    assert ev0 is not None and ev0["new_in"] is True and ev0["suspected_dynamic_op"] is False

    # Step 1: SAME input shape (20, 400) on static module -> None (cached graph, zero recompilation!)
    assert tracker.record_step("Net/0/ReLU", (20, 400), (20, 400), step=1) is None

    # Step 0 & Step 1 on dynamic module `x[x > 0]`: same input (20, 400) produces (198,) then (211,)!
    tracker.record_step("Net/1/InnerNet", (20, 400), (198,), step=0)
    ev_dyn = tracker.record_step("Net/1/InnerNet", (20, 400), (211,), step=1)
    assert ev_dyn is not None
    assert ev_dyn["new_in"] is False and ev_dyn["new_out"] is True
    assert ev_dyn["suspected_dynamic_op"] is True

    # Step 2: input batch size changes 20 -> 30 (new_in=True, expected input recompilation)
    ev2 = tracker.record_step("Net/0/ReLU", (30, 400), (30, 400), step=2)
    assert ev2 is not None and ev2["new_in"] is True and ev2["suspected_dynamic_op"] is False

    summary = tracker.analyse_dynamicity()
    assert summary["suspected_dynamic_op_modules"] == ["Net/1/InnerNet"]
    assert summary["module_leaderboard"][0]["module"] == "Net/1/InnerNet"


def test_lora_studio_dynamicity_bucketing_and_ollama_ctx_floor(tmp_path: Path) -> None:
    plugin = LoraStudioPlugin(datasets_dir=tmp_path / "lora")

    # 1. Analyze real 480-row seed dataset `offline_agent_tasks_500`
    analysis = asyncio.run(
        plugin.invoke(
            "analyze_dynamicity",
            {"dataset_name": "offline_agent_tasks_500", "batch_size": 4, "num_buckets": 4},
        )
    )
    assert analysis["dataset_name"] == "offline_agent_tasks_500"
    assert analysis["dynamicity"]["sample_count"] == 480
    assert analysis["bucketing_plan"]["after_unique_shapes"] <= 4
    assert analysis["bucketing_plan"]["bucketed_pad_waste_ratio"] < analysis["bucketing_plan"]["naive_static_pad_waste_ratio"]

    # 2. Saving bucketed dataset requires approval
    with pytest.raises(LoraStudioApprovalRequired):
        asyncio.run(
            plugin.invoke(
                "bucket_dataset",
                {"dataset_name": "offline_agent_tasks_500", "save_as": "bucketed_sft"},
            )
        )

    saved = asyncio.run(
        plugin.invoke(
            "bucket_dataset",
            {
                "approved": True,
                "dataset_name": "offline_agent_tasks_500",
                "num_buckets": 4,
                "save_as": "bucketed_sft",
            },
        )
    )
    assert saved["status"] == "bucketed_saved"
    assert saved["record_count"] == 480
    assert Path(saved["saved_path"]).is_file()

    # 3. Training plan includes --group_by_length, --dataloader_drop_last, and TORCHINDUCTOR_CACHE_DIR
    plan = asyncio.run(plugin.invoke("generate_training_plan", {"dataset_name": "bucketed_sft", "vram_gb": 8.0}))
    assert "--group_by_length" in plan["wsl2_training_command"]
    assert "--dataloader_drop_last" in plan["wsl2_training_command"]
    assert "TORCHINDUCTOR_CACHE_DIR=" in plan["wsl2_training_command"]

    # 4. Ollama ctx bucket floor prevents 8192 <-> 16384 KV-cache runner ping-pong when configured
    assert snap_ollama_ctx_bucket(8192, floor_ctx=16384) == 16384
    assert snap_image_resolution_bucket(500) == 512

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"message": {"content": "{}"}}

    class FakeClient:
        body: dict[str, Any] | None = None

        def __init__(self, **_: Any) -> None:
            pass

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def post(self, path: str, json: dict[str, Any]) -> FakeResp:
            FakeClient.body = json
            return FakeResp()

    with (
        patch.dict(os.environ, {"OLLAMA_CTX_BUCKET_FLOOR": "16384"}),
        patch("app.plugins.ollama.httpx.AsyncClient", FakeClient),
    ):
        asyncio.run(OllamaPlugin().invoke("chat", {"message": "plan", "max_context_tokens": 8192}))
        assert FakeClient.body is not None
        assert FakeClient.body["options"]["num_ctx"] == 16384
