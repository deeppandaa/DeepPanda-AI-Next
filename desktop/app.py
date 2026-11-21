from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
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
from desktop.page_catalog import CatalogPage
from desktop.page_chat import ChatPage
from desktop.page_database import DatabasePage
from desktop.page_jobs import JobsPage
from desktop.page_mcp import McpPage
from desktop.page_settings import SettingsPage
from desktop.page_system import SystemPage
from desktop.page_tools import ToolsPage
from desktop.tasks import run_background

STYLE = """
* { font-family: 'Segoe UI'; font-size: 10pt; color: #e6e9ef; }
QMainWindow, QWidget { background: #16181d; }
QLabel, QCheckBox { background: transparent; }
QListWidget#nav { background: #101216; border: none; padding: 8px 4px; outline: 0; show-decoration-selected: 1;
  selection-background-color: #2b5ce6; }
QListWidget#nav::item { padding: 10px 12px; border-radius: 6px; margin: 2px 4px; }
QListWidget#nav::item:selected { background: #2b5ce6; color: white; }
QListWidget#nav::item:hover:!selected { background: #1f232b; }
QLabel#brand { font-size: 13pt; font-weight: 600; padding: 14px 12px 6px 12px; background: #101216; }
QLabel#formTitle, QLabel#sectionTitle { font-size: 12pt; font-weight: 600; }
QLabel#hint { color: #8b93a4; }
QLabel#status[kind="ok"], QLabel#cardState[kind="ok"] { color: #4ade80; }
QLabel#status[kind="error"], QLabel#cardState[kind="error"] { color: #f87171; }
QLabel#status[kind="warn"], QLabel#cardState[kind="warn"] { color: #fbbf24; }
QLabel#status[kind="busy"] { color: #93c5fd; }
QLabel#cardTitle { color: #8b93a4; font-size: 9pt; }
QLabel#cardState { font-size: 12pt; font-weight: 600; }
QFrame#card { background: #1d2027; border: 1px solid #2a2f3a; border-radius: 8px; }
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QTreeWidget, QTableWidget {
  background: #1d2027; border: 1px solid #2a2f3a; border-radius: 6px; padding: 4px; selection-background-color: #2b5ce6; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #2b5ce6; }
QTextBrowser#transcript { padding: 10px 14px; font-size: 10.5pt; }
QListWidget { outline: 0; }
QListWidget::item { padding: 5px 4px; border-radius: 4px; }
QListWidget::item:selected { background: #2b5ce6; color: white; }
QPushButton { background: #262b35; border: 1px solid #323846; border-radius: 6px; padding: 6px 12px; }
QPushButton:hover { background: #2f3542; }
QPushButton:disabled { color: #6b7280; }
QPushButton#primary { background: #2b5ce6; border-color: #2b5ce6; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #3a6bf0; }
QPushButton#link { background: transparent; border: 1px solid #2b5ce6; color: #93c5fd; padding: 3px 8px; }
QHeaderView::section { background: #1d2027; border: none; border-bottom: 1px solid #2a2f3a; padding: 4px; }
QTableWidget { alternate-background-color: #1a1d23; gridline-color: #2a2f3a; }
QStatusBar { background: #101216; }
QSplitter::handle { background: #16181d; width: 4px; }
QScrollArea { border: none; }
QToolTip { background: #262b35; color: #e6e9ef; border: 1px solid #323846; }
"""

PAGES = [
    ("chat", "💬  Sohbet"),
    ("tools", "🧰  Araçlar"),
    ("catalog", "📚  Gelişmiş araçlar"),
    ("jobs", "⏱  İşler"),
    ("database", "🗄  Veritabanı"),
    ("mcp", "🔌  MCP / Copilot"),
    ("system", "🖥  Sistem"),
    ("settings", "⚙  Ayarlar"),
]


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
        side.setMinimumWidth(150)
        side.setMaximumWidth(360)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        brand = QLabel("🐼 DeepPanda")
        brand.setObjectName("brand")
        column.addWidget(brand)
        column.addWidget(self.nav, 1)

        root = QSplitter(Qt.Orientation.Horizontal)
        root.setChildrenCollapsible(True)
        root.addWidget(side)
        root.addWidget(self.stack)
        root.setSizes([200, 1160])
        root.setStretchFactor(1, 1)
        self.root_splitter = root
        self.setCentralWidget(root)

        self.health_label = QLabel("API: …")
        self.statusBar().addPermanentWidget(self.health_label)
        self.judge_label = QPushButton("Judge: …")
        self.judge_label.setFlat(True)
        self.judge_label.setToolTip("Judge rapor ayrıntıları için tıklayın.")
        self.judge_label.clicked.connect(self.show_judge_report)
        self.statusBar().addPermanentWidget(self.judge_label)
        self.shopify_label = QPushButton("Shopify: …")
        self.shopify_label.setFlat(True)
        self.shopify_label.setToolTip("Shopify bağlantısı ve son webhook olayları için tıklayın.")
        self.shopify_label.clicked.connect(self.show_shopify_status)
        self.statusBar().addPermanentWidget(self.shopify_label)
        self._startup_health_reported = False
        self._judge_report: dict[str, Any] = {}
        self._shopify_status: dict[str, Any] = {}
        ctx.notify = self.notify
        ctx.navigate = self.navigate
        ctx.insert_into_chat = self._insert_into_chat
        ctx.judge_updated = self.refresh_judge_report

        self.health_timer = QTimer(self)
        self.health_timer.setInterval(30_000)
        self.health_timer.timeout.connect(self.check_health)
        self.health_timer.start()
        self.nav.setCurrentRow(0)
        QTimer.singleShot(200, self.check_health)
        self._restore_ui_state()

    def closeEvent(self, event: QCloseEvent) -> None:
        chat = self.pages["chat"]
        if isinstance(chat, ChatPage) and chat.busy:
            self.health_timer.stop()
            chat.stop()
            event.ignore()
            QTimer.singleShot(200, self.close)
            return
        self.health_timer.stop()
        if isinstance(chat, ChatPage) and chat.mcp_runtime is not None:
            event.ignore()
            chat.release_mcp(self.close)
            return
        self._save_ui_state()
        super().closeEvent(event)

    def _restore_ui_state(self) -> None:
        state = self.ctx.ui_settings
        geometry = state.value("main/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        sizes = state.value("main/root_splitter_sizes")
        if isinstance(sizes, (list, tuple)) and len(sizes) == 2:
            parsed = [int(value) for value in sizes]
            if all(value >= 0 for value in parsed):
                self.root_splitter.setSizes(parsed)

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
        dialog.setWindowTitle("Gemini Judge raporu")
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
