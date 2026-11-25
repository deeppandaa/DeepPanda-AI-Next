from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from tools import install_tracer


def _run_cli(args: list[str]) -> tuple[int, dict[str, object]]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = install_tracer.main([*args, "--json"])
    payload = json.loads(out.getvalue())
    return code, payload


class InstallTracerCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.target_root = self.base / "sandbox_install"
        self.state_dir = self.base / "tracer_state"
        self.target_root.mkdir(parents=True, exist_ok=True)
        (self.target_root / "existing.txt").write_text("keep me\n", encoding="utf-8")

    def test_full_cli_pipeline_discover_snapshot_diff_preview_approval_and_toctou(self) -> None:
        # 1. discover --json
        code_disc, disc = _run_cli(["discover", "--roots", str(self.target_root), "--limit", "20"])
        self.assertEqual(code_disc, 0)
        self.assertTrue(disc["read_only"])
        self.assertEqual(len(disc["footprints"]), 1)  # type: ignore[arg-type]

        # 2. snapshot before --json
        code_b, snap_before = _run_cli([
            "snapshot",
            "--label", "before",
            "--roots", str(self.target_root),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_b, 0)
        self.assertEqual(snap_before["file_count"], 1)

        # Simulate installation leaving normal leftovers, a secret .env file, and a file that will change later
        leftover_dir = self.target_root / "vendor_cache" / "nested"
        leftover_dir.mkdir(parents=True)
        removable_a = leftover_dir / "temp_a.bin"
        removable_a.write_bytes(b"orphaned-payload-A")
        toctou_file = leftover_dir / "modified_later.txt"
        toctou_file.write_text("v1-at-install\n", encoding="utf-8")
        secret_env = self.target_root / "leak.env"
        secret_env.write_text("API_KEY=secret\n", encoding="utf-8")

        # 3. snapshot after --json
        code_a, snap_after = _run_cli([
            "snapshot",
            "--label", "after",
            "--roots", str(self.target_root),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_a, 0)
        self.assertEqual(snap_after["file_count"], 4)

        # 4. diff --json
        code_d, diff_res = _run_cli([
            "diff",
            "--before", str(snap_before["snapshot_id"]),
            "--after", str(snap_after["snapshot_id"]),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_d, 0)
        summary = diff_res["summary"]  # type: ignore[index]
        self.assertEqual(summary["added_files"], 3)  # type: ignore[index]
        self.assertEqual(summary["added_dirs"], 2)  # type: ignore[index]

        # 5. preview-clean --json (must block leak.env and keep mutated=False)
        code_p, plan = _run_cli([
            "preview-clean",
            "--diff", str(diff_res["diff_id"]),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_p, 0)
        self.assertFalse(plan["mutated"])
        plan_summary = plan["summary"]  # type: ignore[index]
        self.assertEqual(plan_summary["eligible_files"], 2)  # type: ignore[index]
        self.assertEqual(plan_summary["blocked_targets"], 1)  # type: ignore[index]
        self.assertTrue(removable_a.exists())

        # 6. clean WITHOUT --approved MUST fail closed with exit code 2 and delete nothing
        code_unapproved, unapproved_err = _run_cli([
            "clean",
            "--plan-id", str(plan["plan_id"]),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_unapproved, 2)
        self.assertEqual(unapproved_err["status"], "error")
        self.assertTrue(removable_a.exists())

        # Mutate `toctou_file` AFTER preview-clean to test TOCTOU SHA-256 protection
        toctou_file.write_text("v2-user-edited-after-preview!\n", encoding="utf-8")

        # 7. clean --approved --backup --json
        code_c, clean_res = _run_cli([
            "clean",
            "--plan-id", str(plan["plan_id"]),
            "--approved",
            "--backup",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_c, 0)
        clean_summary = clean_res["summary"]  # type: ignore[index]
        self.assertEqual(clean_summary["removed_files"], 1)  # type: ignore[index]
        self.assertEqual(clean_summary["skipped_changed"], 1)  # type: ignore[index]
        self.assertFalse(removable_a.exists())
        self.assertTrue(toctou_file.exists(), "Modified file must not be deleted (TOCTOU guard)")
        self.assertTrue(secret_env.exists(), "Protected .env file must never be deleted")
        self.assertTrue((self.target_root / "existing.txt").exists())
        self.assertIsNotNone(clean_res["backup_dir"])
        self.assertTrue(Path(str(clean_res["audit_path"])).is_file())

        # 8. Replaying an already-executed plan MUST fail with exit code 2
        code_replay, _ = _run_cli([
            "clean",
            "--plan-id", str(plan["plan_id"]),
            "--approved",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_replay, 2)

    def test_clean_removes_nested_dirs_when_all_files_are_removed_and_blocks_outside_root(self) -> None:
        orphan_dir = self.target_root / "empty_after_clean" / "sub"
        orphan_dir.mkdir(parents=True)
        orphan_file = orphan_dir / "cache.tmp"
        orphan_file.write_bytes(b"12345")

        outside = self.base / "outside_secret.txt"
        outside.write_text("do not touch\n", encoding="utf-8")

        code_p, plan = _run_cli([
            "preview-clean",
            "--paths", str(self.target_root / "empty_after_clean"), str(outside),
            "--allowed-roots", str(self.target_root),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_p, 0)
        self.assertEqual(plan["summary"]["eligible_files"], 1)  # type: ignore[index]
        self.assertEqual(plan["summary"]["blocked_targets"], 1)  # type: ignore[index]

        code_c, clean_res = _run_cli([
            "clean",
            "--plan-id", str(plan["plan_id"]),
            "--approved",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_c, 0)
        self.assertEqual(clean_res["summary"]["removed_files"], 1)  # type: ignore[index]
        self.assertEqual(clean_res["summary"]["removed_dirs"], 2)  # type: ignore[index]
        self.assertFalse((self.target_root / "empty_after_clean").exists())
        self.assertTrue(outside.exists())

    def test_system_page_install_tracer_button_runs_discover_with_project_python(self) -> None:
        from PySide6.QtWidgets import QApplication

        from desktop.config import Settings
        from desktop.context import AppContext
        from desktop.page_system import SystemPage

        _app = QApplication.instance() or QApplication(["tracer-ui-test", "-platform", "offscreen"])
        settings = Settings(include_vscode_mcp=False)
        ctx = AppContext(settings)
        ctx.run_command = Mock()
        page = SystemPage(ctx)
        try:
            page.install_tracer()
            cmd = ctx.run_command.call_args.args[0]
            root = Path(settings.project_dir)
            self.assertEqual(cmd, [
                str(root / ".venv" / "Scripts" / "python.exe"),
                str(root / "tools" / "install_tracer.py"),
                "discover",
            ])
        finally:
            page.deleteLater()


if __name__ == "__main__":
    unittest.main()
