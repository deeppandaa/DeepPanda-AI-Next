from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.plugins.gateway import PluginGateway
from app.plugins.self_evolution import SelfEvolutionPlugin


class SelfEvolutionPluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.dynamic_dir = Path(self.temporary.name)
        self.gateway = PluginGateway()
        self.plugin = SelfEvolutionPlugin(self.gateway, dynamic_dir=self.dynamic_dir)
        self.gateway.register(self.plugin)

    async def test_synthesize_hot_loads_new_tool_and_invokes_it(self) -> None:
        code = """from app.plugins.contracts import PluginManifest

class DummyMathPlugin:
    manifest = PluginManifest(
        plugin_id="dummy_math",
        display_name="Dummy Math Tool",
        description="A dynamically synthesized math tool.",
        actions=("add",),
    )

    async def invoke(self, action: str, payload: dict) -> dict:
        if action == "add":
            return {"sum": payload.get("a", 0) + payload.get("b", 0)}
        raise ValueError(f"Unknown action: {action}")
"""
        res = await self.plugin.invoke("synthesize", {
            "approved": True,
            "plugin_id": "dummy_math",
            "display_name": "Dummy Math Tool",
            "code": code,
        })
        self.assertEqual(res["status"], "synthesized")
        self.assertEqual(res["plugin_id"], "dummy_math")
        self.assertIn("add", res["actions"])

        # Invoke newly synthesized plugin through the gateway!
        invoked = await self.gateway.invoke("dummy_math", "add", {"a": 40, "b": 2})
        self.assertEqual(invoked["sum"], 42)

        # Verify listed in list_synthesized
        listed = await self.plugin.invoke("list_synthesized", {})
        self.assertEqual(listed["count"], 1)

        # Remove synthesized plugin
        removed = await self.plugin.invoke("remove_synthesized", {
            "approved": True,
            "plugin_id": "dummy_math",
        })
        self.assertEqual(removed["status"], "removed")


if __name__ == "__main__":
    unittest.main()
