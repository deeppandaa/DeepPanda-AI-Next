from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from unittest import TestCase

from tools.deeppanda_error_bot import (
    analyze_test_history,
    build_report,
    summarize_api_logs,
)


class TestErrorBot(TestCase):
    def write_record(
        self,
        root: Path,
        filename: str,
        *,
        project: str,
        passed: bool,
        stderr: str = "",
    ) -> Path:
        directory = root / "data" / "windows-host"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / filename
        path.write_text(
            json.dumps(
                {
                    "action": "project_test",
                    "status": "completed" if passed else "failed",
                    "arguments": {"project": project},
                    "execution": {
                        "project": project,
                        "passed": passed,
                        "tests": {
                            "tests": 3,
                            "failures": 0 if passed else 1,
                            "errors": 0,
                            "passed": passed,
                        },
                        "stderr": stderr,
                    },
                }
            ),
            encoding="utf-8",
        )
        return path

    def test_counts_repeated_failures_but_uses_latest_run_for_current_status(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            older = self.write_record(
                root,
                "older.json",
                project=r"F:\workspace\invoice_audit",
                passed=False,
                stderr="FAIL: test_trimmed_identical_duplicate_success (test_acceptance.TestAcceptance)\n",
            )
            latest = self.write_record(
                root,
                "latest.json",
                project=r"F:\workspace\invoice_audit",
                passed=True,
            )
            os.utime(older, (1, 1))
            os.utime(latest, (2, 2))
            summary = analyze_test_history(root)
            latest_run = max(summary.test_runs, key=lambda run: run.modified)

        test_name = "test_trimmed_identical_duplicate_success (test_acceptance.TestAcceptance)"
        self.assertEqual(summary.failure_counts[test_name], 1)
        self.assertEqual(summary.failure_projects[test_name], ("invoice_audit",))
        self.assertEqual(latest_run.status, "passed")

    def test_unreadable_json_is_reported_without_leaking_file_contents(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = root / "data" / "windows-host" / "bad.json"
            bad.parent.mkdir(parents=True)
            bad.write_text("NOT_A_SECRET_TOKEN", encoding="utf-8")
            summary = analyze_test_history(root)

        self.assertEqual(summary.unreadable_files, 1)
        self.assertEqual(summary.test_runs, ())

    def test_api_log_summary_counts_categories_without_returning_log_text(self) -> None:
        summary = summarize_api_logs(
            'INFO "GET /api/health HTTP/1.1" 200 OK\n'
            "ERROR Request failed\n"
            'INFO "POST /api/chat HTTP/1.1" 502 Bad Gateway\n'
            "Traceback (most recent call last)\n"
            "  File secret-token-value\n"
        )

        self.assertEqual(summary, {
            "ERROR/CRITICAL": 1,
            "HTTP 4xx/5xx": 1,
            "Python traceback": 1,
        })
        self.assertNotIn("secret-token-value", repr(summary))

    def test_report_separates_repeated_old_failure_from_latest_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            failed = self.write_record(
                root,
                "failed.json",
                project="invoice_audit",
                passed=False,
                stderr="FAIL: test_trimmed_identical_duplicate_success\n",
            )
            passed = self.write_record(
                root,
                "passed.json",
                project="invoice_audit",
                passed=True,
            )
            os.utime(failed, (1, 1))
            os.utime(passed, (2, 2))
            report = build_report(
                root,
                api_url="http://127.0.0.1:8787",
                web_url="http://127.0.0.1:8788",
                db_manager_url="http://127.0.0.1:8789",
                live=False,
            )

        self.assertIn("test_trimmed_identical_duplicate_success: 1 rapor", report)
        self.assertIn("Proje başına son kayıt: invoice_audit=passed.", report)
        self.assertIn("bu araç proje testlerini kendisi yeniden çalıştırmaz", report)


if __name__ == "__main__":
    import unittest

    unittest.main()
