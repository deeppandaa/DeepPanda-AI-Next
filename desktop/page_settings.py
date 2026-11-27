from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from desktop.api import ApiClient
from desktop.config import SETTINGS_FILE, Settings
from desktop.context import AppContext, confirm, error_text
from desktop.tasks import run_background
from desktop.widgets import StatusLabel, mono_font

HYBRID_PROVIDER_PRESETS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "anthropic",
        "Anthropic Claude",
        "https://console.anthropic.com/settings/keys",
        ("claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5"),
    ),
    (
        "openai",
        "OpenAI GPT",
        "https://platform.openai.com/api-keys",
        ("gpt-4.1", "gpt-4.1-mini", "o4-mini", "gpt-4o"),
    ),
    (
        "gemini",
        "Google Gemini",
        "https://aistudio.google.com/apikey",
        ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite"),
    ),
    (
        "deepseek",
        "DeepSeek",
        "https://platform.deepseek.com/api_keys",
        ("deepseek-chat", "deepseek-reasoner"),
    ),
    (
        "groq",
        "Groq",
        "https://console.groq.com/keys",
        ("llama-3.3-70b-versatile", "qwen-qwq-32b"),
    ),
    (
        "openrouter",
        "OpenRouter",
        "https://openrouter.ai/settings/keys",
        ("openrouter/auto", "anthropic/claude-sonnet-4", "openai/gpt-4.1"),
    ),
    (
        "xai",
        "xAI Grok",
        "https://console.x.ai/",
        ("grok-3", "grok-3-mini"),
    ),
    (
        "mistral",
        "Mistral",
        "https://console.mistral.ai/api-keys",
        ("mistral-small-latest", "codestral-latest"),
    ),
    (
        "kimi",
        "Moonshot Kimi",
        "https://platform.moonshot.ai/console/api-keys",
        ("kimi-k2-turbo-preview",),
    ),
)


class SettingsPage(QWidget):
    def __init__(self, ctx: AppContext, on_saved: Callable[[], None]) -> None:
        super().__init__()
        self.ctx = ctx
        self.on_saved = on_saved

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        title = QLabel("Platform Ayarları")
        title.setObjectName("formTitle")
        layout.addWidget(title)

        # VANA1 Offline License, Installation ID & Monthly Quota Card
        license_card = QFrame()
        license_card.setObjectName("card")
        license_layout = QVBoxLayout(license_card)
        license_layout.setContentsMargins(16, 14, 16, 14)
        license_layout.setSpacing(10)
        license_heading = QLabel("LİSANS, KOTA VE KURULUM KİMLİĞİ (VANA1)")
        license_heading.setObjectName("groupLabel")
        license_layout.addWidget(license_heading)
        license_hint = QLabel(
            "Ed25519 (VANA1) çevrimdışı lisans anahtarınızı buradan doğrulayıp etkinleştirebilirsiniz. "
            "Lisans üretimi için aşağıdaki Kurulum Kimliğini (Installation ID) kopyalayın."
        )
        license_hint.setObjectName("hint")
        license_hint.setWordWrap(True)
        license_layout.addWidget(license_hint)

        license_form = QFormLayout()
        license_form.setVerticalSpacing(9)
        license_form.setHorizontalSpacing(16)

        install_id_wrap = QWidget()
        install_id_row = QHBoxLayout(install_id_wrap)
        install_id_row.setContentsMargins(0, 0, 0, 0)
        install_id_row.setSpacing(6)
        self.installation_id_edit = QLineEdit()
        self.installation_id_edit.setReadOnly(True)
        self.installation_id_edit.setFont(mono_font())
        self.installation_id_edit.setPlaceholderText("Kurulum kimliği yükleniyor veya 'Durumu sorgula' ile alınır…")
        self.copy_install_id_btn = QPushButton("Kimliği kopyala")
        self.copy_install_id_btn.clicked.connect(self.copy_installation_id)
        install_id_row.addWidget(self.installation_id_edit, 1)
        install_id_row.addWidget(self.copy_install_id_btn)

        self.license_plan_summary = QLabel("Henüz sorgulanmadı — sekme açılışında veya 'Durumu sorgula' ile güncellenir.")
        self.license_plan_summary.setWordWrap(True)
        self.license_plan_summary.setObjectName("hint")

        self.license_key_input = QPlainTextEdit()
        self.license_key_input.setFont(mono_font())
        self.license_key_input.setFixedHeight(68)
        self.license_key_input.setPlaceholderText("VANA1.<payload>.<imza> biçimindeki lisans anahtarınızı buraya yapıştırın…")

        license_form.addRow("Kurulum kimliği", install_id_wrap)
        license_form.addRow("Plan ve kota", self.license_plan_summary)
        license_form.addRow("Lisans anahtarı", self.license_key_input)
        license_layout.addLayout(license_form)

        self._license_busy = False
        self._license_buttons: list[QPushButton] = []
        license_grid = QGridLayout()
        license_grid.setSpacing(8)
        for idx, (label, callback) in enumerate((
            ("Lisansı etkinleştir", self.activate_license_key),
            ("Salt okunur doğrula", self.verify_license_key),
            ("Durumu sorgula", lambda: self.refresh_license_status(quiet=False)),
            ("Lisansı kaldır", self.deactivate_license_key),
            ("Web Lisans Portalı", self.open_license_portal),
        )):
            lbtn = QPushButton(label)
            if label == "Lisansı etkinleştir":
                lbtn.setObjectName("primary")
            lbtn.clicked.connect(callback)
            self._license_buttons.append(lbtn)
            license_grid.addWidget(lbtn, idx // 2, idx % 2)
        license_layout.addLayout(license_grid)
        self.license_status = StatusLabel("Çevrimdışı VANA1 doğrulayıcı hazır.")
        license_layout.addWidget(self.license_status)
        layout.addWidget(license_card)

        general_card = QFrame()
        general_card.setObjectName("card")
        general_layout = QVBoxLayout(general_card)
        general_layout.setContentsMargins(16, 14, 16, 14)
        general_layout.setSpacing(10)
        general_heading = QLabel("BAĞLANTI VE ÇALIŞMA ORTAMI")
        general_heading.setObjectName("groupLabel")
        general_layout.addWidget(general_heading)

        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setHorizontalSpacing(16)
        self.api_url = QLineEdit()
        self.web_url = QLineEdit()
        self.db_manager_url = QLineEdit()
        self.project_dir = QLineEdit()
        self.extra_mcp = QLineEdit()
        self.extra_mcp.setPlaceholderText("Ek mcp.json yolları (; ile ayır)")
        self.include_vscode = QCheckBox("VS Code / Copilot mcp.json sunucularını da kullan")
        self.timeout = QSpinBox()
        self.timeout.setRange(30, 7200)
        self.timeout.setSuffix(" sn")
        self.program_review_model = QLineEdit()
        self.program_review_model.setPlaceholderText("Kapalı; örnek: qwen2.5-coder:7b")
        self.program_review_model.setToolTip(
            "Kurulu farklı yerel model başarısız testi bağımsız inceler. "
            "İlk başarılı testten sonra ayrı onaylı ikinci test yapılır. "
            "Kaynaklar yerel API'ye gönderilir; görüşler kanıt veya yürütme izni değildir."
        )
        self.max_repair_attempts = QSpinBox()
        self.max_repair_attempts.setRange(1, 10)
        self.max_repair_attempts.setSuffix(" tur")
        self.max_repair_attempts.setToolTip("Başarısız proje testlerinde otonom kod onarımı için izin verilen maksimum deneme sayısı.")
        form.addRow("API adresi", self.api_url)
        form.addRow("Web arayüzü adresi", self.web_url)
        form.addRow("DB yöneticisi adresi", self.db_manager_url)
        form.addRow("Proje klasörü", self.project_dir)
        form.addRow("Ek MCP yapılandırmaları", self.extra_mcp)
        form.addRow("İstek zaman aşımı", self.timeout)
        form.addRow("İkinci denetçi model", self.program_review_model)
        form.addRow("Otonom onarım sınırı", self.max_repair_attempts)
        general_layout.addLayout(form)
        general_layout.addWidget(self.include_vscode)

        row = QHBoxLayout()
        save = QPushButton("Ayarları kaydet")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        test = QPushButton("API bağlantısını test et")
        test.clicked.connect(self.test)
        row.addWidget(save)
        row.addWidget(test)
        row.addStretch(1)
        general_layout.addLayout(row)
        layout.addWidget(general_card)

        # Joint Hybrid Cloud Hub (Claude + GPT + Gemini + DeepSeek + Groq + OpenRouter)
        hybrid_card = QFrame()
        hybrid_card.setObjectName("card")
        hybrid_layout = QVBoxLayout(hybrid_card)
        hybrid_layout.setContentsMargins(16, 14, 16, 14)
        hybrid_layout.setSpacing(10)
        hybrid_heading = QLabel("ORTAK HİBRİT BULUT MERKEZİ · CLAUDE · GPT · GEMINI")
        hybrid_heading.setObjectName("groupLabel")
        hybrid_heading.setWordWrap(True)
        hybrid_layout.addWidget(hybrid_heading)
        hybrid_hint = QLabel(
            "Claude, GPT, Gemini ve diğer bulut sağlayıcılarını tek noktadan yapılandırın. "
            "Ortak Hibrit Konsey (Araçlar › Çoklu Ajan) yapılandırılmış sağlayıcılarla yerel Qwen modellerini "
            "mimari, kod üretimi ve çapraz denetim aşamalarında ortak çalıştırır."
        )
        hybrid_hint.setObjectName("hint")
        hybrid_hint.setWordWrap(True)
        hybrid_layout.addWidget(hybrid_hint)

        hybrid_form = QFormLayout()
        hybrid_form.setVerticalSpacing(9)
        hybrid_form.setHorizontalSpacing(16)
        self.cloud_provider_box = QComboBox()
        for pid, pname, _url, _models in HYBRID_PROVIDER_PRESETS:
            self.cloud_provider_box.addItem(f"{pname} ({pid})", pid)
        self.cloud_provider_box.currentIndexChanged.connect(self._cloud_provider_changed)
        self.cloud_key = QLineEdit()
        self.cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_key.setPlaceholderText("API anahtarı (kaydedilince alan temizlenir)")
        cloud_key_wrap = QWidget()
        cloud_key_row = QHBoxLayout(cloud_key_wrap)
        cloud_key_row.setContentsMargins(0, 0, 0, 0)
        cloud_key_row.setSpacing(6)
        self.cloud_key_toggle = QPushButton("Göster")
        self.cloud_key_toggle.setObjectName("ghost")
        self.cloud_key_toggle.setCheckable(True)
        self.cloud_key_toggle.toggled.connect(
            lambda shown: (
                self.cloud_key.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password),
                self.cloud_key_toggle.setText("Gizle" if shown else "Göster"),
            )
        )
        cloud_key_row.addWidget(self.cloud_key, 1)
        cloud_key_row.addWidget(self.cloud_key_toggle)

        self.cloud_model = QComboBox()
        self.cloud_model.setEditable(True)
        hybrid_form.addRow("Sağlayıcı", self.cloud_provider_box)
        hybrid_form.addRow("API anahtarı", cloud_key_wrap)
        hybrid_form.addRow("Varsayılan Model", self.cloud_model)
        hybrid_layout.addLayout(hybrid_form)

        self._cloud_busy = False
        self._cloud_buttons: list[QPushButton] = []
        hybrid_grid = QGridLayout()
        hybrid_grid.setSpacing(8)
        for idx, (label, callback) in enumerate((
            ("Anahtar + modeli kaydet", self.save_cloud_provider),
            ("Modelleri getir", self.load_cloud_models),
            ("Kısa yanıt testi", self.test_cloud_provider),
            ("Anahtar portalı", self.open_cloud_portal),
            ("Anahtarı kaldır", self.remove_cloud_provider),
        )):
            btn = QPushButton(label)
            if label == "Anahtar + modeli kaydet":
                btn.setObjectName("primary")
            btn.clicked.connect(callback)
            self._cloud_buttons.append(btn)
            hybrid_grid.addWidget(btn, idx // 2, idx % 2)
        hybrid_layout.addLayout(hybrid_grid)
        self.cloud_status = StatusLabel("Claude, GPT veya Gemini seçip API anahtarınızı kaydedebilirsiniz.")
        hybrid_layout.addWidget(self.cloud_status)
        layout.addWidget(hybrid_card)
        self._cloud_provider_changed(0)

        # Dedicated NVIDIA NIM Card (preserves exact NVIDIA workflow & test contract)
        nvidia_card = QFrame()
        nvidia_card.setObjectName("card")
        nvidia_layout = QVBoxLayout(nvidia_card)
        nvidia_layout.setContentsMargins(16, 14, 16, 14)
        nvidia_layout.setSpacing(10)
        nvidia_title = QLabel("BULUT SAĞLAYICI · NVIDIA NIM API")
        nvidia_title.setObjectName("groupLabel")
        nvidia_layout.addWidget(nvidia_title)
        info = QLabel(
            "API anahtarları yalnızca yerel API sunucusunun sağlayıcı deposunda saklanır; Qt yapılandırma "
            "dosyasına veya sohbet geçmişine yazılmaz."
        )
        info.setObjectName("hint")
        info.setWordWrap(True)
        nvidia_layout.addWidget(info)
        nvidia_form = QFormLayout()
        nvidia_form.setVerticalSpacing(9)
        nvidia_form.setHorizontalSpacing(16)
        self.nvidia_key = QLineEdit()
        self.nvidia_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.nvidia_key.setPlaceholderText("NVIDIA API anahtarı (kaydedilince alan temizlenir)")
        nvidia_key_wrap = QWidget()
        nvidia_key_row = QHBoxLayout(nvidia_key_wrap)
        nvidia_key_row.setContentsMargins(0, 0, 0, 0)
        nvidia_key_row.setSpacing(6)
        self.nvidia_key_toggle = QPushButton("Göster")
        self.nvidia_key_toggle.setObjectName("ghost")
        self.nvidia_key_toggle.setCheckable(True)
        self.nvidia_key_toggle.toggled.connect(
            lambda shown: (
                self.nvidia_key.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password),
                self.nvidia_key_toggle.setText("Gizle" if shown else "Göster"),
            )
        )
        nvidia_key_row.addWidget(self.nvidia_key, 1)
        nvidia_key_row.addWidget(self.nvidia_key_toggle)

        self.nvidia_model = QComboBox()
        self.nvidia_model.setEditable(True)
        self.nvidia_model.addItem("meta/llama-3.1-8b-instruct")
        nvidia_form.addRow("API anahtarı", nvidia_key_wrap)
        nvidia_form.addRow("Model ID", self.nvidia_model)
        nvidia_layout.addLayout(nvidia_form)
        nvidia_grid = QGridLayout()
        nvidia_grid.setSpacing(8)
        self._nvidia_busy = False
        self._nvidia_buttons: list[QPushButton] = []
        for idx, (label, callback) in enumerate((
            ("Anahtar + modeli kaydet", self.save_nvidia),
            ("Modelleri getir", self.nvidia_models),
            ("Kısa yanıt testi", self.test_nvidia),
            ("NVIDIA API portalı", lambda: self.ctx.open_url("https://build.nvidia.com/")),
        )):
            button = QPushButton(label)
            if label == "Anahtar + modeli kaydet":
                button.setObjectName("primary")
            button.clicked.connect(callback)
            self._nvidia_buttons.append(button)
            nvidia_grid.addWidget(button, idx // 2, idx % 2)
        nvidia_layout.addLayout(nvidia_grid)
        self.nvidia_status = StatusLabel("Henüz NVIDIA bağlantısı doğrulanmadı.")
        nvidia_layout.addWidget(self.nvidia_status)
        layout.addWidget(nvidia_card)

        self.status = StatusLabel(f"Yapılandırma dosyası: {SETTINGS_FILE.name}")
        self.status.setToolTip(str(SETTINGS_FILE))
        layout.addWidget(self.status)
        layout.addStretch(1)
        self.load(ctx.settings)

    def activate(self) -> None:
        self.refresh_license_status(quiet=True)

    def open_license_portal(self) -> None:
        import httpx

        cfg = self.current()
        web_portal = f"{cfg.web_url.rstrip('/')}/portal.html"
        api_portal = f"{cfg.api_url.rstrip('/')}/portal.html"

        def pick_url() -> str:
            for candidate in (web_portal, api_portal):
                try:
                    if httpx.get(candidate, timeout=2.0).status_code < 500:
                        return candidate
                except httpx.HTTPError:
                    continue
            return web_portal

        run_background(pick_url, self.ctx.open_url, lambda _e: self.ctx.open_url(web_portal))

    def copy_installation_id(self) -> None:
        text = self.installation_id_edit.text().strip()
        if not text:
            self.license_status.set("Önce 'Durumu sorgula' ile kurulum kimliğini alın.", "warn")
            return
        QApplication.clipboard().setText(text)
        self.license_status.set("Kurulum kimliği panoya kopyalandı.", "ok")

    def _apply_license_view(self, status_data: dict[str, Any], quota_data: dict[str, Any] | None = None) -> None:
        install_id = str(status_data.get("installation_id") or "").strip()
        if install_id:
            self.installation_id_edit.setText(install_id)
        plan_tr = {
            "trial": "30 Günlük Deneme",
            "monthly": "Aylık Lisans",
            "quarterly": "3 Aylık Lisans",
            "annual": "Yıllık Lisans",
            "lifetime": "Ömür Boyu Lisans",
        }
        plan_code = str(status_data.get("plan") or "trial")
        plan_label = plan_tr.get(plan_code, plan_code)
        active = bool(status_data.get("active"))
        rem_days = status_data.get("remaining_days")
        customer = str(status_data.get("customer") or "").strip()
        parts = [f"Plan: {plan_label}", "Durum: Aktif" if active else "Durum: Etkin değil"]
        if isinstance(rem_days, int):
            parts.append(f"Kalan gün: {rem_days}")
        if customer:
            parts.append(f"Müşteri: {customer}")
        if isinstance(quota_data, dict) and "monthly_limit" in quota_data:
            used = quota_data.get("used_requests", 0)
            limit = quota_data.get("monthly_limit", 0)
            devs = len(quota_data.get("devices") or [])
            max_devs = quota_data.get("max_devices", 1)
            parts.append(f"Aylık kota: {used}/{limit} istek · Cihaz: {devs}/{max_devs}")
        self.license_plan_summary.setText("  ·  ".join(parts))

    def _license_call(self, action: str, payload: dict[str, Any], on_done: Callable[[Any], None]) -> None:
        widgets = [*self._license_buttons, self.license_key_input]

        def finish() -> None:
            self._license_busy = False
            for w in widgets:
                w.setEnabled(True)

        def done(result: Any) -> None:
            finish()
            on_done(result)

        def failed(error: Exception) -> None:
            finish()
            self.license_status.set(error_text(error), "error")

        self._license_busy = True
        for w in widgets:
            w.setEnabled(False)
        self.license_status.set("Lisans işlemi yürütülüyor…", "busy")
        self.ctx.call_action(self, "licensing", action, payload, on_done=done, on_error=failed)

    def refresh_license_status(self, quiet: bool = False) -> None:
        if self._license_busy:
            return
        api_url = self.current().api_url

        def fetch() -> tuple[dict[str, Any], dict[str, Any]]:
            client = ApiClient(api_url, 8)
            st = client.action("licensing", "status", {})
            qt = client.action("licensing", "quota_status", {})
            return st, qt

        def done(pair: tuple[dict[str, Any], dict[str, Any]]) -> None:
            st, qt = pair
            self._apply_license_view(st, qt)
            msg = str(st.get("message") or "Lisans durumu güncellendi.")
            self.license_status.set(msg, "ok" if st.get("active") else "warn")

        def failed(error: Exception) -> None:
            if not quiet:
                self.license_status.set(error_text(error), "error")

        if not quiet:
            self.license_status.set("Lisans ve kota durumu sorgulanıyor…", "busy")
        run_background(fetch, done, failed)

    def verify_license_key(self) -> None:
        if self._license_busy:
            return
        key = self.license_key_input.toPlainText().strip()
        if not key:
            self.license_status.set("Doğrulamak için VANA1 lisans anahtarını kutuya yapıştırın.", "warn")
            return

        def verified(res: dict[str, Any]) -> None:
            valid = bool(res.get("active")) and res.get("status") == "valid"
            msg = str(res.get("message") or ("Lisans geçerli." if valid else "Lisans geçersiz."))
            if valid:
                msg += f" (Plan: {res.get('plan')}, Kalan gün: {res.get('remaining_days')}) — Kalıcı kayıt için 'Lisansı etkinleştir' seçin."
            self.license_status.set(msg, "ok" if valid else "error")

        self._license_call("verify_only", {"license_key": key}, verified)

    def activate_license_key(self) -> None:
        if self._license_busy:
            return
        key = self.license_key_input.toPlainText().strip()
        if not key:
            self.license_status.set("Etkinleştirmek için VANA1 lisans anahtarını kutuya yapıştırın.", "warn")
            return
        if not confirm(
            self,
            "Bu VANA1 lisans anahtarı bu kurulumda etkinleştirilsin mi?",
            details="Anahtar Ed25519 açık anahtarıyla çevrimdışı doğrulanır ve yalnızca geçerliyse sunucu veri dizinine kaydedilir.",
        ):
            return

        def activated(res: dict[str, Any]) -> None:
            ok = bool(res.get("active"))
            self._apply_license_view(res)
            msg = str(res.get("message") or ("Lisans etkinleştirildi." if ok else "Lisans etkinleştirilemedi."))
            if ok:
                self.license_key_input.clear()
                self.refresh_license_status(quiet=True)
            self.license_status.set(msg, "ok" if ok else "error")

        self._license_call("activate", {"license_key": key, "approved": True}, activated)

    def deactivate_license_key(self) -> None:
        if self._license_busy:
            return
        if not confirm(
            self,
            "Kayıtlı lisans anahtarı bu kurulumdan kaldırılsın mı?",
            details="Kayıtlı lisans dosyası silinir ve deneme/kota durumuna dönülür.",
        ):
            return

        def deactivated(res: dict[str, Any]) -> None:
            self._apply_license_view(res)
            self.license_status.set("Kayıtlı lisans kaldırıldı.", "info")
            self.refresh_license_status(quiet=True)

        self._license_call("deactivate", {"approved": True}, deactivated)

    def _selected_preset(self) -> tuple[str, str, str, tuple[str, ...]]:
        idx = self.cloud_provider_box.currentIndex()
        if 0 <= idx < len(HYBRID_PROVIDER_PRESETS):
            return HYBRID_PROVIDER_PRESETS[idx]
        return HYBRID_PROVIDER_PRESETS[0]

    def _cloud_provider_changed(self, _index: int) -> None:
        pid, pname, _url, models = self._selected_preset()
        self.cloud_model.clear()
        self.cloud_model.addItems(list(models))
        self.cloud_key.setPlaceholderText(f"{pname} ({pid}) API anahtarı")

    def open_cloud_portal(self) -> None:
        _pid, _pname, url, _models = self._selected_preset()
        self.ctx.open_url(url)

    def _cloud_call(self, action: str, payload: dict[str, Any], on_done: Callable[[Any], None]) -> None:
        widgets = [*self._cloud_buttons, self.cloud_provider_box, self.cloud_key, self.cloud_model]

        def finish() -> None:
            self._cloud_busy = False
            for w in widgets:
                w.setEnabled(True)

        def done(result: Any) -> None:
            finish()
            on_done(result)

        def failed(error: Exception) -> None:
            finish()
            self.cloud_status.set(error_text(error), "error")

        self._cloud_busy = True
        for w in widgets:
            w.setEnabled(False)
        self.cloud_status.set("Bulut sağlayıcı işlemi sürüyor...", "busy")
        self.ctx.call_action(self, "cloud_providers", action, payload, on_done=done, on_error=failed)

    def save_cloud_provider(self) -> None:
        if self._cloud_busy:
            return
        pid, pname, _url, _models = self._selected_preset()
        key = self.cloud_key.text().strip()
        model = self.cloud_model.currentText().strip()
        if not key or not model:
            self.cloud_status.set(f"{pname} anahtarı ve model adı gerekli.", "warn")
            return
        if not confirm(
            self,
            f"{pname} anahtarı ve model tercihi yerel API deposuna kaydedilsin mi?",
            details=f"Sağlayıcı: {pname} ({pid})\nModel: {model}\nAnahtar yalnızca 0600 izinli sunucu dosyasında tutulur.",
        ):
            return

        def saved(_res: Any) -> None:
            self.cloud_key.clear()
            self.on_saved()
            self.cloud_status.set(
                f"{pname} ({model}) kaydedildi. Sohbet ekranından veya Ortak Hibrit Konsey'den kullanabilirsiniz.",
                "ok",
            )

        self._cloud_call("save_key", {"provider": pid, "api_key": key, "model": model}, saved)

    def load_cloud_models(self) -> None:
        if self._cloud_busy:
            return
        pid, pname, _url, _models = self._selected_preset()
        if not confirm(self, f"{pname} model kataloğu sorgulansın mı?"):
            return

        def loaded(res: dict[str, Any]) -> None:
            if res.get("status") == "auth_required":
                self.cloud_status.set(f"{pname} anahtarı kayıtlı değil; önce anahtarı kaydedin.", "warn")
                return
            models = res.get("models", [])
            selected = res.get("default_model") or self.cloud_model.currentText().strip()
            if models:
                self.cloud_model.clear()
                self.cloud_model.addItems(models)
                self.cloud_model.setCurrentText(selected)
            self.cloud_status.set(f"{pname} kataloğu: {len(models)} model yüklendi.", "info")

        self._cloud_call("models", {"provider": pid}, loaded)

    def test_cloud_provider(self) -> None:
        if self._cloud_busy:
            return
        pid, pname, _url, _models = self._selected_preset()
        model = self.cloud_model.currentText().strip()
        if not model:
            self.cloud_status.set("Test için model ID gerekli.", "warn")
            return
        token = f"{pid.upper()}_CONNECTION_OK"
        if not confirm(
            self,
            f"{pname} ({model}) modeline kısa bağlantı testi gönderilsin mi?",
            details="Sohbet geçmişi veya yerel dosya gönderilmez.",
        ):
            return

        def tested(res: dict[str, Any]) -> None:
            reply = res.get("message", {}).get("content", "").strip()
            passed = res.get("done") is True and token in reply
            self.cloud_status.set(
                f"{pname} ({model}) kısa yanıt testi GEÇTİ." if passed else f"{pname} yanıt verdi ancak beklenen sabit onay metni eşleşmedi.",
                "ok" if passed else "warn",
            )

        self._cloud_call("chat", {"provider": pid, "model": model, "message": f"Reply with {token} only."}, tested)

    def remove_cloud_provider(self) -> None:
        if self._cloud_busy:
            return
        pid, pname, _url, _models = self._selected_preset()
        if not confirm(self, f"{pname} kayıtlı API anahtarı bu cihazdan silinsin mi?"):
            return

        def removed(res: dict[str, Any]) -> None:
            self.on_saved()
            self.cloud_status.set(
                f"{pname} anahtarı kaldırıldı." if res.get("removed") else f"{pname} için kayıtlı UI anahtarı bulunamadı.",
                "info",
            )

        self._cloud_call("remove_key", {"provider": pid}, removed)

    def load(self, settings: Settings) -> None:
        self.api_url.setText(settings.api_url)
        self.web_url.setText(settings.web_url)
        self.db_manager_url.setText(settings.db_manager_url)
        self.project_dir.setText(settings.project_dir)
        self.extra_mcp.setText(settings.extra_mcp_configs)
        self.include_vscode.setChecked(settings.include_vscode_mcp)
        self.timeout.setValue(settings.request_timeout)
        self.program_review_model.setText(settings.program_review_model)
        self.max_repair_attempts.setValue(settings.max_repair_attempts)

    def current(self) -> Settings:
        return replace(
            self.ctx.settings,
            api_url=self.api_url.text().strip().rstrip("/") or Settings.api_url,
            web_url=self.web_url.text().strip().rstrip("/") or Settings.web_url,
            db_manager_url=self.db_manager_url.text().strip().rstrip("/") or Settings.db_manager_url,
            project_dir=self.project_dir.text().strip() or Settings.project_dir,
            extra_mcp_configs=self.extra_mcp.text().strip(),
            include_vscode_mcp=self.include_vscode.isChecked(),
            request_timeout=self.timeout.value(),
            program_review_model=self.program_review_model.text().strip(),
            max_repair_attempts=self.max_repair_attempts.value(),
        )

    def save(self) -> None:
        settings = self.current()
        settings.save()
        self.ctx.apply_settings(settings)
        self.on_saved()
        self.status.set("Ayarlar kaydedildi.", "ok")

    def test(self) -> None:
        settings = self.current()
        client = ApiClient(settings.api_url, 10)
        run_background(client.health, lambda result: self.status.set(f"API yanıt verdi: {result}", "ok"),
                       lambda error: self.status.set(error_text(error), "error"))

    def _nvidia_failed(self, error: Exception) -> None:
        self.nvidia_status.set(error_text(error), "error")

    def _nvidia_call(self, action: str, payload: dict[str, Any], on_done: Callable[[Any], None]) -> None:
        def finish() -> None:
            self._nvidia_busy = False
            for widget in [*self._nvidia_buttons, self.nvidia_key, self.nvidia_model]:
                widget.setEnabled(True)

        def done(result: Any) -> None:
            finish()
            on_done(result)

        def failed(error: Exception) -> None:
            finish()
            self._nvidia_failed(error)

        self._nvidia_busy = True
        for widget in [*self._nvidia_buttons, self.nvidia_key, self.nvidia_model]:
            widget.setEnabled(False)
        self.nvidia_status.set("NVIDIA işlemi sürüyor...", "busy")
        self.ctx.call_action(
            self, "cloud_providers", action, payload, on_done=done, on_error=failed,
        )

    def save_nvidia(self) -> None:
        if self._nvidia_busy:
            return
        key, model = self.nvidia_key.text().strip(), self.nvidia_model.currentText().strip()
        if not key or not model:
            self.nvidia_status.set("NVIDIA anahtarı ve model ID gerekli; hiçbir istek gönderilmedi.", "warn")
            return
        if not confirm(
            self, "NVIDIA anahtarı ve model tercihi mevcut API sunucusunda saklansın mı?",
            details=f"API sunucusu: {self.ctx.settings.api_url}\nModel: {model}\n"
            "Anahtar sohbete/geçmişe veya Qt ayarlarına yazılmaz. Bu işlem NVIDIA'ya model istemi göndermez.",
        ):
            return

        def saved(_result: Any) -> None:
            self.nvidia_key.clear()
            self.nvidia_status.set(
                "NVIDIA anahtarı/modeli kaydedildi; gerçek yanıt henüz doğrulanmadı. "
                "Sohbette model listesini yenileyip Bulut: NVIDIA NIM seçebilirsiniz.", "ok",
            )

        self._nvidia_call(
            "save_key", {"provider": "nvidia", "api_key": key, "model": model}, saved,
        )

    def nvidia_models(self) -> None:
        if self._nvidia_busy:
            return
        if not confirm(
            self, "Kayıtlı NVIDIA anahtarıyla model kataloğu sorgulansın mı?",
            details="Yalnız NVIDIA model listesi istenir; sohbet, ekler ve proje dosyaları gönderilmez.",
        ):
            return

        def loaded(result: dict[str, Any]) -> None:
            if result.get("status") == "auth_required":
                self.nvidia_status.set("NVIDIA anahtarı kayıtlı değil; önce anahtarı kaydedin.", "warn")
                return
            selected = result.get("default_model") or self.nvidia_model.currentText().strip()
            self.nvidia_model.clear()
            self.nvidia_model.addItems(result["models"])
            self.nvidia_model.setCurrentText(selected)
            self.nvidia_status.set(
                f"NVIDIA kataloğu: {len(result['models'])} model. Gerçek yanıt henüz doğrulanmadı. "
                "Model tercihini kalıcı değiştirmek için anahtarla birlikte kaydedin.", "info",
            )

        self._nvidia_call("models", {"provider": "nvidia"}, loaded)

    def test_nvidia(self) -> None:
        if self._nvidia_busy:
            return
        model = self.nvidia_model.currentText().strip()
        if not model:
            self.nvidia_status.set("Test için model ID gerekli.", "warn")
            return
        if not confirm(
            self, "Seçili NVIDIA modeline sabit kısa yanıt testi gönderilsin mi? Kota/ücret uygulanabilir.",
            details=f"Model: {model}\nYalnız NVIDIA_CONNECTION_OK yanıtını isteyen sabit istem gönderilir. "
            "Sohbet geçmişi, dosyalar, ekler veya araç sonuçları gönderilmez; araç çalıştırılmaz.",
        ):
            return

        def tested(result: dict[str, Any]) -> None:
            passed = (
                result.get("done") is True
                and result.get("done_reason") == "stop"
                and result.get("message", {}).get("content", "").strip() == "NVIDIA_CONNECTION_OK"
            )
            self.nvidia_status.set(
                "NVIDIA gerçek kısa yanıt testi GEÇTİ." if passed
                else "NVIDIA testi geçmedi; tamamlanmış beklenen sabit çıktı alınamadı.",
                "ok" if passed else "warn",
            )

        self._nvidia_call(
            "chat",
            {"provider": "nvidia", "model": model, "message": "Reply exactly NVIDIA_CONNECTION_OK. Do not use tools."},
            tested,
        )
