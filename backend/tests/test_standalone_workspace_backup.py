from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.plugins.workspace import WorkspacePlugin


class StandaloneWorkspaceBackupTests(unittest.TestCase):
    def test_auto_backup_relocates_outside_workspace_in_standalone_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_root = Path(tmp) / "DeepPanda"
            ws_root.mkdir()
            local_appdata = Path(tmp) / "LocalAppData"
            local_appdata.mkdir()

            with patch.dict(
                os.environ,
                {
                    "WORKSPACE_ROOT": str(ws_root),
                    "AI_DATA_DIR": str(ws_root / "data"),
                    "LOCALAPPDATA": str(local_appdata),
                    "WORKSPACE_BACKUP_DIR": "",
                },
                clear=False,
            ):
                plugin = WorkspacePlugin()
                self.assertNotEqual(plugin.backup_root, ws_root.resolve())
                self.assertNotIn(ws_root.resolve(), plugin.backup_root.parents)
                self.assertIn(local_appdata.resolve(), plugin.backup_root.parents)

    def test_explicit_backup_root_inside_workspace_is_still_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_root = Path(tmp) / "DeepPanda"
            ws_root.mkdir()
            with self.assertRaisesRegex(ValueError, "Backup root must be outside the workspace"):
                WorkspacePlugin(root=ws_root, backup_root=ws_root / "data" / "backups")
