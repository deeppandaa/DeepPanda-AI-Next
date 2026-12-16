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
from desktop.i18n import apply_qt_language, normalize_lang
from desktop.tasks import run_background
from desktop.widgets import StatusLabel


class OnboardingAndUpdateDialog(QDialog):
    """Qt First-Run Onboarding Checklist, Public Release & Ed25519 Signed Update Checker (`v2.1.9`)."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._latest_release_url = "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/latest"
        self._staged_installer_path = ""
        self._staged_installer_sha = ""
        self.setWindowTitle("DeepPanda v2.1.9 — İlk Kurulum & İmzalı Güncelleme Sihirbazı")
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
        self.pub_check_btn = QPushButton("Güncellemeleri Denetle")
        self.pub_check_btn.clicked.connect(self.check_public_updates)
        self.open_rel_btn = QPushButton("İndirme Sayfasını Aç")
        self.open_rel_btn.clicked.connect(lambda: self.ctx.open_url(self._latest_release_url))
        self.stage_btn = QPushButton("İmzalı Güncellemeyi İndir & Hazırla")
        self.stage_btn.setObjectName("primary")
        self.stage_btn.clicked.connect(self.download_signed_update)
        self.pub_dl_btn = QPushButton("⬇️ Son Sürümü İndir & Doğrula")
        self.pub_dl_btn.clicked.connect(self.download_public_release_update)
        self.pub_install_btn = QPushButton("🚀 Kurulumu Başlat")
        self.pub_install_btn.setEnabled(False)
        self.pub_install_btn.clicked.connect(self.launch_staged_update)
        url_lay.addWidget(self.url_input, 1)
        url_lay.addWidget(self.check_btn)
        url_lay.addWidget(self.pub_check_btn)
        url_lay.addWidget(self.open_rel_btn)
        url_lay.addWidget(self.stage_btn)
        url_lay.addWidget(self.pub_dl_btn)
        url_lay.addWidget(self.pub_install_btn)
        root.addWidget(url_card)

        self.status = StatusLabel()
        root.addWidget(self.status)

        self.report_box = QPlainTextEdit()
        self.report_box.setReadOnly(True)
        root.addWidget(self.report_box, 1)

        footer = QHBoxLayout()
        self.lang_btn = QPushButton("🌐 TR | EN")
        self.lang_btn.setObjectName("langToggleBtn")
        self.lang_btn.clicked.connect(self._toggle_lang)
        footer.addWidget(self.lang_btn)
        footer.addStretch(1)
        close_btn = QPushButton("Kapat")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self._apply_lang(normalize_lang(self.ctx.settings.ui_language))
        self.refresh_status()

    def _apply_lang(self, lang: str) -> None:
        badge_map = {"tr": "🌐 TR", "en": "🌐 EN", "ar": "🌐 AR"}
        self.lang_btn.setText(badge_map.get(lang, "🌐 TR"))
        apply_qt_language(self, lang)

    def _toggle_lang(self) -> None:
        order = ("tr", "en", "ar")
        cur = normalize_lang(self.ctx.settings.ui_language)
        next_lang = order[(order.index(cur) + 1) % len(order)] if cur in order else "en"
        self.ctx.settings.ui_language = next_lang
        self.ctx.settings.save()
        self._apply_lang(next_lang)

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
                f"Sürüm: v{onb.get('current_version', '2.1.9')}  |  Önerilen Profil: {onb.get('recommended_profile', '-')}",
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

    def check_public_updates(self) -> None:
        self.status.set("GitHub ve Yandex Disk üzerinden son sürüm denetleniyor…", "busy")

        def work() -> dict[str, Any]:
            return self.ctx.api.action("updater", "check_public_release", {})

        def done(res: dict[str, Any]) -> None:
            if not res.get("checked", True):
                self.status.set(f"Güncelleme denetlenemedi: {res.get('error', 'çevrimdışı')}", "warn")
                self.report_box.setPlainText(json.dumps(res, ensure_ascii=False, indent=2))
                return
            latest = str(res.get("latest_version") or "-")
            current = str(res.get("current_version") or "-")
            avail = bool(res.get("update_available"))
            rel_url = str(res.get("download_url") or res.get("release_url") or "").strip()
            if rel_url.startswith("https://"):
                self._latest_release_url = rel_url
            lines = [
                f"Mevcut Sürüm: v{current}",
                f"Son Yayınlanan Sürüm: v{latest} (Kaynak: {res.get('source', '-')})",
                f"Durum: {'YENİ SÜRÜM MEVCUT!' if avail else 'Güncel ✓'}",
                f"Yayın Sayfası: {res.get('release_url', '-')}",
                f"Doğrudan Kurucu: {res.get('download_url', '-')}",
                f"Benchmark Portalı: {res.get('portal_url', '-')}",
            ]
            notes = str(res.get("release_notes") or "").strip()
            if notes:
                lines.extend(["", "=== SÜRÜM NOTLARI ===", notes[:2000]])
            self.report_box.setPlainText("\n".join(lines))
            self.status.set(
                f"Yeni sürüm bulundu: v{latest}! 'İndirme Sayfasını Aç' ile alabilirsiniz."
                if avail
                else f"Sürümünüz güncel (v{current}).",
                "warn" if avail else "ok",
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
            self._staged_installer_path = str(res.get("staged_installer_path") or "")
            self._staged_installer_sha = str(res.get("sha256") or "")
            if self._staged_installer_path:
                self.pub_install_btn.setEnabled(True)
            self.report_box.setPlainText(json.dumps(res, ensure_ascii=False, indent=2))
            self.status.set(f"v{res.get('version')} imzalı kurucu doğrulandı ve hazırlandı.", "ok")

        run_background(work, done, lambda err: self.status.set(error_text(err), "error"))

    def download_public_release_update(self) -> None:
        if not confirm(
            self,
            "GitHub Releases üzerinden en son kurulum paketi indirilip SHA-256 ile doğrulansın mı?",
        ):
            return
        self.status.set("Genel sürüm kurucusu indiriliyor ve SHA-256 doğrulanıyor…", "busy")

        def work() -> dict[str, Any]:
            return self.ctx.api.action("updater", "download_public_update", {"approved": True})

        def done(res: dict[str, Any]) -> None:
            self._staged_installer_path = str(res.get("staged_installer_path") or "")
            self._staged_installer_sha = str(res.get("sha256") or "")
            self.pub_install_btn.setEnabled(bool(self._staged_installer_path))
            self.report_box.setPlainText(json.dumps(res, ensure_ascii=False, indent=2))
            self.status.set(
                f"v{res.get('version')} SHA-256 doğrulandı! '🚀 Kurulumu Başlat' ile yükseltebilirsiniz.",
                "ok",
            )

        run_background(work, done, lambda err: self.status.set(error_text(err), "error"))

    def launch_staged_update(self) -> None:
        if not self._staged_installer_path:
            return
        if not confirm(
            self,
            "Doğrulanmış kurulum paketi (/quiet) başlatılsın mı?",
            details=f"Yol: {self._staged_installer_path}",
        ):
            return
        self.status.set("Güncelleme kurulumu başlatılıyor…", "busy")

        def work() -> dict[str, Any]:
            return self.ctx.api.action(
                "updater",
                "apply_staged_update",
                {
                    "approved": True,
                    "staged_installer_path": self._staged_installer_path,
                    "expected_sha256": self._staged_installer_sha,
                    "quiet": True,
                },
            )

        def done(res: dict[str, Any]) -> None:
            self.report_box.setPlainText(json.dumps(res, ensure_ascii=False, indent=2))
            self.status.set(f"Güncelleme kurulumu başlatıldı (PID: {res.get('pid', 0)}).", "ok")

        run_background(work, done, lambda err: self.status.set(error_text(err), "error"))
