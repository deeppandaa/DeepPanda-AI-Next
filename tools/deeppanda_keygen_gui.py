"""DeepPanda AI Next — VANA1 Ed25519 Admin Lisans Üreteci (Masaüstü Arayüzü + CLI)."""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import httpx
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop.app import STYLE
from tools.deeppanda_keygen import (
    DEFAULT_KEYS_DIR,
    PLAN_DURATIONS,
    generate_keypair,
    issue_license,
    verify_license_string,
)
from tools.deeppanda_keygen import (
    main as cli_main,
)


def _mono() -> QFont:
    f = QFont("Cascadia Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSize(9)
    return f


def _read_public_key_b64() -> str:
    b64_file = DEFAULT_KEYS_DIR / "license_public_key.b64"
    if b64_file.is_file():
        return b64_file.read_text(encoding="utf-8").strip()
    pem_file = DEFAULT_KEYS_DIR / "license_public_key.pem"
    if pem_file.is_file():
        from cryptography.hazmat.primitives import serialization

        pub = serialization.load_pem_public_key(pem_file.read_bytes())
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)  # type: ignore[attr-defined]
        return base64.b64encode(raw).decode("utf-8")
    from app.plugins.licensing import LicensingPlugin

    return LicensingPlugin.PUBLIC_KEY_B64


class KeygenWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DeepPanda · VANA1 Lisans Üreteci (Admin Keygen)")
        self.resize(760, 560)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("DeepPanda VANA1 Lisans Üreteci (Admin)")
        title.setObjectName("formTitle")
        root.addWidget(title)

        hint = QLabel(
            "Bu yönetici aracı Ed25519 özel anahtarıyla (tools/license_admin) çevrimdışı VANA1 lisans üretir. "
            "Yalnızca yönetici kullanımına özeldir; müşteri kurulum paketine (DeepPanda-Setup.exe) dahil edilmez."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setHorizontalSpacing(14)

        mid_wrap = QWidget()
        mid_row = QHBoxLayout(mid_wrap)
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(6)
        self.machine_id_edit = QLineEdit()
        self.machine_id_edit.setFont(_mono())
        self.machine_id_edit.setPlaceholderText("Müşterinin 64 haneli Kurulum Kimliği (örn: ABCD-1234-...)")
        fetch_btn = QPushButton("Bu PC Kimliğini Al")
        fetch_btn.clicked.connect(self.fetch_local_installation_id)
        mid_row.addWidget(self.machine_id_edit, 1)
        mid_row.addWidget(fetch_btn)

        self.customer_edit = QLineEdit()
        self.customer_edit.setPlaceholderText("musteri@firma.com veya Müşteri Adı")

        self.plan_box = QComboBox()
        plan_labels = {
            "monthly": "Aylık (30 gün · 5.000 istek/ay · 2 cihaz)",
            "quarterly": "3 Aylık (90 gün · 20.000 istek/ay · 3 cihaz)",
            "annual": "Yıllık (365 gün · 100.000 istek/ay · 5 cihaz)",
            "lifetime": "Ömür Boyu (100 yıl · 1.000.000 istek/ay · 10 cihaz)",
        }
        for key in PLAN_DURATIONS:
            self.plan_box.addItem(plan_labels.get(key, key), key)
        self.plan_box.setCurrentIndex(2)  # annual default

        form.addRow("Kurulum kimliği *", mid_wrap)
        form.addRow("Müşteri / E-posta *", self.customer_edit)
        form.addRow("Lisans planı", self.plan_box)
        card_layout.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        gen_btn = QPushButton("VANA1 Lisans Anahtarı Üret")
        gen_btn.setObjectName("primary")
        gen_btn.clicked.connect(self.generate_license)
        verify_btn = QPushButton("İmzayı Doğrula")
        verify_btn.clicked.connect(self.verify_current_key)
        copy_btn = QPushButton("Anahtarı Kopyala")
        copy_btn.clicked.connect(self.copy_key)
        activate_btn = QPushButton("Bu PC'de Etkinleştir")
        activate_btn.clicked.connect(self.activate_on_local_api)
        actions.addWidget(gen_btn)
        actions.addWidget(verify_btn)
        actions.addWidget(copy_btn)
        actions.addWidget(activate_btn)
        card_layout.addLayout(actions)

        self.output_box = QPlainTextEdit()
        self.output_box.setFont(_mono())
        self.output_box.setPlaceholderText("Üretilen VANA1.<payload>.<imza> lisans anahtarı burada görünür…")
        card_layout.addWidget(self.output_box, 1)

        footer = QHBoxLayout()
        self.key_info = QLabel()
        self.key_info.setObjectName("hint")
        self.key_info.setWordWrap(True)
        init_btn = QPushButton("Anahtar Çifti Kontrol / Üret")
        init_btn.setObjectName("ghost")
        init_btn.clicked.connect(self.ensure_keys_dialog)
        footer.addWidget(self.key_info, 1)
        footer.addWidget(init_btn)
        card_layout.addLayout(footer)

        root.addWidget(card, 1)
        self._refresh_key_state()
        self.fetch_local_installation_id(silent=True)

    def _has_private_key(self) -> bool:
        return (DEFAULT_KEYS_DIR / "license_private_key.pem").is_file() or (
            DEFAULT_KEYS_DIR / "license_private_key.b64"
        ).is_file()

    def _refresh_key_state(self) -> None:
        if self._has_private_key():
            self.key_info.setText(f"Özel anahtar hazır: {DEFAULT_KEYS_DIR.name}/")
        else:
            self.key_info.setText("Özel anahtar bulunamadı — 'Anahtar Çifti Kontrol / Üret' düğmesini kullanın.")

    def fetch_local_installation_id(self, silent: bool = False) -> None:
        try:
            resp = httpx.post(
                "http://127.0.0.1:8787/api/plugins/licensing/actions/status",
                json={"payload": {}},
                timeout=3.0,
            )
            if resp.status_code == 200:
                inst = str(resp.json().get("result", {}).get("installation_id") or "").strip()
                if inst:
                    self.machine_id_edit.setText(inst)
                    return
        except httpx.HTTPError:
            pass
        try:
            from app.plugins.licensing import LicensingPlugin

            lp = LicensingPlugin(state_dir=Path(__file__).resolve().parent.parent / "data" / "license")
            self.machine_id_edit.setText(lp.installation_id())
        except Exception as exc:  # noqa: BLE001
            if not silent:
                QMessageBox.warning(self, "Kurulum Kimliği", f"Yerel kurulum kimliği alınamadı: {exc}")

    def generate_license(self) -> None:
        mid = self.machine_id_edit.text().strip()
        cust = self.customer_edit.text().strip() or "DeepPanda Müşteri"
        plan = str(self.plan_box.currentData() or "annual")
        if not mid:
            QMessageBox.warning(self, "Eksik Bilgi", "Lütfen 64 haneli Kurulum Kimliğini girin.")
            return
        try:
            token = issue_license(machine_id=mid, customer=cust, plan=plan)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Üretim Hatası", str(exc))
            return
        self.output_box.setPlainText(token)
        QApplication.clipboard().setText(token)
        self.key_info.setText(f"Üretildi ve panoya kopyalandı · Plan: {plan} · Müşteri: {cust}")

    def copy_key(self) -> None:
        token = self.output_box.toPlainText().strip()
        if not token:
            QMessageBox.information(self, "Kopyala", "Kopyalanacak lisans anahtarı yok.")
            return
        QApplication.clipboard().setText(token)
        self.key_info.setText("Lisans anahtarı panoya kopyalandı.")

    def verify_current_key(self) -> None:
        token = self.output_box.toPlainText().strip()
        if not token:
            QMessageBox.warning(self, "Doğrulama", "Doğrulamak için VANA1 anahtarı üretin veya yapıştırın.")
            return
        try:
            res = verify_license_string(token, _read_public_key_b64())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Doğrulama Hatası", str(exc))
            return
        if res.get("valid"):
            pl = res.get("payload", {})
            QMessageBox.information(
                self,
                "İmza Geçerli",
                f"VANA1 Ed25519 imzası DOĞRULANDI.\n\n"
                f"Müşteri: {pl.get('customer')}\n"
                f"Plan: {pl.get('plan')}\n"
                f"Lisans ID: {pl.get('license_id')}\n"
                f"Makine: {pl.get('machine_id', '')[:16]}…",
            )
        else:
            QMessageBox.warning(self, "İmza Geçersiz", str(res.get("message") or "Geçersiz lisans."))

    def activate_on_local_api(self) -> None:
        token = self.output_box.toPlainText().strip()
        if not token:
            QMessageBox.warning(self, "Etkinleştir", "Önce bir VANA1 lisans anahtarı üretin.")
            return
        try:
            resp = httpx.post(
                "http://127.0.0.1:8787/api/plugins/licensing/actions/activate",
                json={"payload": {"license_key": token, "approved": True}},
                timeout=5.0,
            )
            data = resp.json().get("result", resp.json())
            if resp.status_code == 200 and data.get("active"):
                QMessageBox.information(
                    self,
                    "Etkinleştirildi",
                    f"Lisans yerel DeepPanda API üzerinde etkinleştirildi!\nPlan: {data.get('plan')} · Kalan gün: {data.get('remaining_days')}",
                )
            else:
                QMessageBox.warning(self, "Etkinleştirilemedi", str(data.get("message") or data))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "API Bağlantı Hatası", f"Yerel API (127.0.0.1:8787) yanıt vermedi: {exc}")

    def ensure_keys_dialog(self) -> None:
        if self._has_private_key():
            ans = QMessageBox.question(
                self,
                "Mevcut Anahtar Çifti Var",
                "tools/license_admin altında zaten bir Ed25519 anahtar çifti bulunuyor.\n"
                "Üzerine yeni anahtar üretmek eski anahtarla imzalanan lisansları geçersiz kılar.\n\n"
                "Yine de yeni anahtar çifti üretilsin mi?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        _priv_b64, pub_b64, _priv_p, pub_p = generate_keypair(DEFAULT_KEYS_DIR)
        self._refresh_key_state()
        QMessageBox.information(
            self,
            "Anahtar Çifti Hazır",
            f"Ed25519 anahtar çifti kaydedildi:\n{pub_p}\n\nGenel Anahtar (PUBLIC_KEY_B64):\n{pub_b64}",
        )


def main() -> int:
    if len(sys.argv) > 1:
        cli_main()
        return 0
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    win = KeygenWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
