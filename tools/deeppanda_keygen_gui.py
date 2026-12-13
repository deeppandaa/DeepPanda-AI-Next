"""DeepPanda AI Next — Ayrıntılı VANA1 Ed25519 Lisans Üretim ve Yönetim Stüdyosu (Tekil GUI + CLI)."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
for _cand in (str(BACKEND_DIR), str(ROOT_DIR)):
    if _cand not in sys.path:
        sys.path.insert(0, _cand)

from app.plugins.licensing import LicensingPlugin  # noqa: E402

from desktop.app import STYLE  # noqa: E402
from desktop.config import Settings  # noqa: E402
from tools.deeppanda_keygen import (  # noqa: E402
    DEFAULT_KEYS_DIR,
    PLAN_DURATIONS,
    UNIVERSAL_MACHINE_ID,
    generate_keypair,
    issue_license,
    load_private_key,
    normalize_machine_id,
    transfer_license,
    unwrap_dplic_container,
    verify_license_string,
    wrap_dplic_container,
)
from tools.deeppanda_keygen import (  # noqa: E402
    main as cli_main,
)

LEDGER_PATH = DEFAULT_KEYS_DIR / "issued_licenses.json"

PLAN_META: dict[str, dict[str, Any]] = {
    "monthly": {"tr": "Aylık Lisans", "days": 30, "quota": 5_000, "daily": 500, "total": 5_000, "devices": 2},
    "quarterly": {"tr": "3 Aylık Lisans", "days": 90, "quota": 20_000, "daily": 1_500, "total": 60_000, "devices": 3},
    "annual": {"tr": "Yıllık Lisans", "days": 365, "quota": 100_000, "daily": 5_000, "total": 1_200_000, "devices": 5},
    "2year": {"tr": "2 Yıllık Lisans (730 Gün)", "days": 730, "quota": 500_000, "daily": 25_000, "total": 12_000_000, "devices": 10},
    "3year": {"tr": "3 Yıllık Pro Lisans (1095 Gün)", "days": 1095, "quota": 1_000_000, "daily": 50_000, "total": 36_000_000, "devices": 10},
    "lifetime": {"tr": "Ömür Boyu Lisans", "days": 36_500, "quota": 1_000_000, "daily": 50_000, "total": None, "devices": 10},
}


def _local_api_base() -> str:
    try:
        url = str(Settings.load().api_url or "").strip().rstrip("/")
        if url:
            return url
    except (OSError, ValueError, TypeError):
        return "http://127.0.0.1:8787"
    return "http://127.0.0.1:8787"


def _unwrap_api_json(resp: httpx.Response) -> dict[str, Any]:
    data = resp.json()
    if isinstance(data, dict):
        nested = data.get("result")
        return nested if isinstance(nested, dict) else data
    return {}


def _mono(size: int = 9) -> QFont:
    font = QFont("Cascadia Mono")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


def _fmt_ts(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"


def _format_hyphenated_id(hex64: str) -> str:
    cleaned = hex64.replace("-", "").replace(" ", "").strip().upper()
    return "-".join(cleaned[i : i + 4] for i in range(0, len(cleaned), 4))


def _active_public_key_b64() -> str:
    b64_file = DEFAULT_KEYS_DIR / "license_public_key.b64"
    if b64_file.is_file():
        return b64_file.read_text(encoding="utf-8").strip()
    pem_file = DEFAULT_KEYS_DIR / "license_public_key.pem"
    if pem_file.is_file():
        from cryptography.hazmat.primitives import serialization

        pub = serialization.load_pem_public_key(pem_file.read_bytes())
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)  # type: ignore[attr-defined]
        return base64.b64encode(raw).decode("ascii")
    try:
        from cryptography.hazmat.primitives import serialization

        priv = load_private_key()
        raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return base64.b64encode(raw).decode("ascii")
    except Exception:  # noqa: BLE001
        return LicensingPlugin.PUBLIC_KEY_B64


def _load_ledger() -> list[dict[str, Any]]:
    if not LEDGER_PATH.is_file():
        return []
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_ledger(records: list[dict[str, Any]]) -> None:
    DEFAULT_KEYS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LEDGER_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(LEDGER_PATH)


def _append_ledger_entry(entry: dict[str, Any]) -> None:
    records = _load_ledger()
    records.insert(0, entry)
    _save_ledger(records[:2_000])


def _delivery_certificate_text(entry: dict[str, Any]) -> str:
    meta = PLAN_META.get(str(entry.get("plan", "")), {"tr": entry.get("plan"), "quota": "-", "daily": "-", "total": None, "devices": "-"})
    monthly_l = entry.get("monthly_limit", meta.get("quota", "-"))
    daily_l = entry.get("daily_limit", meta.get("daily", "-"))
    total_l = entry.get("total_limit", meta.get("total"))
    devices_l = entry.get("max_devices", meta.get("devices", "-"))
    total_txt = "Sınırsız (Ömür Boyu)" if total_l is None else f"{total_l} toplam istek"
    return (
        "====================================================================\n"
        "              DEEPPANDA AI NEXT — LİSANS TESLİM BELGESİ             \n"
        "====================================================================\n"
        f"Lisans Kimliği (ID) : {entry.get('license_id')}\n"
        f"Müşteri / Kurum     : {entry.get('customer')}\n"
        f"Sipariş / Kanal     : {entry.get('channel', '-')} {entry.get('order_ref', '')}".rstrip()
        + "\n"
        f"Lisans Planı        : {meta['tr']} ({entry.get('plan')})\n"
        f"Çevrimdışı Takip    : {monthly_l} istek/ay · {daily_l} istek/gün · {total_txt} · Maks {devices_l} cihaz\n"
        f"Başlangıç Tarihi    : {_fmt_ts(entry.get('issued_at'))}\n"
        f"Bitiş Tarihi        : {_fmt_ts(entry.get('expires_at'))} ({entry.get('days')} gün)\n"
        f"Kurulum Kimliği     : {_format_hyphenated_id(str(entry.get('machine_id', '')))}\n"
        "--------------------------------------------------------------------\n"
        "VANA1 LİSANS ANAHTARI:\n\n"
        f"{entry.get('license_key')}\n\n"
        "--------------------------------------------------------------------\n"
        "ETKİNLEŞTİRME ADIMLARI:\n"
        "1. DeepPanda Kontrol Merkezi (Qt) uygulamasını açın -> sol menüden '⚙ Ayarlar' sekmesine gidin.\n"
        "2. En üstteki 'LİSANS, KOTA VE KURULUM KİMLİĞİ (VANA1)' kartındaki kutuya yukarıdaki\n"
        "   VANA1 anahtarını yapıştırıp 'Lisansı etkinleştir' düğmesine tıklayın.\n"
        "   (Alternatif olarak Web Müşteri Portalı: http://127.0.0.1:8788/portal.html)\n"
        "====================================================================\n"
    )


class KeygenWindow(QMainWindow):
    """Comprehensive 5-tab VANA1 Admin License Studio."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DeepPanda · Lisans Üretim ve Yönetim Stüdyosu (VANA1 Admin)")
        self.resize(1080, 740)
        self._last_issued_entry: dict[str, Any] | None = None
        self._last_transferred_key: str = ""
        self._batch_results: list[dict[str, Any]] = []

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(10)

        # Studio Top Banner
        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("DeepPanda VANA1 Lisans Üretim ve Yönetim Stüdyosu")
        title.setObjectName("formTitle")
        subtitle = QLabel(
            "Ed25519 çevrimdışı imzalama · Özel süre ve kota planlama · Toplu CSV üretimi · "
            "Kriptografik doğrulama · Yerel lisans kayıt defteri"
        )
        subtitle.setObjectName("hint")
        subtitle.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col, 1)

        self.key_badge = QLabel()
        self.key_badge.setObjectName("status")
        self.key_badge.setWordWrap(True)
        header.addWidget(self.key_badge)
        outer.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        for tab_widget, tab_label in (
            (self._build_single_tab(), "✦ Tekil Üret"),
            (self._build_batch_tab(), "⊞ Toplu CSV"),
            (self._build_transfer_tab(), "⇄ Cihaz Transferi"),
            (self._build_inspector_tab(), "🔍 Çözümleyici"),
            (self._build_ledger_tab(), "▤ Lisans Defteri"),
            (self._build_keypair_tab(), "🔐 Anahtar & Sunucu"),
        ):
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(tab_widget)
            self.tabs.addTab(sc, tab_label)
        outer.addWidget(self.tabs, 1)

        self.footer_status = QLabel("Hazır.")
        self.footer_status.setObjectName("hint")
        self.footer_status.setWordWrap(True)
        outer.addWidget(self.footer_status)

        self._refresh_keypair_status()
        self.fetch_local_installation_id(silent=True)
        self._on_plan_changed()
        self._reload_ledger_table()

    # =========================================================================
    # TAB 1: SINGLE DETAILED LICENSE GENERATOR
    # =========================================================================
    def _build_single_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left form card
        form_card = QFrame()
        form_card.setObjectName("card")
        form_lay = QVBoxLayout(form_card)
        form_lay.setContentsMargins(16, 14, 16, 14)
        form_lay.setSpacing(10)

        sec1 = QLabel("MÜŞTERİ, CİHAZ VE PLAN PARAMETRELERİ")
        sec1.setObjectName("groupLabel")
        form_lay.addWidget(sec1)

        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setHorizontalSpacing(14)

        mid_wrap = QWidget()
        mid_row = QHBoxLayout(mid_wrap)
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(6)
        self.machine_id_edit = QLineEdit()
        self.machine_id_edit.setFont(_mono())
        self.machine_id_edit.setPlaceholderText("64 haneli HEX Kurulum Kimliği (XXXX-XXXX-...)")
        self.machine_id_edit.textChanged.connect(self._validate_machine_id_live)
        btn_local_id = QPushButton("Bu PC")
        btn_local_id.setToolTip("Bu bilgisayardaki DeepPanda kurulum kimliğini otomatik çek")
        btn_local_id.clicked.connect(lambda: self.fetch_local_installation_id(silent=False))
        btn_paste_id = QPushButton("Yapıştır")
        btn_paste_id.setToolTip("Panodaki kurulum kimliğini yapıştır ve biçimlendir")
        btn_paste_id.clicked.connect(self._paste_and_format_machine_id)
        mid_row.addWidget(self.machine_id_edit, 1)
        mid_row.addWidget(btn_local_id)
        mid_row.addWidget(btn_paste_id)

        self.universal_chk = QCheckBox("Evrensel Anahtar (Docker + Standalone)")
        self.universal_chk.setToolTip(
            "İşaretlenirse Ed25519 imzalı 0000…0000 evrensel anahtar üretilir; hem Docker hem Windows kurulumlarında çalışır."
        )
        self.universal_chk.toggled.connect(self._on_universal_toggled)

        self.mid_validation_lbl = QLabel("Kurulum kimliği bekleniyor…")
        self.mid_validation_lbl.setObjectName("hint")
        self.mid_validation_lbl.setWordWrap(True)

        self.customer_edit = QLineEdit()
        self.customer_edit.setPlaceholderText("Örn: Ahmet Yılmaz · ahmet@firma.com")

        chan_wrap = QWidget()
        chan_row = QHBoxLayout(chan_wrap)
        chan_row.setContentsMargins(0, 0, 0, 0)
        chan_row.setSpacing(6)
        self.channel_box = QComboBox()
        for ch in ("Shopier", "Gumroad", "Kurumsal / Fatura", "Manuel / Doğrudan", "Test / Demo"):
            self.channel_box.addItem(ch, ch)
        self.order_ref_edit = QLineEdit()
        self.order_ref_edit.setPlaceholderText("Sipariş / Fatura No (isteğe bağlı)")
        chan_row.addWidget(self.channel_box)
        chan_row.addWidget(self.order_ref_edit, 1)

        lid_wrap = QWidget()
        lid_row = QHBoxLayout(lid_wrap)
        lid_row.setContentsMargins(0, 0, 0, 0)
        lid_row.setSpacing(6)
        self.license_id_edit = QLineEdit(f"dp-{uuid.uuid4().hex[:12]}")
        self.license_id_edit.setFont(_mono())
        btn_new_lid = QPushButton("Yeni ID")
        btn_new_lid.clicked.connect(lambda: self.license_id_edit.setText(f"dp-{uuid.uuid4().hex[:12]}"))
        lid_row.addWidget(self.license_id_edit, 1)
        lid_row.addWidget(btn_new_lid)

        self.plan_box = QComboBox()
        for key, meta in PLAN_META.items():
            self.plan_box.addItem(
                f"{meta['tr']} ({key}) — {meta['quota']:,} istek/ay · {meta['devices']} cihaz".replace(",", "."),
                key,
            )
        self.plan_box.setCurrentIndex(2)  # annual
        self.plan_box.currentIndexChanged.connect(self._on_plan_changed)

        self.days_spin = QSpinBox()
        self.days_spin.setRange(1, 36_500)
        self.days_spin.setSuffix(" gün")
        self.days_spin.valueChanged.connect(self._update_plan_preview)

        limits_wrap = QWidget()
        limits_row = QHBoxLayout(limits_wrap)
        limits_row.setContentsMargins(0, 0, 0, 0)
        limits_row.setSpacing(6)
        self.monthly_limit_spin = QSpinBox()
        self.monthly_limit_spin.setRange(10, 100_000_000)
        self.monthly_limit_spin.setSuffix(" /ay")
        self.daily_limit_spin = QSpinBox()
        self.daily_limit_spin.setRange(5, 10_000_000)
        self.daily_limit_spin.setSuffix(" /gün")
        self.devices_spin = QSpinBox()
        self.devices_spin.setRange(1, 500)
        self.devices_spin.setSuffix(" cihaz")
        self.monthly_limit_spin.valueChanged.connect(self._update_plan_preview)
        self.daily_limit_spin.valueChanged.connect(self._update_plan_preview)
        self.devices_spin.valueChanged.connect(self._update_plan_preview)
        limits_row.addWidget(self.monthly_limit_spin, 1)
        limits_row.addWidget(self.daily_limit_spin, 1)
        limits_row.addWidget(self.devices_spin)

        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Yönetici defteri notu (yalnızca yerel deftere kaydedilir)")

        form.addRow("Kurulum kimliği *", mid_wrap)
        form.addRow("Evrensel kip", self.universal_chk)
        form.addRow("Kimlik kontrolü", self.mid_validation_lbl)
        form.addRow("Müşteri / Kurum *", self.customer_edit)
        form.addRow("Satış kanalı / Ref", chan_wrap)
        form.addRow("Lisans ID", lid_wrap)
        form.addRow("Lisans planı", self.plan_box)
        form.addRow("Geçerlilik süresi", self.days_spin)
        form.addRow("İmzalı takip sınırı", limits_wrap)
        form.addRow("Yönetici notu", self.notes_edit)
        form_lay.addLayout(form)

        self.plan_preview_box = QLabel()
        self.plan_preview_box.setObjectName("hint")
        self.plan_preview_box.setWordWrap(True)
        form_lay.addWidget(self.plan_preview_box)

        btn_grid = QGridLayout()
        btn_grid.setSpacing(8)
        gen_btn = QPushButton("VANA1 Lisans Anahtarı Üret")
        gen_btn.setObjectName("primary")
        gen_btn.clicked.connect(self.generate_single_license)
        copy_btn = QPushButton("Anahtarı Kopyala")
        copy_btn.clicked.connect(self.copy_single_key)
        cert_btn = QPushButton("Teslim Belgesi Kaydet (.txt)")
        cert_btn.clicked.connect(self.export_delivery_certificate)
        dplic_btn = QPushButton("📄 Şifreli .dplic Kaydet")
        dplic_btn.clicked.connect(self.export_single_dplic)
        act_btn = QPushButton("Bu PC'de Etkinleştir")
        act_btn.clicked.connect(self.activate_on_local_api)
        btn_grid.addWidget(gen_btn, 0, 0)
        btn_grid.addWidget(copy_btn, 0, 1)
        btn_grid.addWidget(cert_btn, 1, 0)
        btn_grid.addWidget(dplic_btn, 1, 1)
        btn_grid.addWidget(act_btn, 2, 0, 1, 2)
        form_lay.addLayout(btn_grid)
        form_lay.addStretch(1)

        # Right output card
        out_card = QFrame()
        out_card.setObjectName("card")
        out_lay = QVBoxLayout(out_card)
        out_lay.setContentsMargins(16, 14, 16, 14)
        out_lay.setSpacing(8)

        lbl_tok = QLabel("ÜRETİLEN VANA1 LİSANS ANAHTARI")
        lbl_tok.setObjectName("groupLabel")
        out_lay.addWidget(lbl_tok)
        self.output_box = QPlainTextEdit()
        self.output_box.setFont(_mono())
        self.output_box.setPlaceholderText("Üretilen VANA1.<payload>.<imza> anahtarı burada görünür…")
        self.output_box.setMaximumHeight(135)
        out_lay.addWidget(self.output_box)

        lbl_prev = QLabel("ÇÖZÜMLENMİŞ KRİPTOGRAFİK YÜK & TESLİM ÖZETİ")
        lbl_prev.setObjectName("groupLabel")
        out_lay.addWidget(lbl_prev)
        self.single_preview_box = QPlainTextEdit()
        self.single_preview_box.setReadOnly(True)
        self.single_preview_box.setFont(_mono())
        self.single_preview_box.setPlaceholderText("İmza doğrulaması ve müşteri teslim belgesi önizlemesi…")
        out_lay.addWidget(self.single_preview_box, 1)

        splitter.addWidget(form_card)
        splitter.addWidget(out_card)
        splitter.setSizes([520, 520])
        lay.addWidget(splitter, 1)
        return page

    # =========================================================================
    # TAB 2: BATCH CSV GENERATOR
    # =========================================================================
    def _build_batch_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        hint = QLabel(
            "Her satıra  kurulum_kimligi, musteri_adi, plan, gun  biçiminde kayıt girin "
            "(plan ve gün boş bırakılırsa varsayılan 'annual' kullanılır). Üretilen tüm anahtarlar "
            "otomatik olarak Lisans Defteri'ne de kaydedilir."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        bar = QHBoxLayout()
        import_btn = QPushButton("CSV Dosyasından Yükle…")
        import_btn.clicked.connect(self.import_batch_csv)
        sample_btn = QPushButton("Örnek Satır Ekle")
        sample_btn.clicked.connect(self._insert_batch_sample)
        run_btn = QPushButton("Toplu VANA1 Üret")
        run_btn.setObjectName("primary")
        run_btn.clicked.connect(self.run_batch_generation)
        export_btn = QPushButton("Sonuçları CSV Kaydet…")
        export_btn.clicked.connect(self.export_batch_csv)
        bar.addWidget(import_btn)
        bar.addWidget(sample_btn)
        bar.addWidget(run_btn)
        bar.addWidget(export_btn)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.batch_input = QPlainTextEdit()
        self.batch_input.setFont(_mono())
        self.batch_input.setPlaceholderText(
            "ABCD1234...64HEX..., Firma A (info@firmaa.com), annual, 365\n"
            "EF567890...64HEX..., Firma B (teknik@firmab.com), monthly, 30"
        )
        self.batch_input.setMaximumHeight(170)
        lay.addWidget(self.batch_input)

        self.batch_table = QTableWidget(0, 5)
        self.batch_table.setHorizontalHeaderLabels(["Durum", "Müşteri", "Plan / Gün", "Lisans ID", "VANA1 Anahtarı"])
        self.batch_table.verticalHeader().hide()
        self.batch_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.batch_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.batch_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.batch_table, 1)
        return page

    # =========================================================================
    # TAB 3: KEY INSPECTOR & VERIFIER
    # =========================================================================
    def _build_inspector_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        lbl = QLabel("DOĞRULANACAK VANA1 LİSANS ANAHTARI")
        lbl.setObjectName("groupLabel")
        lay.addWidget(lbl)

        self.inspect_input = QPlainTextEdit()
        self.inspect_input.setFont(_mono())
        self.inspect_input.setMaximumHeight(100)
        self.inspect_input.setPlaceholderText("İmzasını ve içeriğini incelemek istediğiniz VANA1.<payload>.<imza> anahtarını yapıştırın…")
        lay.addWidget(self.inspect_input)

        row = QHBoxLayout()
        btn_verify = QPushButton("İmzayı ve Alanları Çözümle")
        btn_verify.setObjectName("primary")
        btn_verify.clicked.connect(self.inspect_key_action)
        btn_paste = QPushButton("Panodan Yapıştır ve Çözümle")
        btn_paste.clicked.connect(
            lambda: (self.inspect_input.setPlainText(QApplication.clipboard().text().strip()), self.inspect_key_action())
        )
        btn_load_dplic = QPushButton("📄 .dplic Dosyası Aç ve Çözümle")
        btn_load_dplic.clicked.connect(self.inspect_dplic_file_action)
        row.addWidget(btn_verify)
        row.addWidget(btn_paste)
        row.addWidget(btn_load_dplic)
        row.addStretch(1)
        lay.addLayout(row)

        self.inspect_output = QPlainTextEdit()
        self.inspect_output.setReadOnly(True)
        self.inspect_output.setFont(_mono())
        self.inspect_output.setPlaceholderText("Ed25519 kriptografik doğrulama raporu burada gösterilir…")
        lay.addWidget(self.inspect_output, 1)
        return page

    # =========================================================================
    # TAB 4: ISSUED LICENSE LEDGER
    # =========================================================================
    def _build_ledger_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        self.ledger_search = QLineEdit()
        self.ledger_search.setPlaceholderText("Müşteri, Lisans ID, sipariş no, plan veya kurulum kimliği ara…")
        self.ledger_search.textChanged.connect(self._reload_ledger_table)
        btn_copy = QPushButton("Seçili Anahtarı Kopyala")
        btn_copy.setObjectName("primary")
        btn_copy.clicked.connect(self.copy_selected_ledger_key)
        btn_cert = QPushButton("Teslim Belgesi Kaydet")
        btn_cert.clicked.connect(self.export_selected_ledger_cert)
        btn_csv = QPushButton("Tüm Defteri CSV Aktar")
        btn_csv.clicked.connect(self.export_ledger_csv)
        btn_del = QPushButton("Seçili Kaydı Sil")
        btn_del.clicked.connect(self.delete_selected_ledger_entry)
        bar.addWidget(self.ledger_search, 1)
        bar.addWidget(btn_copy)
        bar.addWidget(btn_cert)
        bar.addWidget(btn_csv)
        bar.addWidget(btn_del)
        lay.addLayout(bar)

        self.ledger_table = QTableWidget(0, 7)
        self.ledger_table.setHorizontalHeaderLabels(
            ["Üretim Tarihi", "Lisans ID", "Müşteri", "Kanal / Ref", "Plan", "Bitiş Tarihi", "Kurulum Kimliği"]
        )
        self.ledger_table.verticalHeader().hide()
        self.ledger_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ledger_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ledger_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ledger_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.ledger_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.ledger_table, 1)
        return page

    # =========================================================================
    # TAB 5: ED25519 KEYPAIR & LOCAL SERVER STATUS
    # =========================================================================
    def _build_keypair_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        key_card = QFrame()
        key_card.setObjectName("card")
        key_lay = QVBoxLayout(key_card)
        key_lay.setContentsMargins(16, 14, 16, 14)
        key_lay.setSpacing(8)
        lbl1 = QLabel("ED25519 KRİPTOGRAFİK İMZA ANAHTARI (tools/license_admin)")
        lbl1.setObjectName("groupLabel")
        key_lay.addWidget(lbl1)

        self.keypair_details = QPlainTextEdit()
        self.keypair_details.setReadOnly(True)
        self.keypair_details.setFont(_mono())
        self.keypair_details.setMaximumHeight(170)
        key_lay.addWidget(self.keypair_details)

        k_btns = QHBoxLayout()
        btn_refresh_k = QPushButton("Anahtar Durumunu Yenile")
        btn_refresh_k.clicked.connect(self._refresh_keypair_status)
        btn_copy_pub = QPushButton("PUBLIC_KEY_B64 Kopyala")
        btn_copy_pub.clicked.connect(lambda: QApplication.clipboard().setText(_active_public_key_b64()))
        btn_init = QPushButton("Yeni Ed25519 Anahtar Çifti Üret (Dikkat)")
        btn_init.clicked.connect(self.ensure_keys_dialog)
        k_btns.addWidget(btn_refresh_k)
        k_btns.addWidget(btn_copy_pub)
        k_btns.addWidget(btn_init)
        k_btns.addStretch(1)
        key_lay.addLayout(k_btns)
        lay.addWidget(key_card)

        srv_card = QFrame()
        srv_card.setObjectName("card")
        srv_lay = QVBoxLayout(srv_card)
        srv_lay.setContentsMargins(16, 14, 16, 14)
        srv_lay.setSpacing(8)
        lbl2 = QLabel("YEREL DEEPPANDA API (127.0.0.1:8787) AKTİF LİSANS & KOTA DURUMU")
        lbl2.setObjectName("groupLabel")
        srv_lay.addWidget(lbl2)

        self.server_details = QPlainTextEdit()
        self.server_details.setReadOnly(True)
        self.server_details.setFont(_mono())
        srv_lay.addWidget(self.server_details, 1)

        s_btns = QHBoxLayout()
        btn_srv_check = QPushButton("Yerel Sunucu Durumunu Sorgula")
        btn_srv_check.setObjectName("primary")
        btn_srv_check.clicked.connect(self.query_local_server_license)
        btn_srv_deact = QPushButton("Bu PC'deki Aktif Lisansı Kaldır")
        btn_srv_deact.clicked.connect(self.deactivate_local_server_license)
        s_btns.addWidget(btn_srv_check)
        s_btns.addWidget(btn_srv_deact)
        s_btns.addStretch(1)
        srv_lay.addLayout(s_btns)
        lay.addWidget(srv_card, 1)
        return page

    # =========================================================================
    # LOGIC & ACTIONS
    # =========================================================================
    def _has_private_key(self) -> bool:
        return (DEFAULT_KEYS_DIR / "license_private_key.pem").is_file() or (
            DEFAULT_KEYS_DIR / "license_private_key.b64"
        ).is_file()

    def _on_universal_toggled(self, checked: bool) -> None:
        if checked:
            self._saved_pc_mid = self.machine_id_edit.text().strip()
            self.machine_id_edit.setText(_format_hyphenated_id(UNIVERSAL_MACHINE_ID))
            self.machine_id_edit.setReadOnly(True)
        else:
            self.machine_id_edit.setReadOnly(False)
            prev = getattr(self, "_saved_pc_mid", "")
            if prev and prev.replace("-", "").strip("0"):
                self.machine_id_edit.setText(prev)
            else:
                self.fetch_local_installation_id(silent=True)

    def _validate_machine_id_live(self) -> None:
        raw = self.machine_id_edit.text().strip()
        if not raw:
            self.mid_validation_lbl.setText("Kurulum kimliği bekleniyor…")
            self.mid_validation_lbl.setStyleSheet("color: #64748b;")
            return
        try:
            norm = normalize_machine_id(raw)
            if norm == UNIVERSAL_MACHINE_ID:
                self.mid_validation_lbl.setText("✓ Evrensel Kurumsal Anahtar (Docker + Standalone tüm kurulumlar)")
                self.mid_validation_lbl.setStyleSheet("color: #38bdf8; font-weight: 600;")
            else:
                self.mid_validation_lbl.setText(f"✓ Geçerli 64-Hex Kurulum Kimliği ({norm[:8]}…{norm[-8:]})")
                self.mid_validation_lbl.setStyleSheet("color: #34d399; font-weight: 600;")
        except ValueError as exc:
            self.mid_validation_lbl.setText(str(exc))
            self.mid_validation_lbl.setStyleSheet("color: #f87171;")

    def _paste_and_format_machine_id(self) -> None:
        clip = QApplication.clipboard().text().strip()
        if not clip:
            return
        cleaned = clip.replace("-", "").replace(" ", "").upper()
        if len(cleaned) == 64 and all(c in "0123456789ABCDEF" for c in cleaned):
            self.machine_id_edit.setText(_format_hyphenated_id(cleaned))
        else:
            self.machine_id_edit.setText(clip)

    def _on_plan_changed(self) -> None:
        plan = str(self.plan_box.currentData() or "annual")
        max_days = PLAN_DURATIONS[plan] // 86400
        meta = PLAN_META[plan]
        self.days_spin.blockSignals(True)
        self.days_spin.setRange(1, max_days)
        self.days_spin.setValue(max_days)
        self.days_spin.blockSignals(False)
        for spin, val in (
            (self.monthly_limit_spin, int(meta["quota"])),
            (self.daily_limit_spin, int(meta["daily"])),
            (self.devices_spin, int(meta["devices"])),
        ):
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
        self._update_plan_preview()

    def _update_plan_preview(self) -> None:
        days = self.days_spin.value()
        m_lim = self.monthly_limit_spin.value()
        d_lim = self.daily_limit_spin.value()
        devs = self.devices_spin.value()
        now = time.time()
        exp = now + days * 86400
        self.plan_preview_box.setText(
            f"Başlangıç: {_fmt_ts(now)}  ·  Bitiş: {_fmt_ts(exp)} ({days} gün)  ·  "
            f"İmzalı Takip: {m_lim:,}/ay · {d_lim:,}/gün · {devs} cihaz".replace(",", ".")
        )

    def fetch_local_installation_id(self, silent: bool = False) -> None:
        self.universal_chk.blockSignals(True)
        self.universal_chk.setChecked(False)
        self.universal_chk.blockSignals(False)
        self.machine_id_edit.setReadOnly(False)
        api_base = _local_api_base()
        try:
            resp = httpx.post(
                f"{api_base}/api/plugins/licensing/actions/status",
                json={"payload": {}},
                timeout=3.0,
            )
            if resp.status_code == 200:
                body = _unwrap_api_json(resp)
                inst = str(body.get("installation_id") or "").strip()
                if inst:
                    self.machine_id_edit.setText(inst)
                    self.footer_status.setText(f"✓ Canlı DeepPanda sunucusundan kurulum kimliği alındı ({api_base}).")
                    return
        except httpx.HTTPError:
            pass
        try:
            lp = LicensingPlugin(state_dir=ROOT_DIR / "data" / "license")
            self.machine_id_edit.setText(lp.installation_id())
            self.footer_status.setText("Yerel kurulum kimliği yüklendi (API çevrimdışı).")
        except Exception as exc:  # noqa: BLE001
            if not silent:
                QMessageBox.warning(self, "Kurulum Kimliği", f"Yerel kurulum kimliği alınamadı: {exc}")

    def generate_single_license(self) -> None:
        mid_raw = self.machine_id_edit.text().strip()
        cust = self.customer_edit.text().strip() or "DeepPanda Müşteri"
        plan = str(self.plan_box.currentData() or "annual")
        days = int(self.days_spin.value())
        lid = self.license_id_edit.text().strip() or f"dp-{uuid.uuid4().hex[:12]}"
        channel = str(self.channel_box.currentData() or "Manuel")
        order_ref = self.order_ref_edit.text().strip()
        notes = self.notes_edit.text().strip()

        try:
            norm_id = normalize_machine_id(mid_raw)
            now = round(time.time(), 2)
            token = issue_license(
                machine_id=norm_id,
                customer=cust,
                plan=plan,
                issued_at=now,
                license_id=lid,
                custom_days=days,
                monthly_limit=int(self.monthly_limit_spin.value()),
                daily_limit=int(self.daily_limit_spin.value()),
                max_devices=int(self.devices_spin.value()),
            )
            ver = verify_license_string(token, _active_public_key_b64())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Lisans Üretim Hatası", str(exc))
            return

        payload = ver.get("payload", {})
        entry = {
            "created_at": _fmt_ts(now),
            "issued_at": payload.get("issued_at", now),
            "expires_at": payload.get("expires_at", now + days * 86400),
            "days": days,
            "license_id": lid,
            "customer": cust,
            "channel": channel,
            "order_ref": order_ref,
            "notes": notes,
            "plan": plan,
            "monthly_limit": payload.get("monthly_limit"),
            "daily_limit": payload.get("daily_limit"),
            "total_limit": payload.get("total_limit"),
            "max_devices": payload.get("max_devices"),
            "machine_id": norm_id,
            "signature_valid": bool(ver.get("valid")),
            "license_key": token,
        }
        self._last_issued_entry = entry
        _append_ledger_entry(entry)
        self._reload_ledger_table()

        self.output_box.setPlainText(token)
        self.single_preview_box.setPlainText(_delivery_certificate_text(entry))
        QApplication.clipboard().setText(token)
        self.license_id_edit.setText(f"dp-{uuid.uuid4().hex[:12]}")
        self.footer_status.setText(
            f"✓ VANA1 anahtarı üretildi, doğrulandı, deftere kaydedildi ve panoya kopyalandı ({lid} · {cust})."
        )

    def copy_single_key(self) -> None:
        tok = self.output_box.toPlainText().strip()
        if not tok:
            QMessageBox.information(self, "Kopyala", "Önce bir lisans anahtarı üretin.")
            return
        QApplication.clipboard().setText(tok)
        self.footer_status.setText("Lisans anahtarı panoya kopyalandı.")

    def export_delivery_certificate(self) -> None:
        if not self._last_issued_entry:
            QMessageBox.information(self, "Teslim Belgesi", "Önce bir lisans anahtarı üretin.")
            return
        lid = self._last_issued_entry["license_id"]
        path, _ = QFileDialog.getSaveFileName(
            self, "Müşteri Teslim Belgesi Kaydet", f"DeepPanda-Lisans-{lid}.txt", "Metin Dosyası (*.txt)"
        )
        if path:
            Path(path).write_text(_delivery_certificate_text(self._last_issued_entry), encoding="utf-8")
            self.footer_status.setText(f"Teslim belgesi kaydedildi: {path}")

    def export_single_dplic(self) -> None:
        tok = self.output_box.toPlainText().strip()
        if not tok:
            QMessageBox.information(self, "Şifreli .dplic", "Önce bir VANA1 lisans anahtarı üretin.")
            return
        lid = (self._last_issued_entry or {}).get("license_id") or "deeppanda"
        path, _ = QFileDialog.getSaveFileName(
            self, "Şifreli DeepPanda Lisans Dosyası Kaydet", f"DeepPanda-Lisans-{lid}.dplic", "DeepPanda Şifreli Lisans (*.dplic)"
        )
        if not path:
            return
        try:
            dplic_tok = wrap_dplic_container(tok, public_key_b64=_active_public_key_b64())
            Path(path).write_text(dplic_tok, encoding="utf-8")
            self.footer_status.setText(f"✓ Şifreli .dplic lisans dosyası kaydedildi: {path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, ".dplic Kaydetme Hatası", str(exc))

    def activate_on_local_api(self) -> None:
        token = self.output_box.toPlainText().strip()
        if not token:
            QMessageBox.warning(self, "Etkinleştir", "Önce bir VANA1 lisans anahtarı üretin.")
            return
        api_base = _local_api_base()
        try:
            resp = httpx.post(
                f"{api_base}/api/plugins/licensing/actions/activate",
                json={"payload": {"license_key": token, "approved": True}},
                timeout=5.0,
            )
            data = _unwrap_api_json(resp)
            if resp.status_code == 200 and data.get("active"):
                QMessageBox.information(
                    self,
                    "Etkinleştirildi",
                    f"Lisans yerel DeepPanda API ({api_base}) üzerinde etkinleştirildi!\n"
                    f"Plan: {data.get('plan')} · Kalan gün: {data.get('remaining_days')}",
                )
            else:
                srv_id = str(data.get("installation_id") or "")
                hint = f"\nSunucu Kurulum Kimliği: {srv_id}" if srv_id else ""
                QMessageBox.warning(self, "Etkinleştirilemedi", f"{data.get('message') or data}{hint}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "API Bağlantı Hatası", f"Yerel API ({api_base}) yanıt vermedi: {exc}")

    # ---------- Batch ----------
    def _insert_batch_sample(self) -> None:
        mid = self.machine_id_edit.text().strip() or ("A1B2C3D4" * 8)
        cur = self.batch_input.toPlainText().rstrip()
        line = f"{mid}, Ornek Musteri A.S., annual, 365"
        self.batch_input.setPlainText(f"{cur}\n{line}".strip())

    def import_batch_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "CSV İçe Aktar", "", "CSV (*.csv);;Tüm Dosyalar (*)")
        if path:
            self.batch_input.setPlainText(Path(path).read_text(encoding="utf-8-sig"))

    def run_batch_generation(self) -> None:
        lines = [ln.strip() for ln in self.batch_input.toPlainText().splitlines() if ln.strip()]
        if not lines:
            QMessageBox.warning(self, "Toplu Üretim", "En az bir satır girin.")
            return
        self._batch_results.clear()
        self.batch_table.setRowCount(0)
        ok_count = 0
        for idx, line in enumerate(lines):
            if idx == 0 and line.lower().startswith("machine_id"):
                continue
            parts = [p.strip() for p in line.split(",")]
            mid = parts[0] if len(parts) > 0 else ""
            cust = parts[1] if len(parts) > 1 and parts[1] else "Toplu Müşteri"
            plan = parts[2].lower() if len(parts) > 2 and parts[2] else "annual"
            days_raw = parts[3] if len(parts) > 3 and parts[3] else ""
            lid = f"dp-{uuid.uuid4().hex[:12]}"
            try:
                norm_id = normalize_machine_id(mid)
                days = int(days_raw) if days_raw else (PLAN_DURATIONS[plan] // 86400)
                now = round(time.time(), 2)
                tok = issue_license(
                    machine_id=norm_id, customer=cust, plan=plan, issued_at=now, license_id=lid, custom_days=days
                )
                rec = {
                    "created_at": _fmt_ts(now),
                    "issued_at": now,
                    "expires_at": now + days * 86400,
                    "days": days,
                    "license_id": lid,
                    "customer": cust,
                    "channel": "Toplu CSV",
                    "order_ref": "",
                    "notes": "",
                    "plan": plan,
                    "machine_id": norm_id,
                    "license_key": tok,
                    "status": "OK",
                }
                _append_ledger_entry(rec)
                ok_count += 1
            except Exception as exc:  # noqa: BLE001
                rec = {
                    "customer": cust,
                    "plan": plan,
                    "days": "-",
                    "license_id": "-",
                    "license_key": f"HATA: {exc}",
                    "status": "HATA",
                }
            self._batch_results.append(rec)
            r = self.batch_table.rowCount()
            self.batch_table.insertRow(r)
            for c, val in enumerate(
                (rec["status"], rec["customer"], f"{rec['plan']} ({rec['days']}g)", rec["license_id"], rec["license_key"])
            ):
                self.batch_table.setItem(r, c, QTableWidgetItem(str(val)))
        self._reload_ledger_table()
        self.footer_status.setText(f"Toplu üretim tamamlandı: {ok_count} başarılı / {len(self._batch_results)} toplam.")

    @staticmethod
    def _csv_safe_row(row: dict[str, Any]) -> dict[str, Any]:
        safe: dict[str, Any] = {}
        for k, v in row.items():
            s = "" if v is None else str(v)
            if s.startswith(("=", "+", "-", "@", "\t", "\r")):
                s = "'" + s
            safe[k] = s
        return safe

    def export_batch_csv(self) -> None:
        if not self._batch_results:
            QMessageBox.information(self, "Dışa Aktar", "Dışa aktarılacak toplu üretim sonucu yok.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Toplu Sonuçları Kaydet", "deeppanda-batch-licenses.csv", "CSV (*.csv)")
        if not path:
            return
        with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=["status", "license_id", "customer", "plan", "days", "machine_id", "license_key"], extrasaction="ignore"
            )
            writer.writeheader()
            writer.writerows(self._csv_safe_row(r) for r in self._batch_results)
        self.footer_status.setText(f"Toplu CSV kaydedildi: {path}")

    # ---------- Inspector ----------
    def inspect_dplic_file_action(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Şifreli .dplic Lisans Dosyası Seç", "", "DeepPanda Lisans (*.dplic);;Tüm Dosyalar (*)"
        )
        if path:
            self.inspect_input.setPlainText(Path(path).read_text(encoding="utf-8").strip())
            self.inspect_key_action()

    def inspect_key_action(self) -> None:
        tok = self.inspect_input.toPlainText().strip()
        if not tok:
            self.inspect_output.setPlainText("Lütfen bir VANA1 lisans anahtarı veya DPENC1 (.dplic) içeriği girin.")
            return
        pub_b64 = _active_public_key_b64()
        dplic_meta: dict[str, Any] | None = None
        if tok.startswith("DPENC1."):
            try:
                dplic_meta = unwrap_dplic_container(tok, pub_b64)
                tok = str(dplic_meta.get("vana1_key") or "").strip()
            except Exception as exc:  # noqa: BLE001
                self.inspect_output.setPlainText(f"✗ ŞİFRELİ .dplic ÇÖZÜMLENEMEDİ\nNeden: {exc}")
                return
        res = verify_license_string(tok, pub_b64)
        if not res.get("signature_valid", res.get("valid")):
            self.inspect_output.setPlainText(
                f"✗ İMZA GEÇERSİZ\nNeden: {res.get('message')}\nKullanılan Açık Anahtar: {pub_b64}"
            )
            return
        pl = res["payload"]
        now = time.time()
        exp = float(pl.get("expires_at", 0))
        rem_days = max(0, int(exp - now) + 86399) // 86400
        expired = now > exp
        local_mid = self.machine_id_edit.text().replace("-", "").strip().upper()
        pl_mid = str(pl.get("machine_id", "")).replace("-", "").strip().upper()
        is_universal = pl_mid == UNIVERSAL_MACHINE_ID
        same_pc = bool(is_universal or (local_mid and pl_mid == local_mid))
        match_text = (
            "✓ EVRENSEL ANAHTAR (Docker + Standalone tüm kurulumlarda geçerli)"
            if is_universal
            else ("✓ EVET (Bu bilgisayara ait)" if same_pc else "Başka müşteri kurulumuna ait")
        )
        meta = PLAN_META.get(str(pl.get("plan", "")), {"tr": pl.get("plan"), "quota": "-", "daily": "-", "total": None, "devices": "-"})
        m_lim = pl.get("monthly_limit", meta.get("quota", "-"))
        d_lim = pl.get("daily_limit", meta.get("daily", "-"))
        t_lim = pl.get("total_limit", meta.get("total"))
        devs = pl.get("max_devices", meta.get("devices", "-"))
        status_txt = (
            "SÜRESİ DOLMUŞ"
            if expired
            else ("SAAT GERİ ALINMIŞ / GEÇERSİZ" if res.get("clock_rollback") or not res.get("valid") else f"AKTİF ({rem_days} gün kaldı)")
        )
        report = [
            "✓ ED25519 KRİPTOGRAFİK İMZA DOĞRULANDI",
            "=" * 64,
            f"Durum               : {status_txt}",
            f"Lisans ID           : {pl.get('license_id')}",
            f"Müşteri             : {pl.get('customer')}",
            f"Plan                : {meta['tr']} ({pl.get('plan')})",
            f"Çevrimdışı Takip    : {m_lim} istek/ay · {d_lim} istek/gün · {t_lim if t_lim is not None else 'Sınırsız'} toplam · {devs} cihaz",
            f"Transfer Sayacı     : {pl.get('transfer_count', 0)}/{devs}",
            *(
                [
                    f".dplic Dosya Durumu : {dplic_meta.get('used_status', 'KULLANILDI' if dplic_meta.get('used') else 'BEKLEMEDE')} ({dplic_meta.get('used_count', 0)}/{dplic_meta.get('max_devices', devs)} cihaz)",
                    f"Bağlı Kurulumlar    : {', '.join(dplic_meta.get('bound_machines') or []) or '-'}",
                ]
                if dplic_meta is not None
                else []
            ),
            f"Başlangıç Tarihi    : {_fmt_ts(pl.get('issued_at'))}",
            f"Bitiş Tarihi        : {_fmt_ts(exp)}",
            f"Hedef Kurulum Kiml. : {_format_hyphenated_id(pl_mid)}",
            f"Bu PC İle Eşleşme   : {match_text}",
            "",
            "--- HAM JSON YÜKÜ (PAYLOAD) ---",
            json.dumps(pl, ensure_ascii=False, indent=2),
        ]
        self.inspect_output.setPlainText("\n".join(report))

    # ---------- Ledger ----------
    def _filtered_ledger(self) -> list[dict[str, Any]]:
        needle = self.ledger_search.text().strip().lower()
        rows = _load_ledger()
        if not needle:
            return rows
        return [
            r
            for r in rows
            if needle
            in f"{r.get('license_id','')} {r.get('customer','')} {r.get('channel','')} {r.get('order_ref','')} {r.get('plan','')} {r.get('machine_id','')}".lower()
        ]

    def _reload_ledger_table(self) -> None:
        rows = self._filtered_ledger()
        self.ledger_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            ref = f"{r.get('channel', '')} {r.get('order_ref', '')}".strip()
            vals = (
                r.get("created_at") or _fmt_ts(r.get("issued_at")),
                r.get("license_id", ""),
                r.get("customer", ""),
                ref,
                f"{r.get('plan', '')} ({r.get('days', '?')}g)",
                _fmt_ts(r.get("expires_at")),
                _format_hyphenated_id(str(r.get("machine_id", "")))[:24] + "…",
            )
            for c, val in enumerate(vals):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.ItemDataRole.UserRole, r)
                self.ledger_table.setItem(i, c, item)

    def _selected_ledger_record(self) -> dict[str, Any] | None:
        row = self.ledger_table.currentRow()
        if row < 0:
            return None
        item = self.ledger_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def copy_selected_ledger_key(self) -> None:
        rec = self._selected_ledger_record()
        if not rec:
            QMessageBox.information(self, "Lisans Defteri", "Tablodan bir lisans kaydı seçin.")
            return
        QApplication.clipboard().setText(str(rec.get("license_key", "")))
        self.footer_status.setText(f"Kopyalandı: {rec.get('license_id')} ({rec.get('customer')})")

    def export_selected_ledger_cert(self) -> None:
        rec = self._selected_ledger_record()
        if not rec:
            QMessageBox.information(self, "Lisans Defteri", "Tablodan bir lisans kaydı seçin.")
            return
        lid = rec.get("license_id", "lisans")
        path, _ = QFileDialog.getSaveFileName(
            self, "Teslim Belgesi Kaydet", f"DeepPanda-Lisans-{lid}.txt", "Metin Dosyası (*.txt)"
        )
        if path:
            Path(path).write_text(_delivery_certificate_text(rec), encoding="utf-8")
            self.footer_status.setText(f"Teslim belgesi kaydedildi: {path}")

    def export_ledger_csv(self) -> None:
        rows = _load_ledger()
        if not rows:
            QMessageBox.information(self, "Lisans Defteri", "Henüz kayıtlı lisans yok.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Lisans Defterini Kaydet", "deeppanda-issued-licenses.csv", "CSV (*.csv)")
        if not path:
            return
        with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["created_at", "license_id", "customer", "channel", "order_ref", "plan", "days", "machine_id", "license_key"],
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(self._csv_safe_row(r) for r in rows)
        self.footer_status.setText(f"Lisans defteri CSV olarak aktarıldı: {path}")

    def delete_selected_ledger_entry(self) -> None:
        rec = self._selected_ledger_record()
        if not rec:
            return
        lid = rec.get("license_id")
        if (
            QMessageBox.question(self, "Kaydı Sil", f"{lid} ({rec.get('customer')}) yerel defterden silinsin mi?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        remaining = [r for r in _load_ledger() if r.get("license_id") != lid]
        _save_ledger(remaining)
        self._reload_ledger_table()

    # ---------- Keypair & Server ----------
    def _refresh_keypair_status(self) -> None:
        has_priv = self._has_private_key()
        pub_b64 = _active_public_key_b64()
        srv_pub = LicensingPlugin.PUBLIC_KEY_B64
        matches_backend = pub_b64 == srv_pub
        fp = hashlib.sha256(base64.b64decode(pub_b64)).hexdigest()[:24].upper() if pub_b64 else "-"

        if has_priv and matches_backend:
            self.key_badge.setText("● Ed25519 Özel Anahtar Hazır & Sunucuyla Uyumlu")
            self.key_badge.setStyleSheet("color: #34d399; font-weight: 600;")
        elif has_priv:
            self.key_badge.setText("● Özel Anahtar Var (PUBLIC_KEY_B64 Farklı!)")
            self.key_badge.setStyleSheet("color: #fbbf24; font-weight: 600;")
        else:
            self.key_badge.setText("○ Özel Anahtar Eksik")
            self.key_badge.setStyleSheet("color: #f87171; font-weight: 600;")

        lines = [
            f"Anahtar Dizini          : {DEFAULT_KEYS_DIR}",
            f"Özel Anahtar Durumu     : {'Mevcut (Gizli / Git dışı)' if has_priv else 'BULUNAMADI'}",
            f"Aktif PUBLIC_KEY_B64    : {pub_b64}",
            f"Sunucu PUBLIC_KEY_B64   : {srv_pub}",
            f"Sunucu Uyumluluğu       : {'✓ %100 EŞLEŞİYOR' if matches_backend else '✗ UYUŞMUYOR (.env LICENSE_PUBLIC_KEY_B64 güncelleyin)'}",
            f"Açık Anahtar Parmak İzi : SHA256:{fp}",
            f"Kayıtlı Lisans Defteri  : {len(_load_ledger())} üretilmiş lisans ({LEDGER_PATH.name})",
        ]
        self.keypair_details.setPlainText("\n".join(lines))

    def ensure_keys_dialog(self) -> None:
        if self._has_private_key():
            ans = QMessageBox.question(
                self,
                "Mevcut Anahtar Çifti Var",
                "tools/license_admin altında zaten üretimde kullanılan Ed25519 anahtar çifti bulunuyor!\n"
                "Üzerine yeni anahtar üretirseniz mevcut PUBLIC_KEY_B64 değişir.\n\n"
                "Yine de yeni anahtar çifti üretilsin mi?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        _priv_b64, pub_b64, _priv_p, pub_p = generate_keypair(DEFAULT_KEYS_DIR)
        self._refresh_keypair_status()
        QMessageBox.information(
            self,
            "Yeni Anahtar Çifti Üretildi",
            f"Kaydedildi: {pub_p}\nPUBLIC_KEY_B64:\n{pub_b64}",
        )

    def query_local_server_license(self) -> None:
        api_base = _local_api_base()
        try:
            st_resp = httpx.post(f"{api_base}/api/plugins/licensing/actions/status", json={"payload": {}}, timeout=4.0)
            qt_resp = httpx.post(
                f"{api_base}/api/plugins/licensing/actions/quota_status", json={"payload": {}}, timeout=4.0
            )
            self.server_details.setPlainText(
                json.dumps(
                    {"api_base": api_base, "license_status": _unwrap_api_json(st_resp), "quota_status": _unwrap_api_json(qt_resp)},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.server_details.setPlainText(f"Yerel API ({api_base}) sorgulanamadı: {exc}")

    def deactivate_local_server_license(self) -> None:
        if (
            QMessageBox.question(self, "Lisansı Kaldır", "Bu bilgisayardaki aktif lisans kaldırılıp deneme moduna dönülsün mü?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        api_base = _local_api_base()
        try:
            res = httpx.post(
                f"{api_base}/api/plugins/licensing/actions/deactivate",
                json={"payload": {"approved": True}},
                timeout=4.0,
            )
            self.server_details.setPlainText(json.dumps(_unwrap_api_json(res), ensure_ascii=False, indent=2))
        except Exception as exc:  # noqa: BLE001
            self.server_details.setPlainText(f"Hata: {exc}")

    def _build_transfer_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        card = QFrame()
        card.setObjectName("card")
        form_layout = QVBoxLayout(card)
        form_layout.setContentsMargins(16, 14, 16, 14)
        form_layout.setSpacing(10)

        heading = QLabel("KONTROLLÜ CİHAZ TRANSFERİ (SÜRE SIFIRLAMADAN TAŞIMA)")
        heading.setObjectName("groupLabel")
        hint = QLabel(
            "Müşterinin mevcut geçerli VANA1 anahtarını yeni bilgisayarının 64-HEX Kurulum Kimliğine "
            "taşır. Orijinal issued_at ve expires_at tarihleri birebir korunur (ücretsiz süre uzamaz) "
            "ve işlem license_transfers.csv denetim günlüğüne kaydedilir."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        form_layout.addWidget(heading)
        form_layout.addWidget(hint)

        form = QFormLayout()
        self.transfer_old_key = QPlainTextEdit()
        self.transfer_old_key.setFixedHeight(74)
        self.transfer_old_key.setPlaceholderText("Mevcut geçerli VANA1.<payload>.<imza> anahtarı…")
        self.transfer_new_mid = QLineEdit()
        self.transfer_new_mid.setPlaceholderText("Yeni cihazın 64 karakterli Kurulum Kimliği (XXXX-XXXX-…)")
        self.transfer_reason = QLineEdit()
        self.transfer_reason.setPlaceholderText("Örn: Müşteri bilgisayar değişikliği talebi (#TKT-104)")
        form.addRow("Eski VANA1 Anahtarı", self.transfer_old_key)
        form.addRow("Yeni Kurulum Kimliği", self.transfer_new_mid)
        form.addRow("Transfer Gerekçesi", self.transfer_reason)
        form_layout.addLayout(form)

        btn_row = QHBoxLayout()
        run_btn = QPushButton("⇄ Cihaza Transfer Et ve İmzala")
        run_btn.setObjectName("primary")
        run_btn.clicked.connect(self._execute_gui_transfer)
        copy_btn = QPushButton("Yeni Anahtarı Kopyala")
        copy_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(
                self._last_transferred_key or self.transfer_output.toPlainText().strip()
            )
        )
        btn_row.addWidget(run_btn)
        btn_row.addWidget(copy_btn)
        btn_row.addStretch(1)
        form_layout.addLayout(btn_row)

        self.transfer_output = QPlainTextEdit()
        self.transfer_output.setReadOnly(True)
        self.transfer_output.setMinimumHeight(180)
        self.transfer_output.setPlaceholderText("Transfer edilen yeni VANA1 anahtarı ve denetim özeti burada görünür…")
        form_layout.addWidget(self.transfer_output)

        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _execute_gui_transfer(self) -> None:
        old_key = self.transfer_old_key.toPlainText().strip()
        new_mid = self.transfer_new_mid.text().strip()
        reason = self.transfer_reason.text().strip() or "GUI Studio device transfer"
        if not old_key or not new_mid:
            QMessageBox.warning(self, "Eksik Bilgi", "Lütfen eski VANA1 anahtarını ve yeni Kurulum Kimliğini girin.")
            return
        try:
            replacement_key, new_payload, original = transfer_license(
                old_key,
                new_mid,
                reason=reason,
            )
            self._last_transferred_key = replacement_key
            rem_days = max(0, int(float(new_payload.get("expires_at", 0)) - time.time()) + 86399) // 86400
            _append_ledger_entry(
                {
                    "license_id": new_payload.get("license_id"),
                    "customer": new_payload.get("customer"),
                    "plan": new_payload.get("plan"),
                    "days": rem_days,
                    "issued_at": new_payload.get("issued_at"),
                    "expires_at": new_payload.get("expires_at"),
                    "machine_id": new_payload.get("machine_id"),
                    "channel": "device_transfer",
                    "order_ref": f"from:{original.get('license_id', '')}",
                    "notes": reason,
                    "license_key": replacement_key,
                }
            )
            self._reload_ledger_table()
            audit_summary = {
                "old_license_id": original.get("license_id"),
                "new_license_id": new_payload.get("license_id"),
                "customer": new_payload.get("customer"),
                "plan": new_payload.get("plan"),
                "old_machine_id": original.get("machine_id"),
                "new_machine_id": new_payload.get("machine_id"),
                "expires_at": new_payload.get("expires_at"),
                "remaining_days": rem_days,
                "reason": reason,
            }
            self.transfer_output.setPlainText(
                f"YENİ VANA1 ANAHTARI:\n{replacement_key}\n\n"
                f"DENETİM KAYDI:\n{json.dumps(audit_summary, ensure_ascii=False, indent=2)}"
            )
            self.footer_status.setText(f"Cihaz transferi tamamlandı: {new_payload.get('license_id')}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Transfer Hatası", str(exc))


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
