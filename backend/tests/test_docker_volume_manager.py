from __future__ import annotations

import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path

from app.plugins.docker_volume_manager import DockerVolumeManager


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
