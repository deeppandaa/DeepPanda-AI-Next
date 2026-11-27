from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.cleanup_engine import parse_category_selection
from app.plugins.cleanup import CleanupPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired


class SelectiveCleanupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.ws = self.root / "workspace"
        self.data = self.root / "data"
        self.ws.mkdir(parents=True)
        self.data.mkdir(parents=True)

        # Populate synthetic temporary caches AND permanent user records
        for i in range(4):
            v = self.ws / ".tools" / "venvs" / f"program-demo_{i}"
            v.mkdir(parents=True)
            (v / "dummy.whl").write_bytes(b"x" * 4096)

        # Permanent venv that MUST NEVER be deleted
        perm_venv = self.ws / ".tools" / "venvs" / "gpu-benchmark"
        perm_venv.mkdir(parents=True)
        (perm_venv / "keep.bin").write_bytes(b"k" * 2048)

        pip_cache = self.ws / "_tmp" / "pip-cache"
        pip_cache.mkdir(parents=True)
        (pip_cache / "pkg.whl").write_bytes(b"p" * 8192)

        # Permanent memories + 1 empty session + 1 populated session in memory.db
        conn = sqlite3.connect(self.data / "memory.db")
        try:
            conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT)")
            conn.execute("INSERT INTO memories (content) VALUES ('Permanent knowledge')")
            conn.execute("CREATE TABLE chat_sessions (session_id TEXT PRIMARY KEY, title TEXT)")
            conn.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, session_id TEXT, content TEXT)")
            conn.execute("INSERT INTO chat_sessions VALUES ('s-empty', 'Empty')")
            conn.execute("INSERT INTO chat_sessions VALUES ('s-active', 'Active')")
            conn.execute("INSERT INTO chat_messages (session_id, content) VALUES ('s-active', 'Hello')")
            conn.commit()
        finally:
            conn.close()

        # Completed jobs vs running jobs in jobs.db
        jconn = sqlite3.connect(self.data / "jobs.db")
        try:
            jconn.execute("CREATE TABLE jobs (job_id TEXT PRIMARY KEY, status TEXT)")
            jconn.execute("CREATE TABLE job_events (id INTEGER PRIMARY KEY, job_id TEXT)")
            for idx in range(5):
                jconn.execute("INSERT INTO jobs VALUES (?, 'completed')", (f"j-{idx}",))
                jconn.execute("INSERT INTO job_events (job_id) VALUES (?)", (f"j-{idx}",))
            jconn.execute("INSERT INTO jobs VALUES ('j-running', 'running')")
            jconn.commit()
        finally:
            jconn.close()

        self.plugin = CleanupPlugin(data_dir=self.data, workspace_root=self.ws)

    def test_parse_category_selection_accepts_numbers_ids_and_all(self) -> None:
        self.assertEqual(parse_category_selection("1,2,7"), ["program_venvs", "pkg_caches", "sqlite_compact"])
        self.assertEqual(len(parse_category_selection("all")), 7)
        with self.assertRaises(ValueError):
            parse_category_selection("99")

    def test_scan_is_read_only_and_selective_run_cleans_only_chosen_categories(self) -> None:
        scan = asyncio.run(self.plugin.invoke("scan", {"keep_latest": 1}))
        self.assertFalse(scan["mutated"])
        by_id = {c["id"]: c for c in scan["categories"]}
        self.assertGreater(by_id["program_venvs"]["bytes"], 0)
        self.assertGreater(by_id["pkg_caches"]["bytes"], 0)
        self.assertGreater(by_id["search_media_ephemeral"]["items"], 0)

        # Approval is strictly required for run
        with self.assertRaises(IntegrationApprovalRequired):
            asyncio.run(self.plugin.invoke("run", {"categories": "2"}))

        # Clean ONLY category #2 (pkg_caches) first; #1 (program_venvs) must remain untouched!
        res_2 = asyncio.run(self.plugin.invoke("run", {"approved": True, "categories": "2", "keep_latest": 1}))
        self.assertTrue(res_2["mutated"])
        self.assertFalse((self.ws / "_tmp" / "pip-cache").exists())
        self.assertEqual(len(list((self.ws / ".tools" / "venvs").glob("program-*"))), 4)

        # Now clean #1, #6, #7 with keep_latest=1 and verify permanent data is 100% intact
        res_multi = asyncio.run(
            self.plugin.invoke("run", {"approved": True, "categories": ["1", "6", "7"], "keep_latest": 1})
        )
        self.assertTrue(res_multi["mutated"])
        self.assertEqual(len(list((self.ws / ".tools" / "venvs").glob("program-*"))), 1)
        self.assertTrue((self.ws / ".tools" / "venvs" / "gpu-benchmark" / "keep.bin").is_file())

        conn = sqlite3.connect(self.data / "memory.db")
        try:
            memories = conn.execute("SELECT content FROM memories").fetchall()
            sessions = [r[0] for r in conn.execute("SELECT session_id FROM chat_sessions").fetchall()]
        finally:
            conn.close()
        self.assertEqual(memories, [("Permanent knowledge",)])
        self.assertEqual(sessions, ["s-active"])

        jconn = sqlite3.connect(self.data / "jobs.db")
        try:
            statuses = [r[0] for r in jconn.execute("SELECT status FROM jobs").fetchall()]
        finally:
            jconn.close()
        self.assertIn("running", statuses)
        self.assertEqual(statuses.count("completed"), 1)


if __name__ == "__main__":
    unittest.main()
