from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.main import create_app
from app.plugins.worker_bridge import WorkerBridgeApprovalRequired, WorkerBridgePlugin
from fastapi.testclient import TestClient


class WorkerBridgeTests(unittest.TestCase):
    def test_worker_bridge_exe_write_convert_read_and_approval(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            receipt_dir = root / "receipts"
            plugin = WorkerBridgePlugin(receipt_dir=receipt_dir)

            status = asyncio.run(plugin.invoke("status", {}))
            self.assertTrue(status["ok"])
            self.assertEqual(status["worker"], "DeepPandaWorker.exe")

            src_json = root / "records.json"
            out_csv = root / "records.csv"
            out_md = root / "records.md"

            with self.assertRaises(WorkerBridgeApprovalRequired):
                asyncio.run(
                    plugin.invoke(
                        "execute",
                        {"action": "write", "output_path": str(src_json), "content": "[]"},
                    )
                )

            payload = json.dumps(
                [
                    {"name": "alpha", "score": 95},
                    {"name": "beta", "score": 88},
                ],
                ensure_ascii=False,
            )
            write_res = asyncio.run(
                plugin.invoke(
                    "execute",
                    {
                        "action": "write",
                        "output_path": str(src_json),
                        "content": payload,
                        "approved": True,
                    },
                )
            )
            self.assertTrue(write_res["ok"])
            self.assertTrue(src_json.is_file())
            self.assertEqual(write_res["bytes_written"], len(payload.encode("utf-8")))
            self.assertTrue(Path(write_res["receipt_file"]).is_file())

            conv_csv = asyncio.run(
                plugin.invoke(
                    "execute",
                    {
                        "action": "convert",
                        "input_path": str(src_json),
                        "output_path": str(out_csv),
                        "source_format": "json",
                        "target_format": "csv",
                        "approved": True,
                    },
                )
            )
            self.assertTrue(conv_csv["ok"])
            self.assertTrue(out_csv.is_file())
            self.assertIn("alpha,95", out_csv.read_text(encoding="utf-8"))

            conv_md = asyncio.run(
                plugin.invoke(
                    "execute",
                    {
                        "action": "convert",
                        "input_path": str(out_csv),
                        "output_path": str(out_md),
                        "target_format": "md",
                        "approved": True,
                    },
                )
            )
            self.assertTrue(conv_md["ok"])
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("| name | score |", md_text)
            self.assertIn("| alpha | 95 |", md_text)

            read_res = asyncio.run(plugin.invoke("execute", {"action": "read", "input_path": str(out_md)}))
            self.assertEqual(read_res["sha256"], conv_md["sha256"])
            self.assertIn("| beta | 88 |", read_res["content"])

            receipts = asyncio.run(plugin.invoke("receipts", {"limit": 10}))
            self.assertGreaterEqual(receipts["count"], 3)

            with self.assertRaises(ValueError):
                asyncio.run(plugin.invoke("execute", {"action": "read", "input_path": str(root / ".env")}))

            outside_path = Path("/var/deeppanda_outside_probe.txt") if os.name != "nt" else Path("C:/deeppanda_outside_probe.txt")
            with self.assertRaises(WorkerBridgeApprovalRequired):
                asyncio.run(
                    plugin.invoke(
                        "execute",
                        {"action": "read", "input_path": str(outside_path)},
                    )
                )

            win_hosts = r"C:\Windows\System32\drivers\etc\hosts"
            if Path(win_hosts).is_file():
                with self.assertRaises(ValueError):
                    asyncio.run(
                        plugin.invoke(
                            "execute",
                            {"action": "read", "input_path": win_hosts, "approved": True},
                        )
                    )

    def test_worker_exe_direct_cli_and_fastapi_route(self) -> None:
        exe_path = Path(__file__).resolve().parents[2] / "DeepPandaWorker.exe"
        if sys.platform == "win32" and exe_path.is_file():
            proc = subprocess.run(
                [str(exe_path)],
                input=b'{"action":"status"}',
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
            data = json.loads(proc.stdout.decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertIn("json->csv", data["conversion_pairs"])

        app = create_app()
        client = TestClient(app)
        res = client.post("/api/plugins/worker_bridge/actions/status", json={})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["ok"])


if __name__ == "__main__":
    unittest.main()
