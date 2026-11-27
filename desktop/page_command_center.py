from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from desktop.context import AppContext, error_text
from desktop.tasks import run_background
from desktop.widgets import StatusLabel


class CommandCenterPage(QWidget):
    """Qt Autonomous Command Center: live approval queue, unread alerts, schedules, and Qdrant status."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._pending: list[dict[str, Any]] = []
        self._alerts: list[dict[str, Any]] = []
        self._schedules: list[dict[str, Any]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        header = QHBoxLayout()
        title = QLabel("Otonom Komuta Merkezi")
        title.setObjectName("formTitle")
        self.refresh_btn = QPushButton("Yenile")
        self.refresh_btn.clicked.connect(self.refresh)
        self.run_due_btn = QPushButton("Vadesi Gelen Görevleri Çalıştır")
        self.run_due_btn.clicked.connect(self.run_due_schedules)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.run_due_btn)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(10)
        self.kpi_pending = self._make_kpi_card(kpi_grid, 0, 0, "Onay Kuyruğu")
        self.kpi_alerts = self._make_kpi_card(kpi_grid, 0, 1, "Okunmamış Uyarı")
        self.kpi_schedules = self._make_kpi_card(kpi_grid, 1, 0, "Zamanlanmış Görev")
        self.kpi_vector = self._make_kpi_card(kpi_grid, 1, 1, "Qdrant Vektör Hafıza")
        root.addLayout(kpi_grid)

        self.status = StatusLabel()
        root.addWidget(self.status)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(True)

        # Left column: Pending Approvals + Action Preview + Approve/Reject
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        lbl_q = QLabel("Onay Bekleyen Yüksek Riskli Eylemler")
        lbl_q.setObjectName("sectionTitle")
        lbl_q.setWordWrap(True)
        self.queue_list = QListWidget()
        self.queue_list.currentRowChanged.connect(self._on_queue_selected)
        self.queue_preview = QPlainTextEdit()
        self.queue_preview.setReadOnly(True)
        self.queue_preview.setMaximumHeight(160)
        self.queue_preview.setPlaceholderText("Onay kuyruğundan bir kayıt seçin…")

        q_btns = QHBoxLayout()
        self.approve_btn = QPushButton("Onayla ve Çalıştır")
        self.approve_btn.setObjectName("primary")
        self.approve_btn.setEnabled(False)
        self.approve_btn.clicked.connect(self.approve_selected)
        self.reject_btn = QPushButton("Reddet")
        self.reject_btn.setEnabled(False)
        self.reject_btn.clicked.connect(self.reject_selected)
        q_btns.addWidget(self.approve_btn)
        q_btns.addWidget(self.reject_btn)
        q_btns.addStretch(1)

        left_lay.addWidget(lbl_q)
        left_lay.addWidget(self.queue_list, 1)
        left_lay.addWidget(self.queue_preview)
        left_lay.addLayout(q_btns)

        # Right column: Unread Alerts + Schedules & Event Log
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 0, 0, 0)
        lbl_a = QLabel("Okunmamış Uyarılar")
        lbl_a.setObjectName("sectionTitle")
        self.alerts_list = QListWidget()
        self.alerts_list.currentRowChanged.connect(self._on_alert_selected)
        self.ack_btn = QPushButton("Seçili Uyarıyı Okundu İşaretle")
        self.ack_btn.setEnabled(False)
        self.ack_btn.clicked.connect(self.acknowledge_selected)

        lbl_s = QLabel("Zamanlanmış Görevler & Son Olay Akışı")
        lbl_s.setObjectName("sectionTitle")
        lbl_s.setWordWrap(True)
        self.events_box = QPlainTextEdit()
        self.events_box.setReadOnly(True)

        right_lay.addWidget(lbl_a)
        right_lay.addWidget(self.alerts_list, 1)
        right_lay.addWidget(self.ack_btn)
        right_lay.addWidget(lbl_s)
        right_lay.addWidget(self.events_box, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([560, 560])
        root.addWidget(splitter, 1)

    @staticmethod
    def _make_kpi_card(grid: QGridLayout, row: int, col: int, title_text: str) -> QLabel:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 8, 12, 8)
        box.setSpacing(2)
        t = QLabel(title_text)
        t.setObjectName("cardTitle")
        t.setWordWrap(True)
        v = QLabel("…")
        v.setObjectName("cardState")
        v.setWordWrap(True)
        box.addWidget(t)
        box.addWidget(v)
        grid.addWidget(card, row, col)
        return v

    def activate(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.status.set("Otonom merkez verileri yükleniyor…", "busy")
        self.refresh_btn.setEnabled(False)

        def load() -> dict[str, Any]:
            core = self.ctx.api.action("agentic_core", "status", {})
            triggers = self.ctx.api.action("agentic_core", "list_triggers", {})
            schedules = self.ctx.api.action("agentic_core", "list_schedules", {})
            events = self.ctx.api.action("agentic_core", "event_log", {"limit": 10})
            notif = self.ctx.api.action("notifications", "status", {})
            alerts = self.ctx.api.action("notifications", "list_alerts", {"unread_only": True, "limit": 30})
            vec = self.ctx.api.action("memory", "vector_status", {})
            return {
                "core": core,
                "triggers": triggers,
                "schedules": schedules,
                "events": events,
                "notif": notif,
                "alerts": alerts,
                "vec": vec,
            }

        def done(data: dict[str, Any]) -> None:
            self.refresh_btn.setEnabled(True)
            core = data.get("core", {})
            notif = data.get("notif", {})
            vec = data.get("vec", {})
            self._pending = data.get("triggers", {}).get("pending_approvals", [])
            self._alerts = data.get("alerts", {}).get("alerts", [])
            self._schedules = data.get("schedules", {}).get("schedules", [])

            self.kpi_pending.setText(str(core.get("pending_approvals", len(self._pending))))
            unread = int(notif.get("unread_count", len(self._alerts)))
            crit = int(notif.get("unread_critical", 0))
            self.kpi_alerts.setText(f"{unread}" + (f" ({crit} kritik)" if crit else ""))
            self.kpi_schedules.setText(f"{core.get('active_schedules', len(self._schedules))} etkin")
            if vec.get("qdrant_reachable") and vec.get("embed_ready"):
                self.kpi_vector.setText(
                    f"Aktif · {vec.get('memories_points', 0)} anı / {vec.get('playbooks_points', 0)} reçete"
                )
            elif vec.get("configured"):
                self.kpi_vector.setText("Yerel yedek mod")
            else:
                self.kpi_vector.setText("SQLite yerel mod")

            self.queue_list.clear()
            for q in self._pending:
                item = QListWidgetItem(f"{q.get('target')}  ·  {q.get('queue_id')}")
                self.queue_list.addItem(item)
            self.queue_preview.clear()
            self.approve_btn.setEnabled(False)
            self.reject_btn.setEnabled(False)

            self.alerts_list.clear()
            for a in self._alerts:
                sev = str(a.get("severity", "info")).upper()
                item = QListWidgetItem(f"[{sev}] {a.get('title')} — {a.get('message', '')[:90]}")
                self.alerts_list.addItem(item)
            self.ack_btn.setEnabled(False)

            lines: list[str] = []
            if self._schedules:
                lines.append("=== ZAMANLANMIŞ OTONOM GÖREVLER ===")
                for s in self._schedules[:8]:
                    st = "açık" if s.get("enabled") else "duraklatıldı"
                    lines.append(
                        f"• {s.get('name')} ({s.get('target_plugin')}.{s.get('target_action')}) "
                        f"[{st}, her {s.get('interval_seconds')} sn, son={s.get('last_status')}]"
                    )
                lines.append("")
            lines.append("=== SON OLAY GÜNLÜĞÜ ===")
            for ev in data.get("events", {}).get("events", [])[:8]:
                lines.append(
                    f"• {ev.get('created_at')} | {ev.get('event_type')} ({ev.get('source')}) "
                    f"-> {len(ev.get('dispatched', []))} tetikleme"
                )
            self.events_box.setPlainText("\n".join(lines))
            self.status.set("Otonom komuta merkezi güncel.", "ok")

        def failed(err: Exception) -> None:
            self.refresh_btn.setEnabled(True)
            self.status.set(error_text(err), "error")

        run_background(load, done, failed)

    def _on_queue_selected(self, row: int) -> None:
        valid = 0 <= row < len(self._pending)
        self.approve_btn.setEnabled(valid)
        self.reject_btn.setEnabled(valid)
        if valid:
            self.queue_preview.setPlainText(
                json.dumps(self._pending[row], ensure_ascii=False, indent=2)
            )
        else:
            self.queue_preview.clear()

    def _on_alert_selected(self, row: int) -> None:
        self.ack_btn.setEnabled(0 <= row < len(self._alerts))

    def approve_selected(self) -> None:
        row = self.queue_list.currentRow()
        if not (0 <= row < len(self._pending)):
            return
        item = self._pending[row]
        ans = QMessageBox.question(
            self,
            "Eylem Onayı",
            f"{item.get('target')} ({item.get('queue_id')}) eylemini onaylayıp çalıştırmak istiyor musunuz?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.approve_btn.setEnabled(False)
        run_background(
            lambda: self.ctx.api.action(
                "agentic_core", "approve_queued_action", {"approved": True, "queue_id": item["queue_id"]}
            ),
            lambda _res: self.refresh(),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def reject_selected(self) -> None:
        row = self.queue_list.currentRow()
        if not (0 <= row < len(self._pending)):
            return
        item = self._pending[row]
        ans = QMessageBox.question(
            self,
            "Eylemi Reddet",
            f"{item.get('target')} ({item.get('queue_id')}) kaydı onay kuyruğundan reddedilsin mi?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.reject_btn.setEnabled(False)
        run_background(
            lambda: self.ctx.api.action(
                "agentic_core",
                "reject_queued_action",
                {"approved": True, "queue_id": item["queue_id"], "reason": "Qt Otonom Merkez üzerinden reddedildi."},
            ),
            lambda _res: self.refresh(),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def acknowledge_selected(self) -> None:
        row = self.alerts_list.currentRow()
        if not (0 <= row < len(self._alerts)):
            return
        alert = self._alerts[row]
        self.ack_btn.setEnabled(False)
        run_background(
            lambda: self.ctx.api.action("notifications", "acknowledge_alert", {"alert_id": alert["alert_id"]}),
            lambda _res: self.refresh(),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_due_schedules(self) -> None:
        self.run_due_btn.setEnabled(False)
        run_background(
            lambda: self.ctx.api.action("agentic_core", "run_due_schedules", {}),
            lambda _res: (self.run_due_btn.setEnabled(True), self.refresh()),
            lambda err: (self.run_due_btn.setEnabled(True), self.status.set(error_text(err), "error")),
        )
