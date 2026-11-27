from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.plugins.database import DatabasePlugin
from app.plugins.integration_errors import IntegrationApprovalRequired
from app.sqlite_hardening import connect_hardened, harden_all_databases


class SqliteHardeningAndBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)

        # Start with legacy DELETE journal mode on two databases
        for name in ("alpha.db", "beta.db"):
            conn = sqlite3.connect(self.data_dir / name)
            try:
                conn.execute("PRAGMA journal_mode = DELETE")
                conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
                conn.execute("INSERT INTO items (label) VALUES (?)", (f"seed-{name}",))
                conn.commit()
            finally:
                conn.close()

        self.plugin = DatabasePlugin(data_dir=self.data_dir)

    def test_harden_all_upgrades_delete_journals_to_wal_and_validates(self) -> None:
        before = self.plugin.overview()
        self.assertEqual([d["journal_mode"].lower() for d in before["databases"]], ["delete", "delete"])

        with self.assertRaises(IntegrationApprovalRequired):
            asyncio.run(self.plugin.invoke("harden_all", {}))

        report = asyncio.run(self.plugin.invoke("harden_all", {"approved": True}))
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["healthy"], 2)
        self.assertTrue(report["all_wal"])

        after = self.plugin.overview()
        self.assertEqual([d["journal_mode"].lower() for d in after["databases"]], ["wal", "wal"])

    def test_atomic_backup_all_verify_tamper_detection_and_restore(self) -> None:
        harden_all_databases(self.data_dir)
        snap = asyncio.run(self.plugin.invoke("backup_all", {"approved": True, "label": "unit-test", "keep_snapshots": 5}))
        snapshot_id = snap["snapshot_id"]
        self.assertEqual(snap["database_count"], 2)

        listed = asyncio.run(self.plugin.invoke("list_backups", {}))
        self.assertEqual(listed["snapshots"][0]["snapshot_id"], snapshot_id)

        verified = asyncio.run(self.plugin.invoke("verify_backup", {"snapshot_id": snapshot_id}))
        self.assertTrue(verified["verified"])

        # Mutate live database, then restore from verified snapshot
        conn = connect_hardened(self.data_dir / "alpha.db")
        try:
            conn.execute("DELETE FROM items")
            conn.commit()
        finally:
            conn.close()

        rows_empty = self.plugin.query({"database": "alpha.db", "sql": "SELECT COUNT(*) FROM items"})
        self.assertEqual(rows_empty["rows"], [[0]])

        restored = asyncio.run(self.plugin.invoke("restore_backup", {"approved": True, "snapshot_id": snapshot_id}))
        self.assertTrue(restored["restored"])
        self.assertTrue(restored["safety_snapshot_id"].startswith("snapshot-"))

        rows_restored = self.plugin.query({"database": "alpha.db", "sql": "SELECT label FROM items"})
        self.assertEqual(rows_restored["rows"], [["seed-alpha.db"]])

        # Tamper with backup file and ensure verify_backup + restore_backup reject it
        tampered_file = self.data_dir / "db-backups" / snapshot_id / "beta.db"
        tampered_file.write_bytes(b"corrupted-bytes")
        bad_verify = asyncio.run(self.plugin.invoke("verify_backup", {"snapshot_id": snapshot_id}))
        self.assertFalse(bad_verify["verified"])
        with self.assertRaisesRegex(ValueError, "doğrulaması başarısız"):
            asyncio.run(self.plugin.invoke("restore_backup", {"approved": True, "snapshot_id": snapshot_id}))

    def test_maintenance_runs_wal_checkpoint_and_optional_vacuum(self) -> None:
        harden_all_databases(self.data_dir)
        maint = asyncio.run(
            self.plugin.invoke("maintenance", {"approved": True, "database": "alpha.db", "vacuum": True})
        )
        self.assertTrue(maint["ok"])
        self.assertTrue(maint["vacuum_ran"])


if __name__ == "__main__":
    unittest.main()
