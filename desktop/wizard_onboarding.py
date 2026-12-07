from __future__ import annotations

import json
from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop.context import AppContext, confirm, error_text
from desktop.tasks import run_background
from desktop.widgets import StatusLabel


class OnboardingAndUpdateDialog(QDialog):
    """Qt First-Run Onboarding Checklist & Ed25519 Signed Update Checker/Stager (`v1.9.0`)."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("DeepPanda v1.9.0 — İlk Kurulum & İmzalı Güncelleme Sihirbazı")
        self.resize(740, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel("🐼 İlk Kurulum Hazırlığı & Ed25519 Güncelleme Merkezi")
        title.setObjectName("formTitle")
        title.setWordWrap(True)
        root.addWidget(title)

        sub = QLabel(
            "Sistem bileşenlerinizi, Sovereign 506M GPU beyni durumunu, 30 günlük çevrimdışı deneme / VANA1 "
            "lisansınızı ve Ed25519 imzalı yeni sürüm paketlerini tek ekrandan doğrulayın."
        )
        sub.setObjectName("hint")
        sub.setWordWrap(True)
        root.addWidget(sub)

        url_card = QFrame()
        url_card.setObjectName("card")
        url_lay = QHBoxLayout(url_card)
        url_lay.setContentsMargins(10, 8, 10, 8)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("HTTPS İmzalı Manifest URL (isteğe bağlı, ör. https://.../update-manifest.json)")
        self.check_btn = QPushButton("Hazırlığı Yenile")
        self.check_btn.clicked.connect(self.refresh_status)
        self.stage_btn = QPushButton("İmzalı Güncellemeyi İndir & Hazırla")
        self.stage_btn.setObjectName("primary")
        self.stage_btn.clicked.connect(self.download_signed_update)
        url_lay.addWidget(self.url_input, 1)
        url_lay.addWidget(self.check_btn)
        url_lay.addWidget(self.stage_btn)
        root.addWidget(url_card)

        self.status = StatusLabel()
        root.addWidget(self.status)

        self.report_box = QPlainTextEdit()
        self.report_box.setReadOnly(True)
        root.addWidget(self.report_box, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_btn = QPushButton("Kapat")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self.refresh_status()

    def refresh_status(self) -> None:
        self.status.set("Kurulum hazırlığı ve lisans durumu sorgulanıyor…", "busy")

        def work() -> dict[str, Any]:
            onboard = self.ctx.api.action("updater", "onboarding_status", {})
            lic = self.ctx.api.action("licensing", "status", {})
            return {"onboarding": onboard, "license": lic}

        def done(data: dict[str, Any]) -> None:
            onb = data.get("onboarding", {})
            lic = data.get("license", {})
            lines = [
                f"Sürüm: v{onb.get('current_version', '1.8.0')}  |  Önerilen Profil: {onb.get('recommended_profile', '-')}",
                f"Lisans / Deneme: {lic.get('status', '-')} (Aktif: {lic.get('active')}, Kalan Gün: {lic.get('remaining_days', '-')})",
                "",
                "=== BILEŞEN HAZIRLIK KONTROL LİSTESİ ===",
            ]
            for step in onb.get("steps", []):
                mark = "✓ HAZIR" if step.get("ready") else "○ İSTEĞE BAĞLI"
                lines.append(f"[{mark}] {step.get('title')}: {step.get('detail')}")
            staged = onb.get("staged_updates") or []
            if staged:
                lines.append(f"\nHazırlanmış İmzalı Kurucular: {', '.join(staged)}")
            self.report_box.setPlainText("\n".join(lines))
            self.status.set(
                f"Hazırlık tamamlandı ({onb.get('ready_count', 0)}/{onb.get('total_steps', 3)} bileşen hazır).",
                "ok",
            )

        run_background(work, done, lambda err: self.status.set(error_text(err), "error"))

    def download_signed_update(self) -> None:
        url = self.url_input.text().strip()
        if not confirm(
            self,
            "Ed25519 imzası ve SHA-256 özeti doğrulanarak yeni kurulum paketi güvenli hazırlık klasörüne indirilsin mi?",
        ):
            return
        self.status.set("Ed25519 manifesti doğrulanıyor ve kurucu indiriliyor…", "busy")
        payload: dict[str, Any] = {"approved": True}
        if url:
            payload["manifest_url"] = url

        def work() -> dict[str, Any]:
            return self.ctx.api.action("updater", "download_and_stage_update", payload)

        def done(res: dict[str, Any]) -> None:
            self.report_box.setPlainText(json.dumps(res, ensure_ascii=False, indent=2))
            self.status.set(f"v{res.get('version')} imzalı kurucu doğrulandı ve hazırlandı.", "ok")

        run_background(work, done, lambda err: self.status.set(error_text(err), "error"))
