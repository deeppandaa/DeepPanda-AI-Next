from __future__ import annotations

import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path

from app.plugins.docker_volume_manager import DockerizedTaskExecutor, DockerVolumeManager


class DockerVolumeManagerIdTests(unittest.TestCase):
    def test_path_traversal_ids_are_rejected_before_any_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "shared"
            manager = DockerVolumeManager(str(root))
            for bad_id in ["../escape", "a/b", "..", "", "x" * 200]:
                with self.subTest(bad_id=bad_id):
                    with self.assertRaises(ValueError):
                        asyncio.run(manager.save_task_state(bad_id, {"status": "x"}))
            self.assertFalse((Path(directory) / "escape").exists())
            self.assertEqual(list((root / "tasks").iterdir()), [])

    def test_uuid_task_ids_still_persist_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manager = DockerVolumeManager(str(Path(directory) / "shared"))
            task_id = uuid.uuid4().hex
            asyncio.run(manager.save_task_state(task_id, {"status": "running"}))
            loaded = asyncio.run(manager.load_task_state(task_id))
            self.assertEqual(loaded["status"], "running")

    def test_create_file_step_is_confined_to_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manager = DockerVolumeManager(str(Path(directory) / "shared"))
            executor = DockerizedTaskExecutor(manager)
            escapes = ["../outside.py", str(Path(directory) / "abs.py")]
            for bad_path in escapes:
                with self.subTest(path=bad_path):
                    result = asyncio.run(
                        executor._create_file_step({"input_data": {"path": bad_path, "content": "x"}})
                    )
                    self.assertEqual(result["status"], "failed")
            self.assertFalse((Path(directory) / "outside.py").exists())
            self.assertFalse((Path(directory) / "abs.py").exists())
            ok = asyncio.run(
                executor._create_file_step({"input_data": {"path": "sub/ok.py", "content": "print(1)"}})
            )
            self.assertEqual(ok["status"], "created")
            self.assertTrue((Path(directory) / "shared" / "workspace" / "sub" / "ok.py").exists())
