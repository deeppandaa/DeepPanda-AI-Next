"""Tests for DeepPanda live bidirectional Turkish <-> English UI localization (Qt + Web Studio)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.i18n import apply_qt_language
from desktop.model_installer_dialog import MODEL_CATALOG, ModelInstallerDialog


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_qt_bidirectional_tr_en_tr_roundtrip() -> None:
    _ensure_qapp()
    root = QWidget()
    root.setWindowTitle("DeepPanda Kontrol Merkezi")
    lay = QVBoxLayout(root)

    nav = QListWidget()
    nav.setObjectName("nav")
    nav.addItem("◈  Sohbet")
    nav.addItem("⊞  Araçlar")
    nav.addItem("⚙  Ayarlar")
    lay.addWidget(nav)

    lbl = QLabel("Sistem ve Altyapı Durumu")
    btn = QPushButton("Gönder")
    chk = QCheckBox("Otomatik (5 sn)")
    search = QLineEdit()
    search.setPlaceholderText("Sohbetlerde ara…")

    tabs = QTabWidget()
    tabs.addTab(QWidget(), "Yerleşik araçlar")
    tabs.addTab(QWidget(), "MCP / Copilot")

    for w in (lbl, btn, chk, search, tabs):
        lay.addWidget(w)

    # Switch to English
    apply_qt_language(root, "en")
    assert root.windowTitle() == "DeepPanda Control Center"
    assert nav.item(0).text() == "◈  Chat"
    assert nav.item(1).text() == "⊞  Tools"
    assert nav.item(2).text() == "⚙  Settings"
    assert lbl.text() == "System & Infrastructure Status"
    assert btn.text() == "Send"
    assert chk.text() == "Auto (5s)"
    assert search.placeholderText() == "Search conversations…"
    assert tabs.tabText(0) == "Built-in Tools"

    # Switch back to Turkish — 100% lossless roundtrip
    apply_qt_language(root, "tr")
    assert root.windowTitle() == "DeepPanda Kontrol Merkezi"
    assert nav.item(0).text() == "◈  Sohbet"
    assert nav.item(1).text() == "⊞  Araçlar"
    assert nav.item(2).text() == "⚙  Ayarlar"
    assert lbl.text() == "Sistem ve Altyapı Durumu"
    assert btn.text() == "Gönder"
    assert chk.text() == "Otomatik (5 sn)"
    assert search.placeholderText() == "Sohbetlerde ara…"
    assert tabs.tabText(0) == "Yerleşik araçlar"


def test_web_studio_i18n_bundle_wired_across_all_html_pages() -> None:
    fe_dir = Path(__file__).resolve().parents[2] / "frontend"
    i18n_js = fe_dir / "i18n.js"
    assert i18n_js.is_file()
    raw_js = i18n_js.read_text(encoding="utf-8")
    assert "DeepPandaI18n" in raw_js
    assert "Engineering Hub" in raw_js
    assert "System-One Gate & 64-Expert Map" in raw_js

    for page_name in ("index.html", "engineering-hub.html", "portal.html", "pe-lab.html"):
        html_txt = (fe_dir / page_name).read_text(encoding="utf-8")
        assert "/i18n.js" in html_txt, f"{page_name} missing /i18n.js include"


def test_model_installer_catalog_500m_to_500b_and_bilingual_dialog() -> None:
    _ensure_qapp()
    from desktop.config import Settings
    from desktop.context import AppContext

    ids = {entry["id"] for entry in MODEL_CATALOG}
    assert "sovereign_500m_pack" in ids
    assert "qwen2.5-coder:1.5b" in ids
    assert "qwen2.5-coder:7b" in ids
    assert "nomic-embed-text:latest" in ids
    assert "qwen2.5vl:3b" in ids
    assert "deepseek-coder:6.7b" in ids
    assert "gemma:7b" in ids
    assert "qwen3-coder:480b-cloud" in ids
    assert "deepseek-v3.1:671b-cloud" in ids

    settings = Settings(ui_language="en")
    ctx = AppContext(settings=settings)
    dlg = ModelInstallerDialog(ctx, is_first_run_auto=True)
    assert "Select & Install Language Models" in dlg.windowTitle()
    dlg._apply_preset({"sovereign_500m_pack", "qwen3-coder:480b-cloud"})
    assert dlg._selected_ids() == {"sovereign_500m_pack", "qwen3-coder:480b-cloud"}
    dlg.close()


def test_arabic_locale_pack_rtl_and_compact_mode() -> None:
    app = _ensure_qapp()
    import tempfile

    from PySide6.QtCore import QSettings, Qt

    from desktop.app import MainWindow
    from desktop.config import Settings
    from desktop.context import AppContext
    from desktop.i18n import apply_qt_language, available_qt_locales, load_locale_pack

    assert "ar" in available_qt_locales()
    assert "en" in available_qt_locales()
    ar_pack = load_locale_pack("ar")
    assert ar_pack["◈  Sohbet"] == "◈  المحادثة"

    fe_ar = Path(__file__).resolve().parents[2] / "frontend" / "locales" / "ar.json"
    assert fe_ar.is_file()
    raw_ar = fe_ar.read_text(encoding="utf-8")
    assert "المحادثة" in raw_ar
    raw_js = (Path(__file__).resolve().parents[2] / "frontend" / "i18n.js").read_text(encoding="utf-8")
    assert "/locales/ar.json" in raw_js
    assert "rtl" in raw_js

    w = QWidget()
    lay = QVBoxLayout(w)
    btn = QPushButton("Gönder")
    lay.addWidget(btn)
    apply_qt_language(w, "ar")
    assert w.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert btn.text() == "إرسال"
    apply_qt_language(w, "tr")
    assert w.layoutDirection() == Qt.LayoutDirection.LeftToRight
    assert btn.text() == "Gönder"

    with tempfile.TemporaryDirectory() as tmp:
        ctx = AppContext(Settings(compact_ui=True, ui_language="tr"))
        ctx.ui_settings = QSettings(str(Path(tmp) / "ui.ini"), QSettings.Format.IniFormat)
        win = MainWindow(ctx)
        win.health_timer.stop()
        chat = win.pages["chat"]
        chat._mcp_timer.stop()
        # Compact mode hides secondary 5 tabs by default while keeping 4 core tabs visible
        assert not win.nav.isRowHidden(0)
        assert not win.nav.isRowHidden(1)
        assert win.nav.isRowHidden(2)
        assert not win.nav.isRowHidden(8)
        win.toggle_compact_mode()
        assert not win.nav.isRowHidden(2)
        win.toggle_language()  # tr -> en
        assert ctx.settings.ui_language == "en"
        win.toggle_language()  # en -> ar
        assert ctx.settings.ui_language == "ar"
        assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
        win.close()
        app.processEvents()


