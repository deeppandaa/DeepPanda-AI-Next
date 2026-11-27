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

    def test_target_out_flags_and_audit_jsonl_match_test_plan_2_1(self) -> None:
        snap_b_out = self.base / "snap-before.json"
        snap_a_out = self.base / "snap-after.json"
        diff_out = self.base / "diff.json"

        code_b, _ = _run_cli([
            "snapshot",
            "--target", str(self.target_root),
            "--out", str(snap_b_out),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_b, 0)
        self.assertTrue(snap_b_out.is_file())

        added = self.target_root / "plan21_leftover.tmp"
        added.write_bytes(b"temporary-artifact")

        code_a, _ = _run_cli([
            "snapshot",
            "--target", str(self.target_root),
            "--out", str(snap_a_out),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_a, 0)

        code_d, _ = _run_cli([
            "diff",
            "--before", str(snap_b_out),
            "--after", str(snap_a_out),
            "--out", str(diff_out),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_d, 0)
        self.assertTrue(diff_out.is_file())

        code_p, plan = _run_cli([
            "preview-clean",
            "--diff", str(diff_out),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_p, 0)

        code_c, clean_res = _run_cli([
            "clean",
            "--plan-id", str(plan["plan_id"]),
            "--approved",
            "--backup",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_c, 0)
        self.assertFalse(added.exists())
        audit_jsonl = self.state_dir / "audit.jsonl"
        self.assertTrue(audit_jsonl.is_file())
        last_line = json.loads(audit_jsonl.read_text(encoding="utf-8").strip().splitlines()[-1])
        self.assertIn("event_sha256", last_line)
        self.assertEqual(clean_res["audit_jsonl_path"], str(audit_jsonl))

    def test_recovery_mode_offline_hive_probe_backup_mount_unmount_restore_and_live_sysroot_block(self) -> None:
        from unittest.mock import patch

        offline_disk = self.base / "disk_d"
        win_root = offline_disk / "Windows"
        cfg_dir = win_root / "System32" / "config"
        cfg_dir.mkdir(parents=True)
        software_hive = cfg_dir / "SOFTWARE"
        software_hive.write_bytes(b"regf-offline-software-hive-v1")
        user_dir = offline_disk / "Users" / "DemoUser"
        user_dir.mkdir(parents=True)
        (user_dir / "NTUSER.DAT").write_bytes(b"regf-offline-ntuser-v1")

        # 1. Read-only probe discovers both hives and leaves zero residual files on target disk
        code_pr, probe = _run_cli([
            "--mode", "recovery", "recovery", "probe",
            "--windows-root", str(win_root),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_pr, 0)
        self.assertTrue(probe["read_only"])
        self.assertEqual(probe["hive_count"], 2)

        # 2. Block targeting live SystemRoot (C:\Windows)
        live_win = Path(install_tracer.os.getenv("SystemRoot") or r"C:\Windows")
        if live_win.is_dir():
            code_live, _ = _run_cli([
                "--mode", "recovery", "recovery", "probe",
                "--windows-root", str(live_win),
                "--state-dir", str(self.state_dir),
            ])
            self.assertEqual(code_live, 2)

        # 3. Backup offline hive into state_dir with SHA-256 verification (target disk stays clean)
        code_bak, bak = _run_cli([
            "--mode", "recovery", "recovery", "hive-backup",
            "--windows-root", str(win_root),
            "--hive-path", str(software_hive),
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_bak, 0)
        self.assertFalse(bak["target_disk_mutated"])
        backup_id = str(bak["backup_id"])

        # 4. Mount / unmount require --approved and only allow HKU\DP_RECOVERY_* or HKLM\DP_RECOVERY_*
        code_unapp, _ = _run_cli([
            "--mode", "recovery", "recovery", "hive-mount",
            "--hive-path", str(software_hive),
            "--mount-key", "HKU\\DP_RECOVERY_TEST",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_unapp, 2)

        code_badkey, _ = _run_cli([
            "--mode", "recovery", "recovery", "hive-mount",
            "--hive-path", str(software_hive),
            "--mount-key", "HKLM\\SOFTWARE",
            "--approved",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_badkey, 2)

        fake_ok = Mock(returncode=0, stdout="The operation completed successfully.", stderr="")
        with patch("tools.install_tracer.subprocess.run", return_value=fake_ok) as sp_run:
            code_mnt, mnt = _run_cli([
                "--mode", "recovery", "recovery", "hive-mount",
                "--windows-root", str(win_root),
                "--hive-path", str(software_hive),
                "--mount-key", "HKU\\DP_RECOVERY_TEST",
                "--approved",
                "--state-dir", str(self.state_dir),
            ])
            self.assertEqual(code_mnt, 0)
            self.assertTrue(mnt["mounted"])
            self.assertEqual(sp_run.call_args.args[0][1:3], ["load", "HKU\\DP_RECOVERY_TEST"])

            code_unm, unm = _run_cli([
                "--mode", "recovery", "recovery", "hive-unmount",
                "--mount-key", "HKU\\DP_RECOVERY_TEST",
                "--approved",
                "--state-dir", str(self.state_dir),
            ])
            self.assertEqual(code_unm, 0)
            self.assertTrue(unm["unmounted"])
            self.assertEqual(sp_run.call_args.args[0][1:3], ["unload", "HKU\\DP_RECOVERY_TEST"])

        # 5. Simulate corruption on offline hive and restore from verified backup
        software_hive.write_bytes(b"corrupted-hive-bytes")
        code_res, res = _run_cli([
            "--mode", "recovery", "recovery", "hive-restore",
            "--windows-root", str(win_root),
            "--backup-id", backup_id,
            "--approved",
            "--state-dir", str(self.state_dir),
        ])
        self.assertEqual(code_res, 0)
        self.assertTrue(res["restored"])
        self.assertEqual(software_hive.read_bytes(), b"regf-offline-software-hive-v1")


if __name__ == "__main__":
    unittest.main()
