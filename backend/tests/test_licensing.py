from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path

from app.plugins.licensing import (
    LicensingPlugin,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tools.deeppanda_keygen import issue_license


class LicensingPluginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state_dir = Path(self.temporary.name)
        self.machine_id = "A" * 64
        # CI'da gerÃ§ek yÃ¶netici anahtarÄ± Ã§ifti bulunmaz; her test kendi geÃ§ici
        # Ed25519 Ã§iftiyle Ã§alÄ±ÅŸÄ±r ve public key aÃ§Ä±kÃ§a plugine verilir.
        self._private_key = Ed25519PrivateKey.generate()
        self._public_b64 = base64.b64encode(self._private_key.public_key().public_bytes_raw()).decode("ascii")
        self.plugin = LicensingPlugin(
            state_dir=self.state_dir, machine_id=self.machine_id, public_key_b64=self._public_b64,
        )

    def test_trial_initial_state_and_activation(self) -> None:
        status = self.plugin.status()
        self.assertTrue(status["active"])
        self.assertEqual(status["plan"], "trial")
        self.assertEqual(status["remaining_days"], 30)

        # Generate a valid annual license for this machine
        private_key = self._private_key
        license_key = issue_license(
            machine_id=self.machine_id,
            customer="Test Customer",
            plan="annual",
            private_key=private_key,
        )

        activation = self.plugin.activate({"approved": True, "license_key": license_key})
        self.assertTrue(activation["active"])
        self.assertEqual(activation["plan"], "annual")
        self.assertEqual(activation["customer"], "Test Customer")

        # Current status should now be active under the annual plan
        new_status = self.plugin.status()
        self.assertTrue(new_status["active"])
        self.assertEqual(new_status["plan"], "annual")

    def test_wrong_machine_id_rejected(self) -> None:
        private_key = self._private_key
        other_machine = "B" * 64
        license_key = issue_license(
            machine_id=other_machine,
            customer="Other Customer",
            plan="annual",
            private_key=private_key,
        )
        res = self.plugin.verify_key(license_key)
        self.assertFalse(res["active"])
        self.assertEqual(res["status"], "wrong_machine")

    def test_universal_enterprise_key_activates_across_docker_and_standalone_machines(self) -> None:
        private_key = self._private_key
        universal_key = issue_license(
            machine_id="universal",
            customer="Universal Enterprise",
            plan="lifetime",
            private_key=private_key,
        )
        res = self.plugin.verify_key(universal_key)
        self.assertTrue(res["active"])
        self.assertEqual(res["status"], "valid")
        self.assertTrue(res["universal"])

    def test_paid_vana1_clock_rollback_and_pre_issue_clock_rejected(self) -> None:
        import time

        clock_val = [time.time()]
        plugin = LicensingPlugin(
            state_dir=self.state_dir / "paid_clock",
            machine_id=self.machine_id,
            public_key_b64=self._public_b64,
            clock=lambda: clock_val[0],
        )
        key = issue_license(
            machine_id=self.machine_id,
            customer="Clock Guard User",
            plan="monthly",
            private_key=self._private_key,
            issued_at=clock_val[0],
        )
        act = plugin.activate({"approved": True, "license_key": key})
        self.assertTrue(act["active"])

        # Advance 20 days, then wind system clock backward by 10 days -> must lock as clock_rollback!
        clock_val[0] += 20 * 86400
        self.assertTrue(plugin.status()["active"])
        clock_val[0] -= 10 * 86400
        rolled = plugin.status()
        self.assertFalse(rolled["active"])
        self.assertEqual(rolled["status"], "clock_rollback")

        # Clock before key issued_at - 86400 rejected directly in verify_key too
        pre_issue = plugin.verify_key(key, now=act["issued_at"] - 100_000)
        self.assertFalse(pre_issue["active"])
        self.assertEqual(pre_issue["status"], "clock_rollback")

    def test_signed_offline_tracking_limits_hmac_tamper_and_middleware(self) -> None:
        import json
        import os
        import time
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from app.main import create_app

        now = time.time()
        key = issue_license(
            machine_id=self.machine_id,
            customer="Quota Hardened Customer",
            plan="2year",
            private_key=self._private_key,
            issued_at=now,
            monthly_limit=10,
            daily_limit=4,
            total_limit=6,
            max_devices=2,
        )
        st_dir = self.state_dir / "hardened"
        plugin = LicensingPlugin(
            state_dir=st_dir,
            machine_id=self.machine_id,
            public_key_b64=self._public_b64,
            clock=lambda: now,
        )
        act = plugin.activate({"approved": True, "license_key": key})
        self.assertTrue(act["active"])
        self.assertEqual(act["monthly_limit"], 10)
        self.assertEqual(act["daily_limit"], 4)
        self.assertEqual(act["total_limit"], 6)
        self.assertEqual(act["max_devices"], 2)

        # Consume 4 units -> hits daily_limit=4 on 5th
        self.assertTrue(plugin.consume_quota({"units": 4})["allowed"])
        over_daily = plugin.consume_quota({"units": 1})
        self.assertFalse(over_daily["allowed"])
        self.assertEqual(over_daily["reason"], "daily_quota_exceeded")

        # Tampering quota_state.json is detected via HMAC _mac
        raw_q = json.loads((st_dir / "quota_state.json").read_text(encoding="utf-8"))
        raw_q["daily_used"] = 0
        raw_q["used_requests"] = 0
        (st_dir / "quota_state.json").write_text(json.dumps(raw_q), encoding="utf-8")
        tampered = plugin.consume_quota({"units": 1})
        self.assertFalse(tampered["allowed"])
        self.assertEqual(tampered["reason"], "tampered_state")

        # Middleware automatically meters POST compute actions and returns HTTP 429 on quota exceed
        mw_dir = self.state_dir / "mw"
        with patch.dict(
            os.environ,
            {
                "AI_DATA_DIR": str(mw_dir),
                "DEEPPANDA_MACHINE_ID": self.machine_id,
                "LICENSE_PUBLIC_KEY_B64": self._public_b64,
                "LICENSE_ENFORCEMENT": "on",
            },
        ):
            mw_plugin = LicensingPlugin(
                state_dir=mw_dir / "license",
                machine_id=self.machine_id,
                public_key_b64=self._public_b64,
            )
            tight_key = issue_license(
                machine_id=self.machine_id,
                customer="MW Quota",
                plan="3year",
                private_key=self._private_key,
                daily_limit=2,
                monthly_limit=5,
                total_limit=5,
                max_devices=3,
            )
            mw_plugin.activate({"approved": True, "license_key": tight_key})
            client = TestClient(create_app())
            self.assertEqual(client.get("/api/health").status_code, 200)
            # First two metered POST calls pass quota gate
            r1 = client.post("/api/plugins/system/actions/nonexistent_probe", json={"payload": {}})
            r2 = client.post("/api/plugins/system/actions/nonexistent_probe", json={"payload": {}})
            self.assertNotEqual(r1.status_code, 429)
            self.assertNotEqual(r2.status_code, 429)
            # Third call exceeds daily_limit=2 and gets 429!
            r3 = client.post("/api/plugins/system/actions/nonexistent_probe", json={"payload": {}})
            self.assertEqual(r3.status_code, 429)
            self.assertEqual(r3.json()["license_status"], "daily_quota_exceeded")

    def test_transfer_seat_cap_enforced(self) -> None:
        from tools.deeppanda_keygen import generate_keypair, transfer_license

        keys_dir = self.state_dir / "keys_cap"
        _priv_b64, _pub_b64, priv_pem, _pub_pem = generate_keypair(keys_dir)
        k1 = issue_license(
            machine_id="1" * 64,
            customer="Seat Cap",
            plan="2year",
            private_key_path=priv_pem,
            max_devices=1,
        )
        k2, p2, _ = transfer_license(k1, "2" * 64, private_key_path=priv_pem, audit_csv_path=keys_dir / "t.csv")
        self.assertEqual(p2["transfer_count"], 1)
        with self.assertRaises(ValueError):
            transfer_license(k2, "3" * 64, private_key_path=priv_pem, audit_csv_path=keys_dir / "t.csv")


if __name__ == "__main__":
    unittest.main()
