from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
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
            ("📄 .dplic Dosyası Seç", self.activate_dplic_license_file),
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
        store_row = QHBoxLayout()
        store_row.setSpacing(8)
        self.store_addon_combo = QComboBox()
        self.store_addon_combo.addItem("Aylık Pro (dp_monthly — $7.99/mo)", "9NKDG7J8CDQ7")
        self.store_addon_combo.addItem("1 Yıllık Pro (dp_1year — $24.99/yr)", "9NBJQ56CPMLR")
        self.store_addon_combo.addItem("2 Yıllık Pro (dp_2year — $49.99)", "9PN4FCMKRDVW")
        self.store_addon_combo.addItem("3 Yıllık Pro Kalıcı (dp_3year_pro — $119.99)", "9NV13L6HX31X")
        self.store_addon_btn = QPushButton("🛍️ Microsoft Store'dan Satın Al")
        self.store_addon_btn.clicked.connect(self.purchase_ms_store_addon)
        self._license_buttons.append(self.store_addon_btn)
        store_row.addWidget(self.store_addon_combo, 1)
        store_row.addWidget(self.store_addon_btn)
        license_layout.addLayout(store_row)
        self.license_status = StatusLabel("Çevrimdışı VANA1 doğrulayıcı hazır.")
        license_layout.addWidget(self.license_status)
        layout.addWidget(license_card)

        # In-App Application Update Control Card (v2.1.8)
        update_card = QFrame()
        update_card.setObjectName("card")
        update_layout = QVBoxLayout(update_card)
        update_layout.setContentsMargins(16, 14, 16, 14)
        update_layout.setSpacing(10)
        update_heading = QLabel("UYGULAMA GÜNCELLEME VE SÜRÜM KONTROLÜ (OTA / SHA-256)")
        update_heading.setObjectName("groupLabel")
        update_heading.setWordWrap(True)
        update_layout.addWidget(update_heading)
        update_hint = QLabel(
            "GitHub Releases, Yandex Disk ve GitHub Pages üzerinden en son DeepPanda AI sürümünü denetleyin; "
            "kurulum dosyasını SHA-256 doğrulamalı olarak uygulama içinden indirip tek tıkla güncelleyin."
        )
        update_hint.setObjectName("hint")
        update_hint.setWordWrap(True)
        update_layout.addWidget(update_hint)

        update_form = QFormLayout()
        update_form.setVerticalSpacing(8)
        update_form.setHorizontalSpacing(16)
        self.app_update_summary = QLabel("Mevcut Sürüm: v2.1.8  ·  Denetim bekleniyor")
        self.app_update_summary.setWordWrap(True)
        self.app_update_summary.setObjectName("hint")
        self.app_update_notes = QPlainTextEdit()
        self.app_update_notes.setReadOnly(True)
        self.app_update_notes.setFixedHeight(68)
        self.app_update_notes.setPlaceholderText("Sürüm notları ve indirilen SHA-256 doğrulama özeti burada görünür…")
        update_form.addRow("Sürüm durumu", self.app_update_summary)
        update_form.addRow("Sürüm & SHA-256", self.app_update_notes)
        update_layout.addLayout(update_form)

        self._staged_update_path: str = ""
        self._staged_update_sha: str = ""
        self._update_busy = False
        self._update_buttons: list[QPushButton] = []
        update_grid = QGridLayout()
        update_grid.setSpacing(8)
        self.install_staged_update_btn = QPushButton("İndirilen Güncellemeyi Kur (/quiet)")
        self.install_staged_update_btn.setEnabled(False)
        update_btns: list[tuple[str, Any, bool]] = [
            ("Güncellemeleri kontrol et", self.check_app_updates, True),
            ("Güncellemeyi indir ve SHA-256 doğrula", self.download_public_update, False),
            ("__INSTALL_STAGED__", self.install_staged_update, False),
            ("Güncelleme Sihirbazını Aç", self.open_update_wizard_dialog, False),
        ]
        for idx, (label, callback, is_primary) in enumerate(update_btns):
            ubtn = self.install_staged_update_btn if label == "__INSTALL_STAGED__" else QPushButton(label)
            if is_primary:
                ubtn.setObjectName("primary")
            ubtn.clicked.connect(callback)
            self._update_buttons.append(ubtn)
            update_grid.addWidget(ubtn, idx // 2, idx % 2)
        update_layout.addLayout(update_grid)
        self.app_update_status = StatusLabel("Uygulama güncelleme denetleyicisi hazır (v2.1.8).")
        update_layout.addWidget(self.app_update_status)

        startup_row = QHBoxLayout()
        startup_row.setSpacing(8)
        self.auto_check_updates_cb = QCheckBox("Açılışta otomatik güncelleme denetle")
        self.auto_check_updates_cb.setChecked(True)
        self.startup_target_combo = QComboBox()
        self.startup_target_combo.addItem("Arka Plan Servisi (127.0.0.1:8787)", "ServicesOnly")
        self.startup_target_combo.addItem("Web Studio (Tarayıcıyı Aç)", "WebStudio")
        self.startup_target_combo.addItem("Masaüstü Qt Kontrol Merkezi", "Desktop")
        self.enable_startup_btn = QPushButton("🚀 Windows Açılışında Başlat")
        self.enable_startup_btn.clicked.connect(self.enable_windows_startup)
        self.disable_startup_btn = QPushButton("Kapat")
        self.disable_startup_btn.clicked.connect(self.disable_windows_startup)
        startup_row.addWidget(self.auto_check_updates_cb)
        startup_row.addWidget(self.startup_target_combo, 1)
        startup_row.addWidget(self.enable_startup_btn)
        startup_row.addWidget(self.disable_startup_btn)
        update_layout.addLayout(startup_row)
        layout.addWidget(update_card)

        # Sovereign Cortex Learning & Brain Location Card
        brain_card = QFrame()
        brain_card.setObjectName("card")
        brain_layout = QVBoxLayout(brain_card)
        brain_layout.setContentsMargins(16, 14, 16, 14)
        brain_layout.setSpacing(10)
        brain_heading = QLabel("ÖĞRENME VE YÖNETİCİ BEYİN KONUMU (SOVEREIGN CORTEX)")
        brain_heading.setObjectName("groupLabel")
        brain_heading.setWordWrap(True)
        brain_layout.addWidget(brain_heading)
        brain_hint = QLabel(
            "Sıfırdan eğitilen sinir ağı ağırlıklarının (deeppanda_brain_core.pt), canlı öğrenme derslerinin "
            "ve rüya/evrim hafızasının tutulduğu klasörü görüntüleyin veya değiştirin. Özel bir yol seçilmediğinde "
            "diğer tüm kullanıcılar için sabit varsayılan veri alanı kullanılır."
        )
        brain_hint.setObjectName("hint")
        brain_hint.setWordWrap(True)
        brain_layout.addWidget(brain_hint)

        brain_form = QFormLayout()
        brain_form.setVerticalSpacing(9)
        brain_form.setHorizontalSpacing(16)

        self.brain_loc_summary = QLabel("Henüz sorgulanmadı — sekme açılışında veya 'Beyin konumunu sorgula' ile güncellenir.")
        self.brain_loc_summary.setWordWrap(True)
        self.brain_loc_summary.setObjectName("hint")

        brain_dir_wrap = QWidget()
        brain_dir_row = QHBoxLayout(brain_dir_wrap)
        brain_dir_row.setContentsMargins(0, 0, 0, 0)
        brain_dir_row.setSpacing(6)
        self.brain_dir_edit = QLineEdit()
        self.brain_dir_edit.setFont(mono_font())
        self.brain_dir_edit.setPlaceholderText("Sabit varsayılan alan (%LOCALAPPDATA%\\DeepPanda\\ai_data\\native_brain)")
        self.browse_brain_dir_btn = QPushButton("Gözat…")
        self.browse_brain_dir_btn.clicked.connect(self.browse_brain_directory)
        brain_dir_row.addWidget(self.brain_dir_edit, 1)
        brain_dir_row.addWidget(self.browse_brain_dir_btn)

        brain_py_wrap = QWidget()
        brain_py_row = QHBoxLayout(brain_py_wrap)
        brain_py_row.setContentsMargins(0, 0, 0, 0)
        brain_py_row.setSpacing(6)
        self.brain_python_edit = QLineEdit()
        self.brain_python_edit.setFont(mono_font())
        self.brain_python_edit.setPlaceholderText("İsteğe bağlı GPU Python (.venv-native-brain otomatik algılanır)")
        self.browse_brain_py_btn = QPushButton("Seç…")
        self.browse_brain_py_btn.clicked.connect(self.browse_brain_python)
        brain_py_row.addWidget(self.brain_python_edit, 1)
        brain_py_row.addWidget(self.browse_brain_py_btn)

        brain_form.addRow("Aktif durum", self.brain_loc_summary)
        brain_form.addRow("Öğrenme klasörü", brain_dir_wrap)
        brain_form.addRow("GPU Python", brain_py_wrap)
        brain_layout.addLayout(brain_form)

        self.brain_copy_existing = QCheckBox("Yeni klasöre geçerken mevcut ağırlık ve hafıza dosyalarını da kopyala")
        self.brain_copy_existing.setChecked(True)
        brain_layout.addWidget(self.brain_copy_existing)

        self._brain_loc_busy = False
        self._brain_loc_buttons: list[QPushButton] = []
        brain_grid = QGridLayout()
        brain_grid.setSpacing(8)
        for idx, (label, callback) in enumerate((
            ("Konumu kaydet ve bağla", self.save_brain_location),
            ("Sabit varsayılan alana dön", self.reset_brain_location),
            ("Beyin konumunu sorgula", lambda: self.refresh_brain_location(quiet=False)),
            ("Beyin klasörünü aç", self.open_brain_folder),
        )):
            bbtn = QPushButton(label)
            if label == "Konumu kaydet ve bağla":
                bbtn.setObjectName("primary")
            bbtn.clicked.connect(callback)
            self._brain_loc_buttons.append(bbtn)
            brain_grid.addWidget(bbtn, idx // 2, idx % 2)
        brain_layout.addLayout(brain_grid)
        self.brain_loc_status = StatusLabel("Öğrenme ve yönetici beyin konumu hazır.")
        brain_layout.addWidget(self.brain_loc_status)
        layout.addWidget(brain_card)

        # Local AI Models & File Picker Card
        models_card = QFrame()
        models_card.setObjectName("card")
        models_layout = QVBoxLayout(models_card)
        models_layout.setContentsMargins(16, 14, 16, 14)
        models_layout.setSpacing(10)
        models_heading = QLabel("YEREL MODEL KLASÖRÜ VE MODEL DOSYASI (OLLAMA / GGUF / HF)")
        models_heading.setObjectName("groupLabel")
        models_heading.setWordWrap(True)
        models_layout.addWidget(models_heading)
        models_hint = QLabel(
            "İndirilen GGUF, HuggingFace ve Ollama dil modellerinin bulunduğu klasörü veya doğrudan bir model "
            "ağırlık dosyasını (.gguf / .safetensors / .onnx) seçin. Seçilen konum uygulama ve Ollama için kalıcı kaydedilir."
        )
        models_hint.setObjectName("hint")
        models_hint.setWordWrap(True)
        models_layout.addWidget(models_hint)

        models_form = QFormLayout()
        models_form.setVerticalSpacing(9)
        models_form.setHorizontalSpacing(16)

        self.models_loc_summary = QLabel("Henüz sorgulanmadı — sekme açılışında veya 'Model konumunu sorgula' ile güncellenir.")
        self.models_loc_summary.setWordWrap(True)
        self.models_loc_summary.setObjectName("hint")

        models_dir_wrap = QWidget()
        models_dir_row = QHBoxLayout(models_dir_wrap)
        models_dir_row.setContentsMargins(0, 0, 0, 0)
        models_dir_row.setSpacing(6)
        self.models_dir_edit = QLineEdit()
        self.models_dir_edit.setFont(mono_font())
        self.models_dir_edit.setPlaceholderText("Varsayılan models klasörü (örn. F:\\DeepPanda Agentic Al\\models)")
        self.browse_models_dir_btn = QPushButton("Klasör Seç…")
        self.browse_models_dir_btn.clicked.connect(self.browse_models_directory)
        models_dir_row.addWidget(self.models_dir_edit, 1)
        models_dir_row.addWidget(self.browse_models_dir_btn)

        ollama_dir_wrap = QWidget()
        ollama_dir_row = QHBoxLayout(ollama_dir_wrap)
        ollama_dir_row.setContentsMargins(0, 0, 0, 0)
        ollama_dir_row.setSpacing(6)
        self.ollama_dir_edit = QLineEdit()
        self.ollama_dir_edit.setFont(mono_font())
        self.ollama_dir_edit.setPlaceholderText("İsteğe bağlı Ollama model deposu (varsayılan: <Modeller Klasörü>\\ollama)")
        self.browse_ollama_dir_btn = QPushButton("Ollama Seç…")
        self.browse_ollama_dir_btn.clicked.connect(self.browse_ollama_directory)
        ollama_dir_row.addWidget(self.ollama_dir_edit, 1)
        ollama_dir_row.addWidget(self.browse_ollama_dir_btn)

        model_file_wrap = QWidget()
        model_file_row = QHBoxLayout(model_file_wrap)
        model_file_row.setContentsMargins(0, 0, 0, 0)
        model_file_row.setSpacing(6)
        self.model_file_edit = QLineEdit()
        self.model_file_edit.setFont(mono_font())
        self.model_file_edit.setPlaceholderText("İsteğe bağlı doğrudan model dosyası (.gguf / .safetensors / .onnx)")
        self.browse_model_file_btn = QPushButton("Dosya Seç…")
        self.browse_model_file_btn.clicked.connect(self.browse_model_file)
        model_file_row.addWidget(self.model_file_edit, 1)
        model_file_row.addWidget(self.browse_model_file_btn)

        models_form.addRow("Model deposu", self.models_loc_summary)
        models_form.addRow("Modeller klasörü", models_dir_wrap)
        models_form.addRow("Ollama klasörü", ollama_dir_wrap)
        models_form.addRow("Model dosyası", model_file_wrap)
        models_layout.addLayout(models_form)

        self.models_sync_env = QCheckBox("Windows kullanıcı ortam değişkenlerini de güncelle (DEEPPANDA_MODELS_DIR / OLLAMA_MODELS)")
        self.models_sync_env.setChecked(True)
        models_layout.addWidget(self.models_sync_env)

        self._models_loc_busy = False
        self._models_loc_buttons: list[QPushButton] = []
        models_grid = QGridLayout()
        models_grid.setSpacing(8)
        for idx, (label, callback) in enumerate((
            ("Model konumunu kaydet ve uygula", self.save_models_location),
            ("Varsayılan alana dön", self.reset_models_location),
            ("Model konumunu sorgula", lambda: self.refresh_models_location(quiet=False)),
            ("Modeller klasörünü aç", self.open_models_folder),
        )):
            mbtn = QPushButton(label)
            if label == "Model konumunu kaydet ve uygula":
                mbtn.setObjectName("primary")
            mbtn.clicked.connect(callback)
            self._models_loc_buttons.append(mbtn)
            models_grid.addWidget(mbtn, idx // 2, idx % 2)
        models_layout.addLayout(models_grid)
        self.models_loc_status = StatusLabel("Yerel model klasörü ve dosya seçimi hazır.")
        models_layout.addWidget(self.models_loc_status)
        layout.addWidget(models_card)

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
        self.refresh_brain_location(quiet=True)
        self.refresh_models_location(quiet=True)

    def _pick_directory_into(self, target_edit: QLineEdit, title: str) -> None:
        start_dir = target_edit.text().strip() or self.project_dir.text().strip()
        chosen = QFileDialog.getExistingDirectory(self, title, start_dir)
        if chosen:
            target_edit.setText(str(Path(chosen)))

    def _open_folder_from(self, target_edit: QLineEdit, status_label: StatusLabel, empty_msg: str) -> None:
        raw = target_edit.text().strip()
        if not raw:
            status_label.set(empty_msg, "warn")
            return
        target = Path(raw)
        if not target.exists():
            status_label.set(f"Klasör henüz mevcut değil: {target}", "warn")
            return
        self.ctx.open_url(QUrl.fromLocalFile(str(target)).toString())

    def browse_brain_directory(self) -> None:
        self._pick_directory_into(self.brain_dir_edit, "Öğrenme ve Yönetici Beyin Klasörünü Seç")

    def browse_brain_python(self) -> None:
        start_dir = self.brain_python_edit.text().strip() or self.project_dir.text().strip()
        chosen, _flt = QFileDialog.getOpenFileName(
            self,
            "İzole GPU Python Yürütücüsünü Seç (python.exe)",
            start_dir,
            "Python Yürütücüsü (python*.exe);;Tüm Dosyalar (*.*)",
        )
        if chosen:
            self.brain_python_edit.setText(str(Path(chosen)))

    def open_brain_folder(self) -> None:
        self._open_folder_from(
            self.brain_dir_edit,
            self.brain_loc_status,
            "Önce 'Beyin konumunu sorgula' ile aktif klasörü alın.",
        )

    def browse_models_directory(self) -> None:
        self._pick_directory_into(self.models_dir_edit, "Yerel Modeller Klasörünü Seç")

    def browse_ollama_directory(self) -> None:
        self._pick_directory_into(self.ollama_dir_edit, "Ollama Modeller Klasörünü Seç")

    def browse_model_file(self) -> None:
        start_dir = (
            self.model_file_edit.text().strip()
            or self.models_dir_edit.text().strip()
            or self.project_dir.text().strip()
        )
        chosen, _flt = QFileDialog.getOpenFileName(
            self,
            "Yerel Model Ağırlık Dosyasını Seç (.gguf / .safetensors)",
            start_dir,
            "Model Dosyaları (*.gguf *.safetensors *.bin *.onnx *.pt);;Tüm Dosyalar (*.*)",
        )
        if chosen:
            chosen_path = Path(chosen)
            self.model_file_edit.setText(str(chosen_path))
            if not self.models_dir_edit.text().strip():
                self.models_dir_edit.setText(str(chosen_path.parent))

    def open_models_folder(self) -> None:
        self._open_folder_from(
            self.models_dir_edit,
            self.models_loc_status,
            "Önce 'Model konumunu sorgula' ile aktif klasörü alın.",
        )

    def _apply_models_location_view(self, data: dict[str, Any]) -> None:
        active_dir = str(data.get("active_models_dir") or "").strip()
        if active_dir:
            self.models_dir_edit.setText(active_dir)
        ollama_dir = str(data.get("custom_ollama_models_dir") or data.get("active_ollama_models_dir") or "").strip()
        if ollama_dir:
            self.ollama_dir_edit.setText(ollama_dir)
        selected_file = str(data.get("selected_model_file") or "").strip()
        if selected_file:
            self.model_file_edit.setText(selected_file)
        else:
            self.model_file_edit.clear()
        src_label = str(data.get("source_label_tr") or "Varsayılan Alan")
        gguf_n = data.get("gguf_count", 0)
        ollama_n = data.get("ollama_manifest_count", 0)
        file_part = Path(selected_file).name if selected_file else "Yok"
        self.models_loc_summary.setText(
            f"Mod: {src_label}  ·  Ollama model: {ollama_n}  ·  GGUF: {gguf_n}  ·  Seçili dosya: {file_part}"
        )

    def _models_loc_call(self, action: str, payload: dict[str, Any], on_done: Callable[[Any], None]) -> None:
        widgets = [
            *self._models_loc_buttons,
            self.models_dir_edit,
            self.browse_models_dir_btn,
            self.ollama_dir_edit,
            self.browse_ollama_dir_btn,
            self.model_file_edit,
            self.browse_model_file_btn,
            self.models_sync_env,
        ]

        def finish() -> None:
            self._models_loc_busy = False
            for w in widgets:
                w.setEnabled(True)

        def done(result: Any) -> None:
            finish()
            on_done(result)

        def failed(error: Exception) -> None:
            finish()
            self.models_loc_status.set(error_text(error), "error")

        self._models_loc_busy = True
        for w in widgets:
            w.setEnabled(False)
        self.models_loc_status.set("Model konumu işlemi yürütülüyor…", "busy")
        self.ctx.call_action(self, "system", action, payload, on_done=done, on_error=failed)

    def refresh_models_location(self, quiet: bool = False) -> None:
        if self._models_loc_busy:
            return
        api_url = self.current().api_url

        def fetch() -> dict[str, Any]:
            client = ApiClient(api_url, 8)
            return client.action("system", "get_models_location", {})

        def done(res: dict[str, Any]) -> None:
            self._apply_models_location_view(res)
            active_dir = str(res.get("active_models_dir") or "")
            self.models_loc_status.set(f"Aktif model klasörü: {active_dir}", "ok")

        def failed(error: Exception) -> None:
            if not quiet:
                self.models_loc_status.set(error_text(error), "error")

        if not quiet:
            self.models_loc_status.set("Yerel model klasörü ve dosyaları sorgulanıyor…", "busy")
        run_background(fetch, done, failed)

    def save_models_location(self) -> None:
        if self._models_loc_busy:
            return
        target_dir = self.models_dir_edit.text().strip()
        if not target_dir:
            self.models_loc_status.set("Kaydetmek için geçerli bir modeller klasörü girin veya seçin.", "warn")
            return
        ollama_dir = self.ollama_dir_edit.text().strip()
        model_file = self.model_file_edit.text().strip()
        sync_env = self.models_sync_env.isChecked()
        if not confirm(
            self,
            "Yerel modeller ve Ollama klasörü bu kullanıcı için güncellensin mi?",
            details=(
                f"Modeller klasörü: {target_dir}\n"
                f"Ollama deposu: {ollama_dir or (str(Path(target_dir) / 'ollama'))}\n"
                f"Seçili model dosyası: {model_file or 'Yok'}\n"
                f"Kullanıcı ortam değişkenlerini güncelle: {'Evet' if sync_env else 'Hayır'}"
            ),
        ):
            return

        def saved(res: dict[str, Any]) -> None:
            self._apply_models_location_view(res)
            self.models_loc_status.set(
                f"Model konumu kaydedildi: {res.get('active_models_dir')}",
                "ok",
            )

        self._models_loc_call(
            "set_models_location",
            {
                "approved": True,
                "models_dir": target_dir,
                "ollama_models_dir": ollama_dir,
                "selected_model_file": model_file,
                "sync_user_env": sync_env,
            },
            saved,
        )

    def reset_models_location(self) -> None:
        if self._models_loc_busy:
            return
        if not confirm(
            self,
            "Özel model klasörü kaldırılıp varsayılan models alanına dönülsün mü?",
            details="Diskteki model dosyalarınız silinmez; yalnızca DeepPanda varsayılan models klasörüne döner.",
        ):
            return

        def reset_done(res: dict[str, Any]) -> None:
            self._apply_models_location_view(res)
            self.models_loc_status.set(
                f"Varsayılan models alanına dönüldü: {res.get('active_models_dir')}",
                "info",
            )

        self._models_loc_call("reset_models_location", {"approved": True}, reset_done)

    def _apply_brain_location_view(self, data: dict[str, Any]) -> None:
        active_dir = str(data.get("active_brain_dir") or "").strip()
        if active_dir:
            self.brain_dir_edit.setText(active_dir)
        gpu_py = str(data.get("custom_gpu_python") or data.get("resolved_gpu_python") or "").strip()
        if gpu_py:
            self.brain_python_edit.setText(gpu_py)
        else:
            self.brain_python_edit.clear()
        src_label = str(data.get("source_label_tr") or "Sabit Varsayılan Alan")
        ckpt_ok = bool(data.get("checkpoint_exists"))
        ckpt_mb = data.get("checkpoint_size_mb", 0.0)
        lessons = data.get("live_telemetry_samples", 0)
        dreams = data.get("dream_cycles_completed", 0)
        ckpt_part = f"Ağırlık: Hazır ({ckpt_mb} MB)" if ckpt_ok else "Ağırlık: Henüz eğitilmedi"
        self.brain_loc_summary.setText(
            f"Mod: {src_label}  ·  {ckpt_part}  ·  Canlı ders: {lessons}  ·  Rüya evrimi: {dreams}"
        )

    def _brain_loc_call(self, action: str, payload: dict[str, Any], on_done: Callable[[Any], None]) -> None:
        widgets = [
            *self._brain_loc_buttons,
            self.brain_dir_edit,
            self.browse_brain_dir_btn,
            self.brain_python_edit,
            self.browse_brain_py_btn,
            self.brain_copy_existing,
        ]

        def finish() -> None:
            self._brain_loc_busy = False
            for w in widgets:
                w.setEnabled(True)

        def done(result: Any) -> None:
            finish()
            on_done(result)

        def failed(error: Exception) -> None:
            finish()
            self.brain_loc_status.set(error_text(error), "error")

        self._brain_loc_busy = True
        for w in widgets:
            w.setEnabled(False)
        self.brain_loc_status.set("Beyin konumu işlemi yürütülüyor…", "busy")
        self.ctx.call_action(self, "deeppanda_native_brain", action, payload, on_done=done, on_error=failed)

    def refresh_brain_location(self, quiet: bool = False) -> None:
        if self._brain_loc_busy:
            return
        api_url = self.current().api_url

        def fetch() -> dict[str, Any]:
            client = ApiClient(api_url, 8)
            return client.action("deeppanda_native_brain", "get_brain_location", {})

        def done(res: dict[str, Any]) -> None:
            self._apply_brain_location_view(res)
            active_dir = str(res.get("active_brain_dir") or "")
            self.brain_loc_status.set(f"Aktif beyin konumu: {active_dir}", "ok")

        def failed(error: Exception) -> None:
            if not quiet:
                self.brain_loc_status.set(error_text(error), "error")

        if not quiet:
            self.brain_loc_status.set("Beyin ve öğrenme konumu sorgulanıyor…", "busy")
        run_background(fetch, done, failed)

    def save_brain_location(self) -> None:
        if self._brain_loc_busy:
            return
        target_dir = self.brain_dir_edit.text().strip()
        if not target_dir:
            self.brain_loc_status.set("Kaydetmek için geçerli bir öğrenme/beyin klasörü girin veya seçin.", "warn")
            return
        gpu_py = self.brain_python_edit.text().strip()
        copy_flag = self.brain_copy_existing.isChecked()
        if not confirm(
            self,
            "Öğrenme ve Yönetici Beyin konumu bu kullanıcı için güncellensin mi?",
            details=(
                f"Yeni klasör: {target_dir}\n"
                f"GPU Python: {gpu_py or 'Otomatik algıla'}\n"
                f"Mevcut dosyaları kopyala: {'Evet' if copy_flag else 'Hayır'}\n"
                "Bu ayar yalnızca bu bilgisayardaki kullanıcı profilinizde saklanır."
            ),
        ):
            return

        def saved(res: dict[str, Any]) -> None:
            self._apply_brain_location_view(res)
            copied = res.get("copied_files_count", 0)
            extra = f" ({copied} dosya kopyalandı)" if copied else ""
            self.brain_loc_status.set(
                f"Beyin konumu bağlandı: {res.get('active_brain_dir')}{extra}",
                "ok",
            )

        self._brain_loc_call(
            "set_brain_location",
            {
                "approved": True,
                "brain_dir": target_dir,
                "gpu_python": gpu_py,
                "copy_existing": copy_flag,
            },
            saved,
        )

    def reset_brain_location(self) -> None:
        if self._brain_loc_busy:
            return
        if not confirm(
            self,
            "Özel beyin konumu kaldırılıp standart sabit varsayılan alana dönülsün mü?",
            details="Özel klasördeki dosyalarınız silinmez; yalnızca aktif öğrenme yolu sabit varsayılan alana döner.",
        ):
            return

        def reset_done(res: dict[str, Any]) -> None:
            self._apply_brain_location_view(res)
            self.brain_loc_status.set(
                f"Sabit varsayılan alana dönüldü: {res.get('active_brain_dir')}",
                "info",
            )

        self._brain_loc_call("reset_brain_location", {"approved": True}, reset_done)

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

    @staticmethod
    def _native_msix_package_path() -> Path | None:
        import os

        if os.name != "nt":
            return None
        try:
            import ctypes

            length = ctypes.c_uint32(0)
            rc = ctypes.windll.kernel32.GetCurrentPackagePath(ctypes.byref(length), None)
            if rc != 122 or length.value == 0 or length.value > 1024:
                return None
            buf = ctypes.create_unicode_buffer(length.value)
            if ctypes.windll.kernel32.GetCurrentPackagePath(ctypes.byref(length), buf) == 0 and buf.value:
                return Path(buf.value)
        except (AttributeError, OSError):
            return None
        return None

    def purchase_ms_store_addon(self) -> None:
        if self._license_busy:
            return
        store_id = str(self.store_addon_combo.currentData() or "9NBJQ56CPMLR")
        pkg_path = self._native_msix_package_path()
        launcher = (pkg_path / "DeepPanda-StoreLauncher.exe") if pkg_path else None
        if launcher is None or not launcher.is_file():
            self.ctx.open_url("https://apps.microsoft.com/detail/9ND83RZ2W84R")
            self.license_status.set(
                f"Microsoft Store eklenti satın alımı (Store ID: {store_id}) yalnızca Store MSIX sürümünde doğrudan açılır; tarayıcıda Store sayfası açıldı.",
                "info",
            )
            return

        self._license_busy = True
        for b in self._license_buttons:
            b.setEnabled(False)
        self.license_status.set(f"Microsoft Store ödeme penceresi açılıyor ({store_id})…", "busy")

        def run_purchase() -> dict[str, Any]:
            import json
            import subprocess

            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [str(launcher), "--purchase-addon", store_id],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
                creationflags=flags,
            )
            raw = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "{}"
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = {"ok": False, "status": "InvalidOutput", "error": raw}
            return parsed if isinstance(parsed, dict) else {"ok": False}

        def done(res: dict[str, Any]) -> None:
            self._license_busy = False
            for b in self._license_buttons:
                b.setEnabled(True)
            status = str(res.get("status") or "Unknown")
            if res.get("ok"):
                self.license_status.set(f"Microsoft Store satın alımı tamamlandı ({status} / {store_id}).", "ok")
                self.refresh_license_status(quiet=True)
            else:
                err = str(res.get("error") or status)
                self.license_status.set(f"Microsoft Store satın alımı tamamlanamadı ({status}): {err}", "warn")

        def failed(error: Exception) -> None:
            self._license_busy = False
            for b in self._license_buttons:
                b.setEnabled(True)
            self.license_status.set(error_text(error), "error")

        run_background(run_purchase, done, failed)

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
            "biennial": "2 Yıllık Lisans",
            "2year": "2 Yıllık Lisans",
            "triennial": "3 Yıllık Pro Lisans",
            "3year": "3 Yıllık Pro Lisans",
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
        if status_data.get("container_format") == "DPENC1":
            u_cnt = status_data.get("dplic_used_count", status_data.get("bound_devices_count", 1))
            u_max = status_data.get("dplic_max_devices", status_data.get("max_devices", 1))
            parts.append(f".dplic: KULLANILDI ({u_cnt}/{u_max} cihaz)")
        if isinstance(quota_data, dict) and "monthly_limit" in quota_data:
            used = quota_data.get("used_requests", 0)
            limit = quota_data.get("monthly_limit", 0)
            daily_u = quota_data.get("daily_used", 0)
            daily_l = quota_data.get("daily_limit")
            devs = len(quota_data.get("devices") or [])
            max_devs = quota_data.get("max_devices", 1)
            q_str = f"Aylık kota: {used}/{limit}"
            if isinstance(daily_l, int):
                q_str += f" · Günlük: {daily_u}/{daily_l}"
            parts.append(f"{q_str} · Cihaz: {devs}/{max_devs}")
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

    def activate_dplic_license_file(self) -> None:
        if self._license_busy:
            return
        from PySide6.QtWidgets import QFileDialog

        file_path, _ = QFileDialog.getOpenFileName(
            self, "Şifreli DeepPanda Lisans Dosyası (.dplic) Seç", "", "DeepPanda Lisans (*.dplic);;Tüm Dosyalar (*)"
        )
        if not file_path:
            return
        if not confirm(
            self,
            "Seçilen şifreli .dplic dosyası etkinleştirilsin mi?",
            details="Dosya AES-256-GCM + Ed25519 ile doğrulanır, bu kurulum kimliğine bağlanır ve içine KULLANILDI / cihaz sayısı damgası yazılır.",
        ):
            return

        def activated(res: dict[str, Any]) -> None:
            ok = bool(res.get("active"))
            self._apply_license_view(res)
            msg = str(res.get("message") or ("Şifreli .dplic lisansı etkinleştirildi." if ok else "Lisans dosyası etkinleştirilemedi."))
            if ok:
                self.refresh_license_status(quiet=True)
            self.license_status.set(msg, "ok" if ok else "error")

        self._license_call("activate_file", {"license_file_path": file_path, "approved": True}, activated)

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

    # ------------------------------------------------------------------
    # In-App Update Control Area Actions
    # ------------------------------------------------------------------
    def _set_update_busy(self, busy: bool) -> None:
        self._update_busy = busy
        for b in self._update_buttons:
            if b is self.install_staged_update_btn:
                b.setEnabled((not busy) and bool(self._staged_update_path))
            else:
                b.setEnabled(not busy)

    def _apply_update_check_result(self, res: dict[str, Any]) -> None:
        if not res.get("checked", True):
            self.app_update_status.set(f"Güncelleme denetlenemedi: {res.get('error', 'çevrimdışı')}", "warn")
            return
        cur = str(res.get("current_version") or "2.1.8")
        latest = str(res.get("latest_version") or cur)
        src = str(res.get("source") or "-")
        avail = bool(res.get("update_available"))
        self.app_update_summary.setText(
            f"Mevcut: v{cur}  ·  Son Yayın: v{latest} ({src})  ·  "
            f"{'YENİ SÜRÜM MEVCUT' if avail else 'Güncel ✓'}"
        )
        notes = str(res.get("release_notes") or "").strip()
        dl_url = str(res.get("download_url") or "-")
        sha_url = str(res.get("sha256_url") or "-")
        self.app_update_notes.setPlainText(
            f"İndirme: {dl_url}\nSHA-256: {sha_url}\n\n{notes[:900]}".strip()
        )
        self.app_update_status.set(
            f"Yeni sürüm bulundu: v{latest}! 'Güncellemeyi indir ve SHA-256 doğrula' ile alabilirsiniz."
            if avail
            else f"DeepPanda AI güncel (v{cur}).",
            "warn" if avail else "ok",
        )

    def check_app_updates(self) -> None:
        if self._update_busy:
            return
        self._set_update_busy(True)
        self.app_update_status.set("GitHub, Yandex Disk ve Portal üzerinden sürüm kontrol ediliyor…", "busy")

        def done(res: dict[str, Any]) -> None:
            self._set_update_busy(False)
            self._apply_update_check_result(res)

        def failed(err: Exception) -> None:
            self._set_update_busy(False)
            self.app_update_status.set(error_text(err), "error")

        self.ctx.call_action(self, "updater", "check_public_release", {}, on_done=done, on_error=failed)

    def _run_startup_script(self, action: str, target: str = "ServicesOnly") -> None:
        import os
        import subprocess

        if os.name != "nt":
            self.app_update_status.set("Windows başlangıç kaydı yalnızca Windows üzerinde desteklenir.", "warn")
            return
        from desktop.config import PROJECT_ROOT

        script = PROJECT_ROOT / "packaging" / "windows" / "Manage-SigningAndStartup.ps1"
        if not script.is_file():
            self.app_update_status.set(f"Başlatma betiği bulunamadı: {script}", "warn")
            return
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def worker() -> str:
            cmd = [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Action",
                action,
                "-StartupTarget",
                target,
                "-RootPath",
                str(PROJECT_ROOT),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False, creationflags=flags)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or f"Exit {proc.returncode}").strip())
            return proc.stdout.strip()

        def done(_out: str) -> None:
            msg = (
                f"Windows otomatik başlatma etkinleştirildi ({target})."
                if action == "EnableStartup"
                else "Windows otomatik başlatma devre dışı bırakıldı."
            )
            self.app_update_status.set(msg, "ok" if action == "EnableStartup" else "info")

        run_background(worker, done, lambda e: self.app_update_status.set(error_text(e), "error"))

    def enable_windows_startup(self) -> None:
        target = str(self.startup_target_combo.currentData() or "ServicesOnly")
        self._run_startup_script("EnableStartup", target)

    def disable_windows_startup(self) -> None:
        self._run_startup_script("DisableStartup")

    def download_public_update(self) -> None:
        if self._update_busy:
            return
        if not confirm(
            self,
            "En son DeepPanda AI kurulum paketi SHA-256 doğrulamalı olarak indirilsin mi?",
            details="Kurucu yalnızca HTTPS GitHub Releases kaynağından indirilip .sha256 dosyasıyla bit-birebir doğrulanır ve staged-updates klasörüne alınır.",
        ):
            return
        self._set_update_busy(True)
        self.app_update_status.set("Kurucu indiriliyor ve SHA-256 bütünlüğü doğrulanıyor…", "busy")

        def done(res: dict[str, Any]) -> None:
            self._staged_update_path = str(res.get("staged_installer_path") or "")
            self._staged_update_sha = str(res.get("sha256") or "")
            self._set_update_busy(False)
            ver = str(res.get("version") or "?")
            sz = int(res.get("size_bytes") or 0)
            self.app_update_summary.setText(
                f"Hazırlandı: v{ver} ({sz:,} B)  ·  SHA-256 Doğrulandı ✓".replace(",", ".")
            )
            self.app_update_notes.setPlainText(
                f"Dosya : {self._staged_update_path}\n"
                f"SHA256: {self._staged_update_sha}\n"
                f"Komut : {res.get('silent_upgrade_command', '')}"
            )
            self.app_update_status.set(
                f"v{ver} doğrulandı ve kuruluma hazır! 'İndirilen Güncellemeyi Kur (/quiet)' düğmesine basabilirsiniz.",
                "ok",
            )

        def failed(err: Exception) -> None:
            self._set_update_busy(False)
            self.app_update_status.set(error_text(err), "error")

        self.ctx.call_action(self, "updater", "download_public_update", {"approved": True}, on_done=done, on_error=failed)

    def install_staged_update(self) -> None:
        if self._update_busy or not self._staged_update_path:
            return
        if not confirm(
            self,
            "Doğrulanan güncelleme kurulumu başlatılsın mı?",
            details=f"Kurucu: {self._staged_update_path}\nSessiz güncelleme (/quiet) başlatılır ve çalışan bileşenler güncellenir.",
        ):
            return
        self._set_update_busy(True)
        self.app_update_status.set("Güncelleme kurulumu başlatılıyor…", "busy")

        def done(res: dict[str, Any]) -> None:
            self._set_update_busy(False)
            launched = bool(res.get("launched"))
            pid = res.get("pid", 0)
            self.app_update_status.set(
                f"Güncelleme kurulumu arka planda başlatıldı (PID: {pid}). Kısa süre içinde yeni sürüme geçecektir."
                if launched
                else "Kurucu doğrulandı (başlatma ortamı yanıtı alındı).",
                "ok",
            )

        def failed(err: Exception) -> None:
            self._set_update_busy(False)
            self.app_update_status.set(error_text(err), "error")

        self.ctx.call_action(
            self,
            "updater",
            "apply_staged_update",
            {
                "approved": True,
                "staged_installer_path": self._staged_update_path,
                "expected_sha256": self._staged_update_sha,
                "quiet": True,
            },
            on_done=done,
            on_error=failed,
        )

    def open_update_wizard_dialog(self) -> None:
        from desktop.wizard_onboarding import OnboardingAndUpdateDialog

        dlg = OnboardingAndUpdateDialog(self.ctx, self)
        dlg.exec()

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
        self.auto_check_updates_cb.setChecked(bool(getattr(settings, "auto_check_updates", True)))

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
            auto_check_updates=self.auto_check_updates_cb.isChecked(),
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
