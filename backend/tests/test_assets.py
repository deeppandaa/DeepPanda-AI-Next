from __future__ import annotations

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.plugins.assets import AssetsPlugin


class AssetDeleteTests(unittest.TestCase):
    def test_failed_file_removal_keeps_the_asset_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = AssetsPlugin(Path(directory) / "data")
            stored = asyncio.run(plugin.invoke("store", {
                "approved": True,
                "kind": "other",
                "filename": "note.txt",
                "content_base64": base64.b64encode(b"hello").decode("ascii"),
            }))
            asset_id = stored["asset_id"]

            with (
                patch.object(Path, "unlink", side_effect=OSError("locked")),
                self.assertRaises(OSError),
            ):
                asyncio.run(plugin.invoke("delete", {"approved": True, "asset_id": asset_id}))

            self.assertEqual(asyncio.run(plugin.invoke("get", {"asset_id": asset_id}))["asset"]["asset_id"], asset_id)
