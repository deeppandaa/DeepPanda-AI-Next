"""Tests for Autonomous Doc-to-Qdrant/LoRA/506M Harvester, 4-Layer Double-Entry ERP & Interview Analyzer."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest

from app.autonomous_erp_and_doc_harvester import (
    AUTONOMOUS_ERP_TRAINING_LESSONS,
    AutonomousErpAndDocHarvester,
    _is_safe_public_https_url,
)
from app.native_brain_core import build_multitask_dataset
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.plugins.lora_studio import LoraStudioPlugin
from app.sovereign_cortex import execute_dp_purecode_sandbox


class AutonomousErpAndDocHarvesterTests(unittest.TestCase):
    def test_ssrf_and_copyleft_repo_firewall(self) -> None:
        self.assertFalse(_is_safe_public_https_url("http://127.0.0.1:8787/admin")[0])
        self.assertFalse(_is_safe_public_https_url("https://localhost/secret")[0])
        # Direct GPL/LGPL source repos must be blocked while public architectural docs are allowed!
        self.assertFalse(_is_safe_public_https_url("https://github.com/frappe/erpnext")[0])
        self.assertFalse(_is_safe_public_https_url("https://github.com/odoo/odoo")[0])
        self.assertTrue(_is_safe_public_https_url("https://martinfowler.com/eaaDev/AccountingNarrative.html")[0])

    def test_reference_solvers_pass_isolated_sandbox(self) -> None:
        for lesson in AUTONOMOUS_ERP_TRAINING_LESSONS:
            sbx = execute_dp_purecode_sandbox(lesson["purecode"], timeout_s=4.0)
            self.assertTrue(sbx["passed"], f"Failed in {lesson['lesson_id']}: {sbx}")

    def test_ingest_to_embedded_qdrant_lora_and_4layer_erp_synthesis(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_auto_erp_") as tmp:
            root = Path(tmp)
            bdir = root / "native_brain"
            aidir = root / "ai_data"
            sample_md = root / "sample_erp_spec.md"
            sample_md.write_text("# Otonom ERP Spec\nÇift kayıt muhasebe ve durum makinesi standardı.\n", encoding="utf-8")

            harv = AutonomousErpAndDocHarvester(base_dir=bdir, ai_data_dir=aidir)
            manifest = harv.ingest_docs_to_qdrant_and_training(
                fetch_live_web=False,
                extra_urls=["https://github.com/frappe/erpnext", "http://127.0.0.1:9999"],
                local_markdown_files=[str(sample_md)],
            )
            self.assertEqual(manifest["status"], "docs_ingested_to_qdrant_lora_and_native_brain")
            self.assertEqual(len(manifest["rejected_urls"]), 2)
            self.assertGreater(manifest["qdrant_index"]["indexed_points"], 10)

            # Verify Embedded Qdrant semantic retrieval returns Martin Fowler / ERPNext patterns
            q_res = harv.search_qdrant_kb("double entry accounting debit credit immutable ledger", limit=3)
            self.assertGreaterEqual(q_res["count"], 1)

            # Verify generated LoRA SFT dataset passes LoraStudioPlugin strict validation!
            lora_plug = LoraStudioPlugin(datasets_dir=aidir / "lora_datasets")
            val_res = asyncio.run(lora_plug.invoke("validate_dataset", {"dataset_name": "autonomous_erp_engineering_sft"}))
            self.assertTrue(val_res["valid"], f"LoRA SFT validation failed: {val_res}")

            # Verify Native Brain dataset merge picks up autonomous_erp_corpus.jsonl
            ds = build_multitask_dataset(bdir, repeat_factor=5)
            self.assertEqual(ds["autonomous_erp_kb_samples_merged"], manifest["native_brain_records_written"])

            # Verify 4-Layer "Tarayıp Kur" Autonomous ERP Synthesis + Double-Entry + Non-Destructive Schema Migration
            erp_res = harv.synthesize_autonomous_erp(
                project_name="medikal_otomasyon_erp",
                business_brief="Medikal cihaz ve PLC yedek parca uretimi yapan cari stok cift kayit muhasebeli ERP",
                custom_migration_column="lot_serial_track",
            )
            self.assertEqual(erp_res["status"], "autonomous_erp_synthesized_and_verified")
            p4 = erp_res["layer_4_self_healing_proof"]
            self.assertEqual(p4["trial_balance_variance_kurus"], 0)
            self.assertTrue(p4["sandbox_selftest_passed"])
            self.assertIn("lot_serial_track", p4["orders_table_columns"])

            # Verify Qdrant-grounded Job Posting / Technical Interview Analyzer
            iv = harv.analyze_job_or_interview(
                "Senior Python FastAPI, .NET T-SQL, dbt Data Warehouse, Qdrant RAG, MCP, OWASP LLM ve SAP/Odoo ERP Mimarı aranıyor."
            )
            self.assertEqual(iv["status"], "pattern_grounded_analysis_complete")
            self.assertGreaterEqual(iv["matched_competency_pillars_count"], 5)

    def test_plugin_actions_enforce_approval_gates(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_auto_plug_") as tmp:
            plug = DeepPandaNativeBrainPlugin(base_dir=tmp)
            st = asyncio.run(plug.invoke("autonomous_erp_kb_status", {}))
            self.assertGreaterEqual(st["canonical_reference_sources"], 14)

            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plug.invoke("ingest_docs_to_qdrant_and_training", {}))
            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plug.invoke("synthesize_autonomous_erp", {}))


if __name__ == "__main__":
    unittest.main()
