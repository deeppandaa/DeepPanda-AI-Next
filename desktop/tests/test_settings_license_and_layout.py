from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLineEdit, QScrollArea, QWidget

from desktop.app import PAGES, STYLE, MainWindow
from desktop.config import Settings
from desktop.context import AppContext
from desktop.page_chat import ChatPage
from desktop.page_settings import SettingsPage


class SettingsLicenseAndLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self) -> None:
        self.ctx = AppContext(Settings())
        self.ctx.call_action = Mock()
        self.ctx.open_url = Mock()
        self.page = SettingsPage(self.ctx, Mock())
        self.addCleanup(self.page.deleteLater)

    def test_license_card_verify_activate_deactivate_and_clipboard(self) -> None:
        # Empty verify / activate do not invoke API
        self.page.verify_license_key()
        self.page.activate_license_key()
        self.ctx.call_action.assert_not_called()

        sample_key = "VANA1.eyJ2ZXJzaW9uIjoxfQ.c2ln"
        self.page.license_key_input.setPlainText(sample_key)

        # Read-only verify
        self.page.verify_license_key()
        call = self.ctx.call_action.call_args
        self.assertEqual(call.args[1:3], ("licensing", "verify_only"))
        self.assertEqual(call.args[3], {"license_key": sample_key})
        call.kwargs["on_done"](
            {"status": "valid", "active": True, "plan": "annual", "remaining_days": 365, "message": "Lisans geçerli."}
        )
        self.assertIn("annual", self.page.license_status.text())

        # Activate requires user confirmation and clears field on success
        self.ctx.call_action.reset_mock()
        with patch("desktop.page_settings.confirm", return_value=False):
            self.page.activate_license_key()
        self.ctx.call_action.assert_not_called()

        with patch("desktop.page_settings.confirm", return_value=True), patch.object(
            self.page, "refresh_license_status"
        ) as mock_refresh:
            self.page.activate_license_key()
            act_call = self.ctx.call_action.call_args
            self.assertEqual(act_call.args[1:3], ("licensing", "activate"))
            self.assertEqual(act_call.args[3], {"license_key": sample_key, "approved": True})
            act_call.kwargs["on_done"](
                {
                    "status": "valid",
                    "active": True,
                    "plan": "annual",
                    "remaining_days": 365,
                    "customer": "test@deeppanda.ai",
                    "installation_id": "ABCD-1234-EF56-7890",
                    "message": "Lisans etkinleştirildi.",
                }
            )
            mock_refresh.assert_called_once_with(quiet=True)

        self.assertEqual(self.page.license_key_input.toPlainText(), "")
        self.assertEqual(self.page.installation_id_edit.text(), "ABCD-1234-EF56-7890")
        self.assertIn("Yıllık Lisans", self.page.license_plan_summary.text())

        # Copy installation ID
        self.page.copy_installation_id()
        self.assertEqual(QApplication.clipboard().text(), "ABCD-1234-EF56-7890")

        # Deactivate
        self.ctx.call_action.reset_mock()
        with patch("desktop.page_settings.confirm", return_value=True), patch.object(
            self.page, "refresh_license_status"
        ):
            self.page.deactivate_license_key()
            deact_call = self.ctx.call_action.call_args
            self.assertEqual(deact_call.args[1:3], ("licensing", "deactivate"))
            self.assertEqual(deact_call.args[3], {"approved": True})
            deact_call.kwargs["on_done"]({"status": "trial", "active": True, "plan": "trial"})

    def test_api_key_show_hide_toggles_preserve_password_default(self) -> None:
        self.assertEqual(self.page.cloud_key.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(self.page.nvidia_key.echoMode(), QLineEdit.EchoMode.Password)

        self.page.cloud_key_toggle.setChecked(True)
        self.assertEqual(self.page.cloud_key.echoMode(), QLineEdit.EchoMode.Normal)
        self.page.cloud_key_toggle.setChecked(False)
        self.assertEqual(self.page.cloud_key.echoMode(), QLineEdit.EchoMode.Password)

        self.page.nvidia_key_toggle.setChecked(True)
        self.assertEqual(self.page.nvidia_key.echoMode(), QLineEdit.EchoMode.Normal)
        self.page.nvidia_key_toggle.setChecked(False)
        self.assertEqual(self.page.nvidia_key.echoMode(), QLineEdit.EchoMode.Password)

    def test_all_nine_tabs_fit_within_1024px_without_horizontal_overflow(self) -> None:
        # The headless "offscreen" Qt platform has no Segoe UI, so its wider fallback font
        # inflates every size hint. Another test module may start the shared QApplication
        # with `-platform offscreen`, which would make this metric check order-dependent.
        if self.app.platformName() == "offscreen":
            self.skipTest("Layout metrics need real font metrics (Segoe UI); offscreen platform is active.")
        with tempfile.TemporaryDirectory() as tmp:
            ctx = AppContext(Settings())
            ctx.ui_settings = QSettings(str(Path(tmp) / "ui.ini"), QSettings.Format.IniFormat)
            win = MainWindow(ctx)
            self.addCleanup(win.deleteLater)
            win.health_timer.stop()
            chat = win.pages["chat"]
            assert isinstance(chat, ChatPage)
            chat._mcp_timer.stop()

            win.root_splitter.setSizes([200, 824])
            win.resize(1024, 680)
            win.show()
            QApplication.processEvents()

            self.assertLessEqual(win.minimumSizeHint().width(), 1024)

            for idx, (page_id, _label) in enumerate(PAGES):
                with self.subTest(page=page_id):
                    win.nav.setCurrentRow(idx)
                    QApplication.processEvents()
                    page = win.pages[page_id]
                    for scroll in page.findChildren(QScrollArea):
                        if scroll.isVisible() and scroll.widget() is not None:
                            self.assertLessEqual(
                                scroll.widget().minimumSizeHint().width(),
                                scroll.viewport().width() + 2,
                            )
                    for widget in page.findChildren(QWidget):
                        if not widget.isVisible():
                            continue
                        parent = widget.parentWidget()
                        if parent is not None and parent.width() > 0:
                            self.assertLessEqual(
                                widget.x() + widget.width(),
                                parent.width() + 2,
                                f"{page_id}: {widget.__class__.__name__} overflows {parent.__class__.__name__}",
                            )

            # Verify collapsed Chat session drawer hides child controls cleanly
            win.nav.setCurrentRow(0)
            QApplication.processEvents()
            chat.toggle_sessions()
            QApplication.processEvents()
            self.assertFalse(chat.new_button.isVisible())
            self.assertFalse(chat.session_search.isVisible())
            self.assertLessEqual(chat.session_toggle.x() + chat.session_toggle.width(), chat.session_panel.width())
            chat.toggle_sessions()
            QApplication.processEvents()
            self.assertTrue(chat.new_button.isVisible())
