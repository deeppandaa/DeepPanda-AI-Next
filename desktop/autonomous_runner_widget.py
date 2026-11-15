"""
Qt Widget for displaying and managing autonomous task runner progress.
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QGroupBox,
)
from typing import Any
from desktop.api import ApiClient


class AutonomousRunnerWidget(QWidget):
    """Real-time display of autonomous task runner status."""

    status_changed = Signal(str)  # Signal emitted when status changes
    
    def __init__(self, api_client: ApiClient, runner_id: str, parent=None):
        super().__init__(parent)
        self.api_client = api_client
        self.runner_id = runner_id
        self.is_polling = True
        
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
        if not self.is_polling:
            return
        
        try:
            response = self.api_client.action(
                "autonomous_runner",
                "status",
                {"runner_id": self.runner_id}
            )
            
            if response and "status" in response:
                status = response["status"]
                progress = response.get("progress", 0)
                current_step = response.get("current_step", 0)
                total_steps = response.get("total_steps", 0)
                error = response.get("error", None)
                
                # Update progress bar
                self.progress_bar.setValue(progress)
                
                # Update status label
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
                
                # If completed or failed, stop polling
                if status in ("completed", "cancelled", "failed"):
                    self.is_polling = False
                    self.cancel_button.setEnabled(False)
                    self.poll_timer.stop()
                    self.status_changed.emit(status)
                
                # Update results if available
                results = response.get("results", [])
                if results and len(results) > current_step:
                    self.update_results_display(results)
        
        except Exception as e:
            self.status_label.setText(f"Hata: {str(e)}")
    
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
        try:
            response = self.api_client.action(
                "autonomous_runner",
                "cancel",
                {"runner_id": self.runner_id}
            )
            
            if response and response.get("status") == "cancelled":
                self.status_label.setText("✓ İptal edildi")
                self.cancel_button.setEnabled(False)
                self.is_polling = False
                self.poll_timer.stop()
        
        except Exception as e:
            self.status_label.setText(f"İptal hatası: {str(e)}")
    
    def force_refresh(self):
        """Force immediate status update."""
        self.update_status()
    
    def stop_polling(self):
        """Stop polling and close the widget."""
        self.is_polling = False
        self.poll_timer.stop()
        self.deleteLater()
