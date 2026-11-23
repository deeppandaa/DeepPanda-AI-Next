from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.plugins.venture_factory import VentureFactoryPlugin


class VentureFactoryPluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.ventures_dir = Path(self.temporary.name)
        self.plugin = VentureFactoryPlugin(ventures_dir=self.ventures_dir)

    async def test_end_to_end_venture_creation_packaging_publishing(self) -> None:
        # 1. Create venture
        res = await self.plugin.invoke("create_venture", {
            "approved": True,
            "name": "pdf_tool",
            "title": "Smart PDF Pro",
            "description": "OCR ve PDF aracı",
            "price_try": 499.0,
            "plan": "annual",
        })
        self.assertEqual(res["status"], "created")
        self.assertEqual(res["venture"], "pdf_tool")

        # 2. Package venture
        pkg = await self.plugin.invoke("package_venture", {"name": "pdf_tool"})
        self.assertEqual(pkg["status"], "packaged")
        self.assertTrue(Path(pkg["package_file"]).is_file())

        # 3. Publish venture
        pub = await self.plugin.invoke("publish_venture", {
            "approved": True,
            "name": "pdf_tool",
            "platform": "shopier",
        })
        self.assertEqual(pub["status"], "published")
        self.assertIn("shopier.com", pub["buy_url"])

        # 4. List ventures
        listed = await self.plugin.invoke("list_ventures", {})
        self.assertEqual(listed["count"], 1)


if __name__ == "__main__":
    unittest.main()
