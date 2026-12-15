from __future__ import annotations

import html
import json
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop.api import ApiError
from desktop.chat_agent import ChatAgent, compact_result
from desktop.chat_context import (
    ChatCancelled,
    check_cancelled,
    validate_attachment_path,
)
from desktop.chat_continuity import ChatContinuity
from desktop.chat_mcp import ChatMcpRuntime
from desktop.cline import CLINE, ClineClient
from desktop.cline import login as cline_login
from desktop.config import PROJECT_ROOT
from desktop.context import AppContext, confirm, error_text
from desktop.gemini_cli import GEMINI_CLI, GeminiCliClient
from desktop.gemini_cli import login as gemini_cli_login
from desktop.page_mcp import McpPage
from desktop.page_tools import ToolsPage
from desktop.tasks import run_background
from desktop.widgets import StatusLabel

EMBEDDING_HINTS = ("embed", "bge", "minilm", "nomic")
SOVEREIGN_BRAIN = "deeppanda-sovereign"
MUTANT_BRAIN = "deeppanda-mutant"


@dataclass
class Approval:
    title: str
    arguments: dict[str, Any]
    ready: Event = field(default_factory=Event)
    accepted: bool = False


class ChatEditor(QPlainTextEdit):
    files_dropped = Signal(object)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() and all(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            if all(url.isLocalFile() for url in event.mimeData().urls()):
                self.files_dropped.emit([Path(url.toLocalFile()) for url in event.mimeData().urls()])
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        super().dropEvent(event)


def _local_time(value: Any) -> str:
    text = str(value or "")
    try:
        return datetime.fromisoformat(text).astimezone().strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return text[:16]


_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(((?:https?|file)://[^\s)]+)\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_ORDERED_LI_RE = re.compile(r"^(\d+)\.\s+(.*)$")
_BULLET_LI_RE = re.compile(r"^[-*•]\s+(.*)$")


def _inline_md_to_html(text: str, code_pt: float) -> str:
    """Convert inline Markdown (`code`, links, bold, italic) safely to Qt rich HTML."""
    tokens: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        idx = len(tokens)
        escaped = html.escape(match.group(1))
        tokens.append(
            f"<span style=\"background-color:#1e293b; color:#93c5fd; "
            f"font-family:'Cascadia Mono',Consolas,monospace; font-size:{code_pt:g}pt;\">"
            f"&nbsp;{escaped}&nbsp;</span>"
        )
        return f"\x00CODE{idx}\x00"

    def _stash_link(match: re.Match[str]) -> str:
        idx = len(tokens)
        label = html.escape(match.group(1))
        href = html.escape(match.group(2), quote=True)
        tokens.append(f'<a href="{href}" style="color:#60a5fa; text-decoration:underline;">{label}</a>')
        return f"\x00CODE{idx}\x00"

    staged = _INLINE_CODE_RE.sub(_stash_code, text)
    staged = _LINK_RE.sub(_stash_link, staged)
    escaped = html.escape(staged)
    escaped = _BOLD_RE.sub(r'<b style="color:#ffffff;">\1</b>', escaped)
    escaped = _ITALIC_RE.sub(r'<i style="color:#e2e8f0;">\1</i>', escaped)
    for idx, html_piece in enumerate(tokens):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", html_piece)
    return escaped


def _markdown_to_rich_html(md_text: str, body_pt: int = 11, text_color: str = "#f1f5f9") -> str:
    """Render Markdown into structured, spacious Qt HTML cards & framed code blocks."""
    code_pt = max(8.5, round(body_pt - 1.0, 1))
    lines = str(md_text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    para_buf: list[str] = []
    list_kind: str | None = None
    list_items: list[str] = []
    in_code = False
    code_lang = ""
    code_lines: list[str] = []

    def _flush_para() -> None:
        if not para_buf:
            return
        joined = "<br/>".join(_inline_md_to_html(ln, code_pt) for ln in para_buf)
        out.append(
            f'<p style="margin-top:3px; margin-bottom:10px; color:{text_color}; font-size:{body_pt}pt;">'
            f"{joined}</p>"
        )
        para_buf.clear()

    def _flush_list() -> None:
        nonlocal list_kind
        if not list_items or not list_kind:
            return
        tag = list_kind
        items_html = "".join(
            f'<li style="margin-top:3px; margin-bottom:6px; color:{text_color}; font-size:{body_pt}pt;">{it}</li>'
            for it in list_items
        )
        out.append(f'<{tag} style="margin-top:4px; margin-bottom:10px; margin-left:18px;">{items_html}</{tag}>')
        list_items.clear()
        list_kind = None

    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("```"):
            _flush_para()
            _flush_list()
            if not in_code:
                in_code = True
                code_lang = stripped[3:].strip().upper() or "KOD"
                code_lines = []
            else:
                in_code = False
                escaped_code = html.escape("\n".join(code_lines))
                lang_label = html.escape(code_lang[:28])
                out.append(
                    '<table width="100%" cellspacing="0" cellpadding="0" bgcolor="#090d15" '
                    'style="border:1px solid #26334d; margin-top:8px; margin-bottom:12px;">'
                    f'<tr><td bgcolor="#111827" style="padding:5px 12px; color:#93c5fd; '
                    f"font-family:'Cascadia Mono',Consolas,monospace; font-size:8pt; font-weight:600;\">"
                    f"{lang_label}</td></tr>"
                    f'<tr><td style="padding:10px 12px;"><pre style="margin:0; white-space:pre-wrap; '
                    f"color:#e2e8f0; font-family:'Cascadia Mono',Consolas,monospace; font-size:{code_pt:g}pt;\">"
                    f"{escaped_code}</pre></td></tr></table>"
                )
                code_lines = []
            continue

        if in_code:
            code_lines.append(raw)
            continue

        if not stripped:
            _flush_para()
            _flush_list()
            continue

        if stripped in {"---", "***", "___"}:
            _flush_para()
            _flush_list()
            out.append('<hr style="background-color:#243044; border:none; height:1px; margin:12px 0;"/>')
            continue

        h_match = _HEADING_RE.match(stripped)
        if h_match:
            _flush_para()
            _flush_list()
            level = len(h_match.group(1))
            sizes = {1: body_pt + 4, 2: body_pt + 2.5, 3: body_pt + 1.5, 4: body_pt + 0.5}
            h_pt = sizes.get(level, body_pt + 1)
            h_body = _inline_md_to_html(h_match.group(2).strip(), code_pt)
            out.append(
                f'<p style="margin-top:12px; margin-bottom:6px; color:#ffffff; '
                f'font-size:{h_pt:g}pt; font-weight:700;">{h_body}</p>'
            )
            continue

        if stripped.startswith(">"):
            _flush_para()
            _flush_list()
            q_body = _inline_md_to_html(stripped.lstrip(">").strip(), code_pt)
            out.append(
                '<table width="100%" cellspacing="0" cellpadding="8" bgcolor="#111927" '
                'style="border-left:3px solid #3b82f6; margin-top:6px; margin-bottom:10px;">'
                f'<tr><td style="color:#cbd5e1; font-size:{body_pt}pt;">{q_body}</td></tr></table>'
            )
            continue

        b_match = _BULLET_LI_RE.match(stripped)
        if b_match:
            _flush_para()
            if list_kind not in (None, "ul"):
                _flush_list()
            list_kind = "ul"
            list_items.append(_inline_md_to_html(b_match.group(1), code_pt))
            continue

        o_match = _ORDERED_LI_RE.match(stripped)
        if o_match:
            _flush_para()
            if list_kind not in (None, "ol"):
                _flush_list()
            list_kind = "ol"
            list_items.append(_inline_md_to_html(o_match.group(2), code_pt))
            continue

        _flush_list()
        para_buf.append(raw)

    if in_code and code_lines:
        escaped_code = html.escape("\n".join(code_lines))
        out.append(
            '<table width="100%" cellspacing="0" cellpadding="10" bgcolor="#090d15" '
            'style="border:1px solid #26334d; margin-top:8px; margin-bottom:10px;">'
            f'<tr><td><pre style="margin:0; white-space:pre-wrap; color:#e2e8f0; '
            f"font-family:'Cascadia Mono',Consolas,monospace; font-size:{code_pt:g}pt;\">"
            f"{escaped_code}</pre></td></tr></table>"
        )
    _flush_para()
    _flush_list()
    return "".join(out)


def _message_card_html(
    *,
    badge: str,
    badge_color: str,
    card_bg: str,
    border_color: str,
    content_md: str,
    meta: str = "",
    body_pt: int = 11,
    text_color: str = "#f1f5f9",
) -> str:
    meta_html = (
        f'<span style="color:#94a3b8; font-size:{max(8.5, body_pt - 2.0):g}pt; font-weight:400;">'
        f"&nbsp;&nbsp;·&nbsp;&nbsp;{html.escape(meta)}</span>"
        if meta
        else ""
    )
    body_html = _markdown_to_rich_html(content_md, body_pt=body_pt, text_color=text_color)
    return (
        f'<table width="100%" cellspacing="0" cellpadding="14" bgcolor="{card_bg}" '
        f'style="border:1px solid {border_color}; margin-top:4px; margin-bottom:12px;">'
        f"<tr><td>"
        f'<p style="margin-top:0px; margin-bottom:8px;">'
        f'<span style="color:{badge_color}; font-size:{max(9.5, body_pt - 0.5):g}pt; font-weight:700;">'
        f"{badge}</span>{meta_html}</p>"
        f"{body_html}"
        f"</td></tr></table>"
    )


def format_approval_preview(title: str, arguments: Any) -> str:
    """Render tool approval arguments as a clear Turkish summary plus readable previews."""
    args = arguments if isinstance(arguments, dict) else {"value": arguments}
    lines: list[str] = [f"İşlem: {title}"]
    if args.get("action"):
        lines.append(f"Eylem: {args['action']}")
    raw_target = args.get("target")
    target_dict = raw_target if isinstance(raw_target, dict) else {}
    target = args.get("path") or args.get("output_path") or (raw_target if isinstance(raw_target, str) else "")
    if target:
        lines.append(f"Hedef Yol: {target}")
    if args.get("project_path"):
        lines.append(f"Proje Klasörü: {args['project_path']}")
    if args.get("input_path"):
        lines.append(f"Kaynak Yol: {args['input_path']}")
    if args.get("source_format") or args.get("target_format"):
        lines.append(f"Dönüşüm: {args.get('source_format') or '?'} -> {args.get('target_format') or '?'}")
    proj_name = args.get("project") or target_dict.get("project")
    if proj_name:
        lines.append(f"Proje: {proj_name}")
    ep = args.get("entrypoint") or target_dict.get("entrypoint")
    if ep:
        onefile_val = args["onefile"] if "onefile" in args else target_dict.get("onefile")
        win_val = args["windowed"] if "windowed" in args else target_dict.get("windowed")
        desk_val = args.get("deliver_to_desktop") or target_dict.get("deliver_to_desktop")
        deliv_p = args.get("deliver_path") or target_dict.get("deliver_path")
        pkg_flags = [f"tek-dosya={bool(onefile_val)}", f"pencere-modu={bool(win_val)}"]
        if desk_val:
            pkg_flags.append("Masaüstüne Teslim=Evet")
        if deliv_p:
            pkg_flags.append(f"Teslim Yolu={deliv_p}")
        lines.append(f"Paketleme: {ep} ({', '.join(pkg_flags)})")
    pkgs = args.get("packages") or target_dict.get("packages")
    if isinstance(pkgs, list) and pkgs:
        lines.append("Kurulacak Paketler: " + ", ".join(str(p) for p in pkgs))
    if isinstance(args.get("warnings"), list) and args["warnings"]:
        lines.append("\nUyarılar:")
        for w in args["warnings"][:5]:
            lines.append(f"  • {w}")
    if isinstance(args.get("files"), list) and args["files"]:
        lines.append("\nYazılacak / Güncellenecek Dosyalar:")
        for f_item in args["files"][:6]:
            if isinstance(f_item, dict):
                fp = str(f_item.get("path") or "?")
                body = str(f_item.get("content") or f_item.get("diff") or "")
                body_lines = body.splitlines()
                lines.append(f"\n  [{fp}] ({len(body_lines)} satır):")
                for preview_ln in body_lines[:22]:
                    lines.append(f"    {preview_ln}")
                if len(body_lines) > 22:
                    lines.append(f"    ... (+{len(body_lines) - 22} satır daha)")
    if isinstance(args.get("diff"), str) and args["diff"].strip():
        lines.append("\nDeğişiklik Özeti (Diff):")
        for d_ln in args["diff"].splitlines()[:30]:
            lines.append(f"  {d_ln}")
    if isinstance(args.get("content"), str) and args["content"].strip():
        c_lines = args["content"].splitlines()
        lines.append(f"\nYazılacak İçerik ({len(c_lines)} satır):")
        for c_ln in c_lines[:25]:
            lines.append(f"  {c_ln}")
        if len(c_lines) > 25:
            lines.append(f"  ... (+{len(c_lines) - 25} satır daha)")
    compact_args = {
        k: v for k, v in args.items() if k not in {"files", "diff", "content", "before"}
    }
    lines.append("\n--- Teknik Özet (JSON) ---")
    lines.append(json.dumps(compact_args, ensure_ascii=False, indent=2))
    return "\n".join(lines)


def format_tool_result_html(name: str, status: str, result: Any) -> str:
    """Format completed or failed tool execution output with clear Turkish highlights above raw JSON."""
    res = result if isinstance(result, dict) else {"output": result}
    highlights: list[str] = []
    label_map = (
        ("project", "Proje"),
        ("summary", "Özet"),
        ("path", "Yol"),
        ("input_path", "Kaynak"),
        ("output_path", "Çıktı"),
        ("desktop_executable", "Masaüstü EXE"),
        ("delivered_executable", "Teslim Edilen EXE"),
        ("sha256", "SHA-256"),
        ("bytes_written", "Yazılan Bayt"),
        ("passed", "Test Geçti"),
        ("packaged", "EXE Paketlendi"),
        ("error", "Hata"),
    )
    for key, label in label_map:
        val = res.get(key)
        if val is not None and val != "":
            highlights.append(f"<b>{html.escape(label)}:</b> <code>{html.escape(str(val)[:260])}</code>")
    written = res.get("written_files")
    if isinstance(written, list) and written:
        highlights.append("<b>Dosyalar:</b> <code>" + html.escape(", ".join(str(x) for x in written[:8])) + "</code>")
    smoke = res.get("smoke_test")
    if isinstance(smoke, dict) and "smoke_exit_code" in smoke:
        highlights.append(f"<b>EXE Açılış Testi:</b> <code>exit={smoke['smoke_exit_code']}</code>")
    summary_block = ("<br>".join(highlights) + "\n\n") if highlights else ""
    return (
        f"**{html.escape(name)}** · {html.escape(status)}\n\n"
        f"{summary_block}<pre>{html.escape(json.dumps(result, ensure_ascii=False, indent=2))}</pre>"
    )


class ChatPage(QWidget):
    turn_event = Signal(object)
    approval_requested = Signal(object)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.session_id: str | None = None
        self._history_selected = False
        self.messages: list[dict[str, str]] = []
        self.last_question = ""
        self.last_answer = ""
        self.suggested: list[str] = []
        self.busy = False
        self.attachments: list[Path] = []
        self.continuity = ChatContinuity(PROJECT_ROOT / "data" / "chat-continuity")
        self.tool_summaries: list[dict[str, str]] = []
        self.omitted_summaries = 0
        self._continuity_error = ""
        self.mcp_runtime: ChatMcpRuntime | None = None
        self._mcp_api_url = ""
        self.tool_context: list[dict[str, Any]] = []
        self.model_profiles: dict[str, Any] = {}
        self.routing: dict[str, Any] = {}
        self.cline_workspace = Path(ctx.settings.cline_workspace)
        self._cline_model_refresh = False
        self.gemini_cli_workspace = Path(ctx.settings.gemini_cli_workspace)
        self.cancelled: Event | None = None
        self._generation = 0
        self._session_load_id = 0
        self._partial_answer = ""
        self._queued_messages: list[str] = []
        self._backup_id: str | None = None
        self._backup_path = ""
        self.turn_event.connect(self._on_turn_event)
        self.approval_requested.connect(self._show_approval)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(50)
        self._render_timer.timeout.connect(lambda: self._render(pending=self.busy))
        self._mcp_timer = QTimer(self)
        self._mcp_timer.setInterval(1000)
        self._mcp_timer.timeout.connect(self._check_mcp_runtime)
        self._mcp_timer.start()

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_sessions())
        splitter.addWidget(self._build_conversation())
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([240, 900])
        splitter.setChildrenCollapsible(True)
        self.tool_panel = QTabWidget()
        self.tools_page = ToolsPage(ctx)
        self.mcp_page = McpPage(ctx)
        self.tools_page.result_ready.connect(self._capture_tool_result)
        self.mcp_page.result_ready.connect(self._capture_tool_result)
        self.tool_panel.addTab(self.tools_page, "Yerleşik araçlar")
        self.tool_panel.addTab(self.mcp_page, "MCP / Copilot")
        self.tool_panel.hide()
        self.tool_panel.currentChanged.connect(
            lambda index: self.mcp_page.activate() if index == 1 else None
        )
        splitter.addWidget(self.tool_panel)
        self.splitter = splitter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)
        self._restore_layout()
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.send)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self.send)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.choose_files)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self, activated=self.choose_folder)
        QShortcut(QKeySequence("Escape"), self, activated=self.stop)

    # ---------- layout ----------
    def _build_sessions(self) -> QWidget:
        panel = QWidget()
        self.session_panel = panel
        panel.setMinimumWidth(150)
        layout = QVBoxLayout(panel)
        self.session_layout = layout
        layout.setContentsMargins(10, 14, 8, 12)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(4)
        title = QLabel("Sohbetler")
        title.setObjectName("sectionTitle")
        self.session_title = title
        heading.addWidget(title, 1)
        self.session_toggle = QPushButton("◀")
        self.session_toggle.setObjectName("iconGhost")
        self.session_toggle.setFixedWidth(30)
        self.session_toggle.setToolTip("Sohbet geçmişini daralt / aç")
        self.session_toggle.clicked.connect(self.toggle_sessions)
        heading.addWidget(self.session_toggle)
        layout.addLayout(heading)
        self.new_button = QPushButton("+ Yeni sohbet")
        self.new_button.setObjectName("primary")
        self.new_button.setStyleSheet("padding: 6px 10px;")
        self.new_button.clicked.connect(self.new_chat)
        layout.addWidget(self.new_button)
        self.session_search = QLineEdit()
        self.session_search.setPlaceholderText("Sohbetlerde ara…")
        self.session_search.textChanged.connect(self._filter_sessions)
        layout.addWidget(self.session_search)
        self.session_list = QListWidget()
        self.session_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.session_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.session_list.itemClicked.connect(self._open_session)
        layout.addWidget(self.session_list, 1)
        footer = QWidget()
        self.session_footer = footer
        row = QHBoxLayout(footer)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        refresh = QPushButton("Yenile")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_sessions)
        delete = QPushButton("Sil")
        delete.setObjectName("ghost")
        delete.clicked.connect(self.delete_session)
        row.addWidget(refresh)
        row.addWidget(delete)
        layout.addWidget(footer)
        return panel

    def _apply_sessions_collapsed(self, collapsed: bool) -> None:
        for widget in (
            self.session_title,
            self.new_button,
            self.session_search,
            self.session_list,
            self.session_footer,
        ):
            widget.setVisible(not collapsed)
        if collapsed:
            self.session_layout.setContentsMargins(8, 14, 8, 12)
            self.session_toggle.setText("▶")
            self.session_panel.setMinimumWidth(46)
            self.session_panel.setMaximumWidth(46)
        else:
            self.session_layout.setContentsMargins(10, 14, 8, 12)
            self.session_toggle.setText("◀")
            self.session_panel.setMinimumWidth(190)
            self.session_panel.setMaximumWidth(600)

    def toggle_sessions(self) -> None:
        sizes = self.splitter.sizes()
        collapsed = bool(sizes and sizes[0] > 80)
        target = 46 if collapsed else 240
        conversation_width = max(420, sum(sizes[0:2]) - target)
        remaining = sizes[2] if len(sizes) > 2 else 0
        self._apply_sessions_collapsed(collapsed)
        self.splitter.setSizes([target, conversation_width, remaining])
        self._save_layout()

    def _build_conversation(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        # Unified Studio Header Toolbar (2-row responsive layout so model names are never truncated)
        header_card = QFrame()
        header_card.setObjectName("toolbarCard")
        header_outer = QVBoxLayout(header_card)
        header_outer.setContentsMargins(10, 7, 10, 7)
        header_outer.setSpacing(6)

        header_top = QHBoxLayout()
        header_top.setSpacing(6)
        self.model_box = QComboBox()
        self.model_box.setMinimumWidth(110)
        self.model_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_box.setMinimumContentsLength(10)
        self.model_box.setToolTip("Aktif yapay zekâ modeli")
        self.model_box.currentIndexChanged.connect(self._model_details)
        header_top.addWidget(self.model_box, 1)

        reload_models = QPushButton("↻")
        reload_models.setObjectName("iconGhost")
        reload_models.setToolTip("Model listesini yenile")
        reload_models.setFixedWidth(28)
        reload_models.clicked.connect(self.refresh_models)
        header_top.addWidget(reload_models)

        install_models_btn = QPushButton("📥 Modeller")
        install_models_btn.setObjectName("ghost")
        install_models_btn.setToolTip("Dil modellerini seç ve otomatik kur (500M → 500B+)")
        install_models_btn.setStyleSheet("padding: 5px 8px; color: #38bdf8; font-weight: 600;")
        install_models_btn.clicked.connect(self._open_model_installer)
        header_top.addWidget(install_models_btn)

        self.font_smaller_btn = QPushButton("A-")
        self.font_smaller_btn.setObjectName("iconGhost")
        self.font_smaller_btn.setFixedWidth(28)
        self.font_smaller_btn.setToolTip("Sohbet yazı boyutunu küçült")
        self.font_smaller_btn.clicked.connect(lambda: self.adjust_chat_font_size(-1))
        header_top.addWidget(self.font_smaller_btn)

        self.font_larger_btn = QPushButton("A+")
        self.font_larger_btn.setObjectName("iconGhost")
        self.font_larger_btn.setFixedWidth(28)
        self.font_larger_btn.setToolTip("Sohbet yazı boyutunu büyüt")
        self.font_larger_btn.clicked.connect(lambda: self.adjust_chat_font_size(1))
        header_top.addWidget(self.font_larger_btn)

        tools_button = QPushButton("Araçlar / MCP")
        tools_button.setObjectName("ghost")
        tools_button.setStyleSheet("padding: 5px 8px;")
        tools_button.clicked.connect(self.toggle_tools)
        header_top.addWidget(tools_button)

        self.options_toggle = QPushButton("⚙ Seçenekler")
        self.options_toggle.setObjectName("ghost")
        self.options_toggle.setStyleSheet("padding: 5px 8px;")
        self.options_toggle.setCheckable(True)
        self.options_toggle.setChecked(False)
        self.options_toggle.setToolTip("Sohbet sürekliliği, dışa aktarma ve model ayrıntıları")
        header_top.addWidget(self.options_toggle)
        header_outer.addLayout(header_top)

        header_bottom = QHBoxLayout()
        header_bottom.setSpacing(8)
        mode_lbl = QLabel("Çalışma modu")
        mode_lbl.setObjectName("hint")
        header_bottom.addWidget(mode_lbl)
        self.agent_mode = QComboBox()
        self.agent_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.agent_mode.setMinimumContentsLength(8)
        self.agent_mode.addItem("Ajan · araçları otomatik seç", "agent")
        self.agent_mode.addItem("Sor · ekleri oku, araç çağırma", "ask")
        self.agent_mode.addItem("Planla · çalıştırmadan planla", "plan")
        header_bottom.addWidget(self.agent_mode, 1)

        wf_lbl = QLabel("Akış")
        wf_lbl.setObjectName("hint")
        header_bottom.addWidget(wf_lbl)
        self.workflow_box = QComboBox()
        self.workflow_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.workflow_box.setMinimumContentsLength(6)
        self.workflow_box.addItem("Standart", "standard")
        self.workflow_box.setToolTip("İş akışı profili")
        header_bottom.addWidget(self.workflow_box, 1)
        header_outer.addLayout(header_bottom)
        layout.addWidget(header_card)

        # Collapsible Options & Continuity Drawer (clean by default)
        self.options_card = QFrame()
        self.options_card.setObjectName("card")
        options_layout = QVBoxLayout(self.options_card)
        options_layout.setContentsMargins(12, 10, 12, 10)
        options_layout.setSpacing(6)
        self.options_toggle.toggled.connect(self.options_card.setVisible)

        self.model_details = QLabel("Otomatik seçim, ölçülmüş konu önceliklerini kullanır.")
        self.model_details.setWordWrap(True)
        self.model_details.setObjectName("hint")
        options_layout.addWidget(self.model_details)

        self.execution_label = QLabel("Ajan: otomatik seçim")
        self.execution_label.setObjectName("hint")
        self.execution_label.setWordWrap(True)
        options_layout.addWidget(self.execution_label)

        actions_row = QHBoxLayout()
        copy_button = QPushButton("Son yanıtı kopyala")
        copy_button.setObjectName("ghost")
        copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.last_answer))
        actions_row.addWidget(copy_button)
        self.retry_button = QPushButton("Düzenle / tekrar sor")
        self.retry_button.setObjectName("ghost")
        self.retry_button.clicked.connect(self.edit_last_question)
        actions_row.addWidget(self.retry_button)
        export_button = QPushButton("Dışa aktar")
        export_button.setObjectName("ghost")
        export_button.clicked.connect(self.export_chat)
        actions_row.addWidget(export_button)
        actions_row.addStretch(1)
        options_layout.addLayout(actions_row)

        self.remember_paths = QCheckBox("Bu sohbetin ek yollarını bu bilgisayarda hatırla")
        self.remember_paths.setToolTip(
            "İsteğe bağlıdır. Yalnız dosya/klasör yolları saklanır; içerikler ve araç izleri saklanmaz. "
            "Yeniden açınca içerik okunmaz; sonraki Gönder işleminde güncel dosyalar kullanılır."
        )
        self.remember_paths.toggled.connect(self._remember_paths_changed)
        options_layout.addWidget(self.remember_paths)
        self.remember_tools = QCheckBox("Bu sohbetin araç adlarını ve durumlarını yerelde hatırla")
        self.remember_tools.setToolTip(
            "Ayrı onayla yalnız bu andan sonraki son 100 araç adı/durumu saklanır. "
            "Çıktı/argüman/komut kaydedilmez; modele bağlam veya çalıştırma izni verilmez."
        )
        self.remember_tools.toggled.connect(self._remember_tools_changed)
        options_layout.addWidget(self.remember_tools)
        self.keep_mcp = QCheckBox("MCP oturumlarını bu açık sohbette mesajlar arasında tut")
        self.keep_mcp.setToolTip(
            "Varsayılan kapalı; diske kaydedilmez. Her araç çağrısı yine onay ister. "
            "10 dakika boşta kalma/yeni sohbet/oturum değişimi/iptal/kapanış bağlantıları kapatır."
        )
        self.keep_mcp.toggled.connect(self._keep_mcp_changed)
        options_layout.addWidget(self.keep_mcp)
        self.mcp_live_status = QLabel("Canlı MCP sürekliliği kapalı.")
        self.mcp_live_status.setWordWrap(True)
        self.mcp_live_status.setObjectName("hint")
        options_layout.addWidget(self.mcp_live_status)
        self.options_card.hide()
        layout.addWidget(self.options_card)

        # Cline controls card (only visible when Cline model is active)
        self.cline_controls = QFrame()
        self.cline_controls.setObjectName("card")
        cline_layout = QVBoxLayout(self.cline_controls)
        cline_layout.setContentsMargins(12, 10, 12, 10)
        cline_layout.setSpacing(6)
        cline_row = QHBoxLayout()
        login = QPushButton("Cline hesabını bağla")
        login.clicked.connect(self._cline_login)
        folder = QPushButton("Cline klasörü seç")
        folder.clicked.connect(self._cline_folder)
        self.cline_path = QLabel(str(self.cline_workspace))
        self.cline_path.setWordWrap(True)
        self.cline_path.setObjectName("hint")
        cline_row.addWidget(login)
        cline_row.addWidget(folder)
        cline_row.addWidget(self.cline_path, 1)
        cline_layout.addLayout(cline_row)
        cline_options = QHBoxLayout()
        check = QPushButton("Cline bağlantısını doğrula")
        check.clicked.connect(self._cline_check)
        self.cline_model_box = QComboBox()
        self.cline_model_box.addItem("Hesapta seçili model (varsayılan)", None)
        if self.ctx.settings.cline_model:
            self.cline_model_box.addItem(
                self.ctx.settings.cline_model + " (katalog henüz doğrulanmadı)", self.ctx.settings.cline_model,
            )
            self.cline_model_box.setCurrentIndex(1)
        self.cline_model_box.currentIndexChanged.connect(self._cline_model_changed)
        cline_options.addWidget(check)
        test = QPushButton("Cline kısa yanıt testi")
        test.clicked.connect(self._cline_test_response)
        cline_options.addWidget(test)
        cline_options.addWidget(self.cline_model_box, 1)
        cline_layout.addLayout(cline_options)
        self.cline_connection = QLabel("Cline hesabı/oturumu henüz doğrulanmadı.")
        self.cline_connection.setWordWrap(True)
        self.cline_connection.setObjectName("hint")
        cline_layout.addWidget(self.cline_connection)
        self.cline_controls.hide()
        layout.addWidget(self.cline_controls)

        # Gemini CLI controls card (only visible when Gemini CLI model is active)
        self.gemini_cli_controls = QFrame()
        self.gemini_cli_controls.setObjectName("card")
        gcli_layout = QVBoxLayout(self.gemini_cli_controls)
        gcli_layout.setContentsMargins(12, 10, 12, 10)
        gcli_layout.setSpacing(6)
        gcli_row = QHBoxLayout()
        gcli_login_btn = QPushButton("Gemini CLI oturum aç")
        gcli_login_btn.clicked.connect(self._gemini_cli_login)
        gcli_folder_btn = QPushButton("Gemini CLI klasörü seç")
        gcli_folder_btn.clicked.connect(self._gemini_cli_folder)
        self.gemini_cli_path = QLabel(str(self.gemini_cli_workspace))
        self.gemini_cli_path.setWordWrap(True)
        self.gemini_cli_path.setObjectName("hint")
        gcli_row.addWidget(gcli_login_btn)
        gcli_row.addWidget(gcli_folder_btn)
        gcli_row.addWidget(self.gemini_cli_path, 1)
        gcli_layout.addLayout(gcli_row)
        gcli_opts = QHBoxLayout()
        gcli_check_btn = QPushButton("Gemini CLI ACP doğrula")
        gcli_check_btn.clicked.connect(self._gemini_cli_check)
        self.gemini_cli_model_box = QComboBox()
        self.gemini_cli_model_box.addItem("Varsayılan Gemini CLI modeli", None)
        for preset_model in ("gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite"):
            self.gemini_cli_model_box.addItem(preset_model, preset_model)
        if self.ctx.settings.gemini_cli_model:
            idx = self.gemini_cli_model_box.findData(self.ctx.settings.gemini_cli_model)
            if idx < 0:
                self.gemini_cli_model_box.addItem(
                    self.ctx.settings.gemini_cli_model, self.ctx.settings.gemini_cli_model
                )
                idx = self.gemini_cli_model_box.count() - 1
            self.gemini_cli_model_box.setCurrentIndex(idx)
        self.gemini_cli_model_box.currentIndexChanged.connect(self._gemini_cli_model_changed)
        gcli_opts.addWidget(gcli_check_btn)
        gcli_opts.addWidget(self.gemini_cli_model_box, 1)
        gcli_layout.addLayout(gcli_opts)
        self.gemini_cli_connection = QLabel(
            "Yerel .tools/gemini-cli paketi · Bulut Ayarları'ndaki GEMINI_API_KEY veya CLI oturumu kullanılır."
        )
        self.gemini_cli_connection.setWordWrap(True)
        self.gemini_cli_connection.setObjectName("hint")
        gcli_layout.addWidget(self.gemini_cli_connection)
        self.gemini_cli_controls.hide()
        layout.addWidget(self.gemini_cli_controls)

        self.rollback_button = QPushButton("Son dosya değişikliğini geri al")
        self.rollback_button.clicked.connect(self.rollback_last_change)
        self.rollback_button.setEnabled(False)
        self.rollback_button.hide()
        layout.addWidget(self.rollback_button)

        # Transcript & collapsible trace splitter
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setOpenLinks(False)
        self.transcript.anchorClicked.connect(lambda qurl: self.ctx.open_url(qurl.toString()))
        self.transcript.setObjectName("transcript")
        self.transcript.document().setDefaultStyleSheet(
            "body { color: #e2e8f0; line-height: 1.55; }"
            "h3 { color: #f8fafc; font-size: 14pt; font-weight: 700; margin-top: 12px; margin-bottom: 6px; }"
            "h4 { color: #93c5fd; font-size: 9.5pt; font-weight: 600; margin-top: 14px; margin-bottom: 4px; }"
            "sub { color: #64748b; font-size: 8.5pt; }"
            "p { margin-top: 4px; margin-bottom: 10px; }"
            "pre { background-color: #151b26; color: #e2e8f0; padding: 10px 12px; margin: 8px 0; "
            "font-family: 'Cascadia Mono', Consolas, monospace; font-size: 9.5pt; }"
            "code { background-color: #18202f; color: #93c5fd; font-family: 'Cascadia Mono', Consolas, monospace; }"
            "hr { background-color: #1c2331; border: none; height: 1px; margin: 14px 0; }"
            "a { color: #60a5fa; text-decoration: none; }"
        )
        output_splitter = QSplitter(Qt.Orientation.Vertical)
        output_splitter.setChildrenCollapsible(True)
        output_splitter.addWidget(self.transcript)
        self.trace = QTreeWidget()
        self.trace.setHeaderLabels(["İşlem adımları / araç çıktısı"])
        self.trace.setMaximumHeight(36)
        self.trace.hide()
        output_splitter.addWidget(self.trace)
        self.summary_view = QTreeWidget()
        self.summary_view.setHeaderLabels(["Yerel araç özetleri · çıktı içermez / yeniden çalıştırılmaz"])
        self.summary_view.setMaximumHeight(120)
        self.summary_view.hide()
        output_splitter.addWidget(self.summary_view)
        output_splitter.setSizes([680, 36, 80])
        layout.addWidget(output_splitter, 1)
        self.output_splitter = output_splitter

        trace_bar = QHBoxLayout()
        trace_header = QPushButton("İşlem adımları · daraltılmış")
        trace_header.setObjectName("ghost")
        trace_header.setCheckable(True)
        trace_header.setChecked(False)
        trace_header.clicked.connect(self._toggle_trace)
        trace_bar.addWidget(trace_header)
        trace_bar.addStretch(1)
        layout.addLayout(trace_bar)
        self.trace_toggle = trace_header

        self.suggestion_row = QFrame()
        self.suggestion_row.setObjectName("card")
        suggestion_layout = QHBoxLayout(self.suggestion_row)
        suggestion_layout.setContentsMargins(10, 6, 10, 6)
        self.suggestion_label = QLabel()
        self.suggestion_label.setWordWrap(True)
        ask_other = QPushButton("Başka yapay zekâya sor")
        ask_other.clicked.connect(self.ask_other_ai)
        suggestion_layout.addWidget(self.suggestion_label, 1)
        suggestion_layout.addWidget(ask_other)
        self.suggestion_row.hide()
        layout.addWidget(self.suggestion_row)

        # Unified Studio Composer Card
        composer = QFrame()
        composer.setObjectName("composerCard")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(12, 10, 12, 10)
        composer_layout.setSpacing(6)

        self.attachment_list = QListWidget()
        self.attachment_list.setMaximumHeight(68)
        self.attachment_list.hide()
        composer_layout.addWidget(self.attachment_list)

        self.input = ChatEditor()
        self.input.setObjectName("composerInput")
        self.input.files_dropped.connect(self.add_paths)
        self.input.setPlaceholderText("Ne üretmek veya çözmek istiyorsun? Dosya/klasör sürükle…  (Ctrl+Enter gönder)")
        self.input.setMinimumHeight(64)
        self.input.setMaximumHeight(220)
        composer_layout.addWidget(self.input)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        self.file_button = QPushButton("+ Dosya")
        self.file_button.setObjectName("ghost")
        self.file_button.setStyleSheet("min-width: 0px; padding: 4px 6px;")
        self.file_button.clicked.connect(self.choose_files)
        self.folder_button = QPushButton("+ Klasör")
        self.folder_button.setObjectName("ghost")
        self.folder_button.setStyleSheet("min-width: 0px; padding: 4px 6px;")
        self.folder_button.clicked.connect(self.choose_folder)
        self.remove_attachment_button = QPushButton("Eki kaldır")
        self.remove_attachment_button.setObjectName("ghost")
        self.remove_attachment_button.setStyleSheet("min-width: 0px; padding: 4px 6px;")
        self.remove_attachment_button.clicked.connect(self.remove_attachment)
        bottom.addWidget(self.file_button)
        bottom.addWidget(self.folder_button)
        bottom.addWidget(self.remove_attachment_button)
        self.context_label = QLabel("Ek yok")
        self.context_label.setObjectName("hint")
        self.context_label.setMinimumWidth(0)
        bottom.addWidget(self.context_label)
        bottom.addStretch(1)
        self.stop_button = QPushButton("Durdur")
        self.stop_button.setStyleSheet("min-width: 0px; padding: 5px 8px;")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.setEnabled(False)
        self.send_button = QPushButton("Gönder")
        self.send_button.setObjectName("primary")
        self.send_button.setStyleSheet("min-width: 0px; padding: 5px 10px;")
        self.send_button.clicked.connect(self.send)
        bottom.addWidget(self.stop_button)
        bottom.addWidget(self.send_button)
        composer_layout.addLayout(bottom)
        self.status = StatusLabel()
        composer_layout.addWidget(self.status)
        layout.addWidget(composer)
        return panel

    def choose_files(self) -> None:
        if not self.busy:
            paths, _selected = QFileDialog.getOpenFileNames(self, "Sohbete dosya ekle")
            self.add_paths([Path(path) for path in paths])

    def choose_folder(self) -> None:
        if not self.busy:
            path = QFileDialog.getExistingDirectory(self, "Sohbete klasör ekle")
            if path:
                self.add_paths([Path(path)])

    def add_paths(self, paths: list[Path]) -> None:
        if self.busy:
            self.status.set("Ekleri değiştirmeden önce isteği durdurun.", "warn")
            return
        try:
            validated = [validate_attachment_path(path) for path in paths]
            merged = list(dict.fromkeys([*self.attachments, *validated]))
            if len(merged) > 32:
                raise ValueError("En fazla 32 dosya/klasör seçilebilir.")
        except (ValueError, OSError) as exc:
            self.status.set(str(exc), "error")
            return
        self.attachments = merged
        self._update_context()
        self.status.set("Ekler yalnız Gönder'e basınca okunur; klasör sınırları işlem günlüğünde gösterilir.", "info")
        self._save_paths()

    def remove_attachment(self) -> None:
        if self.busy:
            return
        index = self.attachment_list.currentRow()
        if index >= 0:
            self.attachments.pop(index)
            self._update_context()
            self._save_paths()

    def _set_remember_paths(self, checked: bool) -> None:
        self.remember_paths.blockSignals(True)
        self.remember_paths.setChecked(checked)
        self.remember_paths.blockSignals(False)

    def _remember_paths_changed(self, checked: bool) -> None:
        if checked and not confirm(
            self, "Bu sohbetin ek dosya/klasör yolları yerel olarak hatırlansın mı?",
            details="Yollar hassas klasör adları içerebilir. İçerik, araç sonucu veya MCP oturumu saklanmaz. "
            "Sohbet yeniden açılınca yollar tekrar doğrulanır; Gönder güncel içerikleri okur. "
            "İşareti kaldırmak bu sohbetin yerel yol kaydını siler.",
        ):
            self._set_remember_paths(False)
            return
        self._save_paths()

    def _save_paths(self) -> None:
        if not self.session_id:
            return
        try:
            if self.remember_paths.isChecked():
                self.continuity.save(self.ctx.settings.api_url, self.session_id, self.attachments)
            else:
                self.continuity.forget(self.ctx.settings.api_url, self.session_id)
        except (OSError, ValueError) as exc:
            self.status.set("Ek yolları kaydedilemedi/silinemedi: " + str(exc), "error")

    def _set_remember_tools(self, checked: bool) -> None:
        self.remember_tools.blockSignals(True)
        self.remember_tools.setChecked(checked)
        self.remember_tools.blockSignals(False)

    def _set_keep_mcp(self, checked: bool) -> None:
        self.keep_mcp.blockSignals(True)
        self.keep_mcp.setChecked(checked)
        self.keep_mcp.blockSignals(False)

    def _keep_mcp_changed(self, checked: bool) -> None:
        if not checked:
            self.release_mcp()
            return
        if self.mcp_runtime is not None:
            self.status.set("Mevcut canlı MCP bağlantılarını kapatmadan yeni oturum açılamaz.", "warn")
            return
        if not confirm(
            self, "MCP bağlantıları bu açık sohbette mesajlar arasında açık tutulsun mu?",
            details="Sunucu/tarayıcı durumu ve başlatılmış süreçler bellekte yaşayabilir; "
            "bu bir araç çağrısı izni değildir. Her çağrı yine ayrı onay ister. "
            "En fazla dört sunucu, son ajan araç turundan sonra 10 dakika boşta kalma sınırı. "
            "İşareti kaldırma, yeni sohbet, sohbet açma/silme, iptal ve pencere kapanışı bağlantıları kapatır. "
            "Kimlik bilgisi değiştirirken önce kapatın; açık bağlantı önceki yetkilendirmeyi kullanabilir. "
            "Sunucuda başlatılmış uzak işlemler veya harici tarayıcı yan etkileri geri alınmaz. "
            "Diskten/önceki uygulama açılışından geri yüklenmez; Cline ve manuel MCP panelini kapsamaz.",
        ):
            self._set_keep_mcp(False)
            return
        self.mcp_runtime = ChatMcpRuntime()
        self._mcp_api_url = self.ctx.settings.api_url
        self.mcp_live_status.setText("Canlı MCP açık · yalnız bu sohbet · her çağrı ayrı onay · 10 dk boşta sınırı.")

    def release_mcp(self, after: Callable[[], object] | None = None) -> None:
        runtime = self.mcp_runtime
        if runtime is None:
            self._set_keep_mcp(False)
            if after is not None:
                after()
            return
        self.cancelled = None
        self._set_busy(True)
        self.mcp_live_status.setText("Canlı MCP bağlantıları kapatılıyor…")

        def done(_result: Any) -> None:
            self.mcp_runtime = None
            self._mcp_api_url = ""
            self._set_keep_mcp(False)
            self._set_busy(False)
            self.mcp_live_status.setText("Canlı MCP bağlantıları kapatıldı; uzak yan etkiler geri alınmadı.")
            if after is not None:
                after()
            else:
                self.status.set("Canlı MCP bağlantıları kapatıldı.", "info")

        def failed(error: Exception) -> None:
            if runtime.closed.is_set():
                self.mcp_runtime = None
                self._mcp_api_url = ""
                self._set_keep_mcp(False)
            else:
                self._set_keep_mcp(True)
            self._set_busy(False)
            self.mcp_live_status.setText("Canlı MCP kapanışı başarısız; bağlantı/süreç durumunu inceleyin.")
            self.status.set(error_text(error), "error")

        run_background(runtime.close, done, failed)

    def _check_mcp_runtime(self) -> None:
        runtime = self.mcp_runtime
        if runtime is not None and runtime.closed.is_set() and not self.busy:
            self.release_mcp()
            self.mcp_live_status.setText("Canlı MCP süresi doldu veya bağlantı kapandı; yeniden onay gerekir.")

    def _remember_tools_changed(self, checked: bool) -> None:
        if checked and not confirm(
            self, "Bu andan sonraki araç adları ve durumları bu sohbet için yerelde saklansın mı?",
            details="Araç adları özel sunucu/işlem adları içerebilir. Yalnız son 100 ad/durum tutulur; "
            "eski özetlerin çıkarıldığı sayıyla belirtilir. Çıktı, argüman, komut ve kimlik bilgisi "
            "işlemleri kaydedilmez. Modele gönderilmez ve yeniden çalıştırılmaz. "
            "İşareti kaldırmak bu sohbetin yerel araç özetlerini siler.",
        ):
            self._set_remember_tools(False)
            return
        self.tool_summaries.clear()
        self.omitted_summaries = 0
        self._render_summaries()
        self._save_summaries()

    def _save_summaries(self) -> None:
        if not self.session_id:
            return
        try:
            if self.remember_tools.isChecked():
                self.continuity.save_summaries(
                    self.ctx.settings.api_url, self.session_id, self.tool_summaries, self.omitted_summaries,
                )
            else:
                self.continuity.forget_summaries(self.ctx.settings.api_url, self.session_id)
        except (OSError, ValueError) as exc:
            self._continuity_error = "Araç özetleri kaydedilemedi/silinemedi: " + str(exc)
            self.status.set(self._continuity_error, "error")
        else:
            self._continuity_error = ""

    def _render_summaries(self) -> None:
        self.summary_view.clear()
        if self.omitted_summaries:
            self.summary_view.addTopLevelItem(QTreeWidgetItem([f"{self.omitted_summaries} eski özet sınır nedeniyle çıkarıldı."]))
        for item in self.tool_summaries:
            self.summary_view.addTopLevelItem(QTreeWidgetItem([f"{item['name']} · {item['status']}"]))
        self.summary_view.setVisible(bool(self.tool_summaries or self.omitted_summaries))

    def _record_tool_summary(self, name: str, status: str) -> None:
        if not self.remember_tools.isChecked() or status not in {"completed", "failed", "cancelled"}:
            return
        if re.search(r"(?:^|[^a-z0-9_])(?:save_key|delete_key|remove_key|login|auth)(?:$|[^a-z0-9_])", name.casefold()):
            return
        if not 1 <= len(name) <= 200 or any(ord(char) < 32 for char in name):
            self._continuity_error = "Araç adı yerel özet biçimine uymadı; saklanmadı."
            self.status.set(self._continuity_error, "warn")
            return
        self.tool_summaries.append({"name": name, "status": status})
        if len(self.tool_summaries) > 100:
            self.tool_summaries.pop(0)
            self.omitted_summaries += 1
        self._render_summaries()
        self._save_summaries()

    def _update_context(self) -> None:
        self.attachment_list.clear()
        for path in self.attachments:
            item = QListWidgetItem(path.name)
            item.setToolTip(str(path))
            self.attachment_list.addItem(item)
        self.attachment_list.setVisible(bool(self.attachments))
        self.context_label.setText(f"{len(self.attachments)} ek · {len(self.tool_context)} araç sonucu")

    def _open_model_installer(self) -> None:
        open_fn = getattr(self.ctx, "open_model_installer", None)
        if callable(open_fn):
            open_fn(is_first_run_auto=False)
            return
        from desktop.model_installer_dialog import ModelInstallerDialog

        dlg = ModelInstallerDialog(self.ctx, self, on_models_installed=self.refresh_models, is_first_run_auto=False)
        dlg.exec()

    def toggle_tools(self) -> None:
        visible = not self.tool_panel.isVisible()
        self.tool_panel.setVisible(visible)
        self.splitter.setSizes([200, 720, 600 if visible else 0])
        self._save_layout()

    def _toggle_trace(self, expanded: bool) -> None:
        self.trace.setMaximumHeight(16777215 if expanded else 36)
        self.trace_toggle.setText("İşlem adımları · genişletildi" if expanded else "İşlem adımları · daraltılmış")
        if expanded:
            self.trace.expandAll()
            sizes = self.output_splitter.sizes()
            self.output_splitter.setSizes([max(240, sizes[0] - 180), 220, sizes[2] if len(sizes) > 2 else 0])
        else:
            self.trace.collapseAll()
        self._save_layout()

    def _restore_layout(self) -> None:
        state = self.ctx.ui_settings
        session_sizes = state.value("chat/session_splitter_sizes")
        if isinstance(session_sizes, (list, tuple)) and len(session_sizes) == 3:
            parsed = [int(value) for value in session_sizes]
            if all(value >= 0 for value in parsed):
                self._apply_sessions_collapsed(parsed[0] <= 72)
                self.splitter.setSizes(parsed)
        output_sizes = state.value("chat/output_splitter_sizes")
        if isinstance(output_sizes, (list, tuple)) and len(output_sizes) == 3:
            parsed = [int(value) for value in output_sizes]
            if all(value >= 0 for value in parsed):
                self.output_splitter.setSizes(parsed)
        trace_expanded = str(state.value("chat/trace_expanded", "false")).lower() in {"1", "true", "yes", "on"}
        self.trace_toggle.setChecked(trace_expanded)
        self._toggle_trace(trace_expanded)

    def _save_layout(self) -> None:
        state = self.ctx.ui_settings
        state.setValue("chat/session_splitter_sizes", self.splitter.sizes())
        state.setValue("chat/output_splitter_sizes", self.output_splitter.sizes())
        state.setValue("chat/trace_expanded", self.trace_toggle.isChecked())
        state.sync()

    def _capture_tool_result(self, plugin: str, action: str, result: Any) -> None:
        lowered_action = action.casefold()
        if (
            action in {"save_key", "delete_key", "remove_key", "activate", "verify_only", "save_connection", "save_cj_config"}
            or any(tok in lowered_action for tok in ("login", "auth", "token", "secret", "password"))
        ):
            self.status.set("Kimlik bilgisi işleminin sonucu model bağlamına eklenmedi.", "info")
            return
        name = f"{plugin}.{action}"
        failed = isinstance(result, dict) and (
            result.get("is_error") or (plugin == "windows_host" and result.get("status") == "failed")
        )
        status = "failed" if failed else "completed"
        item = {"name": name, "status": status, "result": compact_result(result)}
        if len(self.tool_context) >= 5:
            self.status.set("Beş araç sonucu sınırı dolu; yeni sohbet açın. Son çıktı araç panelinde kaldı.", "warn")
            return
        self.tool_context.append(item)
        self._remember_backup(name, result)
        self._show_tool_result(item)
        self._update_context()
        if not self._continuity_error:
            self.status.set(
                "Araç başarısız; gerçek çıktı sonraki mesajın bağlamına eklendi." if failed
                else "Gerçek araç çıktısı sonraki mesajın bağlamına eklendi.",
                "error" if failed else "info",
            )

    def _show_tool_result(self, item: dict[str, Any]) -> None:
        name, status = str(item["name"]), str(item["status"])
        self.messages.append({
            "role": "tool",
            "content": format_tool_result_html(name, status, item["result"]),
            "meta": "",
        })
        self._render(pending=self.busy)
        self._record_tool_summary(name, status)

    def _filter_sessions(self, text: str) -> None:
        query = text.strip().casefold()
        for index in range(self.session_list.count()):
            item = self.session_list.item(index)
            item.setHidden(bool(query) and query not in item.text().casefold())

    def _model_details(self) -> None:
        name = self.model_box.currentData()
        self.cline_controls.setVisible(name == CLINE)
        self.gemini_cli_controls.setVisible(name == GEMINI_CLI)
        profile = self.model_profiles.get(name)
        if profile:
            description = str(profile.get("description", "Ölçüm açıklaması yok."))
            cold = profile.get("max_observed_load_seconds")
            suffix = f" · Ölçülen en uzun yükleme: {cold:g} sn" if isinstance(cold, (float, int)) else ""
            self.model_details.setText(f"{profile.get('status', 'untested')} · {description}{suffix}")
        elif name == SOVEREIGN_BRAIN:
            self.model_details.setText(
                "⚡ DeepPanda Sovereign Cortex 500M (506.0M · 28 Katman 5:1 GQA 20Q/4KV · 2048 Bağlam · Kahan-BF16): "
                "70 eklenti + 559 eylem öz-farkındalığı, donanım/8GB VRAM yönetimi, canlı _dp_selftest() sandbox, RAG ve OpenAI /v1 IDE köprüsü."
            )
        elif name == MUTANT_BRAIN:
            self.model_details.setText(
                "🧬 DeepPanda Mutant Hibrit (Özdüşünümlü Çoklu Uzman): Taslak (hız) → Halüsinasyon & Kanıt Kapısı "
                "→ Geri Dönüşlü Araştırma (Qdrant + workspace + Web) → Doğrulanmış Sentez. Ajan modunda dosya/internet/komut tam yetkili."
            )
        elif name == CLINE:
            self.model_details.setText(
                "Cline hesabı / ACP: model Cline girişinde seçilir. Bulut/kullanım ücreti olabilir; "
                "İzin istekleri tek çağrılıktır; bazı okumalar ayrıca sorulmayabilir. "
                "Sor/Plan düzenleme ve komut izinlerini reddeder. "
                "Klasör/model tercihi yerelde saklanır; Cline sandbox değildir."
            )
        elif name == GEMINI_CLI:
            self.model_details.setText(
                "Gemini CLI (ACP / .tools/gemini-cli): GEMINI_API_KEY veya CLI oturumu kullanır. "
                "İzin istekleri tek çağrılıktır; Sor/Plan yazma ve komut izinlerini reddeder."
            )
        elif name is None:
            areas = self.routing.get("available_priorities", {})
            labels = {"answer": "Yanıt", "intent": "Yönlendirme", "planning": "Plan",
                      "source_grounded": "Kaynak", "learning": "Öğrenme", "code_change": "Kod"}
            leaders = [f"{labels.get(area, area)}: {models[0]}" for area, models in areas.items() if models]
            self.model_details.setText(" · ".join(leaders) or "Otomatik: konu öncelikleri henüz yüklenmedi.")
        else:
            self.model_details.setText("Açık model seçimi otomatik öncelikleri geçersiz kılar; ölçüm bilgisi yoksa üstünlük varsayılmaz.")

    def edit_last_question(self) -> None:
        if self.last_question and not self.busy:
            self.insert_text(self.last_question)
            self.status.set("Düzenleyip Gönder'e basın. Önceki konuşma değiştirilmez; yeni bir tur eklenir.", "info")

    def export_chat(self) -> None:
        if not self.messages:
            self.status.set("Dışa aktarılacak mesaj yok.", "warn")
            return
        filename, _selected = QFileDialog.getSaveFileName(
            self, "Sohbeti dışa aktar", "deeppanda-sohbet.md", "Markdown (*.md)",
        )
        if not filename:
            return
        text = "\n\n---\n\n".join(f"## {message['role']}\n\n{message['content']}" for message in self.messages)
        try:
            Path(filename).write_text(text, encoding="utf-8")
        except OSError as exc:
            self.status.set(f"Sohbet kaydedilemedi: {exc}", "error")
        else:
            self.status.set(f"Sohbet kaydedildi: {filename}", "ok")

    def _remember_backup(self, name: str, result: Any) -> None:
        if name.endswith("workspace.write") and isinstance(result, dict) and isinstance(result.get("backup_id"), str):
            self._backup_id = result["backup_id"]
            self._backup_path = str(result.get("path", ""))
            self.rollback_button.show()
            self.rollback_button.setEnabled(not self.busy)

    def rollback_last_change(self) -> None:
        if not self._backup_id or self.busy:
            return
        self._set_busy(True)

        def done(result: Any) -> None:
            self._backup_id = None
            self._set_busy(False)
            self._capture_tool_result("workspace", "rollback", result)

        def failed(error: Exception) -> None:
            self._set_busy(False)
            self.status.set(error_text(error), "error")

        if not self.ctx.call_action(
            self, "workspace", "rollback", {"backup_id": self._backup_id},
            approval=f"{self._backup_path} dosyasının son onaylı değişikliği yedekten geri alınsın mı?",
            on_done=done, on_error=failed,
        ):
            self._set_busy(False)

    def _command(self, text: str) -> bool:
        command, _separator, rest = text.partition(" ")
        if command in {"/ask", "/plan", "/agent"}:
            self.agent_mode.setCurrentIndex(self.agent_mode.findData(command[1:]))
            self.input.setPlainText(rest)
            if rest.strip():
                self.send()
            return True
        if text == "/tools":
            self.toggle_tools()
            self.input.clear()
            return True
        if text == "/clear":
            self.new_chat()
            self.input.clear()
            return True
        if text == "/help":
            self.status.set(
                "/ask soru · /plan istek · /agent istek · /temizle [1,2,4] · /tools · /clear. "
                "Ctrl+O dosya, Ctrl+Shift+O klasör, Ctrl+Enter gönder, Esc durdur. "
                "Ajan en fazla üç araç adımı uygular; riskli işlemler açık onay ister.", "info",
            )
            return True
        if command in {"/temizle", "/clean"}:
            self.input.clear()
            self._handle_cleanup_command(rest.strip())
            return True
        return False

    def _handle_cleanup_command(self, selection: str) -> None:
        from app.cleanup_engine import (
            parse_category_selection,
            run_selective_cleanup,
            scan_cleanup_categories,
        )

        def do_scan() -> dict[str, Any]:
            try:
                return self.ctx.api.action("cleanup", "scan", {"keep_latest": 2, "older_than_days": 0})
            except ApiError as exc:
                if exc.status != 0:
                    raise
                return scan_cleanup_categories(data_dir=PROJECT_ROOT / "data", workspace_root=PROJECT_ROOT, keep_latest=2)

        if not selection or selection.lower() in {"scan", "tara"}:
            self.status.set("Geçici hafıza ve önbellek boyutları taranıyor…", "busy")

            def show_scan(report: dict[str, Any]) -> None:
                lines = [
                    "### 🧹 Seçmeli Hafıza & Önbellek Taraması (Önizleme)",
                    "| No | Kod | Boyut | Öğe | Açıklama |",
                    "| :--- | :--- | ---: | ---: | :--- |",
                ]
                for cat in report.get("categories", []):
                    lines.append(
                        f"| `[{cat['index']}]` | `{cat['id']}` | **{cat['megabytes']:.2f} MB** | {cat['items']} | {cat['title']} |"
                    )
                lines.append(
                    f"\n**Toplam geri kazanılabilir geçici alan:** `{report.get('total_reclaimable_mb', 0):.2f} MB`\n"
                    "- Seçerek temizlemek için örnek: `/temizle 1,2,4` veya **Sistem** sekmesindeki kutucukları kullanın."
                )
                self.messages.append({"role": "assistant", "content": "\n".join(lines), "meta": "Seçmeli Temizlik · Salt Okunur Tarama"})
                self._render()
                self.status.set("Geçici alan taraması tamamlandı.", "ok")

            run_background(do_scan, show_scan, lambda e: self.status.set(error_text(e), "error"))
            return

        try:
            selected_ids = parse_category_selection(selection)
        except ValueError as exc:
            self.status.set(str(exc), "error")
            return
        if not confirm(
            self,
            f"Seçilen {len(selected_ids)} geçici kategori temizlensin mi?\n"
            f"Kategoriler: {', '.join(selected_ids)}\n"
            "(Kalıcı hafızalar, playbook'lar ve aktif belgeler kesinlikle korunur.)",
        ):
            self.status.set("Temizlik onaylanmadı.", "warn")
            return

        self.status.set("Seçilen geçici kategoriler temizleniyor…", "busy")

        def do_clean() -> dict[str, Any]:
            try:
                return self.ctx.api.action(
                    "cleanup", "run", {"approved": True, "categories": selected_ids, "keep_latest": 2}
                )
            except ApiError as exc:
                if exc.status != 0:
                    raise
                return run_selective_cleanup(
                    selected_ids, data_dir=PROJECT_ROOT / "data", workspace_root=PROJECT_ROOT, keep_latest=2
                )

        def show_clean(res: dict[str, Any]) -> None:
            bullets = [f"- `[{r['index']}] {r['id']}`: **{r['megabytes']:.2f} MB** ({r['items']} öğe)" for r in res.get("results", [])]
            summary = (
                f"### ✓ Seçmeli Temizlik Tamamlandı\n\n"
                f"**Geri kazanılan toplam alan:** `{res.get('reclaimed_mb', 0):.2f} MB` (`{res.get('reclaimed_items', 0)}` öğe)\n\n"
                + "\n".join(bullets)
            )
            self.messages.append({"role": "assistant", "content": summary, "meta": "Seçmeli Temizlik · Tamamlandı"})
            self._render()
            self.status.set(f"Temizlik tamamlandı: {res.get('reclaimed_mb', 0):.2f} MB kazanıldı.", "ok")

        run_background(do_clean, show_clean, lambda e: self.status.set(error_text(e), "error"))

    def stop(self) -> None:
        if self.busy and self.cancelled is not None:
            self.cancelled.set()
            self.stop_button.setEnabled(False)
            self.status.set(
                "İptal istendi. Model akışı kapatılıyor; yerel Python çalıştırma/test/ortam süreç ağacı sonlandırılıyor. "
                "Diğer eşzamanlı araçlar güvenli dönüşünde durur. Önceki değişiklikler geri alınmaz.", "warn",
            )

    def _request_approval(
        self, generation: int, cancelled: Event, title: str, arguments: dict[str, Any],
    ) -> bool:
        check_cancelled(cancelled)
        request = Approval(title, arguments)
        self.approval_requested.emit((generation, request))
        while not request.ready.wait(0.1):
            check_cancelled(cancelled)
        check_cancelled(cancelled)
        return request.accepted

    def _show_approval(self, value: tuple[int, Approval]) -> None:
        generation, request = value
        if generation != self._generation or self.cancelled is None or self.cancelled.is_set():
            request.ready.set()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Araç çağrısını onayla")
        dialog.resize(640, 450)
        layout = QVBoxLayout(dialog)
        label = QLabel(request.title)
        label.setWordWrap(True)
        layout.addWidget(label)
        preview = QPlainTextEdit(format_approval_preview(request.title, request.arguments))
        preview.setReadOnly(True)
        layout.addWidget(preview, 1)
        buttons = QDialogButtonBox()
        buttons.addButton("Onayla ve çalıştır", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        timer = QTimer(dialog)
        timer.setInterval(100)
        timer.timeout.connect(lambda: dialog.reject() if self.cancelled and self.cancelled.is_set() else None)
        timer.start()
        request.accepted = dialog.exec() == QDialog.DialogCode.Accepted
        request.ready.set()
        dialog.deleteLater()

    def _on_turn_event(self, value: tuple[int, dict[str, Any]]) -> None:
        generation, event = value
        if generation != self._generation or not self.busy:
            return
        if event["type"] == "token":
            content = event.get("content")
            if isinstance(content, str):
                self._partial_answer += content
                if not self._render_timer.isActive():
                    self._render_timer.start()
        elif event["type"] == "progress":
            message = str(event.get("message", "İşlem sürüyor"))
            self.status.set(message, "busy")
            item = QTreeWidgetItem([message])
            details = {key: value for key, value in event.items() if key not in {"type", "message"}}
            if details:
                QTreeWidgetItem(item, [json.dumps(details, ensure_ascii=False, indent=2)])
            result = event.get("result")
            if isinstance(result, dict) and result.get("status") == "completed":
                self._remember_backup(str(result.get("name", "")), result.get("result"))
            if (
                isinstance(result, dict) and isinstance(result.get("name"), str)
                and result.get("status") in {"completed", "failed"} and "result" in result
            ):
                self._show_tool_result(result)
            self.trace.addTopLevelItem(item)
            while self.trace.topLevelItemCount() > 100:
                self.trace.takeTopLevelItem(0)
            self.trace.show()
            self.trace_toggle.show()
            selected = event.get("result") if isinstance(event.get("result"), dict) else {}
            agent_name = selected.get("name") if isinstance(selected, dict) else None
            self.execution_label.setText(f"Seçilen ajan / araç: {agent_name or event.get('stage') or 'işlem akışı'}")
            self.trace.scrollToItem(item)
            if self._continuity_error:
                self.status.set(self._continuity_error, "error")

    # ---------- data loading ----------
    def activate(self) -> None:
        if self.model_box.count() == 0:
            self.refresh_models()
            self.refresh_sessions()
            self._load_workflows()

    def refresh_models(self) -> None:
        current = self.model_box.currentData()
        self.model_box.clear()
        self.model_box.addItem("Otomatik (Kendi Modellerimiz → Gemini → Qwen 2.5 7B)", None)
        self.model_box.addItem("⚡ Sovereign Cortex (Sıfırdan Kendi Beyni · GPU)", SOVEREIGN_BRAIN)
        self.model_box.addItem("🧬 Mutant Hibrit (Özdüşünümlü · Halüsinasyon Kalkanlı)", MUTANT_BRAIN)

        def load() -> dict[str, Any]:
            out: dict[str, Any] = {"ollama": [], "default": None, "cloud": [], "errors": [], "profiles": {}, "routing": {}}
            try:
                data = self.ctx.api.models()
                out["default"] = data.get("default_model")
                out["routing"] = data.get("routing") or {}
                for model in data.get("models", []):
                    name = model.get("name") or model.get("model")
                    if name and not any(hint in name.lower() for hint in EMBEDDING_HINTS):
                        details = model.get("details") or {}
                        out["ollama"].append((name, details.get("parameter_size", "")))
                        out["profiles"][name] = model.get("evaluation") or {}
            except ApiError as exc:
                out["errors"].append(f"Ollama: {exc.detail}")
            try:
                out["cloud"] = self.ctx.api.action("cloud_providers", "catalog", {}).get("providers", [])
            except ApiError as exc:
                out["errors"].append(f"Bulut kataloğu: {exc.detail}")
                out["cloud"] = []
            return out

        def done(data: dict[str, Any]) -> None:
            self.model_profiles = data["profiles"]
            self.routing = data["routing"]
            for name, size in data["ollama"]:
                label = f"Yerel: {name}" + (f"  ({size})" if size else "")
                if name == data["default"]:
                    label += "  ★"
                self.model_box.addItem(label, name)
                profile = self.model_profiles.get(name)
                if profile:
                    self.model_box.setItemData(
                        self.model_box.count() - 1, json.dumps(profile, ensure_ascii=False, indent=2),
                        Qt.ItemDataRole.ToolTipRole,
                    )
            self.model_box.addItem("Cline (hesabım / ACP)", CLINE)
            self.model_box.addItem("Gemini CLI (yerel paket / ACP)", GEMINI_CLI)
            self.model_box.addItem("FreeLLMAPI (otomatik)", "freellmapi:auto")
            for provider in data["cloud"]:
                state = "" if provider.get("configured") else "  (oturum yok)"
                self.model_box.addItem(f"Bulut: {provider.get('name', provider['id'])}{state}", f"cloud:{provider['id']}")
            index = self.model_box.findData(current)
            self.model_box.setCurrentIndex(max(index, 0))
            self._model_details()
            if data["errors"]:
                self.status.set("; ".join(data["errors"]), "warn")

        run_background(load, done, lambda error: self.status.set(error_text(error), "error"))

    def _load_workflows(self) -> None:
        def done(result: Any) -> None:
            workflows = result.get("workflows", []) if isinstance(result, dict) else []
            if workflows:
                self.workflow_box.clear()
                for item in workflows:
                    self.workflow_box.addItem(str(item.get("name") or item.get("id")), item.get("id"))

        run_background(
            lambda: self.ctx.api.action("workflows", "catalog", {}), done,
            lambda error: self.status.set(f"Çalışma modları: {error_text(error)}", "warn"),
        )

    def refresh_sessions(self) -> None:
        def done(result: dict[str, Any]) -> None:
            self.session_list.clear()
            for session in result.get("sessions", []):
                when = _local_time(session.get("updated_at"))
                count = session.get("message_count", 0)
                item = QListWidgetItem(f"{session.get('title') or 'Sohbet'}\n{when} · {count} mesaj")
                item.setData(Qt.ItemDataRole.UserRole, session["session_id"])
                item.setToolTip(f"{session.get('message_count', 0)} mesaj")
                self.session_list.addItem(item)
                if self._history_selected and session["session_id"] == self.session_id:
                    item.setSelected(True)
            self._filter_sessions(self.session_search.text())

        run_background(lambda: self.ctx.api.sessions(100), done, lambda error: self.status.set(error_text(error), "error"))

    def _open_session(self, item: QListWidgetItem) -> None:
        if self.busy:
            return
        if self.mcp_runtime is not None:
            selected = item.clone()
            self.release_mcp(lambda: self._open_session(selected))
            return
        session_id = item.data(Qt.ItemDataRole.UserRole)
        self._session_load_id += 1
        load_id = self._session_load_id

        def done(result: dict[str, Any]) -> None:
            if load_id != self._session_load_id or self.busy:
                return
            self.session_id = session_id
            self._history_selected = True
            self.messages = [
                {"role": message["role"], "content": message["content"], "meta": ""}
                for message in result.get("messages", [])
            ]
            self.messages = list(reversed(list(reversed(self.messages))[:2]))
            self.suggestion_row.hide()
            self.attachments.clear()
            self.tool_context.clear()
            self.trace.clear()
            self.trace.hide()
            self._backup_id, self._backup_path = None, ""
            self.rollback_button.hide()
            self.last_question = next((m["content"] for m in reversed(self.messages) if m["role"] == "user"), "")
            self.last_answer = next((m["content"] for m in reversed(self.messages) if m["role"] == "assistant"), "")
            self._set_remember_paths(False)
            warning = ""
            try:
                remembered, paths, warnings = self.continuity.load(self.ctx.settings.api_url, session_id)
                self._set_remember_paths(remembered)
                self.attachments = paths
                if remembered:
                    warning = " Ek yolları geri yüklendi; içerikler Gönder'e basılana kadar okunmaz."
                if warnings:
                    warning += "\n" + "\n".join(warnings)
            except (OSError, ValueError) as exc:
                warning = " Yerel ek yolları yüklenemedi: " + str(exc)
            self._set_remember_tools(False)
            self.tool_summaries.clear()
            self.omitted_summaries = 0
            self._continuity_error = ""
            try:
                enabled, summaries, omitted = self.continuity.load_summaries(self.ctx.settings.api_url, session_id)
                self._set_remember_tools(enabled)
                self.tool_summaries, self.omitted_summaries = summaries, omitted
                if summaries:
                    warning += " Yerel araç özetleri yüklendi; yeniden çalıştırılmadı ve model bağlamına eklenmedi."
            except (OSError, ValueError) as exc:
                warning += " Yerel araç özetleri yüklenemedi: " + str(exc)
            self._render_summaries()
            self._update_context()
            self._render()
            self.status.set("Sohbet yüklendi." + warning, "warn" if warning else "ok")

        run_background(lambda: self.ctx.api.session_messages(session_id), done, lambda e: self.status.set(error_text(e), "error"))

    def new_chat(self) -> None:
        if self.busy:
            self.status.set("Önce çalışan isteği durdurun.", "warn")
            return
        if self.mcp_runtime is not None:
            self.release_mcp(self.new_chat)
            return
        self._session_load_id += 1
        self.session_id = None
        self._history_selected = False
        self._set_remember_paths(False)
        self._set_remember_tools(False)
        self.tool_summaries.clear()
        self.omitted_summaries = 0
        self._continuity_error = ""
        self._render_summaries()
        self.messages = []
        self.last_question = ""
        self.last_answer = ""
        self.attachments.clear()
        self.tool_context.clear()
        self._backup_id, self._backup_path = None, ""
        self.rollback_button.hide()
        self.trace.clear()
        self.trace.hide()
        self._update_context()
        self.suggestion_row.hide()
        self.session_list.clearSelection()
        self._render()
        self.input.setFocus()

    def delete_session(self) -> None:
        if self.busy:
            self.status.set("Çalışan sohbet bitmeden oturum silinemez.", "warn")
            return
        item = self.session_list.currentItem()
        if item is None:
            selected = self.session_list.selectedItems()
            item = selected[0] if selected else None
        if item is None:
            self.status.set("Silmek için soldan bir sohbet seç.", "warn")
            return
        if not confirm(self, "Seçili sohbet ve tüm mesajları silinsin mi?"):
            return
        session_id = item.data(Qt.ItemDataRole.UserRole)

        def done(_result: Any) -> None:
            warning = ""
            try:
                self.continuity.forget(self.ctx.settings.api_url, session_id)
            except OSError as exc:
                warning = "Sohbet silindi fakat yerel ek yolu kaydı silinemedi: " + str(exc)
            try:
                self.continuity.forget_summaries(self.ctx.settings.api_url, session_id)
            except OSError as exc:
                warning += " Yerel araç özeti silinemedi: " + str(exc)
            if self.session_id == session_id:
                self.new_chat()
            self.refresh_sessions()
            self.status.set(warning or "Sohbet silindi.", "error" if warning else "ok")

        run_background(lambda: self.ctx.api.delete_session(session_id, True), done, lambda e: self.status.set(error_text(e), "error"))

    # ---------- sending ----------
    def _cline_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Cline çalışma klasörü", str(self.cline_workspace))
        if not directory:
            return
        try:
            validate_attachment_path(Path(directory))
        except ValueError as exc:
            self.status.set(str(exc), "error")
            return
        self.cline_workspace = Path(directory)
        self.cline_path.setText(directory)
        self.ctx.settings.cline_workspace = directory
        self.ctx.settings.save()
        self.cline_connection.setText("Çalışma klasörü değişti; Cline bağlantısını yeniden doğrulayın.")

    def _cline_model_changed(self) -> None:
        if self._cline_model_refresh:
            return
        self.ctx.settings.cline_model = self.cline_model_box.currentData() or ""
        self.ctx.settings.save()
        self.cline_connection.setText("Model tercihi kaydedildi; sonraki turda yeni katalogla doğrulanacak.")

    def _cline_check(self) -> None:
        if self.busy or not confirm(
            self, "Cline ACP bağlantısı ve yeni oturum/model kataloğu kontrol edilsin mi?\n"
            "Modele mesaj/geçmiş gönderilmez ve dosya/komut izinleri verilmez. "
            "Cline kendi sağlayıcı/katalog bağlantısını kurabilir; bu gerçek model yanıtı doğrulaması değildir.",
            details=str(self.cline_workspace),
        ):
            return
        self.cancelled = Event()
        self._set_busy(True)
        client = ClineClient(self.cancelled, lambda _event: None, lambda *_args: False, timeout=45)

        def done(result: dict[str, Any]) -> None:
            self.cancelled = None
            self._set_busy(False)
            if not result.get("session_ready"):
                message = "ACP çalışıyor; Cline oturumu hazır değil. " + result.get("error", "")
                self.cline_connection.setText(message)
                self.status.set(message, "warn")
                return
            selected = self.ctx.settings.cline_model
            self._cline_model_refresh = True
            try:
                self.cline_model_box.clear()
                self.cline_model_box.addItem("Hesapta seçili model (varsayılan)", None)
                for item in result["models"]:
                    self.cline_model_box.addItem(item["name"], item["id"])
                index = self.cline_model_box.findData(selected) if selected else 0
                if index < 0:
                    self.cline_model_box.addItem(selected + " (bu katalogda yok)", selected)
                    index = self.cline_model_box.count() - 1
                self.cline_model_box.setCurrentIndex(index)
            finally:
                self._cline_model_refresh = False
            message = (
                f"Cline oturumu hazır; {len(result['models'])} model. "
                f"Hesapta seçili: {result.get('current_model') or 'bildirilmedi'}. "
                "Henüz gerçek model yanıtı doğrulanmadı."
            )
            if selected and selected not in {item["id"] for item in result["models"]}:
                message += " Kaydedilmiş model bu katalogda yok; yeni model seçin."
            self.cline_connection.setText(message)
            self.status.set(message, "info")

        def failed(error: Exception) -> None:
            self.cancelled = None
            self._set_busy(False)
            self.cline_connection.setText("Cline doğrulaması tamamlanamadı: " + error_text(error))
            self.status.set(error_text(error), "warn" if isinstance(error, ChatCancelled) else "error")

        workspace = self.cline_workspace
        run_background(lambda: client.run(workspace, check_session=True), done, failed)

    def _cline_test_response(self) -> None:
        if self.busy or not confirm(
            self, "Seçili Cline modeline yalnız CLINE_CONNECTION_OK yanıtını isteyen sabit test mesajı gönderilsin mi?\n"
            "Boş geçici klasör kullanılır; sohbet geçmişi/ekler gönderilmez ve bütün araç izinleri reddedilir. "
            "Sağlayıcı ücretlendirebilir. Bu test ödeme yapmaz veya bakiye yüklemez.",
            details="Model: " + (self.cline_model_box.currentData() or "Cline hesabında seçili model"),
        ):
            return
        self.cancelled = Event()
        self._set_busy(True)
        model = self.cline_model_box.currentData()
        client = ClineClient(self.cancelled, lambda _event: None, lambda *_args: False, timeout=90)

        def work() -> dict[str, Any]:
            projects = PROJECT_ROOT / "projects"
            projects.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="cline-check-", dir=projects) as directory:
                return client.run(
                    Path(directory), "Reply exactly CLINE_CONNECTION_OK. Do not read files or use tools.",
                    "ask", model=model,
                )

        def done(result: dict[str, Any]) -> None:
            self.cancelled = None
            self._set_busy(False)
            verified = result.get("model_response_verified") is True
            expected = result.get("answer", "").strip() == "CLINE_CONNECTION_OK"
            no_tools = not result.get("tools_used")
            if not verified:
                message = "Cline kısa yanıt testi doğrulanamadı; tamamlanmış model yanıtı yok."
            elif not expected:
                message = "Cline model yanıtı alındı fakat beklenen sabit test çıktısı eşleşmedi; test geçmedi."
            elif not no_tools:
                message = "Cline model yanıtı alındı fakat araç çağrısı bildirildi; araçsız kısa yanıt testi geçmedi."
            else:
                message = "Cline gerçek kısa yanıt testi GEÇTİ. Model: " + (result.get("model") or "hesapta seçili model")
            self.cline_connection.setText(message)
            self.status.set(message, "ok" if verified and expected and no_tools else "warn")

        def failed(error: Exception) -> None:
            self.cancelled = None
            self._set_busy(False)
            message = "Cline gerçek yanıt testi tamamlanamadı: " + error_text(error)
            self.cline_connection.setText(message)
            self.status.set(message, "warn" if isinstance(error, ChatCancelled) else "error")

        run_background(work, done, failed)

    def _cline_login(self) -> None:
        if confirm(self, "Cline'ın resmî hesap giriş terminali açılsın mı?\n"
                         "Hesabını bu pencerede/tarayıcıda bağla ve model seç. Şifre veya anahtarı sohbete yazma. "
                         "Proje içindeki ayrı Cline profili kullanılır; VS Code kimlik bilgileri kopyalanmaz."):
            self.cline_connection.setText("Giriş tamamlandıktan sonra Cline bağlantısını doğrula düğmesine basın.")
            run_background(cline_login, lambda result: self.status.set(result["message"], "info"),
                           lambda error: self.status.set(error_text(error), "error"))

    def _gemini_cli_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Gemini CLI çalışma klasörü", str(self.gemini_cli_workspace))
        if not directory:
            return
        try:
            validate_attachment_path(Path(directory))
        except ValueError as exc:
            self.status.set(str(exc), "error")
            return
        self.gemini_cli_workspace = Path(directory)
        self.gemini_cli_path.setText(directory)
        self.ctx.settings.gemini_cli_workspace = directory
        self.ctx.settings.save()
        self.gemini_cli_connection.setText("Çalışma klasörü güncellendi; Gemini CLI ACP bağlantısını doğrulayabilirsiniz.")

    def _gemini_cli_model_changed(self) -> None:
        self.ctx.settings.gemini_cli_model = self.gemini_cli_model_box.currentData() or ""
        self.ctx.settings.save()

    def _gemini_cli_check(self) -> None:
        if self.busy or not confirm(
            self,
            "Yerel Gemini CLI ACP protokolü ve oturum başlatma kontrol edilsin mi?\n"
            "Modele istem gönderilmez ve dosya/komut izinleri verilmez.",
            details=str(self.gemini_cli_workspace),
        ):
            return
        self.cancelled = Event()
        self._set_busy(True)
        client = GeminiCliClient(self.cancelled, lambda _event: None, lambda *_args: False, timeout=45)

        def done(result: dict[str, Any]) -> None:
            self.cancelled = None
            self._set_busy(False)
            if not result.get("session_ready"):
                msg = "ACP başlatıldı; Gemini CLI oturumu hazır değil: " + str(result.get("error") or "")
                self.gemini_cli_connection.setText(msg)
                self.status.set(msg, "warn")
                return
            msg = (
                f"Gemini CLI ACP hazır ({result.get('version') or 'kurulu'}). "
                f"API anahtarı: {'mevcut' if result.get('api_key_present') else 'yok (CLI oturumu gerekir)'}."
            )
            self.gemini_cli_connection.setText(msg)
            self.status.set(msg, "ok")

        def failed(error: Exception) -> None:
            self.cancelled = None
            self._set_busy(False)
            msg = "Gemini CLI doğrulaması tamamlanamadı: " + error_text(error)
            self.gemini_cli_connection.setText(msg)
            self.status.set(error_text(error), "warn" if isinstance(error, ChatCancelled) else "error")

        workspace = self.gemini_cli_workspace
        run_background(lambda: client.run(workspace, check_session=True), done, failed)

    def _gemini_cli_login(self) -> None:
        if confirm(
            self,
            "Gemini CLI etkileşimli terminali açılsın mı?\n"
            "Google / Code Assist hesabınızı pencerede bağlayabilir veya Ayarlar > Bulut'tan GEMINI_API_KEY tanımlayabilirsiniz.",
        ):
            self.gemini_cli_connection.setText("Oturum açtıktan sonra 'Gemini CLI ACP doğrula' düğmesine basın.")
            run_background(
                gemini_cli_login,
                lambda result: self.status.set(result["message"], "info"),
                lambda error: self.status.set(error_text(error), "error"),
            )

    def insert_text(self, text: str) -> None:
        self.input.setPlainText(text)
        self.input.moveCursor(QTextCursor.MoveOperation.End)
        self.input.setFocus()

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return
        if self.busy:
            if len(self._queued_messages) >= 10:
                self.status.set("Sırada en fazla 10 bekleyen mesaj olabilir.", "warn")
                return
            self._queued_messages.append(text)
            self.input.clear()
            self._update_send_button()
            self._render(pending=True)
            self.status.set(
                f"Mesaj sıraya alındı ({len(self._queued_messages)} bekleyen) — mevcut görev biter bitmez otomatik gönderilecek.",
                "info",
            )
            return
        if self._command(text):
            return
        if self.mcp_runtime is not None and self._mcp_api_url != self.ctx.settings.api_url:
            self.release_mcp()
            self.status.set("API adresi değişti; canlı MCP kapatılıyor. Mesaj gönderilmedi.", "warn")
            return
        model = self.model_box.currentData()
        workflow = self.workflow_box.currentData() or "standard"
        has_context = bool(self.attachments or self.tool_context)
        if model == CLINE and has_context:
            self.status.set("Cline için ek/araç bağlamını kaldırıp Cline çalışma klasörünü seçin.", "warn")
            return
        if model == CLINE and (not self.cline_workspace.is_dir() or len(text) > 20000):
            self.status.set("Cline için mevcut bir klasör ve en fazla 20.000 karakterlik mesaj gerekir.", "warn")
            return
        if model == CLINE:
            try:
                validate_attachment_path(self.cline_workspace)
            except ValueError as exc:
                self.status.set(str(exc), "error")
                return
        if model == CLINE and not confirm(
            self, "Mesajın ve bu sohbetin son mesajları Cline hesabındaki model sağlayıcısına gönderilecek. "
            "Cline seçilen klasörde dosya okuyabilir; okudukları sağlayıcıya aktarılabilir. Kullanım ücretli olabilir. "
            "Bu bir sandbox değildir; dosya/komut izinleri ayrıca sorulur. Devam edilsin mi?",
            details=str(self.cline_workspace),
        ):
            self.status.set("Cline veri aktarımı onaylanmadı; istek gönderilmedi.", "warn")
            return
        if model == GEMINI_CLI and has_context:
            self.status.set("Gemini CLI için ek/araç bağlamını kaldırıp Gemini CLI klasörünü seçin.", "warn")
            return
        if model == GEMINI_CLI and (not self.gemini_cli_workspace.is_dir() or len(text) > 20000):
            self.status.set("Gemini CLI için mevcut bir klasör ve en fazla 20.000 karakterlik mesaj gerekir.", "warn")
            return
        if model == GEMINI_CLI:
            try:
                validate_attachment_path(self.gemini_cli_workspace)
            except ValueError as exc:
                self.status.set(str(exc), "error")
                return
        if model == GEMINI_CLI and not confirm(
            self,
            "Mesajınız ve son sohbet bağlamı yerel Gemini CLI üzerinden Google Gemini servisine gönderilecek.\n"
            "Seçilen çalışma klasörü okunabilir; yazma ve komut işlemleri ayrıca tekil onay ister. Devam edilsin mi?",
            details=str(self.gemini_cli_workspace),
        ):
            self.status.set("Gemini CLI veri aktarımı onaylanmadı; istek gönderilmedi.", "warn")
            return
        cloud_approved = False
        if model and str(model).startswith(("cloud:", "freellmapi:")) and (has_context or self.agent_mode.currentData() == "agent"):
            cloud_approved = confirm(
                self, "Seçilen dosya içerikleri ve araç sonuçları bu bulut sağlayıcısına gönderilebilir. Devam edilsin mi?",
            )
            if not cloud_approved:
                self.status.set("Buluta bağlam aktarımı onaylanmadı.", "warn")
                return
        self._generation += 1
        generation = self._generation
        self._partial_answer = ""
        self.trace.clear()
        self.trace.hide()
        self.cancelled = Event()
        cancelled = self.cancelled
        self.input.clear()
        self.messages.append({"role": "user", "content": text, "meta": ""})
        self.last_question = text
        self.suggestion_row.hide()
        self._render(pending=True)
        self._set_busy(True)
        if model == CLINE:
            workspace, mode = self.cline_workspace, self.agent_mode.currentData()
            cline_model = self.cline_model_box.currentData()
            client = ClineClient(
                cancelled, lambda event: self.turn_event.emit((generation, event)),
                lambda title, arguments: self._request_approval(generation, cancelled, title, arguments),
                timeout=self.ctx.settings.request_timeout,
            )
            run_background(
                lambda: self._cline_turn(text, workspace, mode, client, model=cline_model),
                lambda result: self._answer(result) if generation == self._generation else None,
                lambda error: self._failed(error) if generation == self._generation else None,
            )
        elif model == GEMINI_CLI:
            workspace, mode = self.gemini_cli_workspace, self.agent_mode.currentData()
            gcli_model = self.gemini_cli_model_box.currentData()
            gcli_client = GeminiCliClient(
                cancelled,
                lambda event: self.turn_event.emit((generation, event)),
                lambda title, arguments: self._request_approval(generation, cancelled, title, arguments),
                timeout=self.ctx.settings.request_timeout,
            )
            run_background(
                lambda: self._gemini_cli_turn(text, workspace, mode, gcli_client, model=gcli_model),
                lambda result: self._answer(result) if generation == self._generation else None,
                lambda error: self._failed(error) if generation == self._generation else None,
            )
        else:
            agent = ChatAgent(
                self.ctx.api, self.ctx.settings, cancelled,
                lambda event: self.turn_event.emit((generation, event)),
                lambda title, arguments: self._request_approval(generation, cancelled, title, arguments),
                mcp_runtime=self.mcp_runtime,
            )
            options = {
                "message": text, "model": model, "workflow": workflow, "session_id": self.session_id,
                "paths": list(self.attachments), "mode": self.agent_mode.currentData(),
                "tool_results": list(self.tool_context), "context_cloud_approved": cloud_approved,
            }
            run_background(
                lambda: agent.run(**options),
                lambda result: self._answer(result) if generation == self._generation else None,
                lambda error: self._failed(error) if generation == self._generation else None,
            )

    def _cline_turn(
        self, text: str, workspace: Path, mode: str, client: ClineClient, *, model: str | None = None,
    ) -> dict[str, Any]:
        api = self.ctx.api
        history = api.action("sessions", "context", {"session_id": self.session_id}).get("messages", []) if self.session_id else []
        context = json.dumps(history[-10:], ensure_ascii=False)
        if len(context) > 24000:
            context = context[:24000] + "\n[Önceki sohbet bağlamı kesildi.]"
        result = client.run(workspace, "Previous conversation:\n" + context + "\nCurrent request:\n" + text, mode, model=model)
        session_id = self.session_id or api.create_session(text[:80])["session_id"]
        api.action("sessions", "append_turn", {
            "session_id": session_id, "title": text[:80], "user_message": text, "assistant_message": result["answer"],
        })
        return {"message": {"content": result["answer"]}, "model": "Cline / " + (result.get("model") or "hesapta seçili model"),
                "session_id": session_id, "tools_used": result.get("tools_used", []),
                "cline_verification": {"model_response_verified": result.get("model_response_verified") is True}}

    def _gemini_cli_turn(
        self, text: str, workspace: Path, mode: str, client: GeminiCliClient, *, model: str | None = None,
    ) -> dict[str, Any]:
        api = self.ctx.api
        history = api.action("sessions", "context", {"session_id": self.session_id}).get("messages", []) if self.session_id else []
        context = json.dumps(history[-10:], ensure_ascii=False)
        if len(context) > 24000:
            context = context[:24000] + "\n[Önceki sohbet bağlamı kesildi.]"
        result = client.run(
            workspace,
            "Previous conversation:\n" + context + "\nCurrent request:\n" + text,
            mode,
            model=model,
        )
        session_id = self.session_id or api.create_session(text[:80])["session_id"]
        api.action(
            "sessions",
            "append_turn",
            {
                "session_id": session_id,
                "title": text[:80],
                "user_message": text,
                "assistant_message": result["answer"],
            },
        )
        return {
            "message": {"content": result["answer"]},
            "model": "Gemini CLI / " + (result.get("model") or "varsayılan"),
            "session_id": session_id,
            "tools_used": result.get("tools_used", []),
        }

    def _answer(self, result: dict[str, Any]) -> None:
        self._render_timer.stop()
        self._partial_answer = ""
        self.cancelled = None
        self._set_busy(False)
        if result.get("status") == "auth_required":
            self.messages.pop()
            self._render()
            self._restore_queued_to_input()
            self._ask_key(result.get("auth") or {}, retry_text=self.last_question)
            return
        content = (result.get("message") or {}).get("content", "")
        meta = str(result.get("model") or "")
        truncated_context = bool((result.get("context_used") or {}).get("selected_context_truncated"))
        if truncated_context:
            meta += " · seçili bağlam kesildi"
        route = result.get("intent_route") or {}
        if route.get("intent"):
            meta += f" · {route['intent']}"
        tools = [tool.get("name", "") for tool in result.get("tools_used") or [] if tool.get("status") == "completed"]
        if tools:
            meta += " · araç: " + ", ".join(tools)
        judge = result.get("judge_review")
        if isinstance(judge, dict):
            if judge.get("status") == "ok":
                verdict = "onaylandı" if judge.get("accepted") else "risk bulundu"
                repair = " · tamir önerisi var" if judge.get("repair_suggested") else ""
                meta += f" · hakim: {verdict} %{judge.get('confidence', 0)}{repair}"
            else:
                meta += " · hakim: denetlenemedi"
        agent_label = str(result.get("model") or "otomatik")
        if tools:
            agent_label += " · " + ", ".join(tools)
        if isinstance(judge, dict):
            agent_label += (
                " · ikinci model: denetlenemedi"
                if judge.get("status") != "ok"
                else " · ikinci model: "
                + ("onaylandı" if judge.get("accepted") else "risk bulundu")
                + f" %{judge.get('confidence', 0)}"
            )
        self.execution_label.setText(f"Seçilen ajan / araç: {agent_label}")
        self.messages.append({"role": "assistant", "content": content, "meta": meta})
        self.last_answer = content
        new_session = result.get("session_id")
        if new_session and new_session != self.session_id:
            self.session_id = new_session
        self._render()
        QTimer.singleShot(0, self._scroll_to_latest_answer)
        self.refresh_sessions()
        self._history_selected = False
        self.session_list.clearSelection()
        self._filter_sessions(self.session_search.text())
        self.ctx.judge_updated()
        suggestion = result.get("cloud_suggestion")
        if suggestion:
            self.suggested = [provider["id"] for provider in suggestion.get("providers", [])][:3]
            names = ", ".join(provider.get("name", provider["id"]) for provider in suggestion.get("providers", [])[:3])
            self.suggestion_label.setText(f"{suggestion.get('reason', '')}  ({names})")
            self.suggestion_row.show()
        verification = result.get("program_verification")
        package_verification = result.get("package_verification")
        if package_verification and not package_verification["verified"]:
            self.status.set("EXE paketleme başarısız / doğrulanamadı.", "error")
        elif verification:
            self.status.set(
                "Testler geçti; gereksinimler henüz bağımsız doğrulanmadı."
                if verification["tests_passed"] else "Program testleri başarısız / doğrulanamadı.",
                "warn" if verification["tests_passed"] else "error",
            )
        elif package_verification:
            self.status.set("Paketleme geçti; gereksinimler henüz bağımsız doğrulanmadı.", "warn")
        elif truncated_context:
            self.status.set("Yanıt alındı; araç sonuçlarını korumak için seçili bağlam kesildi.", "warn")
        else:
            self.status.set("Yanıt alındı.", "ok")
        if (result.get("cline_verification") or {}).get("model_response_verified") is True:
            self.cline_connection.setText("Gerçek Cline model yanıtı alındı: " + str(result["model"]))
        self._save_paths()
        self._save_summaries()
        if self._queued_messages and not self.busy:
            QTimer.singleShot(0, self._drain_queued_message)

    def _drain_queued_message(self) -> None:
        if self.busy or not self._queued_messages:
            return
        next_text = self._queued_messages.pop(0)
        existing = self.input.toPlainText().strip()
        self._update_send_button()
        self.input.setPlainText(next_text)
        self.send()
        if existing and not self.input.toPlainText().strip():
            self.input.setPlainText(existing)

    def _restore_queued_to_input(self) -> None:
        if not self._queued_messages:
            return
        queued_text = "\n".join(self._queued_messages)
        self._queued_messages.clear()
        current = self.input.toPlainText().strip()
        self.input.setPlainText(f"{queued_text}\n{current}".strip() if current else queued_text)
        self._update_send_button()

    def _failed(self, error: Exception) -> None:
        if self.mcp_runtime is not None:
            self.release_mcp(lambda: self._failed(error))
            return
        self._render_timer.stop()
        self.cancelled = None
        self._restore_queued_to_input()
        self._set_busy(False)
        if isinstance(error, ChatCancelled):
            if self._partial_answer:
                self.messages.append({"role": "assistant", "content": self._partial_answer, "meta": "İptal · tamamlanmamış yanıt"})
            self._partial_answer = ""
            self._render()
            message = "İstek durduruldu. Önceki dosya değişiklikleri ve kısmi kurulumlar geri alınmadı."
            if self._continuity_error:
                message += "\n" + self._continuity_error
            self.status.set(message, "warn")
            self.refresh_sessions()
            return
        self._partial_answer = ""
        if isinstance(error, ApiError) and error.status == 401 and isinstance(error.body, dict) and error.body.get("auth"):
            self.messages.pop()
            self._render()
            self._ask_key(error.body["auth"], retry_text=self.last_question)
            return
        self.messages.append({"role": "error", "content": error_text(error), "meta": ""})
        self._render()
        message = error_text(error)
        if self._continuity_error:
            message += "\n" + self._continuity_error
        self.status.set(message, "error")

    def _ask_key(self, auth: dict[str, Any], retry_text: str) -> None:
        provider = auth.get("provider")
        name = auth.get("provider_name", provider)
        links = " · ".join(url for url in (auth.get("key_url"), auth.get("signup_url")) if url)
        key, ok = QInputDialog.getText(
            self, f"{name} oturumu",
            f"{auth.get('question', '')}\n\nAnahtar adresi: {links}\n\nAPI anahtarını yapıştır (yalnızca bu bilgisayarda saklanır):",
            QLineEdit.EchoMode.Password,
        )
        if not ok or not key.strip() or not provider:
            self.status.set(f"{name} için anahtar girilmedi; istek gönderilmedi.", "warn")
            return

        def saved(_result: Any) -> None:
            self.status.set(f"{name} anahtarı kaydedildi; soru tekrar gönderiliyor.", "ok")
            self.refresh_models()
            self.input.setPlainText(retry_text)
            self.send()

        def failed(error: Exception) -> None:
            self.status.set(f"{name} anahtarı kaydedilemedi: {error_text(error)}", "error")

        self.ctx.call_action(
            self, "cloud_providers", "save_key", {"provider": provider, "api_key": key.strip()},
            on_done=saved, on_error=failed,
        )

    def ask_other_ai(self) -> None:
        if not self.suggested or not self.last_question:
            return
        payload = {"providers": self.suggested, "task": "info", "message": self.last_question,
                   "previous_answer": self.last_answer[:40_000]}
        self._set_busy(True)
        self.suggestion_row.hide()

        def done(result: dict[str, Any]) -> None:
            self._set_busy(False)
            for item in result.get("results", []):
                if item.get("status") == "ok":
                    self.messages.append({"role": "assistant", "content": item["content"],
                                          "meta": f"{item.get('provider_name')} · {item.get('model')}"})
                elif item.get("status") == "auth_required":
                    self.messages.append({"role": "error", "content": item.get("question", "Oturum gerekli."), "meta": ""})
                else:
                    self.messages.append({"role": "error", "content": f"{item.get('provider_name')}: {item.get('error')}", "meta": ""})
            self._render()

        def failed(error: Exception) -> None:
            self._set_busy(False)
            self.status.set(error_text(error), "error")

        self.ctx.call_action(self, "cloud_providers", "consult", payload, on_done=done, on_error=failed)

    # ---------- rendering ----------
    def _update_send_button(self) -> None:
        self.send_button.setEnabled(True)
        if not self.busy:
            self.send_button.setText("Gönder")
            self.send_button.setToolTip("Mesajı gönder (Ctrl+Enter)")
        elif self._queued_messages:
            self.send_button.setText(f"Sıraya Al ({len(self._queued_messages)})")
            self.send_button.setToolTip("Mevcut görev biter bitmez sırayla otomatik gönderilir (Ctrl+Enter)")
        else:
            self.send_button.setText("Sıraya Al")
            self.send_button.setToolTip("Durdurmadan sıraya ekle; mevcut görev bitince otomatik gönderilir (Ctrl+Enter)")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._update_send_button()
        self.stop_button.setEnabled(busy and self.cancelled is not None)
        self.rollback_button.setEnabled(not busy and self._backup_id is not None)
        for control in (
            self.new_button, self.session_list, self.model_box, self.workflow_box,
            self.agent_mode, self.file_button, self.folder_button, self.remove_attachment_button,
            self.tool_panel, self.retry_button,
            self.cline_controls,
            self.gemini_cli_controls,
            self.remember_paths,
            self.remember_tools,
            self.keep_mcp,
        ):
            control.setEnabled(not busy)
        if busy:
            self.status.set("Yanıt bekleniyor… (Yeni mesaj yazıp 'Sıraya Al' ile kuyruğa ekleyebilirsiniz)", "busy")

    def adjust_chat_font_size(self, delta: int) -> None:
        current_pt = int(getattr(self.ctx.settings, "chat_font_size", 11) or 11)
        new_pt = max(9, min(16, current_pt + delta))
        if new_pt == current_pt:
            return
        self.ctx.settings.chat_font_size = new_pt
        self.ctx.settings.save()
        self._render(pending=self.busy)
        self.status.set(f"Sohbet yazı boyutu: {new_pt} pt", "info")

    def _apply_comfortable_line_height(self) -> None:
        doc = self.transcript.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        block = doc.begin()
        while block.isValid():
            if not block.charFormat().fontFixedPitch():
                fmt = block.blockFormat()
                fmt.setLineHeight(142.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
                c = QTextCursor(block)
                c.setBlockFormat(fmt)
            block = block.next()
        cursor.endEditBlock()

    def _render(self, pending: bool = False) -> None:
        body_pt = max(9, min(16, int(getattr(self.ctx.settings, "chat_font_size", 11) or 11)))
        cards: list[str] = []
        for message in self.messages:
            role = message.get("role", "assistant")
            content = str(message.get("content") or "")
            meta = str(message.get("meta") or "")
            if role == "user":
                cards.append(
                    _message_card_html(
                        badge="👤 SİZ",
                        badge_color="#93c5fd",
                        card_bg="#152238",
                        border_color="#28436e",
                        content_md=content,
                        body_pt=body_pt,
                        text_color="#f8fafc",
                    )
                )
            elif role == "error":
                cards.append(
                    _message_card_html(
                        badge="⚠ HATA",
                        badge_color="#f87171",
                        card_bg="#281419",
                        border_color="#692632",
                        content_md=content,
                        body_pt=body_pt,
                        text_color="#fecaca",
                    )
                )
            elif role == "tool":
                cards.append(
                    _message_card_html(
                        badge="🔧 ARAÇ SONUCU",
                        badge_color="#fbbf24",
                        card_bg="#171f2c",
                        border_color="#334155",
                        content_md=content,
                        meta=meta,
                        body_pt=body_pt,
                        text_color="#e2e8f0",
                    )
                )
            else:
                cards.append(
                    _message_card_html(
                        badge="🐼 DeepPanda",
                        badge_color="#34d399",
                        card_bg="#131b26",
                        border_color="#223044",
                        content_md=content,
                        meta=meta,
                        body_pt=body_pt,
                        text_color="#f1f5f9",
                    )
                )
        if pending:
            cards.append(
                _message_card_html(
                    badge="🐼 DeepPanda",
                    badge_color="#60a5fa",
                    card_bg="#131b26",
                    border_color="#2563eb",
                    content_md=self._partial_answer or "*Yanıt hazırlanıyor…*",
                    meta="canlı akış",
                    body_pt=body_pt,
                    text_color="#f1f5f9",
                )
            )
            for idx, q_msg in enumerate(self._queued_messages, start=1):
                cards.append(
                    _message_card_html(
                        badge=f"⏳ SIRADAKİ MESAJ #{idx}",
                        badge_color="#fbbf24",
                        card_bg="#18202d",
                        border_color="#3b4963",
                        content_md=q_msg,
                        meta="mevcut işlem bitince otomatik gönderilecek",
                        body_pt=body_pt,
                        text_color="#e2e8f0",
                    )
                )
        if not cards:
            welcome_md = (
                "### DeepPanda Studio\n\n"
                "Kod geliştirme, otonom yazılım üretimi veya sistem analizi için isteğini aşağıya yaz.\n\n"
                "- **Ajan:** Gerekli araçları seçer, test eder ve hataları otonom onarır.\n"
                "- **Sor:** Yalnızca eklenen dosyaları ve soruyu yanıtlar.\n"
                "- **Planla:** Değişiklik yapmadan adım adım yol haritası çıkarır.\n\n"
                "*Kısayollar:* `Ctrl+O` Dosya ekle · `Ctrl+Shift+O` Klasör ekle · `Ctrl+Enter` Gönder · `A- / A+` Yazı boyutu"
            )
            cards.append(
                _message_card_html(
                    badge="🐼 DeepPanda Studio",
                    badge_color="#34d399",
                    card_bg="#131b26",
                    border_color="#223044",
                    content_md=welcome_md,
                    body_pt=body_pt,
                    text_color="#f1f5f9",
                )
            )

        bar = self.transcript.verticalScrollBar()
        prev_val = bar.value()
        full_html = (
            "<html><body style=\"background-color:#0b0f17; color:#f1f5f9; "
            "font-family:'Segoe UI Variable Text','Segoe UI',sans-serif;\">"
            + "".join(cards)
            + "</body></html>"
        )
        self.transcript.setHtml(full_html)
        self._apply_comfortable_line_height()
        bar.setValue(bar.maximum() if pending else prev_val)

    def _scroll_to_latest_answer(self) -> None:
        cursor = QTextCursor(self.transcript.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        found = self.transcript.document().find(
            "🐼 DeepPanda", cursor, QTextDocument.FindFlag.FindBackward,
        )
        if found is not None and not found.isNull():
            self.transcript.setTextCursor(found)
            self.transcript.ensureCursorVisible()
