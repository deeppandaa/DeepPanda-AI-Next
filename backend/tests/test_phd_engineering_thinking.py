"""Tests for Doctoral Multi-Discipline Engineering Thinking Model (`phd_engineering_curriculum`)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest

from app.native_brain_core import build_multitask_dataset
from app.phd_engineering_curriculum import (
    EXPLICITLY_BLOCKED_COPYLEFT_REPOS,
    PHD_THESIS_UNITS,
    PhDEngineeringCurriculumEngine,
)
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.sovereign_cortex import execute_dp_purecode_sandbox, verify_native_chat_relevance


class PhDEngineeringThinkingTests(unittest.TestCase):
    def test_copyleft_license_firewall_rejects_gpl_and_accepts_permissive(self) -> None:
        for blocked in EXPLICITLY_BLOCKED_COPYLEFT_REPOS:
            ok, reason = PhDEngineeringCurriculumEngine.check_repo_license_policy(blocked, "MIT")
            self.assertFalse(ok)
            self.assertIn("blocked_copyleft", reason)

        for copyleft_spdx in ("GPL-2.0", "GPL-3.0", "AGPL-3.0", "LGPL-3.0", "NOASSERTION", ""):
            ok, _ = PhDEngineeringCurriculumEngine.check_repo_license_policy("some/repo", copyleft_spdx)
            self.assertFalse(ok)

        for permissive in ("MIT", "BSD-3-Clause", "Apache-2.0"):
            ok, spdx = PhDEngineeringCurriculumEngine.check_repo_license_policy("Cantera/cantera", permissive)
            self.assertTrue(ok)
            self.assertEqual(spdx, permissive)

    def test_all_nine_engineering_disciplines_pass_isolated_mathematical_selftest(self) -> None:
        expected_disciplines = {
            "math_eng",
            "chem_eng",
            "elec_eng",
            "mech_eng",
            "ctrl_eng",
            "civil_eng",
            "mat_eng",
            "power_eng",
            "cs_eng",
        }
        covered = {u.discipline for u in PHD_THESIS_UNITS}
        self.assertEqual(covered, expected_disciplines)

        for unit in PHD_THESIS_UNITS:
            sbx = execute_dp_purecode_sandbox(unit.purecode_module, timeout_s=4.0)
            self.assertTrue(sbx["passed"], f"Solver failed in {unit.thesis_id}: {sbx}")
            self.assertIn("DP_SELFTEST_OK:", sbx["stdout"])
            for q in unit.chat_questions_tr:
                self.assertTrue(
                    verify_native_chat_relevance(q, unit.chat_first_principles_tr),
                    f"Chat coherence failed in {unit.thesis_id}",
                )

    def test_corpus_build_merges_into_master_and_dream_subcortex_datasets(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_phd_test_") as tmp:
            bdir = Path(tmp)
            eng = PhDEngineeringCurriculumEngine(bdir)
            manifest = eng.build_and_verify_phd_corpus(fetch_online_literature=False)
            self.assertEqual(manifest["status"], "phd_corpus_verified_and_built")
            self.assertEqual(manifest["verified_thesis_solvers"], len(PHD_THESIS_UNITS))
            self.assertGreater(manifest["total_records"], 90)

            master_ds = build_multitask_dataset(bdir, repeat_factor=5)
            self.assertEqual(master_ds["phd_engineering_samples_merged"], manifest["total_records"])

            sub_dir = bdir / "dream_subcortex"
            sub_dir.mkdir(parents=True, exist_ok=True)
            sub_ds = build_multitask_dataset(sub_dir, repeat_factor=5)
            self.assertEqual(sub_ds["phd_engineering_samples_merged"], manifest["total_records"])

    def test_plugin_actions_enforce_approval_and_run_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="dp_phd_plug_") as tmp:
            plugin = DeepPandaNativeBrainPlugin(base_dir=tmp)
            st0 = asyncio.run(plugin.invoke("phd_engineering_status", {}))
            self.assertEqual(st0["thesis_units_defined"], len(PHD_THESIS_UNITS))

            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plugin.invoke("harvest_phd_engineering", {}))

            built = asyncio.run(
                plugin.invoke(
                    "harvest_phd_engineering",
                    {"approved": True, "fetch_online_literature": False},
                )
            )
            self.assertEqual(built["status"], "phd_corpus_verified_and_built")

            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(plugin.invoke("run_phd_qualifying_exam", {}))

            exam = asyncio.run(
                plugin.invoke(
                    "run_phd_qualifying_exam",
                    {"approved": True, "target": "dream_subcortex", "auto_evolve_on_gap": False},
                )
            )
            self.assertIn("discipline_scores", exam)
            self.assertEqual(set(exam["discipline_scores"].keys()), {
                "math_eng", "chem_eng", "elec_eng", "mech_eng",
                "ctrl_eng", "civil_eng", "mat_eng", "power_eng", "cs_eng",
            })


if __name__ == "__main__":
    unittest.main()
