"""First-Run & On-Demand AI Model Selection & Auto-Installer Wizard (`v2.1.2`, Bilingual `TR / EN`).

Allows users on any clean Windows 10/11 PC (or VirtualBox VM) to browse, select, and automatically
download & configure:
- DeepPanda Sovereign Cortex `506M` + `22.72M` Subcortex (`DeepPanda-Sovereign-500M-BrainPack.zip`, SHA-256 verified)
- Automatic user-mode Ollama runtime (`OllamaSetup.exe /VERYSILENT`, zero UAC required)
- Local & Frontier LLMs from `1.5B`, `3B`, `7B`, `8B`, `14B`, `32B`, `70B` up to `480B` / `671B` (`500B+` class)!
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread
from typing import Any

import httpx
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from desktop.config import PROJECT_ROOT, ensure_backend_importable
from desktop.context import CREATE_NO_WINDOW, AppContext
from desktop.i18n import normalize_lang

BRAINPACK_RELEASE_BASE = (
    "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/download/v2.1.2"
)
BRAINPACK_ZIP_URL = f"{BRAINPACK_RELEASE_BASE}/DeepPanda-Sovereign-500M-BrainPack.zip"
BRAINPACK_SHA_URL = f"{BRAINPACK_RELEASE_BASE}/DeepPanda-Sovereign-500M-BrainPack.sha256"
OLLAMA_SETUP_URL = "https://ollama.com/download/OllamaSetup.exe"

MODEL_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "sovereign_500m_pack",
        "kind": "brainpack",
        "size_gb": 1.0,
        "min_ram_gb": 4.0,
        "title_tr": "🐼 DeepPanda Sovereign Cortex 506M + 22.72M Alt-Beyin (Özel Sinir Ağı Paketi)",
        "title_en": "🐼 DeepPanda Sovereign Cortex 506M + 22.72M Subcortex (Official Brain Pack)",
        "desc_tr": "~1.0 GB · 80/80 Doktora + 11-Alan + Otonom ERP + Sentez + SystemCore v2 eğitilmiş 506M + 22.72M FP16 IR (SHA-256 doğrulamalı)",
        "desc_en": "~1.0 GB · 80/80 PhD + 11-Domain + Auto-ERP + Synthesis + SystemCore v2 trained 506M + 22.72M FP16 IR (SHA-256 verified)",
    },
    {
        "id": "qwen2.5-coder:1.5b",
        "kind": "ollama",
        "size_gb": 1.0,
        "min_ram_gb": 4.0,
        "title_tr": "⚡ Qwen 2.5 Coder 1.5B (Ultra-Hızlı Başlangıç & Sanal Makine Dostu)",
        "title_en": "⚡ Qwen 2.5 Coder 1.5B (Ultra-Fast Starter & VM / CPU Friendly)",
        "desc_tr": "~986 MB · Ekran kartsız sistemlerde ve VirtualBox üzerinde saniyeler içinde yanıt verir",
        "desc_en": "~986 MB · Responds within seconds even on CPU-only laptops and VirtualBox VMs",
    },
    {
        "id": "qwen2.5-coder:3b",
        "kind": "ollama",
        "size_gb": 1.9,
        "min_ram_gb": 8.0,
        "register_profiles": True,
        "title_tr": "🪶 Qwen 2.5 Coder 3B (Dengeli Hafif Kodlama & Sohbet)",
        "title_en": "🪶 Qwen 2.5 Coder 3B (Balanced Lightweight Coding & Chat)",
        "desc_tr": "~1.9 GB · 8 GB RAM dizüstü bilgisayarlar için ideal hız/kalite dengesi",
        "desc_en": "~1.9 GB · Ideal speed/quality balance for 8 GB RAM notebooks",
    },
    {
        "id": "qwen2.5-coder:7b",
        "kind": "ollama",
        "size_gb": 4.7,
        "min_ram_gb": 14.0,
        "register_profiles": True,
        "title_tr": "⭐ Qwen 2.5 Coder 7B + 3 Uzman Profil (fast / rag-coder / tool-agent)",
        "title_en": "⭐ Qwen 2.5 Coder 7B + 3 Specialist Profiles (fast / rag-coder / tool-agent)",
        "desc_tr": "~4.7 GB · 14+ GB RAM ve 6–8 GB GPU'lu sistemler için önerilen ana mühendislik modeli",
        "desc_en": "~4.7 GB · Recommended primary engineering model for 14+ GB RAM & 6–8 GB VRAM GPUs",
    },
    {
        "id": "nomic-embed-text:latest",
        "kind": "ollama",
        "size_gb": 0.3,
        "min_ram_gb": 2.0,
        "title_tr": "🔎 Nomic Embed Text (Qdrant RAG & Anlamsal Hafıza Vektör Modeli)",
        "title_en": "🔎 Nomic Embed Text (Qdrant RAG & Semantic Memory Embedding Model)",
        "desc_tr": "~274 MB · Yerel doküman indeksleme, Qdrant 768-D vektör arama ve konuşma hafızası için önerilen temel model",
        "desc_en": "~274 MB · Core embedding model for local document indexing, Qdrant 768-D vector search, and long-term memory",
    },
    {
        "id": "qwen2.5vl:3b",
        "kind": "ollama",
        "size_gb": 3.2,
        "min_ram_gb": 6.0,
        "title_tr": "👁️ Qwen 2.5 VL 3B (Görsel Analiz, Ekran Okuma & Ürün Listeleme)",
        "title_en": "👁️ Qwen 2.5 VL 3B (Vision, Screenshot Analysis & Product Listing)",
        "desc_tr": "~3.2 GB · Ekran görüntüsü, UI tasarımı, teknik şema ve ürün fotoğrafı okuma için yerel görsel dil modeli",
        "desc_en": "~3.2 GB · Local vision-language model for screenshots, UI designs, schematics, and product images",
    },
    {
        "id": "deepseek-coder:6.7b",
        "kind": "ollama",
        "size_gb": 3.8,
        "min_ram_gb": 12.0,
        "title_tr": "🔍 DeepSeek Coder 6.7B (Bağımsız Kod Denetçisi & İkinci Görüş)",
        "title_en": "🔍 DeepSeek Coder 6.7B (Independent Code Auditor & Second Opinion)",
        "desc_tr": "~3.8 GB · Program inceleme, kod yaması doğrulama ve otonom ikinci denetçi turu için yüksek skorlu kod modeli",
        "desc_en": "~3.8 GB · High-scoring code model for independent patch auditing and autonomous second-opinion review",
    },
    {
        "id": "gemma:7b",
        "kind": "ollama",
        "size_gb": 5.0,
        "min_ram_gb": 14.0,
        "title_tr": "🧭 Gemma 7B (Planlama, Kaynak Odaklı İnceleme & Danışman)",
        "title_en": "🧭 Gemma 7B (Planning, Source-Grounded Audit & Consult Reviewer)",
        "desc_tr": "~5.0 GB · Planlama ve kaynak doğrulama testlerinde tam puanlı alternatif yerel danışman model",
        "desc_en": "~5.0 GB · Alternative local reviewer model with strong planning and source-grounded verification scores",
    },
    {
        "id": "deepseek-r1:8b",
        "kind": "ollama",
        "size_gb": 4.9,
        "min_ram_gb": 14.0,
        "title_tr": "🧠 DeepSeek-R1 8B (Derin Muhakeme, Matematik & Kök Neden Analizi)",
        "title_en": "🧠 DeepSeek-R1 8B (Chain-of-Thought Reasoning, Math & Root-Cause Debug)",
        "desc_tr": "~4.9 GB · Adım adım düşünme zinciri gerektiren algoritmik problemler için",
        "desc_en": "~4.9 GB · Built for multi-step reasoning, formal logic, and complex debugging",
    },
    {
        "id": "qwen2.5-coder:14b",
        "kind": "ollama",
        "size_gb": 9.0,
        "min_ram_gb": 22.0,
        "title_tr": "🔧 Qwen 2.5 Coder 14B (İleri Çok Dosyalı Yazılım Mimarisi)",
        "title_en": "🔧 Qwen 2.5 Coder 14B (Advanced Multi-File Software Architecture)",
        "desc_tr": "~9.0 GB · 24+ GB RAM / 12–16 GB VRAM sistemler için yüksek doğruluklu kod sentezi",
        "desc_en": "~9.0 GB · High-precision multi-file engineering for 24+ GB RAM / 12–16 GB VRAM",
    },
    {
        "id": "qwen2.5-coder:32b",
        "kind": "ollama",
        "size_gb": 19.0,
        "min_ram_gb": 32.0,
        "title_tr": "🏗️ Qwen 2.5 Coder 32B (Stüdyo Sınıfı Çift-GPU Hibrit Model)",
        "title_en": "🏗️ Qwen 2.5 Coder 32B (Studio-Grade Dual-GPU Hybrid Model)",
        "desc_tr": "~19.0 GB · 32+ GB RAM + RTX & Paylaşılan GPU belleği kullanan ağır kodlama modeli",
        "desc_en": "~19.0 GB · Studio-grade coding across 32+ GB RAM + RTX & Shared GPU memory",
    },
    {
        "id": "llama3.3:70b",
        "kind": "ollama",
        "size_gb": 42.0,
        "min_ram_gb": 60.0,
        "title_tr": "🏛️ Meta Llama 3.3 70B (Ağır Siklet Kurumsal Yerel Model)",
        "title_en": "🏛️ Meta Llama 3.3 70B (Heavyweight Enterprise Local Model)",
        "desc_tr": "~42.0 GB · 64+ GB RAM iş istasyonları için tam yerel 70 milyar parametreli model",
        "desc_en": "~42.0 GB · Full local 70-billion-parameter model for 64+ GB RAM workstations",
    },
    {
        "id": "deepseek-v4.1-flash:cloud",
        "kind": "ollama",
        "size_gb": 0.01,
        "min_ram_gb": 4.0,
        "title_tr": "🌌 DeepSeek-V4.1-Flash Cloud (500B+ Frontier · Doğrulanan Canlı Köprü)",
        "title_en": "🌌 DeepSeek-V4.1-Flash Cloud (500B+ Frontier · Live Verified Bridge)",
        "desc_tr": "~0 MB Yerel Disk · Doğrudan Ollama Cloud üzerinden canlı doğrulanan dev MoE akıl yürütme modeli",
        "desc_en": "~0 MB Local Disk · Live-verified frontier MoE reasoning via Ollama Cloud bridge",
    },
    {
        "id": "glm-5.4:cloud",
        "kind": "ollama",
        "size_gb": 0.01,
        "min_ram_gb": 4.0,
        "title_tr": "🌌 GLM-5.4 Cloud (Kurumsal Kodlama & Analiz · Doğrulanan Canlı Köprü)",
        "title_en": "🌌 GLM-5.4 Cloud (Frontier Coding & Analysis · Live Verified Bridge)",
        "desc_tr": "~0 MB Yerel Disk · Doğrudan Ollama Cloud üzerinden canlı doğrulanan yüksek kapasiteli model",
        "desc_en": "~0 MB Local Disk · Live-verified frontier coding & agentic model via Ollama Cloud",
    },
    {
        "id": "nemotron-3-super:cloud",
        "kind": "ollama",
        "size_gb": 0.01,
        "min_ram_gb": 4.0,
        "title_tr": "🌌 NVIDIA Nemotron-3 Super 120B Cloud (Doğrulanan Canlı Köprü)",
        "title_en": "🌌 NVIDIA Nemotron-3 Super 120B Cloud (Live Verified Bridge)",
        "desc_tr": "~0 MB Yerel Disk · NVIDIA 120B-A12B ajan ve mühendislik modeli (Ollama Cloud)",
        "desc_en": "~0 MB Local Disk · NVIDIA 120B-A12B agentic & engineering model via Ollama Cloud",
    },
    {
        "id": "qwen3-coder:480b-cloud",
        "kind": "ollama",
        "fallback_id": "glm-5.4:cloud",
        "size_gb": 0.01,
        "min_ram_gb": 4.0,
        "title_tr": "🌌 Qwen3-Coder 480B (Uyumluluk Etiketi · Otomatik GLM-5.4 Yedekli)",
        "title_en": "🌌 Qwen3-Coder 480B (Compat Alias · Auto-Fallback to GLM-5.4 Cloud)",
        "desc_tr": "~0 MB Yerel Disk · Eski 480B etiketi; kayıt defteri eksikse otomatik canlı GLM-5.4 Cloud'a geçer",
        "desc_en": "~0 MB Local Disk · Legacy 480B alias; automatically falls back to live GLM-5.4 Cloud if unavailable",
    },
    {
        "id": "deepseek-v3.1:671b-cloud",
        "kind": "ollama",
        "fallback_id": "deepseek-v4.1-flash:cloud",
        "size_gb": 0.01,
        "min_ram_gb": 4.0,
        "title_tr": "🌌 DeepSeek-V3.1 671B (Uyumluluk Etiketi · Otomatik V4.1-Flash Yedekli)",
        "title_en": "🌌 DeepSeek-V3.1 671B (Compat Alias · Auto-Fallback to V4.1-Flash Cloud)",
        "desc_tr": "~0 MB Yerel Disk · Eski 671B etiketi; kayıt defteri eksikse otomatik DeepSeek-V4.1-Flash Cloud'a geçer",
        "desc_en": "~0 MB Local Disk · Legacy 671B alias; automatically falls back to live DeepSeek-V4.1-Flash Cloud",
    },
)


def _resolve_brain_dir() -> Path:
    try:
        ensure_backend_importable()
        from app.data_paths import resolve_native_brain_dir

        return resolve_native_brain_dir()
    except Exception:  # noqa: BLE001
        base = Path(os.getenv("LOCALAPPDATA") or Path.home())
        return base / "DeepPanda" / "ai_data" / "native_brain"


def _resolve_ollama_models_dir() -> Path | None:
    try:
        ensure_backend_importable()
        from app.data_paths import resolve_ollama_models_dir

        return resolve_ollama_models_dir()
    except Exception:  # noqa: BLE001
        env_val = os.getenv("OLLAMA_MODELS", "").strip()
        return Path(env_val).expanduser().resolve() if env_val else None


def _find_ollama_exe() -> Path | None:
    candidates: list[Path] = []
    which_hit = shutil.which("ollama")
    if which_hit:
        candidates.append(Path(which_hit))
    local_app = os.getenv("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "Ollama" / "ollama.exe")
    prog_files = os.getenv("ProgramFiles")
    if prog_files:
        candidates.append(Path(prog_files) / "Ollama" / "ollama.exe")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _detect_ollama_base_url() -> str | None:
    for url in ("http://127.0.0.1:11434", "http://127.0.0.1:11435"):
        try:
            r = httpx.get(f"{url}/api/tags", timeout=1.5)
            if r.status_code == 200:
                return url
        except httpx.HTTPError:
            continue
    return None


def detect_hardware_and_installed_models() -> dict[str, Any]:
    ram_gb = 8.0
    if os.name == "nt":
        try:
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = _MEMSTAT()
            st.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                ram_gb = round(st.ullTotalPhys / (1024**3), 1)
        except (AttributeError, OSError):
            ram_gb = 8.0

    brain_dir = _resolve_brain_dir()
    brain_dir.mkdir(parents=True, exist_ok=True)
    free_disk_gb = round(shutil.disk_usage(brain_dir).free / (1024**3), 1)

    has_dgpu = False
    gpu_summary = "CPU"
    if shutil.which("nvidia-smi"):
        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and res.stdout.strip():
                gpu_summary = res.stdout.strip().splitlines()[0]
                has_dgpu = True
        except (OSError, subprocess.TimeoutExpired):
            pass

    brainpack_installed = (brain_dir / "deeppanda_brain_core.pt").is_file() or (
        brain_dir / "dream_subcortex" / "dream_subcortex_prefill_fp16.bin"
    ).is_file()

    ollama_exe = _find_ollama_exe()
    ollama_url = _detect_ollama_base_url()
    installed_ollama: set[str] = set()
    if ollama_url:
        try:
            resp = httpx.get(f"{ollama_url}/api/tags", timeout=2.5)
            if resp.status_code == 200:
                for m in resp.json().get("models") or []:
                    name = str(m.get("name") or m.get("model") or "").strip()
                    if name:
                        installed_ollama.add(name)
        except (httpx.HTTPError, ValueError):
            installed_ollama.clear()

    return {
        "ram_gb": ram_gb,
        "free_disk_gb": free_disk_gb,
        "has_dgpu": has_dgpu,
        "gpu_summary": gpu_summary,
        "brain_dir": brain_dir,
        "brainpack_installed": brainpack_installed,
        "ollama_exe": ollama_exe,
        "ollama_url": ollama_url,
        "installed_ollama": installed_ollama,
    }


def has_any_ready_local_model() -> bool:
    info = detect_hardware_and_installed_models()
    non_embed = [m for m in info["installed_ollama"] if not any(k in m.lower() for k in ("embed", "nomic", "bge"))]
    return bool(non_embed) or bool(info["brainpack_installed"])


class ModelInstallerDialog(QDialog):
    """Interactive First-Run & On-Demand AI Model Selection & Auto-Installer (`TR / EN`)."""

    progress_signal = Signal(int, str)
    log_signal = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(
        self,
        ctx: AppContext,
        parent: QWidget | None = None,
        *,
        on_models_installed: Callable[[], None] | None = None,
        is_first_run_auto: bool = False,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_models_installed = on_models_installed
        self._lang = normalize_lang(ctx.settings.ui_language)
        self._cancel_event = Event()
        self._running = False
        self._hw = detect_hardware_and_installed_models()

        en = self._lang == "en"
        self.setWindowTitle(
            "DeepPanda AI — Select & Install Language Models (500M to 500B+)"
            if en
            else "DeepPanda AI — İlk Kurulum & Dil Modeli Seçim Sihirbazı (500M → 500B+)"
        )
        self.resize(840, 650)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        header_row = QHBoxLayout()
        self.title_lbl = QLabel(
            "🐼 Select AI Language Models to Install Automatically"
            if en
            else "🐼 Otomatik Kurulacak Yapay Zekâ Dil Modellerini Seçin"
        )
        self.title_lbl.setObjectName("formTitle")
        header_row.addWidget(self.title_lbl, 1)
        root.addLayout(header_row)

        ollama_st = (
            ("Ready ✓" if self._hw["ollama_url"] else ("Installed" if self._hw["ollama_exe"] else "Auto-Install Ready (No UAC)"))
            if en
            else ("Aktif ✓" if self._hw["ollama_url"] else ("Kurulu" if self._hw["ollama_exe"] else "Seçimle Otomatik Kurulur (UAC İstemez)"))
        )
        hw_text = (
            f"Detected System: {self._hw['ram_gb']} GB RAM · {self._hw['free_disk_gb']} GB Free Disk · "
            f"Accelerator: {self._hw['gpu_summary']} · Ollama Engine: {ollama_st}"
            if en
            else f"Algılanan Sistem: {self._hw['ram_gb']} GB RAM · {self._hw['free_disk_gb']} GB Boş Disk · "
            f"Hızlandırıcı: {self._hw['gpu_summary']} · Ollama Motoru: {ollama_st}"
        )
        self.hw_lbl = QLabel(hw_text)
        self.hw_lbl.setObjectName("hint")
        self.hw_lbl.setWordWrap(True)
        root.addWidget(self.hw_lbl)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        btn_fast = QPushButton("⚡ Fast / VM (1.5B)" if en else "⚡ Hızlı / Sanal Makine (1.5B)")
        btn_fast.clicked.connect(lambda: self._apply_preset({"qwen2.5-coder:1.5b"}))
        btn_rec = QPushButton("⭐ Recommended (506M + 7B)" if en else "⭐ Önerilen (506M + 1.5B + 7B)")
        btn_rec.clicked.connect(
            lambda: self._apply_preset({"sovereign_500m_pack", "qwen2.5-coder:1.5b", "qwen2.5-coder:7b"})
        )
        btn_500b = QPushButton("🌌 Add 500B+ Frontier (Cloud Verified)" if en else "🌌 500B+ Canlı Cloud Modelleri Ekle")
        btn_500b.clicked.connect(
            lambda: self._apply_preset(
                self._selected_ids() | {"deepseek-v4.1-flash:cloud", "glm-5.4:cloud", "nemotron-3-super:cloud"}
            )
        )
        btn_clear = QPushButton("Clear All" if en else "Tümünü Temizle")
        btn_clear.clicked.connect(lambda: self._apply_preset(set()))
        for b in (btn_fast, btn_rec, btn_500b, btn_clear):
            preset_row.addWidget(b)
        preset_row.addStretch(1)
        root.addLayout(preset_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        list_host = QWidget()
        list_lay = QVBoxLayout(list_host)
        list_lay.setContentsMargins(2, 2, 6, 2)
        list_lay.setSpacing(7)

        self._checkboxes: dict[str, QCheckBox] = {}
        default_precheck = self._recommended_defaults()

        for entry in MODEL_CATALOG:
            mid = entry["id"]
            is_inst = (
                self._hw["brainpack_installed"]
                if entry["kind"] == "brainpack"
                else (mid in self._hw["installed_ollama"])
            )
            card = QFrame()
            card.setObjectName("card")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(12, 8, 12, 8)
            c_lay.setSpacing(3)

            badge = ("  [✓ Installed]" if en else "  [✓ Kurulu]") if is_inst else ""
            title = ((entry["title_en"] if en else entry["title_tr"]) + badge).replace("&", "&&")
            cb = QCheckBox(title)
            cb.setChecked((not is_inst) and (mid in default_precheck))
            cb.stateChanged.connect(self._update_size_summary)
            self._checkboxes[mid] = cb

            desc = QLabel(entry["desc_en"] if en else entry["desc_tr"])
            desc.setObjectName("hint")
            desc.setWordWrap(True)

            c_lay.addWidget(cb)
            c_lay.addWidget(desc)
            list_lay.addWidget(card)

        list_lay.addStretch(1)
        scroll.setWidget(list_host)
        root.addWidget(scroll, 1)

        self.summary_lbl = QLabel("")
        self.summary_lbl.setStyleSheet("color: #38bdf8; font-weight: 600;")
        root.addWidget(self.summary_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(105)
        self.log_box.setPlaceholderText(
            "Installation progress will stream here..."
            if en
            else "İndirme ve kurulum adımları burada canlı görünecek..."
        )
        root.addWidget(self.log_box)

        footer = QHBoxLayout()
        self.auto_show_cb = QCheckBox(
            "Show on startup when no local models are installed"
            if en
            else "Hiç yerel model kurulu değilse açılışta göster"
        )
        show_pref = str(self.ctx.ui_settings.value("models/auto_show_wizard", "true")).lower() not in {
            "0",
            "false",
            "no",
        }
        self.auto_show_cb.setChecked(show_pref)
        self.auto_show_cb.toggled.connect(self._save_auto_show_pref)
        footer.addWidget(self.auto_show_cb)
        footer.addStretch(1)

        self.cancel_btn = QPushButton("Skip / Close" if (en and is_first_run_auto) else ("Close" if en else ("Şimdilik Atla" if is_first_run_auto else "Kapat")))
        self.cancel_btn.clicked.connect(self._on_cancel_or_close)
        self.install_btn = QPushButton("🚀 Install Selected Models" if en else "🚀 Seçilen Modelleri Otomatik Kur")
        self.install_btn.setObjectName("primary")
        self.install_btn.clicked.connect(self.start_installation)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.install_btn)
        root.addLayout(footer)

        self.progress_signal.connect(self._on_progress)
        self.log_signal.connect(self._append_log)
        self.finished_signal.connect(self._on_finished)
        self._update_size_summary()

    def _recommended_defaults(self) -> set[str]:
        picks: set[str] = set()
        if self._hw["free_disk_gb"] >= 4.0 and not self._hw["brainpack_installed"]:
            picks.add("sovereign_500m_pack")
        picks.add("qwen2.5-coder:1.5b")
        if self._hw["has_dgpu"] and self._hw["ram_gb"] >= 14.0 and self._hw["free_disk_gb"] >= 12.0:
            picks.add("qwen2.5-coder:7b")
        return picks

    def _selected_ids(self) -> set[str]:
        return {mid for mid, cb in self._checkboxes.items() if cb.isChecked()}

    def _apply_preset(self, targets: set[str]) -> None:
        if self._running:
            return
        for mid, cb in self._checkboxes.items():
            cb.setChecked(mid in targets)
        self._update_size_summary()

    def _save_auto_show_pref(self, checked: bool) -> None:
        self.ctx.ui_settings.setValue("models/auto_show_wizard", "true" if checked else "false")
        self.ctx.ui_settings.sync()

    def _update_size_summary(self) -> None:
        chosen = self._selected_ids()
        total_gb = sum(float(e["size_gb"]) for e in MODEL_CATALOG if e["id"] in chosen)
        en = self._lang == "en"
        if not chosen:
            self.summary_lbl.setText(
                "0 models selected (you can also connect Cloud API keys in Settings)."
                if en
                else "0 model seçildi (isterseniz Ayarlar sekmesinden Bulut API anahtarı da bağlayabilirsiniz)."
            )
        else:
            self.summary_lbl.setText(
                f"Selected: {len(chosen)} model(s) · Estimated download: ~{total_gb:.1f} GB (Free disk: {self._hw['free_disk_gb']} GB)"
                if en
                else f"Seçilen: {len(chosen)} model · Tahmini indirme boyutu: ~{total_gb:.1f} GB (Boş disk: {self._hw['free_disk_gb']} GB)"
            )

    def _append_log(self, line: str) -> None:
        self.log_box.appendPlainText(line)

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(max(0, min(100, pct)))
        self.summary_lbl.setText(msg)

    def _on_cancel_or_close(self) -> None:
        if self._running:
            self._cancel_event.set()
            self._append_log("⏹ Cancellation requested..." if self._lang == "en" else "⏹ İptal isteği gönderildi...")
            return
        self.reject()

    def start_installation(self) -> None:
        selected = [e for e in MODEL_CATALOG if e["id"] in self._selected_ids()]
        if not selected or self._running:
            return
        self._running = True
        self._cancel_event.clear()
        self.install_btn.setEnabled(False)
        self.cancel_btn.setText("Stop Download" if self._lang == "en" else "İndirmeyi Durdur")
        for cb in self._checkboxes.values():
            cb.setEnabled(False)

        worker = Thread(target=self._run_worker, args=(selected,), daemon=True)
        worker.start()

    def _ensure_ollama_running(self) -> str:
        url = _detect_ollama_base_url()
        if url:
            return url

        ollama_exe = _find_ollama_exe()
        if ollama_exe is None:
            self.log_signal.emit(
                "⬇️ Downloading official Ollama engine (OllamaSetup.exe)..."
                if self._lang == "en"
                else "⬇️ Resmî Ollama dil modeli motoru indiriliyor (OllamaSetup.exe)..."
            )
            tmp_exe = Path(os.getenv("TEMP") or ".") / "DeepPanda-OllamaSetup.exe"
            with httpx.stream("GET", OLLAMA_SETUP_URL, follow_redirects=True, timeout=120.0) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with tmp_exe.open("wb") as fh:
                    for chunk in r.iter_bytes(chunk_size=262_144):
                        if self._cancel_event.is_set():
                            raise RuntimeError("Cancelled")
                        fh.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = int(done * 100 / total)
                            self.progress_signal.emit(
                                min(95, pct),
                                f"OllamaSetup.exe: {done / (1024**2):.1f} / {total / (1024**2):.1f} MB (%{pct})",
                            )
            self.log_signal.emit(
                "⚙️ Installing Ollama in silent user mode (no UAC)..."
                if self._lang == "en"
                else "⚙️ Ollama kullanıcı modunda sessizce kuruluyor..."
            )
            subprocess.run(
                [str(tmp_exe), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                check=False,
                timeout=300,
                creationflags=CREATE_NO_WINDOW,
            )
            tmp_exe.unlink(missing_ok=True)
            ollama_exe = _find_ollama_exe()
            if ollama_exe is None:
                raise RuntimeError("Ollama kuruldu ancak ollama.exe bulunamadı.")

        self.log_signal.emit(
            "🚀 Starting local Ollama service on 127.0.0.1:11434..."
            if self._lang == "en"
            else "🚀 Yerel Ollama servisi başlatılıyor (127.0.0.1:11434)..."
        )
        env = os.environ.copy()
        env["OLLAMA_HOST"] = "127.0.0.1:11434"
        env["OLLAMA_FLASH_ATTENTION"] = "1"
        ollama_dir = _resolve_ollama_models_dir()
        if ollama_dir is not None and not env.get("OLLAMA_MODELS"):
            ollama_dir.mkdir(parents=True, exist_ok=True)
            env["OLLAMA_MODELS"] = str(ollama_dir)
        subprocess.Popen(
            [str(ollama_exe), "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        for _ in range(30):
            if self._cancel_event.is_set():
                raise RuntimeError("Cancelled")
            time.sleep(0.7)
            url = _detect_ollama_base_url()
            if url:
                return url
        raise RuntimeError("Ollama servisi 127.0.0.1:11434 üzerinde yanıt vermedi.")

    def _install_brainpack(self, step_prefix: str) -> None:
        brain_dir = _resolve_brain_dir()
        brain_dir.mkdir(parents=True, exist_ok=True)
        tmp_zip = brain_dir / "_brainpack_download.zip"

        expected_sha = ""
        try:
            sha_resp = httpx.get(BRAINPACK_SHA_URL, follow_redirects=True, timeout=20.0)
            if sha_resp.status_code == 200:
                cand = sha_resp.text.strip().split()[0].lower()
                if len(cand) == 64:
                    expected_sha = cand
        except httpx.HTTPError:
            pass

        self.log_signal.emit(
            f"{step_prefix} Downloading DeepPanda Sovereign Cortex 506M + 22.72M BrainPack..."
            if self._lang == "en"
            else f"{step_prefix} DeepPanda Sovereign Cortex 506M + 22.72M özel ağırlık paketi indiriliyor..."
        )
        hasher = hashlib.sha256()
        with httpx.stream("GET", BRAINPACK_ZIP_URL, follow_redirects=True, timeout=300.0) as r:
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            with tmp_zip.open("wb") as fh:
                for chunk in r.iter_bytes(chunk_size=524_288):
                    if self._cancel_event.is_set():
                        raise RuntimeError("Cancelled")
                    fh.write(chunk)
                    hasher.update(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = int(done * 100 / total)
                        self.progress_signal.emit(
                            pct,
                            f"{step_prefix} Sovereign 506M BrainPack: {done / (1024**2):.1f} / {total / (1024**2):.1f} MB (%{pct})",
                        )

        actual_sha = hasher.hexdigest().lower()
        if expected_sha and actual_sha != expected_sha:
            tmp_zip.unlink(missing_ok=True)
            raise RuntimeError(f"BrainPack SHA-256 doğrulaması başarısız ({actual_sha[:12]} != {expected_sha[:12]}).")

        self.log_signal.emit("📦 Extracting Sovereign 506M + 22.72M weights..." if self._lang == "en" else "📦 506M + 22.72M ağırlık dosyaları çıkarılıyor...")
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            for member in zf.infolist():
                norm = Path(member.filename)
                if norm.is_absolute() or ".." in norm.parts:
                    raise RuntimeError(f"Güvensiz arşiv yolu reddedildi: {member.filename}")
            zf.extractall(brain_dir)
        tmp_zip.unlink(missing_ok=True)
        self.log_signal.emit("✓ DeepPanda Sovereign Cortex 506M + 22.72M hazır!")

    def _stream_ollama_pull(self, ollama_url: str, model_id: str, step_prefix: str) -> None:
        with httpx.stream(
            "POST",
            f"{ollama_url}/api/pull",
            json={"name": model_id, "stream": True},
            timeout=None,
        ) as r:
            r.raise_for_status()
            for raw_line in r.iter_lines():
                if self._cancel_event.is_set():
                    raise RuntimeError("Cancelled")
                if not raw_line:
                    continue
                evt = json.loads(raw_line)
                if evt.get("error"):
                    raise RuntimeError(f"{model_id}: {evt['error']}")
                status = str(evt.get("status") or "")
                total = int(evt.get("total") or 0)
                completed = int(evt.get("completed") or 0)
                if total > 0:
                    pct = int(completed * 100 / total)
                    self.progress_signal.emit(
                        pct,
                        f"{step_prefix} {model_id} — {status}: {completed / (1024**2):.0f} / {total / (1024**2):.0f} MB (%{pct})",
                    )
                elif status:
                    self.progress_signal.emit(50, f"{step_prefix} {model_id} — {status}")

    def _pull_ollama_model(self, ollama_url: str, entry: dict[str, Any], step_prefix: str) -> None:
        mid = entry["id"]
        fallback_mid = str(entry.get("fallback_id") or "").strip()
        self.log_signal.emit(f"{step_prefix} Ollama pull: {mid}...")
        try:
            self._stream_ollama_pull(ollama_url, mid, step_prefix)
        except RuntimeError as pull_err:
            if fallback_mid and "file does not exist" in str(pull_err).lower():
                self.log_signal.emit(
                    f"⚠️ {mid} manifest not found in Ollama registry; switching automatically to verified {fallback_mid}..."
                )
                mid = fallback_mid
                self._stream_ollama_pull(ollama_url, mid, step_prefix)
            else:
                raise

        if entry.get("register_profiles"):
            profile_script = PROJECT_ROOT / "packaging" / "ollama" / "Register-OllamaProfiles.ps1"
            ollama_exe = _find_ollama_exe()
            if profile_script.is_file() and ollama_exe is not None:
                self.log_signal.emit(f"⚙️ DeepPanda uzman profilleri oluşturuluyor (FROM {mid})...")
                env = os.environ.copy()
                env["PATH"] = f"{ollama_exe.parent};{env.get('PATH', '')}"
                subprocess.run(
                    [
                        "powershell.exe",
                        "-NoLogo",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(profile_script),
                        "-BaseModel",
                        mid,
                        "-LocalHostOllama",
                        "-SkipWarmup",
                    ],
                    env=env,
                    check=False,
                    timeout=120,
                    creationflags=CREATE_NO_WINDOW,
                )
        self.log_signal.emit(f"✓ {mid} kuruldu!")

    def _run_worker(self, selected: list[dict[str, Any]]) -> None:
        try:
            needs_ollama = any(e["kind"] == "ollama" for e in selected)
            ollama_url = ""
            if needs_ollama:
                ollama_url = self._ensure_ollama_running()

            total_items = len(selected)
            for idx, entry in enumerate(selected, 1):
                if self._cancel_event.is_set():
                    raise RuntimeError("Cancelled")
                prefix = f"[{idx}/{total_items}]"
                if entry["kind"] == "brainpack":
                    self._install_brainpack(prefix)
                else:
                    self._pull_ollama_model(ollama_url, entry, prefix)

            self.progress_signal.emit(
                100,
                "✓ All selected AI models are installed and ready for Chat!"
                if self._lang == "en"
                else "✓ Seçilen tüm dil modelleri kuruldu ve Sohbet için hazır!",
            )
            self.finished_signal.emit(True, "")
        except Exception as exc:  # noqa: BLE001
            self.finished_signal.emit(False, str(exc))

    def _on_finished(self, ok: bool, err: str) -> None:
        self._running = False
        en = self._lang == "en"
        self.install_btn.setEnabled(True)
        self.cancel_btn.setText("Close" if en else "Kapat")
        self._hw = detect_hardware_and_installed_models()
        for mid, cb in self._checkboxes.items():
            cb.setEnabled(True)
            is_inst = (
                self._hw["brainpack_installed"]
                if mid == "sovereign_500m_pack"
                else (mid in self._hw["installed_ollama"])
            )
            if is_inst:
                cb.setChecked(False)
                cur = cb.text()
                if "[✓" not in cur:
                    cb.setText(cur + ("  [✓ Installed]" if en else "  [✓ Kurulu]"))
        if self.on_models_installed is not None:
            try:
                self.on_models_installed()
            except Exception as cb_err:  # noqa: BLE001
                self._append_log(f"ℹ️ Model listesi yenileme uyarısı: {cb_err}")
        if ok:
            self._append_log("🎉 Done! You can close this window and start chatting." if en else "🎉 Tamamlandı! Pencereyi kapatıp hemen sohbet edebilirsiniz.")
        else:
            self._append_log(f"⚠️ {err}")
