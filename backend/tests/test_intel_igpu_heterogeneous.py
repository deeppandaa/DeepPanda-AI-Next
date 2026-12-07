"""Tests for Heterogeneous Dual-GPU, Intel iGPU FP16 IR + KV-Cache, 768-D Embeddings & Intel XTU Advisor."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
import tempfile
import unittest

from app.intel_igpu_coprocessor import (
    _estimate_wddm_shared_gpu_gb,
    get_intel_igpu_dream_engine,
    plan_heterogeneous_workload,
    probe_heterogeneous_gpus,
    probe_intel_xtu_and_silicon,
    probe_quicksync_encoders,
)
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.edge_export import EdgeExportPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.plugins.ktransformers_bridge import KTransformersPlugin
from app.plugins.media import MediaPlugin
from app.plugins.ollama import OllamaPlugin
from app.plugins.system import SystemPlugin


class IntelIGPUHeterogeneousTests(unittest.TestCase):
    def test_wddm_shared_gpu_memory_formula_matches_modern_intel_driver(self) -> None:
        self.assertAlmostEqual(_estimate_wddm_shared_gpu_gb(63.69, "32.0.101.7092"), 47.77, places=2)
        self.assertAlmostEqual(_estimate_wddm_shared_gpu_gb(64.0, "27.20.100.8681"), 32.0, places=2)

    def test_topology_probe_32b_hybrid_layer_planner_and_xtu_advisor(self) -> None:
        topo = probe_heterogeneous_gpus()
        self.assertIn("primary_dgpu", topo)
        self.assertIn("secondary_intel_igpu", topo)
        self.assertGreater(topo["system_ram_total_gb"], 1.0)

        plan = plan_heterogeneous_workload(
            {
                "dgpu_vram_gb": 8.0,
                "shared_igpu_gb": 47.77,
                "param_billions": 32.0,
                "context_length": 16384,
                "offload_auxiliary_to_intel_igpu": True,
            }
        )
        self.assertFalse(plan["fits_dgpu_8gb_alone"])
        self.assertTrue(plan["fits_heterogeneous_dgpu_plus_47gb_shared"])
        self.assertEqual(
            plan["layer_allocation"]["primary_dgpu_cuda_layers"]
            + plan["layer_allocation"]["intel_igpu_and_shared_pool_layers"],
            plan["layer_allocation"]["total_layers"],
        )

        xtu = probe_intel_xtu_and_silicon({"param_billions": 32.0})
        self.assertIn("ai_dual_gpu_sustained", xtu["xtu_profiles"])
        self.assertTrue(xtu["svg_chart"].startswith("<svg"))
        self.assertGreaterEqual(len(xtu["pre_reboot_and_bios_checklist"]), 3)

    def test_system_edge_ktransformers_and_media_expose_intel_igpu_capabilities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gw = PluginGateway()
            sys_p = SystemPlugin(gw, data_dir=Path(tmp))
            edge_p = EdgeExportPlugin(data_dir=Path(tmp))
            kt_p = KTransformersPlugin(database_path=Path(tmp) / "kt.db")
            media_p = MediaPlugin(gw)

            hw = asyncio.run(sys_p.invoke("hardware", {}))
            self.assertIn("heterogeneous_gpus", hw)

            xtu_res = asyncio.run(sys_p.invoke("xtu_tuning_advisor", {"param_billions": 46.0}))
            self.assertIn("xtu_profiles", xtu_res)

            profs = asyncio.run(sys_p.invoke("runtime_profiles", {}))
            igpu_prof = next(p for p in profs["profiles"] if p["id"] == "intel_igpu_coprocessor")
            self.assertEqual(igpu_prof["resolved_role_models"]["embedding"], "intel-igpu-embed:768")

            edge_plan = asyncio.run(
                edge_p.invoke(
                    "plan_quantization_vram",
                    {
                        "param_billions": 32.0,
                        "context_length": 16384,
                        "hardware_target": "rtx4060_plus_intel_igpu_47gb",
                    },
                )
            )
            self.assertEqual(edge_plan["available_vram_gb"], 51.7)

            kt_st = asyncio.run(kt_p.invoke("status", {}))
            self.assertIn("intel_igpu", kt_st["hardware"])

            m_st = asyncio.run(media_p.invoke("status", {}))
            self.assertIn("intel_quicksync", m_st)
            self.assertIsInstance(probe_quicksync_encoders()["encoders"], list)

    def test_native_brain_kv_cache_and_768d_intel_igpu_embeddings(self) -> None:
        nb = DeepPandaNativeBrainPlugin()
        st = asyncio.run(nb.invoke("intel_igpu_status", {}))
        self.assertIn("xtu_silicon_advisor", st)
        self.assertTrue(st["svg_chart"].startswith("<svg"))

        with self.assertRaises(IntegrationApprovalRequired):
            asyncio.run(nb.invoke("offload_subcortex_to_intel_igpu", {"approved": False}))

        eng = get_intel_igpu_dream_engine()
        if eng.is_onnx_up_to_date():
            self.assertTrue(eng.ensure_loaded(auto_export=False))
            ans = eng.generate_text("TOOL_CALL", "istek=cyclonedx sbom uret", max_new_tokens=50)
            self.assertIsNotNone(ans)
            self.assertIn("sbom_compliance", str(ans))

            emb_res = asyncio.run(
                nb.invoke(
                    "intel_igpu_embed",
                    {"input": ["KVKK TC Kimlik Mod-10 maskeleme", "SCADA Modbus RTU 4-20mA telemetri"]},
                )
            )
            self.assertEqual(emb_res["dimensions"], 768)
            self.assertEqual(len(emb_res["embeddings"]), 2)
            vec0 = emb_res["embeddings"][0]
            l2_norm = math.sqrt(sum(v * v for v in vec0))
            self.assertAlmostEqual(l2_norm, 1.0, places=3)

            # Verify OllamaPlugin embed bridge serves intel-igpu-embed:768 offline with 0 HTTP traffic!
            ol = OllamaPlugin(base_url="http://127.0.0.1:9")
            ol_emb = asyncio.run(ol.invoke("embed", {"model": "intel-igpu-embed:768", "input": ["test sorgusu"]}))
            self.assertEqual(ol_emb["dimensions"], 768)
            self.assertEqual(len(ol_emb["embeddings"]), 1)


if __name__ == "__main__":
    unittest.main()
