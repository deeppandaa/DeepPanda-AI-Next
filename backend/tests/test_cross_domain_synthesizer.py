"""Tests for Universal Cross-Domain System Synthesizer (`cross_domain_synthesizer`)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from app.cross_domain_synthesizer import (
    SYNTHESIS_ARCHETYPES,
    CrossDomainSynthesisEngine,
)
from app.native_brain_core import build_multitask_dataset
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.sovereign_cortex import execute_dp_purecode_sandbox


class CrossDomainSynthesizerTests(unittest.TestCase):
    def test_all_synthesis_archetypes_pass_sandbox_and_materialize_live_systems(self) -> None:
        self.assertEqual(len(SYNTHESIS_ARCHETYPES), 3)
        for arch in SYNTHESIS_ARCHETYPES:
            sbx = execute_dp_purecode_sandbox(arch.purecode_module, timeout_s=4.0)
            self.assertTrue(sbx["passed"], f"Sandbox failed for {arch.archetype_id}: {sbx}")

        with tempfile.TemporaryDirectory(prefix="dp_syn_") as tmp:
            root = Path(tmp)
            eng = CrossDomainSynthesisEngine(base_dir=root / "brain", ai_data_dir=root / "data")
            manifest = eng.build_synthesis_curriculum()
            self.assertEqual(manifest["status"], "cross_domain_synthesis_corpus_built")

            ds = build_multitask_dataset(root / "brain", repeat_factor=5)
            self.assertEqual(ds["cross_domain_synthesis_samples_merged"], manifest["total_records"])

            built = eng.synthesize_all_flagship_systems()
            self.assertEqual(len(built), 3)
            for item in built:
                self.assertTrue(item["sandbox_verified"])
                self.assertTrue(Path(item["core_module_path"]).is_file())
                self.assertTrue(Path(item["sqlite_wal_ledger_path"]).is_file())

    def test_plugin_actions_enforce_approval(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_syn_plug_") as tmp:
            plug = DeepPandaNativeBrainPlugin(base_dir=tmp)
            st = asyncio.run(plug.invoke("synthesis_engine_status", {}))
            self.assertEqual(st["archetypes_defined"], 3)
            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plug.invoke("synthesize_cross_domain_system", {}))


if __name__ == "__main__":
    unittest.main()
