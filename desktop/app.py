from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.api import ApiError
from desktop.config import Settings
from desktop.context import AppContext
from desktop.i18n import apply_qt_language, normalize_lang
from desktop.model_installer_dialog import (
    ModelInstallerDialog,
    has_any_ready_local_model,
)
from desktop.page_catalog import CatalogPage
from desktop.page_chat import ChatPage
from desktop.page_command_center import CommandCenterPage
from desktop.page_database import DatabasePage
from desktop.page_jobs import JobsPage
from desktop.page_mcp import McpPage
from desktop.page_settings import SettingsPage
from desktop.page_system import SystemPage
from desktop.page_tools import ToolsPage
from desktop.tasks import run_background

STYLE = """
* { font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 9.75pt; color: #e2e8f0; }
QMainWindow, QWidget { background: #0f131a; }
QDialog, QMessageBox { background: #141923; }
QLabel, QCheckBox { background: transparent; }
QCheckBox { spacing: 8px; color: #cbd5e1; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #334155; background: #10141d; }
QCheckBox::indicator:hover { border-color: #3b82f6; }
QCheckBox::indicator:checked { background: #2563eb; border-color: #2563eb; }

QWidget#sidebar { background: #0b0e14; border-right: 1px solid #1c222e; }
QWidget#brandBox { background: #0b0e14; border-bottom: 1px solid #171c26; }
QLabel#brand { font-size: 12.5pt; font-weight: 700; color: #f8fafc; background: transparent; padding: 0; }
QLabel#brandSub { font-size: 7.5pt; font-weight: 600; color: #64748b; letter-spacing: 1px; background: transparent; }

QListWidget#nav {
  background: #0b0e14; border: none; padding: 10px 6px; outline: 0; show-decoration-selected: 1;
}
QListWidget#nav::item {
  padding: 9px 12px; border-radius: 7px; margin: 2px 4px; color: #94a3b8; font-weight: 500;
}
QListWidget#nav::item:selected {
  background: #1e293b; color: #f8fafc; font-weight: 600; border-left: 3px solid #3b82f6;
}
QListWidget#nav::item:hover:!selected { background: #141923; color: #e2e8f0; }

QLabel#formTitle { font-size: 13pt; font-weight: 700; color: #f8fafc; }
QLabel#sectionTitle { font-size: 10.5pt; font-weight: 600; color: #f1f5f9; }
QLabel#groupLabel { font-size: 8.5pt; font-weight: 600; color: #64748b; text-transform: uppercase; letter-spacing: 0.6px; }
QLabel#hint { color: #64748b; font-size: 9pt; }
QLabel#status[kind="ok"], QLabel#cardState[kind="ok"] { color: #34d399; }
QLabel#status[kind="error"], QLabel#cardState[kind="error"] { color: #f87171; }
QLabel#status[kind="warn"], QLabel#cardState[kind="warn"] { color: #fbbf24; }
QLabel#status[kind="busy"] { color: #60a5fa; }

QLabel#cardTitle { color: #94a3b8; font-size: 8.5pt; font-weight: 600; }
QLabel#cardState { font-size: 11.5pt; font-weight: 600; color: #f8fafc; }
QFrame#card { background: #151a24; border: 1px solid #222a38; border-radius: 10px; }
QFrame#toolbarCard { background: #131822; border: 1px solid #1e2533; border-radius: 9px; }
QFrame#composerCard { background: #141923; border: 1px solid #263042; border-radius: 10px; }

QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QTreeWidget, QTableWidget {
  background: #131821; border: 1px solid #232b3a; border-radius: 7px; padding: 6px 9px;
  selection-background-color: #2563eb; selection-color: #ffffff;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
  border-color: #3b82f6; background: #151b26;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
  background: #151b26; border: 1px solid #2a3446; selection-background-color: #2563eb; padding: 4px; outline: 0;
}

QTextBrowser#transcript {
  background: #0b0f17; border: 1px solid #1e2736; border-radius: 10px; padding: 16px 20px; font-size: 11pt; color: #f1f5f9;
}
QPlainTextEdit#composerInput {
  background: transparent; border: none; padding: 5px 4px; font-size: 10.75pt; color: #f8fafc;
}

QListWidget, QTreeWidget, QTableWidget { outline: 0; }
QListWidget::item, QTreeWidget::item { padding: 6px 6px; border-radius: 5px; }
QListWidget::item:selected, QTreeWidget::item:selected { background: #1e293b; color: #f8fafc; }
QListWidget::item:hover:!selected, QTreeWidget::item:hover:!selected { background: #171d28; }

QPushButton {
  background: #19202c; border: 1px solid #283244; border-radius: 7px; padding: 6px 13px; color: #cbd5e1; font-weight: 500;
}
QPushButton:hover { background: #222b3a; border-color: #36435a; color: #f8fafc; }
QPushButton:pressed { background: #151b26; }
QPushButton:disabled { background: #131720; border-color: #1c222e; color: #475569; }
QPushButton#primary {
  background: #2563eb; border: 1px solid #3b82f6; color: #ffffff; font-weight: 600; padding: 6px 16px;
}
QPushButton#primary:hover { background: #3b82f6; border-color: #60a5fa; }
QPushButton#primary:pressed { background: #1d4ed8; }
QPushButton#primary:disabled { background: #1e293b; border-color: #283548; color: #64748b; }
QPushButton#ghost {
  background: transparent; border: 1px solid transparent; color: #94a3b8; padding: 5px 10px; border-radius: 6px;
}
QPushButton#ghost:hover { background: #181f2b; color: #f1f5f9; }
QPushButton#ghost:checked { background: #1e293b; border-color: #334155; color: #f8fafc; }
QPushButton#iconGhost {
  background: transparent; border: 1px solid transparent; color: #94a3b8; padding: 4px 4px; border-radius: 6px;
}
QPushButton#iconGhost:hover { background: #181f2b; color: #f1f5f9; }
QPushButton#link {
  background: rgba(37, 99, 235, 0.12); border: 1px solid rgba(59, 130, 246, 0.35); color: #93c5fd;
  padding: 4px 10px; border-radius: 6px; font-size: 9pt;
}
QPushButton#link:hover { background: rgba(37, 99, 235, 0.22); color: #bfdbfe; }

QTabWidget::pane { border: 1px solid #222a38; border-radius: 8px; background: #131821; top: -1px; }
QTabBar::tab {
  background: transparent; color: #94a3b8; padding: 7px 14px; border: 1px solid transparent;
  border-bottom: 2px solid transparent; margin-right: 4px; font-weight: 500;
}
QTabBar::tab:selected { color: #f8fafc; border-bottom: 2px solid #3b82f6; font-weight: 600; }
QTabBar::tab:hover:!selected { color: #cbd5e1; }

QHeaderView::section {
  background: #151a24; color: #94a3b8; font-size: 8.75pt; font-weight: 600;
  border: none; border-bottom: 1px solid #232b3a; padding: 7px 8px;
}
QTableWidget { alternate-background-color: #151b24; gridline-color: #1e2533; }

QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #262f40; min-height: 28px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #38455c; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: #262f40; min-width: 28px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #38455c; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }

QStatusBar { background: #0b0e14; border-top: 1px solid #1c222e; font-size: 8.5pt; }
QStatusBar::item { border: none; }
QStatusBar QLabel { font-size: 8.5pt; padding: 0 4px; }
QStatusBar QPushButton#ghost { font-size: 8.5pt; padding: 2px 6px; }
QSplitter::handle { background: #171c26; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QScrollArea { border: none; background: transparent; }
QToolTip { background: #1e2533; color: #f1f5f9; border: 1px solid #334155; padding: 5px 8px; border-radius: 5px; }
"""

PAGES = [
    ("chat", "◈  Sohbet"),
    ("tools", "⊞  Araçlar"),
    ("catalog", "❖  Katalog"),
    ("jobs", "◷  İşler"),
    ("command_center", "◎  Otonom Merkez"),
    ("database", "▤  Veritabanı"),
    ("mcp", "☍  MCP / Copilot"),
    ("system", "⬡  Sistem"),
    ("settings", "⚙  Ayarlar"),
]
CORE_COMPACT_PAGES = frozenset({"chat", "tools", "system", "settings"})


def judge_status_text(report: dict[str, Any]) -> str:
    completed = int(report.get("completed", 0))
    unavailable = int(report.get("unavailable", 0))
    if completed == 0:
        suffix = f" · denetlenemedi {unavailable}" if unavailable else ""
        return f"Judge: hazır · henüz denetim yok{suffix}"
    confidence = report.get("average_confidence")
    rate = report.get("approval_rate")
    confidence_text = int(confidence) if isinstance(confidence, (int, float)) else "-"
    approval_text = int(rate * 100) if isinstance(rate, (int, float)) else "-"
    return f"Judge: {completed} · %{confidence_text} · onay {approval_text}%"


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("DeepPanda Kontrol Merkezi")
        self.resize(1360, 860)

        self.pages: dict[str, QWidget] = {
            "chat": ChatPage(ctx),
            "tools": ToolsPage(ctx),
            "catalog": CatalogPage(ctx, self._open_plugin),
            "jobs": JobsPage(ctx),
            "command_center": CommandCenterPage(ctx),
            "database": DatabasePage(ctx),
            "mcp": McpPage(ctx),
            "system": SystemPage(ctx),
        }
        self.pages["settings"] = SettingsPage(ctx, self._settings_saved)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setMinimumWidth(150)
        self.nav.setMaximumWidth(360)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.stack = QStackedWidget()
        for key, label in PAGES:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(item)
            self.stack.addWidget(self.pages[key])
        self.nav.currentRowChanged.connect(self._page_changed)
        self.nav.itemClicked.connect(lambda item: self._page_changed(self.nav.row(item)))

        side = QWidget()
        side.setObjectName("sidebar")
        side.setMinimumWidth(168)
        side.setMaximumWidth(320)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        brand_box = QWidget()
        brand_box.setObjectName("brandBox")
        brand_layout = QVBoxLayout(brand_box)
        brand_layout.setContentsMargins(16, 14, 14, 12)
        brand_layout.setSpacing(4)
        brand = QLabel("DeepPanda")
        brand.setObjectName("brand")
        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(6)
        brand_sub = QLabel("AGENTIC STUDIO")
        brand_sub.setObjectName("brandSub")
        self.lang_btn = QPushButton("🌐 TR | EN | AR")
        self.lang_btn.setObjectName("langToggleBtn")
        self.lang_btn.setStyleSheet(
            "padding: 2px 7px; font-size: 7.75pt; font-weight: 700; border-radius: 999px; "
            "background: #131b2e; border: 1px solid #2563eb; color: #e2e8f0;"
        )
        self.lang_btn.clicked.connect(self.toggle_language)
        sub_row.addWidget(brand_sub)
        sub_row.addStretch(1)
        sub_row.addWidget(self.lang_btn)
        brand_layout.addWidget(brand)
        brand_layout.addLayout(sub_row)
        column.addWidget(brand_box)
        column.addWidget(self.nav, 1)
        self.compact_btn = QPushButton("⊕  Tümü (9)")
        self.compact_btn.setObjectName("compactToggleBtn")
        self.compact_btn.setToolTip("Sade arayüz ve tam görünüm arasında geçiş yap")
        self.compact_btn.setStyleSheet(
            "margin: 6px 10px 10px 10px; padding: 6px 10px; font-size: 8.5pt; "
            "border-radius: 8px; background: #131a27; border: 1px solid #1e293b; color: #cbd5e1;"
        )
        self.compact_btn.clicked.connect(self.toggle_compact_mode)
        column.addWidget(self.compact_btn)

        root = QSplitter(Qt.Orientation.Horizontal)
        root.setChildrenCollapsible(True)
        root.addWidget(side)
        root.addWidget(self.stack)
        root.setSizes([210, 1150])
        root.setStretchFactor(1, 1)
        self.root_splitter = root
        self.setCentralWidget(root)

        self.health_label = QLabel("API: …")
        self.statusBar().addPermanentWidget(self.health_label)
        self.judge_label = QPushButton("Judge: …")
        self.judge_label.setObjectName("ghost")
        self.judge_label.setFlat(True)
        self.judge_label.setToolTip("Judge rapor ayrıntıları için tıklayın.")
        self.judge_label.clicked.connect(self.show_judge_report)
        self.statusBar().addPermanentWidget(self.judge_label)
        self.shopify_label = QPushButton("Shopify: …")
        self.shopify_label.setObjectName("ghost")
        self.shopify_label.setFlat(True)
        self.shopify_label.setToolTip("Shopify bağlantısı ve son webhook olayları için tıklayın.")
        self.shopify_label.clicked.connect(self.show_shopify_status)
        self.statusBar().addPermanentWidget(self.shopify_label)
        self.alerts_label = QPushButton("Uyarılar: …")
        self.alerts_label.setObjectName("ghost")
        self.alerts_label.setFlat(True)
        self.alerts_label.setToolTip("Okunmamış uyarılar ve onay bekleyen otonom eylemler için tıklayın.")
        self.alerts_label.clicked.connect(self.show_alerts_summary)
        self.statusBar().addPermanentWidget(self.alerts_label)
        self.update_label = QPushButton("v2.1.7")
        self.update_label.setObjectName("ghost")
        self.update_label.setFlat(True)
        self.update_label.setToolTip("GitHub ve Yandex Disk üzerinden sürüm güncellemelerini denetleyin.")
        self.update_label.clicked.connect(self._open_update_center)
        self.statusBar().addPermanentWidget(self.update_label)
        self._startup_health_reported = False
        self._judge_report: dict[str, Any] = {}
        self._shopify_status: dict[str, Any] = {}
        self._alerts_summary: dict[str, Any] = {}
        ctx.notify = self.notify
        ctx.navigate = self.navigate
        ctx.insert_into_chat = self._insert_into_chat
        ctx.judge_updated = self.refresh_judge_report
        ctx.open_model_installer = self.open_model_installer  # type: ignore[attr-defined]

        self.health_timer = QTimer(self)
        self.health_timer.setInterval(30_000)
        self.health_timer.timeout.connect(self.check_health)
        self.health_timer.start()
        self.nav.setCurrentRow(0)
        first_page = self.pages[PAGES[0][0]]
        if hasattr(first_page, "activate"):
            first_page.activate()
        self.set_language(self.ctx.settings.ui_language, persist=False)
        self.set_compact_mode(bool(getattr(self.ctx.settings, "compact_ui", True)), persist=False)
        QTimer.singleShot(200, self.check_health)
        QTimer.singleShot(950, self._maybe_show_first_run_model_wizard)
        QTimer.singleShot(2500, self._check_updates_silently)
        self._restore_ui_state()
        self.set_language(self.ctx.settings.ui_language, persist=False)

    def _open_update_center(self) -> None:
        from desktop.wizard_onboarding import OnboardingAndUpdateDialog

        dlg = OnboardingAndUpdateDialog(self.ctx, self)
        dlg.exec()

    def _check_updates_silently(self) -> None:
        import os as _os

        if "pytest" in sys.modules or _os.getenv("PYTEST_CURRENT_TEST"):
            return
        if not getattr(self.ctx.settings, "auto_check_updates", True):
            return

        def work() -> dict[str, Any]:
            return self.ctx.api.action("updater", "check_public_release", {})

        def done(res: dict[str, Any]) -> None:
            if not isinstance(res, dict) or not res.get("checked", True):
                return
            latest = str(res.get("latest_version") or "2.1.9")
            settings_page = self.pages.get("settings")
            if hasattr(settings_page, "_apply_update_check_result"):
                settings_page._apply_update_check_result(res)
            if res.get("update_available"):
                self.update_label.setText(f"🆕 v{latest}")
                self.update_label.setStyleSheet("color: #fbbf24; font-weight: 700; padding-right: 8px;")
                self.update_label.setToolTip(f"Yeni DeepPanda AI v{latest} mevcut! İndirmek için tıklayın.")
                self.notify(f"Yeni DeepPanda AI sürümü mevcut: v{latest}", "warn")
            else:
                self.update_label.setText(f"v{res.get('current_version', '2.1.9')} ✓")
                self.update_label.setStyleSheet("color: #4ade80; padding-right: 8px;")

        run_background(work, done, lambda _err: None)

    def _on_models_installed(self) -> None:
        chat_page = self.pages.get("chat")
        if hasattr(chat_page, "refresh_models"):
            chat_page.refresh_models()
        self.check_health()

    def open_model_installer(self, *, is_first_run_auto: bool = False) -> None:
        dlg = ModelInstallerDialog(
            self.ctx,
            self,
            on_models_installed=self._on_models_installed,
            is_first_run_auto=is_first_run_auto,
        )
        dlg.exec()

    def _maybe_show_first_run_model_wizard(self) -> None:
        import os as _os

        if "pytest" in sys.modules or _os.getenv("PYTEST_CURRENT_TEST"):
            return
        auto_pref = str(self.ctx.ui_settings.value("models/auto_show_wizard", "true")).lower()
        if auto_pref in {"0", "false", "no"}:
            return
        if not has_any_ready_local_model():
            self.open_model_installer(is_first_run_auto=True)

    def set_compact_mode(self, compact: bool, *, persist: bool = True) -> None:
        self.ctx.settings.compact_ui = bool(compact)
        if persist:
            self.ctx.settings.save()
        for row, (page_key, _label) in enumerate(PAGES):
            self.nav.setRowHidden(row, bool(compact) and page_key not in CORE_COMPACT_PAGES)
        self.judge_label.setVisible(not compact)
        self.shopify_label.setVisible(not compact)
        label_key = "⊕  Tümü (9)" if compact else "⊟  Sade (4)"
        self.compact_btn.setProperty("_dp_tr_text", label_key)
        self.compact_btn.setText(label_key)
        apply_qt_language(self.compact_btn, normalize_lang(self.ctx.settings.ui_language))

    def toggle_compact_mode(self) -> None:
        self.set_compact_mode(not bool(getattr(self.ctx.settings, "compact_ui", True)), persist=True)

    def set_language(self, lang: str, *, persist: bool = True) -> None:
        clean = normalize_lang(lang)
        self.ctx.settings.ui_language = clean
        if persist:
            self.ctx.settings.save()
        badge_map = {"tr": "🌐 TR", "en": "🌐 EN", "ar": "🌐 AR"}
        tip_map = {
            "tr": "Dil değiştir (TR → EN → AR)",
            "en": "Switch language (EN → AR → TR)",
            "ar": "تبديل اللغة (AR → TR → EN)",
        }
        self.lang_btn.setText(badge_map.get(clean, "🌐 TR"))
        self.lang_btn.setToolTip(tip_map.get(clean, tip_map["tr"]))
        apply_qt_language(self, clean)

    def toggle_language(self) -> None:
        order = ("tr", "en", "ar")
        cur = normalize_lang(self.ctx.settings.ui_language)
        next_lang = order[(order.index(cur) + 1) % len(order)] if cur in order else "en"
        self.set_language(next_lang, persist=True)

    def closeEvent(self, event: QCloseEvent) -> None:
        retries = getattr(self, "_close_retries", 0)
        chat = self.pages["chat"]
        if retries < 20:
            if isinstance(chat, ChatPage) and chat.busy:
                self._close_retries = retries + 1
                self.health_timer.stop()
                chat.stop()
                event.ignore()
                QTimer.singleShot(200, self.close)
                return
            self.health_timer.stop()
            if isinstance(chat, ChatPage) and chat.mcp_runtime is not None:
                self._close_retries = retries + 1
                event.ignore()
                chat.release_mcp(self.close)
                return
        self.health_timer.stop()
        self._save_ui_state()
        super().closeEvent(event)

    def _restore_ui_state(self) -> None:
        state = self.ctx.ui_settings
        geometry = state.value("main/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.width() >= 800 and avail.height() >= 540:
                clamped_w = min(self.width(), avail.width())
                clamped_h = min(self.height(), avail.height())
                if clamped_w != self.width() or clamped_h != self.height():
                    self.resize(clamped_w, clamped_h)
                new_x = min(max(self.x(), avail.left()), max(avail.left(), avail.right() - self.width()))
                new_y = min(max(self.y(), avail.top()), max(avail.top(), avail.bottom() - self.height()))
                if new_x != self.x() or new_y != self.y():
                    self.move(new_x, new_y)
        sizes = state.value("main/root_splitter_sizes")
        if isinstance(sizes, (list, tuple)) and len(sizes) == 2:
            parsed = [int(value) for value in sizes]
            if all(value >= 0 for value in parsed):
                side_w = min(max(parsed[0], 168), 320) if parsed[0] > 0 else 210
                self.root_splitter.setSizes([side_w, max(600, self.width() - side_w)])

    def _save_ui_state(self) -> None:
        state = self.ctx.ui_settings
        state.setValue("main/geometry", self.saveGeometry())
        state.setValue("main/root_splitter_sizes", self.root_splitter.sizes())
        state.sync()

    def _page_changed(self, row: int) -> None:
        if row < 0:
            return
        page = self.pages[PAGES[row][0]]
        if self.stack.currentWidget() is page:
            return
        previous = self.stack.currentWidget()
        if hasattr(previous, "deactivate"):
            previous.deactivate()
        self.stack.setCurrentWidget(page)
        if hasattr(page, "activate"):
            page.activate()

    def navigate(self, key: str) -> None:
        for row, (page_key, _label) in enumerate(PAGES):
            if page_key == key:
                self.nav.setCurrentRow(row)
                return

    def _insert_into_chat(self, text: str) -> None:
        self.navigate("chat")
        self.pages["chat"].insert_text(text)

    def _open_plugin(self, plugin: str) -> None:
        self.navigate("tools")
        page = self.pages["tools"]
        if isinstance(page, ToolsPage) and not page.select_plugin(plugin):
            self.notify(f"{plugin} için hazır form yok; Gelişmiş bölümünden eylem seç.", "warn")

    def notify(self, text: str, kind: str = "info") -> None:
        colors = {"error": "#f87171", "warn": "#fbbf24", "ok": "#4ade80"}
        self.statusBar().setStyleSheet(f"QStatusBar {{ color: {colors.get(kind, '#e6e9ef')}; }}")
        self.statusBar().showMessage(text, 10_000)

    def check_health(self) -> None:
        def done(result: Any) -> None:
            checks = result.get("checks", {}) if isinstance(result, dict) else {}
            healthy = 0
            if isinstance(result, dict):
                healthy = int(
                    result.get(
                        "healthy",
                        sum(item.get("status") == "ok" for item in checks.values()),
                    )
                )
            total = int(result.get("total", len(checks))) if isinstance(result, dict) else 0
            ready = isinstance(result, dict) and result.get("status") == "ok"
            self.health_label.setText(f"Sağlık: {'●' if ready else '▲'} {healthy}/{total}")
            self.health_label.setToolTip("\n".join(
                f"{name}: {check.get('detail', '')}" for name, check in checks.items()
            ))
            self.health_label.setStyleSheet(
                f"color: {'#4ade80' if ready else '#fbbf24'}; padding-right: 8px;"
            )
            if not self._startup_health_reported:
                self._startup_health_reported = True
                self.notify(
                    "Başlangıç sağlığı tamamlandı." if ready else "Başlangıç sağlığında sorun var; duruma basılı açıklamayı okuyun.",
                    "ok" if ready else "warn",
                )

        def failed(error: Exception) -> None:
            detail = error.detail if isinstance(error, ApiError) else str(error)
            self.health_label.setText("Sağlık: ○ bağlı değil")
            self.health_label.setToolTip(detail)
            self.health_label.setStyleSheet("color: #f87171; padding-right: 8px;")
            if not self._startup_health_reported:
                self._startup_health_reported = True
                self.notify(f"Başlangıç sağlığı alınamadı: {detail}", "error")

        run_background(self.ctx.api.startup_health, done, failed)
        self.refresh_judge_report()
        self.refresh_shopify_status()
        self.refresh_alerts_status()

    def refresh_judge_report(self) -> None:
        def done(result: Any) -> None:
            self._judge_report = result if isinstance(result, dict) else {}
            self.judge_label.setText(judge_status_text(self._judge_report))
            self.judge_label.setToolTip(
                f"Onay {result.get('approved', 0)} · risk {result.get('rejected', 0)} · "
                f"tamir {result.get('repair_suggestions', 0)} · "
                f"denetlenemedi {result.get('unavailable', 0)}\nAyrıntılı rapor için tıklayın."
            )
            warning = int(result.get("unavailable", 0)) > 0 or int(result.get("rejected", 0)) > 0
            self.judge_label.setStyleSheet(
                f"color: {'#fbbf24' if warning else '#93c5fd'}; padding-right: 8px;"
            )

        def failed(error: Exception) -> None:
            self._judge_report = {}
            self.judge_label.setText("Judge: rapor yok")
            detail = error.detail if isinstance(error, ApiError) else str(error)
            self.judge_label.setToolTip(detail)
            self.judge_label.setStyleSheet("color: #fbbf24; padding-right: 8px;")

        run_background(self.ctx.api.judge_report, done, failed)

    def show_judge_report(self) -> None:
        report = self._judge_report
        if not report:
            self.refresh_judge_report()
            self.notify("Judge raporu yenileniyor.", "info")
            return
        filters = report.get("filters") if isinstance(report.get("filters"), dict) else {}
        details = [
            f"Örnek sayısı: {report.get('sample_size', 0)}",
            f"Tamamlanan denetim: {report.get('completed', 0)}",
            f"Onaylanan: {report.get('approved', 0)}",
            f"Risk bulunan: {report.get('rejected', 0)}",
            f"Tamir önerisi: {report.get('repair_suggestions', 0)}",
            f"Denetlenemedi: {report.get('unavailable', 0)}",
            f"Ortalama güven: {report.get('average_confidence') if report.get('average_confidence') is not None else '-'}",
            f"Onay oranı: {report.get('approval_rate') if report.get('approval_rate') is not None else '-'}",
            f"Sağlayıcı filtresi: {filters.get('provider') or 'tümü'}",
            (
                f"Zaman penceresi: {filters['since_hours']} saat"
                if filters.get("since_hours") is not None
                else "Zaman penceresi: sınırsız"
            ),
        ]
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Yapay Zekâ Judge raporu")
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText("Son Judge denetim özeti")
        dialog.setInformativeText("\n".join(details))
        dialog.exec()

    def refresh_shopify_status(self) -> None:
        def load() -> dict[str, Any]:
            status = self.ctx.api.action("shopify", "status", {})
            events = self.ctx.api.action("shopify", "events", {"limit": 10}) if status.get("configured") else {"events": []}
            return {"status": status, "events": events.get("events", [])}

        def done(result: Any) -> None:
            self._shopify_status = result if isinstance(result, dict) else {}
            status = self._shopify_status.get("status", {})
            events = self._shopify_status.get("events", [])
            if status.get("configured"):
                self.shopify_label.setText(f"Shopify: bağlı · {status.get('shop_domain')} · {len(events)} olay")
                self.shopify_label.setStyleSheet("color: #4ade80; padding-right: 8px;")
            else:
                self.shopify_label.setText("Shopify: kurulum bekliyor")
                self.shopify_label.setStyleSheet("color: #fbbf24; padding-right: 8px;")

        def failed(error: Exception) -> None:
            self._shopify_status = {}
            self.shopify_label.setText("Shopify: durum yok")
            detail = error.detail if isinstance(error, ApiError) else str(error)
            self.shopify_label.setToolTip(detail)
            self.shopify_label.setStyleSheet("color: #f87171; padding-right: 8px;")

        run_background(load, done, failed)

    def show_shopify_status(self) -> None:
        status = self._shopify_status.get("status")
        if not isinstance(status, dict):
            self.refresh_shopify_status()
            self.notify("Shopify durumu yenileniyor.", "info")
            return
        events = self._shopify_status.get("events", [])
        recent = "\n".join(
            f"- {item.get('topic')} · {item.get('received_at')}" for item in events[:5]
        ) or "Henüz webhook olayı yok."
        details = [
            f"Mağaza: {status.get('shop_domain') or 'bağlı değil'}",
            f"API sürümü: {status.get('api_version')}",
            f"Bağlantı: {'hazır' if status.get('configured') else 'eksik'}",
            f"Webhook: {'hazır' if status.get('webhooks_configured') else 'kurulum gerekli'}",
            f"Public callback: {status.get('public_webhook_url') or '-'}",
            "",
            "Son olaylar:",
            recent,
        ]
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Shopify canlı durumu")
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText("Dropshipping bağlantı özeti")
        dialog.setInformativeText("\n".join(details))
        dialog.exec()

    def refresh_alerts_status(self) -> None:
        def load() -> dict[str, Any]:
            notif = self.ctx.api.action("notifications", "status", {})
            alerts = (
                self.ctx.api.action("notifications", "list_alerts", {"unread_only": True, "limit": 5})
                if notif.get("unread_count", 0) > 0
                else {"alerts": []}
            )
            core = self.ctx.api.action("agentic_core", "status", {})
            triggers = (
                self.ctx.api.action("agentic_core", "list_triggers", {})
                if core.get("pending_approvals", 0) > 0
                else {"pending_approvals": []}
            )
            return {
                "notif": notif,
                "unread_alerts": alerts.get("alerts", []),
                "core": core,
                "pending_approvals": triggers.get("pending_approvals", []),
            }

        def done(result: Any) -> None:
            self._alerts_summary = result if isinstance(result, dict) else {}
            notif = self._alerts_summary.get("notif", {})
            core = self._alerts_summary.get("core", {})
            unread = int(notif.get("unread_count", 0))
            crit = int(notif.get("unread_critical", 0))
            pending = int(core.get("pending_approvals", 0))
            if unread == 0 and pending == 0:
                self.alerts_label.setText("Uyarılar: temiz")
                self.alerts_label.setStyleSheet("color: #4ade80; padding-right: 8px;")
            else:
                parts = []
                if unread:
                    parts.append(f"{unread} uyarı" + (f" ({crit} kritik)" if crit else ""))
                if pending:
                    parts.append(f"{pending} onay bekliyor")
                self.alerts_label.setText("Uyarılar: " + " · ".join(parts))
                color = "#f87171" if crit > 0 else "#fbbf24"
                self.alerts_label.setStyleSheet(f"color: {color}; font-weight: 600; padding-right: 8px;")

        def failed(_error: Exception) -> None:
            self._alerts_summary = {}
            self.alerts_label.setText("Uyarılar: -")
            self.alerts_label.setStyleSheet("color: #64748b; padding-right: 8px;")

        run_background(load, done, failed)

    def show_alerts_summary(self) -> None:
        if not self._alerts_summary:
            self.refresh_alerts_status()
            self.notify("Uyarı ve onay kuyruğu yenileniyor.", "info")
            return
        unread_list = self._alerts_summary.get("unread_alerts", [])
        pending_list = self._alerts_summary.get("pending_approvals", [])
        lines: list[str] = []
        if unread_list:
            lines.append("Okunmamış son uyarılar:")
            for item in unread_list[:5]:
                lines.append(f"• [{item.get('severity', '').upper()}] {item.get('title')} ({item.get('alert_id')})")
        else:
            lines.append("Okunmamış uyarı yok.")
        lines.append("")
        if pending_list:
            lines.append("Onay bekleyen yüksek riskli eylemler:")
            for q in pending_list[:5]:
                lines.append(f"• {q.get('target')} (Kuyruk ID: {q.get('queue_id')})")
        else:
            lines.append("Onay kuyruğunda bekleyen eylem yok.")

        dialog = QMessageBox(self)
        dialog.setWindowTitle("Canlı Uyarılar & Otonom Onay Kuyruğu")
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText("Bildirim Merkezi ve Agentic Politika Özeti")
        dialog.setInformativeText("\n".join(lines))
        open_cc = dialog.addButton("Otonom Merkezi Aç", QMessageBox.ButtonRole.AcceptRole)
        open_notif = dialog.addButton("Bildirimlere Git", QMessageBox.ButtonRole.ActionRole)
        open_core = dialog.addButton("Onay Kuyruğuna Git", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton("Kapat", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked == open_cc:
            self.navigate("command_center")
        elif clicked == open_notif:
            self._open_plugin("notifications")
        elif clicked == open_core:
            self._open_plugin("agentic_core")

    def _settings_saved(self) -> None:
        self.check_health()
        self.notify("Ayarlar kaydedildi.", "ok")


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("DeepPanda Kontrol Merkezi")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow(AppContext(Settings.load()))
    window.show()
    return app.exec()
