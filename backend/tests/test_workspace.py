import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.main import create_app
from app.plugins.gateway import PluginGateway
from app.plugins.workspace import (
    WorkspaceCommandApprovalRequired,
    WorkspacePlugin,
    WorkspaceWriteApprovalRequired,
)


class WorkspacePluginTests(unittest.TestCase):
    def test_api_routes_workspace_actions_and_enforces_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            (root / "note.txt").write_text("before", encoding="utf-8")
            gateway = PluginGateway()
            gateway.register(WorkspacePlugin(root, Path(directory) / "backups"))
            app = create_app(gateway)

            async def exercise_api() -> tuple[httpx.Response, httpx.Response, httpx.Response]:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    preview = await client.post(
                        "/api/plugins/workspace/actions/preview_write",
                        json={"payload": {"path": "note.txt", "content": "after"}},
                    )
                    denied = await client.post(
                        "/api/plugins/workspace/actions/write",
                        json={"payload": {"path": "note.txt", "content": "after"}},
                    )
                    written = await client.post(
                        "/api/plugins/workspace/actions/write",
                        json={"payload": {"approved": True, "path": "note.txt", "content": "after"}},
                    )
                    return preview, denied, written

            preview_response, denied_response, written_response = asyncio.run(exercise_api())
            self.assertEqual((root / "note.txt").read_text(encoding="utf-8"), "after")

        self.assertEqual(preview_response.status_code, 200)
        self.assertEqual(denied_response.status_code, 403)
        self.assertEqual(written_response.status_code, 200)

    def test_reads_workspace_files_and_rejects_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            (root / "note.txt").write_text("local content", encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")

            result = asyncio.run(plugin.invoke("read", {"path": "note.txt"}))
            with self.assertRaises(ValueError):
                asyncio.run(plugin.invoke("read", {"path": "../outside.txt"}))

        self.assertEqual(result["content"], "local content")

    def test_rejects_foreign_absolute_and_ambiguous_workspace_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            plugin = WorkspacePlugin(root, Path(directory) / "backups")
            invalid = [
                r"C:\Users\example\Desktop\file.txt",
                r"C:relative\file.txt",
                r"\\server\share\file.txt",
                r"\Users\example\file.txt",
                r"..\outside.txt",
            ]
            if os.name != "nt":
                invalid.append(r"folder\file.txt")
            for path in invalid:
                with self.subTest(path=path):
                    with self.assertRaises(ValueError):
                        plugin._preview_write({"path": path, "content": "test"})
                    with self.assertRaises(ValueError):
                        plugin._write({"path": path, "content": "test", "approved": True})
            self.assertEqual(list(root.iterdir()), [])
            if os.name == "nt":
                self.assertEqual(plugin._safe_path(r"folder\file.txt"), root / "folder" / "file.txt")

    def test_preview_refuses_oversized_existing_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "big.txt"
            target.write_text("x" * 64, encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")
            plugin.max_read_bytes = 16

            with self.assertRaises(ValueError):
                asyncio.run(plugin.invoke("preview_write", {"path": "big.txt", "content": "small"}))
            self.assertEqual(target.read_text(encoding="utf-8"), "x" * 64)

    def test_preview_does_not_write_and_write_requires_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "note.txt"
            target.write_text("before", encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")

            preview = asyncio.run(plugin.invoke("preview_write", {"path": "note.txt", "content": "after"}))
            with self.assertRaises(WorkspaceWriteApprovalRequired):
                asyncio.run(plugin.invoke("write", {"path": "note.txt", "content": "after"}))
            self.assertIn("-before", preview["diff"])
            self.assertEqual(target.read_text(encoding="utf-8"), "before")

    def test_write_rejects_content_changed_since_preview(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "note.txt"
            target.write_text("before", encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")
            preview = asyncio.run(plugin.invoke("preview_write", {"path": "note.txt", "content": "approved"}))
            target.write_text("external edit", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "changed after preview"):
                asyncio.run(plugin.invoke("write", {
                    "approved": True,
                    "path": "note.txt",
                    "content": "approved",
                    "expected_sha256": preview["expected_sha256"],
                }))

            self.assertEqual(target.read_text(encoding="utf-8"), "external edit")

    def test_rollback_refuses_to_overwrite_a_later_workspace_edit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "note.txt"
            target.write_text("original", encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")
            preview = asyncio.run(plugin.invoke("preview_write", {"path": "note.txt", "content": "agent edit"}))
            write = asyncio.run(plugin.invoke("write", {
                "approved": True,
                "path": "note.txt",
                "content": "agent edit",
                "expected_sha256": preview["expected_sha256"],
            }))
            target.write_text("later user edit", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "changed since this backup"):
                asyncio.run(plugin.invoke("rollback", {"approved": True, "backup_id": write["backup_id"]}))

            self.assertEqual(target.read_text(encoding="utf-8"), "later user edit")

    def test_approved_write_can_be_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "note.txt"
            target.write_text("original", encoding="utf-8")
            plugin = WorkspacePlugin(root, Path(directory) / "backups")

            result = asyncio.run(plugin.invoke("write", {
                "approved": True,
                "path": "note.txt",
                "content": "updated",
            }))
            rolled_back = asyncio.run(plugin.invoke("rollback", {
                "approved": True,
                "backup_id": result["backup_id"],
            }))
            self.assertEqual(target.read_text(encoding="utf-8"), "original")
            self.assertTrue(rolled_back["restored"])

    def test_rollback_removes_a_file_created_by_the_approved_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            target = root / "new.txt"
            plugin = WorkspacePlugin(root, Path(directory) / "backups")

            result = asyncio.run(plugin.invoke("write", {
                "approved": True,
                "path": "new.txt",
                "content": "created",
            }))
            rolled_back = asyncio.run(plugin.invoke("rollback", {
                "approved": True,
                "backup_id": result["backup_id"],
            }))

            self.assertFalse(target.exists())
            self.assertTrue(rolled_back["removed_created_file"])

    def test_commands_require_approval_and_run_without_shell(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            plugin = WorkspacePlugin(root, Path(directory) / "backups")

            with self.assertRaises(WorkspaceCommandApprovalRequired):
                asyncio.run(plugin.invoke("run", {"command": ["python", "--version"]}))
            with self.assertRaises(ValueError):
                asyncio.run(plugin.invoke("run", {
                    "approved": True,
                    "command": [sys.executable, "--version"],
                }))

            result = asyncio.run(plugin.invoke("run", {
                "approved": True,
                "command": ["python", "-c", "print('workspace-ok')"],
            }))

        self.assertTrue(result["passed"])
        self.assertIn("workspace-ok", result["stdout"])

    def test_commands_do_not_inherit_service_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            root.mkdir()
            plugin = WorkspacePlugin(root, Path(directory) / "backups")
            probe = "import os; print(os.environ.get('DEEPPANDA_TEST_API_KEY', 'missing'), 'PATH' in os.environ)"

            with patch.dict(os.environ, {"DEEPPANDA_TEST_API_KEY": "secret-value"}):
                result = asyncio.run(plugin.invoke("run", {
                    "approved": True,
                    "command": ["python", "-c", probe],
                }))

        self.assertTrue(result["passed"])
        self.assertEqual(result["stdout"].split(), ["missing", "True"])

    def test_default_backup_root_escapes_workspace_when_tmpdir_is_inside_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            inside_tmp = root / "_tmp" / "temp"
            inside_data = root / "data"
            inside_tmp.mkdir(parents=True)
            inside_data.mkdir(parents=True)
            env_overrides = {
                "WORKSPACE_ROOT": str(root),
                "WORKSPACE_BACKUP_DIR": "",
                "AI_DATA_DIR": str(inside_data),
                "LOCALAPPDATA": "",
                "XDG_DATA_HOME": "",
                "TMPDIR": str(inside_tmp),
                "TEMP": str(inside_tmp),
                "TMP": str(inside_tmp),
            }
            with patch.dict(os.environ, env_overrides, clear=False), patch("tempfile.gettempdir", return_value=str(inside_tmp)):
                plugin = WorkspacePlugin()
            self.assertNotEqual(plugin.backup_root, plugin.root)
            self.assertNotIn(plugin.root, plugin.backup_root.parents)


if __name__ == "__main__":
    unittest.main()
