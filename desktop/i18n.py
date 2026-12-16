"""Live multilingual TR / EN / AR UI translation & RTL helper for DeepPanda Qt Control Center."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTabWidget,
    QTreeWidget,
    QWidget,
)

QT_TR_TO_EN: dict[str, str] = {
    # Window & Navigation
    "DeepPanda Kontrol Merkezi": "DeepPanda Control Center",
    "◈  Sohbet": "◈  Chat",
    "⊞  Araçlar": "⊞  Tools",
    "❖  Katalog": "❖  Catalog",
    "◷  İşler": "◷  Jobs",
    "◎  Otonom Merkez": "◎  Autonomous Hub",
    "▤  Veritabanı": "▤  Database",
    "☍  MCP / Copilot": "☍  MCP / Copilot",
    "⬡  Sistem": "⬡  System",
    "⚙  Ayarlar": "⚙  Settings",
    "Judge rapor ayrıntıları için tıklayın.": "Click for Judge evaluation details.",
    "Shopify bağlantısı ve son webhook olayları için tıklayın.": "Click for Shopify status and recent webhooks.",
    "Okunmamış uyarılar ve onay bekleyen otonom eylemler için tıklayın.":
        "Click for unread alerts and pending autonomous approvals.",

    # Chat Page
    "Yerleşik araçlar": "Built-in Tools",
    "Sohbetler": "Conversations",
    "Sohbet geçmişini daralt / aç": "Collapse / expand chat history",
    "+ Yeni sohbet": "+ New Chat",
    "Sohbetlerde ara…": "Search conversations…",
    "Yenile": "Refresh",
    "Sil": "Delete",
    "Aktif yapay zekâ modeli": "Active AI model",
    "Model listesini yenile": "Refresh model list",
    "📥 Modeller": "📥 Models",
    "Dil modellerini seç ve otomatik kur (500M → 500B+)": "Select & auto-install AI language models (500M → 500B+)",
    "Sohbet yazı boyutunu küçült": "Decrease chat font size",
    "Sohbet yazı boyutunu büyüt": "Increase chat font size",
    "Araçlar / MCP": "Tools / MCP",
    "⚙ Seçenekler": "⚙ Options",
    "Sohbet sürekliliği, dışa aktarma ve model ayrıntıları": "Chat continuity, export, and model details",
    "Çalışma modu": "Mode",
    "Ajan · araçları otomatik seç": "Agent · auto-select tools",
    "Sor · ekleri oku, araç çağırma": "Ask · read attachments, no tools",
    "Planla · çalıştırmadan planla": "Plan · plan without execution",
    "Akış": "Workflow",
    "Standart": "Standard",
    "İş akışı profili": "Workflow profile",
    "Otomatik seçim, ölçülmüş konu önceliklerini kullanır.": "Auto-routing selects the best model by domain.",
    "Ajan: otomatik seçim": "Agent: auto-routing",
    "Son yanıtı kopyala": "Copy last reply",
    "Düzenle / tekrar sor": "Edit / ask again",
    "Dışa aktar": "Export",
    "Bu sohbetin ek yollarını bu bilgisayarda hatırla": "Remember attachment paths on this computer",
    "Bu sohbetin araç adlarını ve durumlarını yerelde hatırla": "Remember tool names and status locally",
    "MCP oturumlarını bu açık sohbette mesajlar arasında tut": "Keep MCP sessions alive across turns in this chat",
    "Canlı MCP sürekliliği kapalı.": "Live MCP continuity is off.",
    "Gemini CLI ACP doğrula": "Verify Gemini CLI ACP",
    "Varsayılan Gemini CLI modeli": "Default Gemini CLI model",
    "Son dosya değişikliğini geri al": "Undo last file change",
    "İşlem adımları / araç çıktısı": "Execution trace / tool output",
    "Yerel araç özetleri · çıktı içermez / yeniden çalıştırılmaz": "Local tool summaries · no raw output",
    "İşlem adımları · daraltılmış": "Execution steps · collapsed",
    "Başka yapay zekâya sor": "Ask another AI",
    "Ne üretmek veya çözmek istiyorsun? Dosya/klasör sürükle…  (Ctrl+Enter gönder)":
        "What would you like to build or solve? Drag files/folders… (Ctrl+Enter to send)",
    "+ Dosya": "+ File",
    "+ Klasör": "+ Folder",
    "Eki kaldır": "Remove attachment",
    "Ek yok": "No attachments",
    "Durdur": "Stop",
    "Gönder": "Send",

    # Tools Page
    "Gelişmiş: herhangi bir eklenti eylemi": "Advanced: Run Any Plugin Action",
    "Eklenti": "Plugin",
    "Eylem": "Action",
    "Eklentileri yükle": "Load plugins",
    "Çalıştır": "Run",
    "Onay gerektiren eylemlerde tek bir onay sorulur.": "Actions requiring approval will prompt once before running.",

    # Catalog Page
    "Gelişmiş Araçlar Kataloğu": "Advanced Tools Catalog",
    "Araç, yetenek veya kullanım alanı ara…": "Search tools, capabilities, or domains…",
    "API kaydını kontrol et": "Check API registry",
    "Tüm kategoriler": "All categories",
    "Tüm bağlantılar": "All integrations",
    "API eklentisi": "API plugin",
    "MCP sunucusu": "MCP server",
    "Araç": "Tool",
    "Kategori": "Category",
    "Bağlantı": "Integration",
    "Kayıt durumu": "Registration Status",

    # Jobs Page
    "Arka Plan İşleri": "Background Jobs",
    "Filtre": "Filter",
    "Tümü": "All",
    "Otomatik (5 sn)": "Auto (5s)",
    "Ayrıntı": "Details",
    "İptal et": "Cancel",
    "Yeniden dene": "Retry",
    "Takılı işleri kurtar": "Recover stuck jobs",
    "İş": "Job",
    "Tür": "Kind",
    "Durum": "Status",
    "İlerleme": "Progress",
    "Güncellendi": "Updated",
    "Hata": "Error",

    # Autonomous Command Center
    "Otonom Komuta Merkezi": "Autonomous Command Center",
    "Vadesi Gelen Görevleri Çalıştır": "Run Due Schedules",
    "Onay Kuyruğu": "Approval Queue",
    "Okunmamış Uyarı": "Unread Alerts",
    "Zamanlanmış Görev": "Scheduled Tasks",
    "Qdrant Vektör Hafıza": "Qdrant Vector Memory",
    "Ajan İzleri & Yörünge": "Agent Traces & Trajectory",
    "Korkuluk / HITL / A2A": "Guardrails / HITL / A2A",
    "Onay Bekleyen Yüksek Riskli Eylemler": "Pending High-Risk Actions",

    # Database Page
    "Yerel SQLite Gezgini": "Local SQLite Explorer",
    "Veritabanı": "Database",
    "Bütünlük kontrolü": "Integrity Check",
    "WAL Sağlamlaştır": "Harden WAL",
    "JOIN & Liste Denetle": "Audit JOINs & Lists",
    "Tekil Yedek": "Single Backup",
    "Tam Yedek (SHA-256)": "Full Backup (SHA-256)",
    "Onarım Önizle / Onar": "Preview / Repair",
    "Son Onarımı Geri Al": "Rollback Last Repair",
    "sqlite-web aç": "Open sqlite-web",
    "Tablo / sütun": "Table / Column",
    "Tür / satır": "Type / Rows",

    # System & Onboarding Wizard
    "Sistem ve Altyapı Durumu": "System & Infrastructure Status",
    "Hibrit Bulut (Claude/GPT/Gemini)": "Hybrid Cloud (Claude/GPT/Gemini)",
    "DB yöneticisi": "DB Manager",
    "Web arayüzü": "Web Studio",
    "DeepPanda v2.1.2 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.2 — First-Run Setup & Signed Update Wizard",
    "DeepPanda v2.1.1 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.1 — First-Run Setup & Signed Update Wizard",
    "🐼 İlk Kurulum Hazırlığı & Ed25519 Güncelleme Merkezi":
        "🐼 First-Run Readiness & Ed25519 Signed Update Center",
    "Sistem bileşenlerinizi, Sovereign 506M GPU beyni durumunu, 30 günlük çevrimdışı deneme / VANA1 "
    "lisansınızı ve Ed25519 imzalı yeni sürüm paketlerini tek ekrandan doğrulayın.":
        "Verify system components, Sovereign 506M GPU brain status, 30-day offline trial / VANA1 license, "
        "and Ed25519-signed release updates from a single screen.",
    "HTTPS İmzalı Manifest URL (isteğe bağlı, ör. https://.../update-manifest.json)":
        "HTTPS Signed Manifest URL (optional, e.g. https://.../update-manifest.json)",
    "Hazırlığı Yenile": "Refresh Readiness",
    "İmzalı Güncellemeyi İndir & Hazırla": "Download & Stage Signed Update",
    "Kapat": "Close",
    "DeepPanda v2.1.5 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.5 — First-Run Setup & Signed Update Wizard",
    "DeepPanda v2.1.6 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.6 — First-Run Setup & Signed Update Wizard",
    "DeepPanda v2.1.7 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.7 — First-Run Setup & Signed Update Wizard",
    "DeepPanda v2.1.9 — İlk Kurulum & İmzalı Güncelleme Sihirbazı":
        "DeepPanda v2.1.9 — First-Run Setup & Signed Update Wizard",
    "Güncellemeleri kontrol et": "Check for Updates",
    "Güncellemeleri Denetle": "Check Updates",
    "İndirme Sayfasını Aç": "Open Download Page",

    # v2.1.5 Command Center quick actions
    "Otonom Mühendis Durumu": "Autonomous Engineer Status",
    "Canlı SCADA NAMUR NE43 Testi": "Live SCADA NAMUR NE43 Test",
    "CycloneDX SBOM & CRA Denetimi": "CycloneDX SBOM & CRA Audit",
    "PID Dijital İkiz & RUL Testi": "PID Digital Twin & RUL Test",
    "FinOps Yerel/Bulut ROI Hesabı": "FinOps Local/Cloud ROI",
    "İzleri & Yörüngeyi Göster": "Show Traces & Trajectories",
    "Korkuluk & HITL Kayıtları": "Guardrail & HITL Logs",
    "Canlı Harness + Yörünge Testi": "Live Harness + Trajectory Test",
    "A2A Agent Card & Araç Şeması": "A2A Agent Card & Tool Schema",
    "PoC Durumu & Öğrenme Kararı": "PoC Status & Learning Decision",
    "Örnek A/B PoC Deneyi Çalıştır": "Run Sample A/B PoC",
    "HITL Onayla & Harness Sürdür": "Approve HITL & Resume Harness",
    "HITL Reddet": "Reject HITL",

    # Tool groups & v2.1.5 native brain forms
    "Sıfırdan Native Beyin & 8 Mikro Ajan": "From-Scratch Native Brain & 8 Micro-Agents",
    "Native Beyin ve GPU çalışma ortamı durumu": "Native Brain & GPU runtime status",
    "Aktif beyin ve öğrenme klasörü konumu": "Active brain & learning folder location",
    "Rüya Alt-Beyni (Dream Subcortex 22.72M) durumu ve sınav raporu": "Dream Subcortex (22.72M) status & exam report",
    "Çift-GPU: Intel iGPU OpenVINO + RTX topolojisi ve XTU danışmanı":
        "Dual-GPU: Intel iGPU OpenVINO + RTX topology & XTU advisor",
    "System-One: 0-token olasılıksal karar kapısı": "System-One: 0-token probabilistic decision gate",
    "Öğrenen 64-uzman sinir yolu atlası": "Learned 64-expert neural pathway atlas",
    "9-Dal Doktora mühendislik müfredatı durumu": "9-Discipline PhD engineering curriculum status",
    "Doktora yeterlilik sınavını çalıştır (26 soru)": "Run PhD qualifying exam (26 probes)",
    "11-Alan kurumsal müfredat durumu": "11-Domain enterprise curriculum status",
    "11-Alan kurumsal polymath sınavını çalıştır (22 soru)": "Run 11-domain enterprise polymath exam (22 probes)",
    "Otonom ERP & gömülü Qdrant 768-D bilgi tabanı durumu": "Autonomous ERP & embedded Qdrant 768-D KB status",
    "Qdrant mühendislik bilgi tabanında anlamsal arama": "Semantic search in Qdrant engineering KB",
    "İş ilanı / teknik mülakat sorusu analizi": "Job posting / technical interview analysis",
    "Otonom çift-kayıt muhasebeli ERP sentezle (FastAPI + SQLite)":
        "Synthesize autonomous double-entry ERP (FastAPI + SQLite)",
    "Çapraz disiplin sistem sentezleyici durumu": "Cross-domain system synthesizer status",
    "Çapraz disiplin sistem sentezle ve doğrula": "Synthesize & verify cross-domain system",
    "SystemCore v2 donanım / seri port ajanı durumu": "SystemCore v2 hardware / serial-port agent status",
    "SystemCore v2 USB/COM, EventLog ve çevrimdışı EXE paketini sentezle":
        "Synthesize SystemCore v2 USB/COM, EventLog & offline EXE bundle",
    "Onayla ve çalıştır": "Approve & Run",

    # Settings - Models Location & File Picker
    "YEREL MODEL KLASÖRÜ VE MODEL DOSYASI (OLLAMA / GGUF / HF)":
        "LOCAL MODELS FOLDER & MODEL FILE (OLLAMA / GGUF / HF)",
    "İndirilen GGUF, HuggingFace ve Ollama dil modellerinin bulunduğu klasörü veya doğrudan bir model ağırlık dosyasını (.gguf / .safetensors / .onnx) seçin. Seçilen konum uygulama ve Ollama için kalıcı kaydedilir.":
        "Select the folder containing downloaded GGUF, HuggingFace, and Ollama models or pick a model weight file (.gguf / .safetensors / .onnx) directly. Saved permanently for DeepPanda and Ollama.",
    "Henüz sorgulanmadı — sekme açılışında veya 'Model konumunu sorgula' ile güncellenir.":
        "Not queried yet — updates when opening this tab or clicking 'Query model location'.",
    "Varsayılan models klasörü (örn. F:\\DeepPanda Agentic Al\\models)":
        "Default models folder (e.g. F:\\DeepPanda Agentic Al\\models)",
    "İsteğe bağlı Ollama model deposu (varsayılan: <Modeller Klasörü>\\ollama)":
        "Optional Ollama model store (default: <Models Folder>\\ollama)",
    "İsteğe bağlı doğrudan model dosyası (.gguf / .safetensors / .onnx)":
        "Optional direct model file (.gguf / .safetensors / .onnx)",
    "Model deposu": "Model store",
    "Modeller klasörü": "Models folder",
    "Ollama klasörü": "Ollama folder",
    "Model dosyası": "Model file",
    "Klasör Seç…": "Select Folder…",
    "Ollama Seç…": "Select Ollama…",
    "Dosya Seç…": "Select File…",
    "Windows kullanıcı ortam değişkenlerini de güncelle (DEEPPANDA_MODELS_DIR / OLLAMA_MODELS)":
        "Also update Windows user environment variables (DEEPPANDA_MODELS_DIR / OLLAMA_MODELS)",
    "Model konumunu kaydet ve uygula": "Save & apply model location",
    "Varsayılan alana dön": "Restore default folder",
    "Model konumunu sorgula": "Query model location",
    "Modeller klasörünü aç": "Open models folder",
    "Yerel model klasörü ve dosya seçimi hazır.": "Local models folder and file picker ready.",
    "Aktif modeller klasörü ve seçili model dosyası konumu":
        "Active models folder & selected model file location",
    "Modeller klasörü ve model dosyası konumunu değiştir (Kullanıcıya özel)":
        "Change models folder & model file location (Per-user)",
    "Modeller klasörünü varsayılan alana döndür":
        "Reset models folder to default",
}


_LOCALES_DIR = Path(__file__).resolve().parent / "locales"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("tr", "en", "ar")


@lru_cache(maxsize=8)
def load_locale_pack(lang: str) -> dict[str, str]:
    """Load an external Qt UI locale pack (`desktop/locales/<lang>.json`)."""
    clean = normalize_lang(lang)
    if clean == "tr":
        return {}
    path = _LOCALES_DIR / f"{clean}.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
        except (OSError, ValueError):
            pass
    return dict(QT_TR_TO_EN) if clean == "en" else {}


def available_qt_locales() -> tuple[str, ...]:
    """Return available Qt language codes."""
    found = ["tr"]
    if _LOCALES_DIR.is_dir():
        for code in ("en", "ar"):
            if (_LOCALES_DIR / f"{code}.json").is_file():
                found.append(code)
    return tuple(found)


def normalize_lang(raw: str | None) -> str:
    val = str(raw or "").strip().lower()
    if val in {"en", "ar", "tr"}:
        return val
    return "tr"


def tr_text(text: str, lang: str) -> str:
    clean = normalize_lang(lang)
    if clean == "tr":
        return text
    pack = load_locale_pack(clean)
    if text in pack:
        return pack[text]
    if clean == "en":
        return QT_TR_TO_EN.get(text, text)
    return text


def _translate_str(widget: QWidget, prop_key: str, current: str, lang: str) -> str | None:
    if not current:
        return None
    stored = widget.property(prop_key)
    if stored is None:
        en_pack = load_locale_pack("en")
        ar_pack = load_locale_pack("ar")
        if current in QT_TR_TO_EN or current in en_pack or current in ar_pack:
            widget.setProperty(prop_key, current)
            stored = current
        else:
            return None
    orig_tr = str(stored)
    target = tr_text(orig_tr, lang)
    return target if target != current else None


def apply_qt_language(root: QWidget, lang: str) -> None:
    """Recursively translate visible labels, buttons, placeholders, tabs, and headers + apply RTL for Arabic."""
    target_lang = normalize_lang(lang)
    desired_dir = Qt.LayoutDirection.RightToLeft if target_lang == "ar" else Qt.LayoutDirection.LeftToRight
    if root.layoutDirection() != desired_dir:
        root.setLayoutDirection(desired_dir)

    win_title = root.windowTitle()
    next_win = _translate_str(root, "_dp_tr_win_title", win_title, target_lang)
    if next_win is not None:
        root.setWindowTitle(next_win)

    all_widgets = [root, *root.findChildren(QWidget)]
    for w in all_widgets:
        if w.objectName() == "langToggleBtn":
            continue

        tip = w.toolTip()
        next_tip = _translate_str(w, "_dp_tr_tip", tip, target_lang)
        if next_tip is not None:
            w.setToolTip(next_tip)

        if isinstance(w, (QLabel, QPushButton, QCheckBox)):
            next_txt = _translate_str(w, "_dp_tr_text", w.text(), target_lang)
            if next_txt is not None:
                w.setText(next_txt)
        elif isinstance(w, QGroupBox):
            next_title = _translate_str(w, "_dp_tr_title", w.title(), target_lang)
            if next_title is not None:
                w.setTitle(next_title)
        elif isinstance(w, (QLineEdit, QPlainTextEdit)):
            next_ph = _translate_str(w, "_dp_tr_ph", w.placeholderText(), target_lang)
            if next_ph is not None:
                w.setPlaceholderText(next_ph)
        elif isinstance(w, QTabWidget):
            for idx in range(w.count()):
                cur_tab = w.tabText(idx)
                prop = f"_dp_tr_tab_{idx}"
                next_tab = _translate_str(w, prop, cur_tab, target_lang)
                if next_tab is not None:
                    w.setTabText(idx, next_tab)
        elif isinstance(w, QListWidget) and w.objectName() == "nav":
            for idx in range(w.count()):
                item = w.item(idx)
                if item is None:
                    continue
                cur_item = item.text()
                prop = f"_dp_tr_nav_{idx}"
                next_item = _translate_str(w, prop, cur_item, target_lang)
                if next_item is not None:
                    item.setText(next_item)
        elif isinstance(w, QComboBox) and (w.count() <= 12 or w.objectName() == "model_box"):
            for idx in range(w.count()):
                cur_opt = w.itemText(idx)
                prop = f"_dp_tr_opt_{idx}"
                next_opt = _translate_str(w, prop, cur_opt, target_lang)
                if next_opt is not None:
                    w.setItemText(idx, next_opt)
        elif isinstance(w, QTableWidget):
            for col in range(w.columnCount()):
                hdr = w.horizontalHeaderItem(col)
                if hdr is None:
                    continue
                next_hdr = _translate_str(w, f"_dp_tr_th_{col}", hdr.text(), target_lang)
                if next_hdr is not None:
                    hdr.setText(next_hdr)
        elif isinstance(w, QTreeWidget):
            hdr_item = w.headerItem()
            if hdr_item is not None:
                for col in range(w.columnCount()):
                    next_hdr = _translate_str(w, f"_dp_tr_treeh_{col}", hdr_item.text(col), target_lang)
                    if next_hdr is not None:
                        hdr_item.setText(col, next_hdr)
            _translate_tree_items(w, target_lang)


def _translate_tree_items(tree: QTreeWidget, target_lang: str) -> None:
    """Translate QTreeWidget item labels (column 0) recursively, storing originals on each item."""
    from PySide6.QtCore import Qt

    role = int(Qt.ItemDataRole.UserRole) + 77
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop()
        if item is None:
            continue
        original = item.data(0, role)
        if not isinstance(original, str):
            original = item.text(0)
            item.setData(0, role, original)
        translated = tr_text(original, target_lang)
        item.setText(0, translated or original)
        stack.extend(item.child(i) for i in range(item.childCount()))
