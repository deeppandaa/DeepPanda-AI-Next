"""Live bidirectional Turkish <-> English UI translation helper for DeepPanda Qt Control Center."""

from __future__ import annotations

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
}


def normalize_lang(raw: str | None) -> str:
    return "en" if str(raw or "").strip().lower() == "en" else "tr"


def tr_text(text: str, lang: str) -> str:
    if normalize_lang(lang) == "en":
        return QT_TR_TO_EN.get(text, text)
    return text


def _translate_str(widget: QWidget, prop_key: str, current: str, lang: str) -> str | None:
    if not current:
        return None
    stored = widget.property(prop_key)
    if stored is None:
        if current in QT_TR_TO_EN:
            widget.setProperty(prop_key, current)
            stored = current
        else:
            return None
    orig_tr = str(stored)
    target = QT_TR_TO_EN.get(orig_tr, orig_tr) if lang == "en" else orig_tr
    return target if target != current else None


def apply_qt_language(root: QWidget, lang: str) -> None:
    """Recursively translate visible labels, buttons, placeholders, tabs, and headers without mutating data."""
    target_lang = normalize_lang(lang)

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
        elif isinstance(w, QLineEdit) or isinstance(w, QPlainTextEdit) and w.objectName() == "composerInput":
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
        elif isinstance(w, QComboBox) and w.count() <= 12:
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
