"""Tests for the Isolated Parallel Multi-Agent Orchestrator & Steps 1-6 Audit."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.main import create_app
from app.model_routing import ModelRoutingPreferences
from app.parallel_orchestrator import (
    build_multi_agent_isolation_audit,
    curate_isolated_memory_proposal,
    run_parallel_orchestration,
    safe_trace_output_path,
)
from app.plugins.multi_agent import MultiAgentApprovalRequired
from fastapi.testclient import TestClient


class _FakeGateway:
    def __init__(self, script: list[dict[str, object]]) -> None:
        self._script = list(script)
        self.calls: list[tuple[str, str, dict[str, object]]] = []
        self.memory_proposals: list[dict[str, object]] = []

    async def invoke(self, plugin: str, action: str, payload: dict[str, object] | None = None) -> dict[str, object]:
        req = dict(payload or {})
        self.calls.append((plugin, action, req))
        if (plugin, action) == ("ollama", "models"):
            return {"default_model": "qwen2.5-coder:7b", "models": [{"name": "qwen2.5-coder:7b"}]}
        if (plugin, action) == ("memory", "propose"):
            self.memory_proposals.append(req)
            return {"status": "proposed", "proposal_id": "p1"}
        if (plugin, action) == ("ollama", "chat"):
            nxt = self._script.pop(0) if self._script else {"content": "Tamam"}
            if nxt.get("sleep"):
                await asyncio.sleep(float(nxt["sleep"]))
            if nxt.get("raise"):
                raise RuntimeError(str(nxt["raise"]))
            return {"message": {"content": str(nxt.get("content", ""))}}
        return {}


class ParallelOrchestratorTests(unittest.TestCase):
    def test_step1_sandbox_blocks_traversal_reserved_and_invalid_trace(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "workspace_out"
            ok_path = safe_trace_output_path(root, "abcd1234ef", "rapor.md")
            self.assertEqual(ok_path.name, "rapor.md")
            with self.assertRaises(ValueError):
                safe_trace_output_path(root, "../bad", "rapor.md")
            with self.assertRaises(ValueError):
                safe_trace_output_path(root, "abcd1234ef", "CON.py")
            with self.assertRaises(ValueError):
                safe_trace_output_path(root, "abcd1234ef", " ")

    def test_step2_4_5_6_router_retry_parallel_fault_isolation_and_python_self_correction(self) -> None:
        route_json = json.dumps(
            {
                "requires_tools": True,
                "subtasks": [
                    {
                        "task_id": "t1",
                        "task_type": "NORMAL_TASK",
                        "instruction": "Ankara saha ozet tablosunu hazirla",
                        "target_filename": "ankara_ozet.md",
                    },
                    {
                        "task_id": "t2",
                        "task_type": "IDE_TASK",
                        "instruction": "Toplam hesaplayan python betigi yaz",
                        "target_filename": "hesapla.py",
                    },
                    {
                        "task_id": "t3",
                        "task_type": "DESIGN_TASK",
                        "instruction": "Arayuz taslagi hazirla",
                        "target_filename": "ui.html",
                    },
                ],
            }
        )
        gw = _FakeGateway(
            [
                # Attempt 1 router malformed -> forces Step 2 retry!
                {"content": "{bad json"},
                {"content": route_json},
                # 3 parallel workers: t1 succeeds, t2 broken python -> fixed cleanly, t3 fails/crashes
                {"content": "# Ankara Saha Ozeti\n- Gelir: 100\n"},
                {"content": "def calc(:\n    return 1"},
                {"raise": "simulated worker crash"},
                # Self-correction for t2:
                {"content": "def calc(x: int) -> int:\n    return x + 1\n"},
                # Synthesis + Curator:
                {"content": "Ankara raporu ve Python betigi hazir."},
                {"content": "NONE"},
            ]
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            res = asyncio.run(
                run_parallel_orchestration(
                    gw,
                    ModelRoutingPreferences(),
                    request_text="Ankara saha ozeti ve hesapla.py uret",
                    data_dir=Path(tmpdir),
                    timeout_s=5.0,
                )
            )
            self.assertEqual(res["router_retries"], 1)
            self.assertEqual(len(res["worker_results"]), 3)
            by_id = {w["task_id"]: w for w in res["worker_results"]}
            self.assertEqual(by_id["t1"]["status"], "success")
            self.assertEqual(by_id["t2"]["status"], "success")
            self.assertTrue(by_id["t2"]["self_corrected"])
            self.assertEqual(by_id["t2"]["verification"], "py_compile+ruff_ok")
            self.assertEqual(by_id["t3"]["status"], "failed")
            self.assertEqual(len(res["files"]), 2)
            self.assertGreaterEqual(res["timings_ms"]["total_ms"], 0)
            # Step 3: Workers must never receive the core_chat isolation prompt!
            ollama_calls = [c for c in gw.calls if c[:2] == ("ollama", "chat")]
            worker_prompts = [c[2]["messages"][0]["content"] for c in ollama_calls]
            self.assertFalse(any("sohbet ve sentez katmanısın" in p and "hesaplayan python" in str(c) for p, c in zip(worker_prompts, ollama_calls, strict=True)))

    def test_step3_curator_blocks_secret_leakage(self) -> None:
        gw = _FakeGateway([])
        out = asyncio.run(
            curate_isolated_memory_proposal(
                gw,
                ModelRoutingPreferences(),
                "api_key=sk-secret12345678901234567890",
                "ok",
                {"models": []},
                None,
            )
        )
        self.assertEqual(out, {"proposed": False, "reason": "filtered_by_dlp_guard"})
        self.assertEqual(gw.memory_proposals, [])

    def test_plugin_gateway_approval_audit_and_file_download_endpoint(self) -> None:
        audit = build_multi_agent_isolation_audit()
        self.assertEqual(audit["status"], "audited")
        self.assertTrue(audit["isolation_steps"]["step_1_path_and_permission_contracts"]["core_chat_fs_isolated"])

        app = create_app()
        with TestClient(app) as client:
            r_audit = client.post("/api/plugins/multi_agent/actions/audit_multi_agent_isolation", json={"payload": {}})
            self.assertEqual(r_audit.status_code, 200)
            r_bad_path = client.get("/api/multi-agent/files/not-valid-trace/rapor.md")
            self.assertEqual(r_bad_path.status_code, 400)

        gw = app.state.plugin_gateway
        with self.assertRaises(MultiAgentApprovalRequired):
            asyncio.run(gw.invoke("multi_agent", "parallel_orchestrate", {"request": "Test", "approved": False}))

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "workspace_out"
            f = safe_trace_output_path(root, "abcd1234ef", "cikti.txt")
            f.write_text("merhaba", encoding="utf-8")
            with patch("app.main.resolve_workspace_out_dir", return_value=root), TestClient(app) as client:
                dl = client.get("/api/multi-agent/files/abcd1234ef/cikti.txt")
                self.assertEqual(dl.status_code, 200)
                self.assertEqual(dl.text, "merhaba")


if __name__ == "__main__":
    unittest.main()
