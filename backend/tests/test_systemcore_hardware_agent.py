"""Tests for SystemCore v2 Hardware, Serial/USB, EventLog Self-Healing, Unsloth QLoRA->GGUF & Offline .EXE Engine."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from app.native_brain_core import build_multitask_dataset
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.sovereign_cortex import execute_dp_purecode_sandbox
from app.systemcore_hardware_agent_curriculum import (
    SYSTEMCORE_LESSONS,
    SystemCoreHardwareAgentEngine,
)


class SystemCoreHardwareAgentTests(unittest.TestCase):
    def test_all_4_systemcore_purecode_lessons_pass_sandbox(self) -> None:
        self.assertEqual(len(SYSTEMCORE_LESSONS), 4)
        for ls in SYSTEMCORE_LESSONS:
            res = execute_dp_purecode_sandbox(ls.purecode_module, timeout_s=4.0)
            self.assertTrue(res["passed"], f"{ls.lesson_id} failed sandbox: {res}")
            self.assertIn(f"DP_SELFTEST_OK:{ls.lesson_id}", res["stdout"])

    def test_build_curriculum_and_merge_into_multitask_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "native_brain"
            eng = SystemCoreHardwareAgentEngine(bdir)
            m = eng.build_systemcore_curriculum()
            self.assertEqual(m["status"], "systemcore_hardware_corpus_built")
            self.assertGreaterEqual(m["total_records"], 21)

            ds = build_multitask_dataset(bdir, repeat_factor=2)
            self.assertGreater(ds["systemcore_hardware_samples_merged"], 0)

    def test_synthesize_complete_22_22_systemcore_v2_offline_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "native_brain"
            eng = SystemCoreHardwareAgentEngine(bdir)
            eng.out_bundle_dir = Path(tmp) / "systemcore_v2_offline_agent"
            out = eng.synthesize_systemcore_v2_bundle()
            self.assertEqual(out["checklist_completed"], "22/22")
            self.assertEqual(out["selftest_stdout"], "SYSTEMCORE_V2_22_22_SELFTEST_OK")
            for expected in (
                "main.py",
                "config.json",
                "build_agent.spec",
                "installer_setup_offline.iss",
                "unsloth_qlora_to_gguf.py",
                "Modelfile",
                "PROJE_PLANI_22_22_TAMAMLANDI.txt",
            ):
                self.assertIn(expected, out["files"])

    def test_plugin_approval_gate_on_systemcore_synthesis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin = DeepPandaNativeBrainPlugin(base_dir=tmp)
            st = asyncio.run(plugin.invoke("systemcore_hardware_status", {}))
            self.assertEqual(st["lessons_count"], 4)
            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plugin.invoke("synthesize_systemcore_v2_bundle", {"approved": False}))


if __name__ == "__main__":
    unittest.main()
