"""
Qt Widget for displaying and managing autonomous task runner progress.
"""

from typing import Any

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from desktop.api import ApiClient
from desktop.tasks import run_background


class AutonomousRunnerWidget(QWidget):
    """Real-time display of autonomous task runner status."""

    status_changed = Signal(str)  # Signal emitted when status changes

    def __init__(self, api_client: ApiClient, runner_id: str, parent=None):
        super().__init__(parent)
        self.api_client = api_client
        self.runner_id = runner_id
        self.is_polling = True
        self.request_inflight = False

        self.setup_ui()
        self.setup_polling()

    def setup_ui(self):
        """Initialize UI components."""
        layout = QVBoxLayout(self)

        # Header
        header = QLabel(f"Otonom Çalıştırma: {self.runner_id[:12]}...")
        header.setStyleSheet("font-weight: bold; font-size: 12pt;")
        layout.addWidget(header)

        # Progress bar
        progress_group = QGroupBox("İlerleme")
        progress_layout = QVBoxLayout()

        self.progress_bar = QProgressBar()
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)
        progress_layout.addWidget(self.progress_bar)

        # Status info
        status_layout = QHBoxLayout()
        self.status_label = QLabel("Durumu yükleniyor...")
        self.step_label = QLabel("Adım: -/-")
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()
        status_layout.addWidget(self.step_label)
        progress_layout.addLayout(status_layout)

        progress_group.setLayout(progress_layout)
        layout.addWidget(progress_group)

        # Results/Logs
        logs_group = QGroupBox("Adım Sonuçları")
        logs_layout = QVBoxLayout()

        self.results_text = QTextEdit()
        self.results_text.setReadOnly(True)
        self.results_text.setMinimumHeight(150)
        logs_layout.addWidget(self.results_text)

        logs_group.setLayout(logs_layout)
        layout.addWidget(logs_group)

        # Control buttons
        control_layout = QHBoxLayout()

        self.cancel_button = QPushButton("İptal Et")
        self.cancel_button.clicked.connect(self.cancel_runner)
        control_layout.addWidget(self.cancel_button)

        self.refresh_button = QPushButton("Yenile")
        self.refresh_button.clicked.connect(self.force_refresh)
        control_layout.addWidget(self.refresh_button)

        control_layout.addStretch()

        self.close_button = QPushButton("Kapat")
        self.close_button.clicked.connect(self.stop_polling)
        control_layout.addWidget(self.close_button)

        layout.addLayout(control_layout)
        layout.addStretch()

    def setup_polling(self):
        """Set up periodic status polling."""
        self.poll_timer = QTimer()
        self.poll_timer.timeout.connect(self.update_status)
        self.poll_timer.start(1000)  # Poll every 1 second

        # Initial update
        self.update_status()

    def update_status(self):
        """Poll the autonomous runner status from API."""
        if not self.is_polling or self.request_inflight:
            return

        self.request_inflight = True
        run_background(
            lambda: self.api_client.action(
                "autonomous_runner",
                "status",
                {"runner_id": self.runner_id}
            ),
            self._status_done,
            self._request_failed,
        )

    def _status_done(self, response: Any) -> None:
        self.request_inflight = False
        if not self.is_polling:
            return
        if not isinstance(response, dict) or "status" not in response:
            self.status_label.setText("Durum yanıtı geçersiz.")
            return

        status = response["status"]
        progress = response.get("progress", 0)
        current_step = response.get("current_step", 0)
        total_steps = response.get("total_steps", 0)
        error = response.get("error")

        self.progress_bar.setValue(progress)
        status_text = {
            "queued": "⏱️ Kuyruğa alındı",
            "running": "▶️ Çalışıyor",
            "completed": "✅ Tamamlandı",
            "cancelled": "⛔ İptal edildi",
            "failed": "❌ Başarısız",
        }.get(status, status)
        if error:
            status_text += f" - Hata: {error}"
        self.status_label.setText(status_text)
        self.step_label.setText(f"Adım: {current_step}/{total_steps}")

        results = response.get("results", [])
        if isinstance(results, list):
            self.update_results_display(results)

        if status in ("completed", "cancelled", "failed"):
            self.is_polling = False
            self.cancel_button.setEnabled(False)
            self.poll_timer.stop()
            self.status_changed.emit(status)

    def _request_failed(self, error: Exception) -> None:
        self.request_inflight = False
        if self.is_polling:
            self.status_label.setText(f"Hata: {error}")

    def update_results_display(self, results: list[dict[str, Any]]):
        """Update the results text display."""
        text_parts = []
        for i, result in enumerate(results, 1):
            title = result.get("title", f"Adım {i}")
            summary = result.get("summary", "Sonuç yok")
            model = result.get("model", "Bilinmiyor")

            text_parts.append(f"[Adım {i}] {title}")
            text_parts.append(f"  Model: {model}")
            text_parts.append(f"  Sonuç: {summary[:200]}...")
            text_parts.append("")

        self.results_text.setPlainText("\n".join(text_parts))

    def cancel_runner(self):
        """Cancel the running task."""
        self.cancel_button.setEnabled(False)
        run_background(
            lambda: self.api_client.action(
                "autonomous_runner",
                "cancel",
                {"runner_id": self.runner_id}
            ),
            self._cancel_done,
            self._cancel_failed,
        )

    def _cancel_done(self, response: Any) -> None:
        if not self.is_polling:
            return
        if isinstance(response, dict) and response.get("status") == "cancelled":
            self.status_label.setText("✓ İptal edildi")
            self.is_polling = False
            self.poll_timer.stop()
            self.status_changed.emit("cancelled")
            return
        self.cancel_button.setEnabled(True)
        self.status_label.setText("İptal yanıtı geçersiz.")

    def _cancel_failed(self, error: Exception) -> None:
        if not self.is_polling:
            return
        self.cancel_button.setEnabled(True)
        self.status_label.setText(f"İptal hatası: {error}")

    def force_refresh(self):
        """Force immediate status update."""
        self.update_status()

    def stop_polling(self):
        """Stop polling and close the widget."""
        self.is_polling = False
        self.poll_timer.stop()
        self.deleteLater()
