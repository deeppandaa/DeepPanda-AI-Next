from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.plugins.licensing import LicensingPlugin
from PySide6.QtWidgets import QApplication

from desktop.app import STYLE
from tools.deeppanda_keygen import generate_keypair, issue_license
from tools.deeppanda_keygen_gui import KeygenWindow


class LicenseStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def test_single_custom_days_batch_and_inspector_roundtrip_with_backend_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            keys_dir = Path(tmp) / "keys"
            ledger_file = keys_dir / "issued_licenses.json"
            _priv_b64, pub_b64, _priv_p, _pub_p = generate_keypair(keys_dir)
            machine_id = "AB12CD34" * 8

            with (
                patch("tools.deeppanda_keygen.DEFAULT_KEYS_DIR", keys_dir),
                patch("tools.deeppanda_keygen_gui.DEFAULT_KEYS_DIR", keys_dir),
                patch("tools.deeppanda_keygen_gui.LEDGER_PATH", ledger_file),
            ):
                win = KeygenWindow()
                self.addCleanup(win.deleteLater)
                win.resize(1080, 740)
                win.show()
                QApplication.processEvents()

                # Layout guard across all 5 tabs
                self.assertLessEqual(win.minimumSizeHint().width(), 1080)
                for tab_idx in range(win.tabs.count()):
                    win.tabs.setCurrentIndex(tab_idx)
                    QApplication.processEvents()

                # Issue custom 14-day monthly license via Studio UI
                win.tabs.setCurrentIndex(0)
                win.machine_id_edit.setText(machine_id)
                win.customer_edit.setText("Kurumsal Test Musteri")
                win.plan_box.setCurrentIndex(0)  # monthly
                win.days_spin.setValue(14)
                win.generate_single_license()

                token = win.output_box.toPlainText().strip()
                self.assertTrue(token.startswith("VANA1."))

                # Verify with real backend LicensingPlugin!
                plugin = LicensingPlugin(
                    state_dir=Path(tmp) / "srv_state",
                    machine_id=machine_id,
                    public_key_b64=pub_b64,
                )
                verified = plugin.verify_key(token)
                self.assertTrue(verified["active"])
                self.assertEqual(verified["plan"], "monthly")
                self.assertEqual(verified["remaining_days"], 14)

                # Inspector tab decodes and validates signature
                win.inspect_input.setPlainText(token)
                win.inspect_key_action()
                self.assertIn("DOĞRULANDI", win.inspect_output.toPlainText())
                self.assertIn("Kurumsal Test Musteri", win.inspect_output.toPlainText())

                # Batch CSV generation
                win.batch_input.setPlainText(
                    f"{machine_id}, Toplu Musteri 1, annual, 365\n"
                    f"{machine_id}, Toplu Musteri 2, quarterly, 60"
                )
                win.run_batch_generation()
                self.assertEqual(win.batch_table.rowCount(), 2)
                self.assertEqual(win.ledger_table.rowCount(), 3)

                # Top-level installation_id response from live Docker API (no 'result' wrapper)
                docker_inst_id = "-".join(["A9F46D4E"] * 8)
                fake_resp = unittest.mock.Mock(status_code=200)
                fake_resp.json.return_value = {"status": "trial", "active": True, "installation_id": docker_inst_id}
                with patch("tools.deeppanda_keygen_gui.httpx.post", return_value=fake_resp):
                    win.fetch_local_installation_id(silent=True)
                self.assertEqual(win.machine_id_edit.text().replace("-", ""), "A9F46D4E" * 8)

                # Universal enterprise checkbox issues a key accepted on ANY machine_id
                win.universal_chk.setChecked(True)
                win.generate_single_license()
                uni_token = win.output_box.toPlainText().strip()
                other_srv = LicensingPlugin(
                    state_dir=Path(tmp) / "other_srv",
                    machine_id="F" * 64,
                    public_key_b64=pub_b64,
                )
                uni_verified = other_srv.verify_key(uni_token)
                self.assertTrue(uni_verified["active"])
                self.assertTrue(uni_verified["universal"])

            # Direct custom_days out-of-bounds guard
            with self.assertRaises(ValueError):
                issue_license(machine_id=machine_id, customer="X", plan="monthly", private_key_path=_priv_p, custom_days=45)
