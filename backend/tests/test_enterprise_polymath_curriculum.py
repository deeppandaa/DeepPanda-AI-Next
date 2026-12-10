"""Tests for 11-Domain Enterprise, AI/MLOps, Security, DevOps, Field & ERP/CBAP Curriculum & Datasheet."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from app.enterprise_polymath_curriculum import (
    ENTERPRISE_DOMAIN_UNITS,
    EnterprisePolymathCurriculumEngine,
)
from app.native_brain_core import build_multitask_dataset
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.sovereign_cortex import execute_dp_purecode_sandbox, verify_native_chat_relevance


class EnterprisePolymathCurriculumTests(unittest.TestCase):
    def test_all_eleven_domains_pass_sandbox_and_chat_coherence(self) -> None:
        self.assertEqual(len(ENTERPRISE_DOMAIN_UNITS), 11)
        expected_domains = {
            "python_backend",
            "dotnet_mssql",
            "db_vector_memory",
            "dwh_bi_quality",
            "ai_llm_rag_agents",
            "mlops_governance",
            "desktop_web_ui",
            "security_compliance",
            "packaging_devops_cloud",
            "industrial_field_ops",
            "erp_ba_product",
        }
        self.assertEqual({u.domain_id for u in ENTERPRISE_DOMAIN_UNITS}, expected_domains)

        for unit in ENTERPRISE_DOMAIN_UNITS:
            sbx = execute_dp_purecode_sandbox(unit.purecode_module, timeout_s=4.0)
            self.assertTrue(sbx["passed"], f"Sandbox failed in {unit.unit_id}: {sbx}")
            self.assertIn("DP_SELFTEST_OK:", sbx["stdout"])
            for q in unit.primary_questions_tr:
                self.assertTrue(verify_native_chat_relevance(q, unit.primary_answer_tr))
            for sub_q, sub_a in unit.subtopic_qa_tr:
                self.assertTrue(verify_native_chat_relevance(sub_q, sub_a))

    def test_datasheet_generation_and_multitask_dataset_merge(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_ent_ds_") as tmp:
            bdir = Path(tmp)
            eng = EnterprisePolymathCurriculumEngine(bdir)
            built = eng.build_corpus_and_datasheet()
            self.assertEqual(built["status"], "enterprise_corpus_and_datasheet_built")
            self.assertEqual(built["verified_domain_engines"], 11)
            self.assertGreaterEqual(built["total_records"], 90)
            self.assertTrue(Path(built["datasheet_markdown_path"]).is_file())
            self.assertTrue(Path(built["datasheet_json_path"]).is_file())

            ds_json = json.loads(Path(built["datasheet_json_path"]).read_text(encoding="utf-8"))
            self.assertEqual(ds_json["composition_metrics"]["corpus_sha256"], built["corpus_sha256"])

            master_ds = build_multitask_dataset(bdir, repeat_factor=5)
            self.assertEqual(master_ds["enterprise_polymath_samples_merged"], built["total_records"])

            sub_dir = bdir / "dream_subcortex"
            sub_dir.mkdir(parents=True, exist_ok=True)
            sub_ds = build_multitask_dataset(sub_dir, repeat_factor=5)
            self.assertEqual(sub_ds["enterprise_polymath_samples_merged"], built["total_records"])

    def test_plugin_actions_enforce_approval_and_build_datasheet(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_ent_plug_") as tmp:
            plugin = DeepPandaNativeBrainPlugin(base_dir=tmp)
            st = asyncio.run(plugin.invoke("enterprise_curriculum_status", {}))
            self.assertEqual(st["domains_defined"], 11)

            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plugin.invoke("build_enterprise_curriculum", {}))

            built = asyncio.run(plugin.invoke("build_enterprise_curriculum", {"approved": True}))
            self.assertEqual(built["status"], "enterprise_corpus_and_datasheet_built")

            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plugin.invoke("run_enterprise_polymath_exam", {}))

            exam = asyncio.run(
                plugin.invoke(
                    "run_enterprise_polymath_exam",
                    {"approved": True, "target": "dream_subcortex", "auto_evolve_on_gap": False},
                )
            )
            self.assertEqual(exam["total_probes"], 22)


if __name__ == "__main__":
    unittest.main()
