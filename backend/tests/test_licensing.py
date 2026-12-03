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


if __name__ == "__main__":
    unittest.main()
