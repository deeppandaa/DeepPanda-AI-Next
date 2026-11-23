from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.plugins.windows_watchdog import WindowsWatchdogPlugin


class WindowsWatchdogPluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state_dir = Path(self.temporary.name).resolve()
        self.spawned: list[tuple[str, Path | None]] = []
        self.plugin = WindowsWatchdogPlugin(
            state_dir=self.state_dir,
            spawner=lambda cmd, cwd: self.spawned.append((cmd, cwd)),
        )

    async def test_watchdog_incident_recording_and_auto_healing(self) -> None:
        # Create a dummy script with a bug
        dummy_script = self.state_dir / "buggy_app.py"
        dummy_script.write_text(
            'def run():\n'
            '    data = None\n'
            '    print(data.lower())\n'
            'run()\n',
            encoding="utf-8",
        )

        # 1. Watch process
        watch_res = await self.plugin.invoke("watch_process", {
            "name": "my_service",
            "command": "python buggy_app.py",
            "source_root": str(self.state_dir),
        })
        self.assertEqual(watch_res["status"], "watching")

        # 2. Simulate process crash with traceback
        traceback = (
            'Traceback (most recent call last):\n'
            f'  File "{dummy_script}", line 3, in run\n'
            '    print(data.lower())\n'
            "AttributeError: 'NoneType' object has no attribute 'lower'\n"
        )
        report_res = await self.plugin.invoke("report_incident", {
            "process_name": "my_service",
            "exit_code": 1,
            "stderr": traceback,
        })
        self.assertEqual(report_res["status"], "incident_recorded")
        incident_id = report_res["incident"]["id"]
        self.assertEqual(report_res["incident"]["failing_line"], 3)

        # 3. Heal the incident
        heal_res = await self.plugin.invoke("heal_incident", {
            "approved": True,
            "incident_id": incident_id,
        })
        self.assertEqual(heal_res["status"], "healed")
        self.assertTrue(heal_res["patch_applied"])
        self.assertTrue(heal_res["restarted"])
        self.assertEqual(self.spawned, [("python buggy_app.py", self.state_dir)])

        # Check patched code
        patched_code = dummy_script.read_text(encoding="utf-8")
        self.assertIn("DeepPanda Watchdog Immune Guard", patched_code)


if __name__ == "__main__":
    unittest.main()
