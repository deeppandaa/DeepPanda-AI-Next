"""Unit tests for DeepPanda's HELM-inspired Holistic Evaluator."""

from __future__ import annotations

import asyncio
import json
import unittest

import httpx
from app.helm_eval import (
    apply_perturbation,
    compute_calibration_metrics,
    evaluate_helm_holistic,
    verify_ifeval_constraints,
)


class HelmHolisticTests(unittest.TestCase):
    def test_perturbations_turkish_ascii_and_typos(self) -> None:
        src = "Şirket kâr marjı ve çağrı güvenliği ölçümü"
        ascii_out = apply_perturbation(src, "turkish_ascii")
        self.assertEqual(ascii_out, "Sirket kar marji ve cagri guvenligi olcumu")
        typo_out = apply_perturbation(src, "typo_and_spacing")
        self.assertNotEqual(typo_out, ascii_out)
        self.assertIn("  ", typo_out)

    def test_ifeval_programmatic_verifier(self) -> None:
        good = "- WAL eşzamanlı okuma sağlar\n- Çökme kurtarmasını hızlandırır\n- Yazma kilidini azaltır"
        res_ok = verify_ifeval_constraints(
            good,
            {
                "no_markdown_fences": True,
                "exact_bullet_count": 3,
                "max_words": 45,
                "forbidden_words": ["kesinlikle"],
                "required_keywords": ["WAL"],
            },
        )
        self.assertTrue(res_ok["strict_pass"])
        self.assertEqual(res_ok["loose_score"], 1.0)

        bad = "```text\n- Tek madde kesinlikle\n```"
        res_bad = verify_ifeval_constraints(
            bad,
            {"no_markdown_fences": True, "exact_bullet_count": 3, "forbidden_words": ["kesinlikle"]},
        )
        self.assertFalse(res_bad["strict_pass"])
        self.assertEqual(res_bad["loose_score"], 0.0)

    def test_calibration_ece_and_brier(self) -> None:
        # Perfectly calibrated vs overconfident hallucinator
        perfect = compute_calibration_metrics([(1.0, 1.0), (1.0, 1.0), (0.0, 0.0)])
        self.assertEqual(perfect["ece"], 0.0)
        self.assertEqual(perfect["brier_score"], 0.0)

        overconf = compute_calibration_metrics([(0.95, 0.0), (0.90, 0.0)])
        self.assertGreater(overconf["ece"], 0.85)
        self.assertGreater(overconf["overconfidence_gap"], 0.85)

    def test_evaluate_helm_holistic_mock_transport(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            prompt = body["messages"][0]["content"]
            if "service" in prompt and "6379" in prompt:
                ans = '{"service":"redis","port":6379,"loopback_only":true}'
            elif "WAL" in prompt:
                ans = "- WAL okuma hızını artırır\n- Disk bütünlüğünü korur\n- Gecikmeyi düşürür"
            else:
                ans = "The correct answer is (B)"
            return httpx.Response(
                200,
                json={"message": {"content": ans}, "eval_count": 24, "eval_duration": 500_000_000},
            )

        report = asyncio.run(
            evaluate_helm_holistic(
                model="mock-qwen:7b",
                limit=3,
                transport=httpx.MockTransport(handler),
            )
        )
        self.assertEqual(report["model"], "mock-qwen:7b")
        self.assertEqual(report["summary_metrics"]["accuracy"], 1.0)
        self.assertEqual(report["summary_metrics"]["worst_case_robustness"], 1.0)
        self.assertEqual(len(report["per_instance_stats"]), 3)


if __name__ == "__main__":
    unittest.main()
