from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from desktop.api import ApiError
from desktop.config import PROJECT_ROOT
from desktop.context import AppContext, confirm, error_text
from desktop.host_commands import API_LOGS, COMPOSE_STATUS
from desktop.tasks import run_background
from desktop.widgets import StatusLabel, mono_font

PRIMARY_MODEL = "qwen2.5-coder:7b"
CARDS = [("api", "API"), ("ollama", "Ollama / Qwen 2.5"), ("cloud_providers", "Hibrit Bulut (Claude/GPT/Gemini)"),
         ("graphify", "graphify"), ("db_manager", "DB yöneticisi"), ("web", "Web arayüzü")]


class StatusCard(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        heading.setWordWrap(True)
        self.state = QLabel("…")
        self.state.setObjectName("cardState")
        self.state.setWordWrap(True)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setObjectName("hint")
        layout.addWidget(heading)
        layout.addWidget(self.state)
        layout.addWidget(self.detail)

    def set(self, ok: bool | None, state: str, detail: str = "") -> None:
        self.state.setProperty("kind", "ok" if ok else ("warn" if ok is None else "error"))
        self.state.setText(("● " if ok else "○ ") + state)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.detail.setText(detail)


class SystemPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        top_scroll = QScrollArea()
        top_scroll.setWidgetResizable(True)
        top_scroll.setFrameShape(QFrame.Shape.NoFrame)
        top_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        top_widget = QWidget()
        layout = QVBoxLayout(top_widget)
        layout.setContentsMargins(18, 16, 18, 10)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Sistem ve Altyapı Durumu")
        title.setObjectName("formTitle")
        header.addWidget(title, 1)
        refresh_btn = QPushButton("Durumu yenile")
        refresh_btn.setObjectName("primary")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        web_btn = QPushButton("Web arayüzünü aç")
        web_btn.clicked.connect(self.open_web)
        header.addWidget(web_btn)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards: dict[str, StatusCard] = {}
        for index, (key, card_title) in enumerate(CARDS):
            card = StatusCard(card_title)
            self.cards[key] = card
            grid.addWidget(card, index // 3, index % 3)
        layout.addLayout(grid)

        groups = [
            ("SERVİS VE KONTEYNERLER", [
                ("Yığını başlat", self.compose_up),
                ("Konteyner durumu", self.compose_ps),
                ("API günlükleri", self.api_logs),
                ("API'yi yeniden derle", self.rebuild_api),
                ("Normal profili başlat", self.start_default_profile),
                ("Temiz profili başlat", self.start_clean_profile),
            ]),
            ("MODELLER, ARAÇLAR VE TANILAMA", [
                ("Qwen 2.5 indir", self.pull_model),
                ("MCP araçlarını kur", self.install_local_tools),
                ("MCP doğrula", self.verify_local_tools),
                ("Cline kur / doğrula", self.install_cline),
                ("Gemini CLI doğrula", self.verify_gemini_cli),
                ("Kurulum denetimi (Doctor)", self.doctor),
                ("Kurulum izleyici (Discover)", self.install_tracer),
                ("Tanılama taraması", self.diagnostics),
                ("Hata koçu", self.error_bot),
            ]),
        ]
        actions_card = QFrame()
        actions_card.setObjectName("card")
        actions_layout = QVBoxLayout(actions_card)
        actions_layout.setContentsMargins(14, 12, 14, 12)
        actions_layout.setSpacing(8)
        for group_title, buttons in groups:
            lbl = QLabel(group_title)
            lbl.setObjectName("groupLabel")
            actions_layout.addWidget(lbl)
            btn_grid = QGridLayout()
            btn_grid.setSpacing(6)
            for idx, (text, slot) in enumerate(buttons):
                button = QPushButton(text)
                button.clicked.connect(slot)
                btn_grid.addWidget(button, idx // 3, idx % 3)
            actions_layout.addLayout(btn_grid)
        layout.addWidget(actions_card)
        layout.addStretch(1)
        top_scroll.setWidget(top_widget)

        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(18, 6, 18, 14)
        bottom_layout.setSpacing(6)
        self.status = StatusLabel()
        bottom_layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(mono_font())
        self.log.setMinimumHeight(140)
        self.log.setPlaceholderText("Sistem, Docker ve tanılama çıktıları burada görünür.")
        bottom_layout.addWidget(self.log, 1)

        splitter.addWidget(top_scroll)
        splitter.addWidget(bottom_widget)
        splitter.setSizes([565, 255])
        outer.addWidget(splitter)

    def activate(self) -> None:
        self.refresh()

    # ---------- status ----------
    def refresh(self) -> None:
        api, settings = self.ctx.api, self.ctx.settings

        def probe(url: str) -> bool:
            try:
                return httpx.get(url, timeout=3).status_code < 500
            except httpx.HTTPError:
                return False

        def work() -> dict[str, Any]:
            out: dict[str, Any] = {}
            try:
                api.health()
                out["api"] = (True, "çalışıyor", api.base_url)
            except ApiError as exc:
                out["api"] = (False, "ulaşılamıyor", exc.detail)
                for key in ("ollama", "cloud_providers", "graphify"):
                    out[key] = (None, "API kapalı", "")
            if out["api"][0]:
                try:
                    models = api.models()
                    names = [item.get("name") or item.get("model") for item in models.get("models", [])]
                    has_primary = PRIMARY_MODEL in names
                    out["ollama"] = (has_primary, f"{len(names)} model",
                                     f"Varsayılan: {models.get('default_model')}"
                                     + ("" if has_primary else f"\n{PRIMARY_MODEL} yok → 'Qwen 2.5 modelini indir'"))
                except ApiError as exc:
                    out["ollama"] = (False, "ulaşılamıyor", exc.detail)
                try:
                    cloud_cat = api.action("cloud_providers", "catalog", {})
                    active_cloud = [p["name"] for p in cloud_cat.get("providers", []) if p.get("configured")]
                    out["cloud_providers"] = (
                        bool(active_cloud) or None,
                        f"{len(active_cloud)} aktif" if active_cloud else "anahtar yok",
                        ", ".join(active_cloud[:4]) if active_cloud else "Ayarlar › Ortak Hibrit Bulut Merkezi",
                    )
                except ApiError as exc:
                    out["cloud_providers"] = (False, "hata", exc.detail)
                try:
                    graph = api.action("graphify", "status", {})
                    out["graphify"] = (bool(graph.get("exists")), "grafik hazır" if graph.get("exists") else "grafik yok",
                                       graph.get("hint") or graph.get("graph_path", ""))
                except ApiError as exc:
                    out["graphify"] = (False, "hata", exc.detail)
            manager = probe(settings.db_manager_url)
            out["db_manager"] = (manager or None, "çalışıyor" if manager else "kapalı (isteğe bağlı)", settings.db_manager_url)
            web = probe(settings.web_url)
            if web:
                out["web"] = (True, "çalışıyor", settings.web_url)
            elif probe(settings.api_url.rstrip("/") + "/portal.html"):
                out["web"] = (True, "çalışıyor (Standalone)", settings.api_url)
            else:
                out["web"] = (None, "kapalı (isteğe bağlı)", settings.web_url)
            return out

        self.status.set("Durum kontrol ediliyor…", "busy")

        def done(out: dict[str, Any]) -> None:
            for key, value in out.items():
                self.cards[key].set(*value)
            self.status.set("Durum güncellendi.", "ok")

        run_background(work, done, lambda error: self.status.set(error_text(error), "error"))

    # ---------- docker ----------
    def install_local_tools(self) -> None:
        if confirm(
            self, "Node 24 ve sabitlenmiş beş MCP sunucusu proje içindeki .tools/tools alanına indirilsin mi?\n"
            "Global kurulum yapılmaz; dosya aracı ayrı çalışma klasörüne salt okunur erişir. "
            "Tarayıcı ve native analiz motorları indirilmez."
        ):
            self._run("Yerel MCP kurulumu", self._local_tools_command())

    def verify_local_tools(self) -> None:
        if confirm(self, "Beş yerel MCP süreci başlatılıp yalnızca araç listeleri doğrulansın mı?"):
            self._run("Yerel MCP doğrulaması", [*self._local_tools_command(), "-VerifyOnly"])

    def install_cline(self) -> None:
        if confirm(self, "Resmî sabit sürümlü Cline CLI proje içindeki .tools alanına indirilsin mi?\n"
                         "Global kurulum veya mevcut VS Code hesabından kimlik bilgisi kopyalama yapılmaz."):
            self._run("Cline kurulumu", [
                "powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(PROJECT_ROOT / "setup-cline.ps1"),
            ])

    def verify_gemini_cli(self) -> None:
        self._run("Gemini CLI doğrulaması", [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-File",
            str(PROJECT_ROOT / "setup-gemini-cli.ps1"), "-VerifyOnly",
        ])

    def doctor(self) -> None:
        python = Path(self.ctx.settings.project_dir) / ".venv" / "Scripts" / "python.exe"
        script = Path(self.ctx.settings.project_dir) / "tools" / "deeppanda_doctor.py"
        self._run("Kurulum ve araç denetimi", [
            str(python), str(script),
            "--api-url", self.ctx.settings.api_url,
            "--web-url", self.ctx.settings.web_url,
            "--db-manager-url", self.ctx.settings.db_manager_url,
        ])

    def install_tracer(self) -> None:
        python = Path(self.ctx.settings.project_dir) / ".venv" / "Scripts" / "python.exe"
        script = Path(self.ctx.settings.project_dir) / "tools" / "install_tracer.py"
        self._run("Kurulum izleyici keşfi (salt okunur)", [str(python), str(script), "discover"])

    def error_bot(self) -> None:
        python = Path(self.ctx.settings.project_dir) / ".venv" / "Scripts" / "python.exe"
        script = Path(self.ctx.settings.project_dir) / "tools" / "deeppanda_error_bot.py"
        self._run("Hata koçu", [
            str(python), str(script),
            "--api-url", self.ctx.settings.api_url,
            "--web-url", self.ctx.settings.web_url,
            "--db-manager-url", self.ctx.settings.db_manager_url,
        ])

    def start_clean_profile(self) -> None:
        if confirm(
            self,
            "Yeni ve izole Docker profili başlatılsın mı?",
            details=(
                "Mevcut standart profil durdurulur; etkin AI istekleri kesilebilir. "
                "Yeni deeppanda-ai-clean profili ayrı Docker volume'ları kullanır. "
                "Hiçbir volume silinmez; standart profile dönülebilir. "
                "Eksik image'lar indirilebilir."
            ),
        ):
            self._switch_compose_profile("clean")

    def start_default_profile(self) -> None:
        if confirm(
            self,
            "Standart Docker profili başlatılsın mı?",
            details=(
                "Temiz profil durdurulur ve deeppanda-ai-next profili başlatılır. "
                "Her iki profilin Docker volume'ları korunur. "
                "Eksik image'lar indirilebilir."
            ),
        ):
            self._switch_compose_profile("default")

    def _switch_compose_profile(self, target: str) -> None:
        script = Path(self.ctx.settings.project_dir) / "switch-compose-profile.ps1"
        self._run("Docker profili değiştiriliyor", [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script), "-Target", target,
        ], self.refresh)

    def _local_tools_command(self) -> list[str]:
        return [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-File",
            str(Path(self.ctx.settings.project_dir) / "setup-tools.ps1"),
        ]

    def _run(self, title: str, args: list[str], after: Any = None) -> None:
        self.status.set(f"{title}…", "busy")
        self.log.appendPlainText(f"$ {' '.join(args)}")

        def done(result: dict[str, Any]) -> None:
            self.log.appendPlainText((result["output"] or "(çıktı yok)") + "\n")
            self.status.set(f"{title}: {'tamam' if result['ok'] else 'başarısız (kod ' + str(result['code']) + ')'}",
                            "ok" if result["ok"] else "error")
            if result["ok"] and after is not None:
                after()

        self.ctx.run_command(args, done)

    def compose_up(self) -> None:
        if confirm(self, "Docker yığını başlatılsın mı? (api, ollama, freellmapi, redis, qdrant)\n"
                         "Eksik imajlar varsa indirilir/derlenir; mevcut veriler korunur."):
            self._run("Yığın başlatılıyor", ["docker", "compose", "up", "-d"], self.refresh)

    def compose_ps(self) -> None:
        self._run("Konteyner durumu", list(COMPOSE_STATUS))

    def api_logs(self) -> None:
        self._run("API günlükleri", list(API_LOGS))

    def rebuild_api(self) -> None:
        if confirm(self, "API imajı yeniden derlenip yalnızca api konteyneri yenilensin mi?\n"
                         "(Veriler ai_data biriminde korunur; birkaç dakika sürebilir.)"):
            self._run("API derleniyor", ["docker", "compose", "build", "api"],
                      lambda: self._run("API yeniden başlatılıyor", ["docker", "compose", "up", "-d", "api"], self.refresh))

    def open_web(self) -> None:
        url = self.ctx.settings.web_url
        standalone_url = self.ctx.settings.api_url.rstrip("/")

        def resolve_web() -> str:
            try:
                if httpx.get(url, timeout=3).status_code < 500:
                    return url
            except httpx.HTTPError:
                pass
            try:
                if httpx.get(standalone_url + "/portal.html", timeout=2).status_code < 500:
                    return standalone_url
            except httpx.HTTPError:
                pass
            return ""

        def after(target: str) -> None:
            if target:
                self.ctx.open_url(target)
            elif confirm(self, "Web arayüzü kapalı. Docker'da başlatılıp açılsın mı?\n(docker compose --profile web up -d web)"):
                self._run("Web arayüzü başlatılıyor", ["docker", "compose", "--profile", "web", "up", "-d", "web"],
                          lambda: self.ctx.open_url(url))

        run_background(resolve_web, after, lambda _error: after(""))

    # ---------- api actions ----------
    def pull_model(self) -> None:
        self.status.set(f"{PRIMARY_MODEL} indiriliyor (birkaç GB; uzun sürebilir)…", "busy")
        self.ctx.call_action(
            self, "ollama", "pull", {"model": PRIMARY_MODEL},
            approval=f"{PRIMARY_MODEL} Ollama'ya indirilsin mi? (~4.7 GB)",
            timeout=7200,
            on_done=lambda result: (self.log.appendPlainText(str(result)), self.status.set("Model hazır.", "ok"), self.refresh()),
            on_error=lambda error: self.status.set(error_text(error), "error"),
        )

    def diagnostics(self) -> None:
        self.status.set("Tanılama çalışıyor…", "busy")

        def done(result: Any) -> None:
            self.log.appendPlainText(json.dumps(result, ensure_ascii=False, indent=2)[:20_000])
            self.status.set("Tanılama tamamlandı.", "ok")

        run_background(self.ctx.api.diagnostics_scan, done, lambda error: self.status.set(error_text(error), "error"))
