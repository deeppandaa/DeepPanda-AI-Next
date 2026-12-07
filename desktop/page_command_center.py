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
        self._hitl_pending: list[dict[str, Any]] = []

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
        self.kpi_tracing = self._make_kpi_card(kpi_grid, 2, 0, "Ajan İzleri & Yörünge")
        self.kpi_guardrails = self._make_kpi_card(kpi_grid, 2, 1, "Korkuluk / HITL / A2A")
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

        # Agent Engineering Stack Card (Tracing, Trajectory Eval, Runtime Guardrails, HITL, Context, A2A)
        eng_card = QFrame()
        eng_card.setObjectName("card")
        eng_lay = QVBoxLayout(eng_card)
        eng_lay.setContentsMargins(14, 12, 14, 12)
        eng_lay.setSpacing(8)

        eng_title = QLabel("AJAN MÜHENDİSLİĞİ: TRACING · TRAJECTORY EVAL · GUARDRAILS · HITL · A2A")
        eng_title.setObjectName("groupLabel")
        eng_title.setWordWrap(True)
        eng_lay.addWidget(eng_title)

        eng_grid = QGridLayout()
        eng_grid.setSpacing(6)
        for b_idx, (b_label, b_slot) in enumerate((
            ("İzleri & Yörüngeyi Göster", self.show_traces_and_trajectories),
            ("Korkuluk & HITL Kayıtları", self.show_guardrails_and_hitl),
            ("Canlı Harness + Yörünge Testi", self.run_live_harness_probe),
            ("A2A Agent Card & Araç Şeması", self.show_a2a_and_tools),
            ("PoC Durumu & Öğrenme Kararı", self.show_poc_lab_overview),
            ("Örnek A/B PoC Deneyi Çalıştır", self.run_sample_ab_poc),
            ("Otonom Mühendis v1.8 Durumu", self.show_autonomous_engineer_v18),
            ("Canlı SCADA NAMUR NE43 Testi", self.run_live_scada_telemetry),
            ("CycloneDX SBOM & CRA Denetimi", self.run_sbom_cra_check),
            ("PID Dijital İkiz & RUL Testi", self.run_digital_twin_check),
            ("FinOps Yerel/Bulut ROI Hesabı", self.run_finops_roi_check),
        )):
            btn = QPushButton(b_label)
            btn.setStyleSheet("min-width: 0px; padding: 5px 8px;")
            btn.clicked.connect(b_slot)
            eng_grid.addWidget(btn, b_idx // 2, b_idx % 2)
        eng_lay.addLayout(eng_grid)

        self.hitl_list = QListWidget()
        self.hitl_list.setMaximumHeight(86)
        self.hitl_list.currentRowChanged.connect(self._on_hitl_selected)
        eng_lay.addWidget(self.hitl_list)

        hitl_btns = QHBoxLayout()
        self.hitl_approve_btn = QPushButton("HITL Onayla & Harness Sürdür")
        self.hitl_approve_btn.setObjectName("primary")
        self.hitl_approve_btn.setStyleSheet("min-width: 0px; padding: 5px 8px;")
        self.hitl_approve_btn.setEnabled(False)
        self.hitl_approve_btn.clicked.connect(self.approve_selected_hitl)
        self.hitl_reject_btn = QPushButton("HITL Reddet")
        self.hitl_reject_btn.setStyleSheet("min-width: 0px; padding: 5px 8px;")
        self.hitl_reject_btn.setEnabled(False)
        self.hitl_reject_btn.clicked.connect(self.reject_selected_hitl)
        hitl_btns.addWidget(self.hitl_approve_btn)
        hitl_btns.addWidget(self.hitl_reject_btn)
        hitl_btns.addStretch(1)
        eng_lay.addLayout(hitl_btns)

        self.harness_box = QPlainTextEdit()
        self.harness_box.setReadOnly(True)
        self.harness_box.setMinimumHeight(130)
        self.harness_box.setPlaceholderText(
            "Agent Tracing, Trajectory Evaluation, Runtime Guardrails, HITL ve A2A çıktıları burada görünür…"
        )
        eng_lay.addWidget(self.harness_box)
        root.addWidget(eng_card)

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
            try:
                harness = self.ctx.api.action("agent_harness", "status", {})
                hitl = self.ctx.api.action("agent_harness", "list_hitl_checkpoints", {"status": "pending", "limit": 20})
            except Exception:  # noqa: BLE001
                harness = {}
                hitl = {"checkpoints": []}
            return {
                "core": core,
                "triggers": triggers,
                "schedules": schedules,
                "events": events,
                "notif": notif,
                "alerts": alerts,
                "vec": vec,
                "harness": harness,
                "hitl": hitl,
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

            pillars = (data.get("harness") or {}).get("pillars") or {}
            tr_info = pillars.get("agent_tracing") or {}
            te_info = pillars.get("trajectory_evaluation") or {}
            gr_info = pillars.get("runtime_guardrails") or {}
            hi_info = pillars.get("human_in_the_loop") or {}
            a2a_info = pillars.get("a2a_protocol") or {}
            self.kpi_tracing.setText(
                f"{tr_info.get('traces', 0)} iz ({tr_info.get('spans', 0)} span) · Yörünge ort: {te_info.get('avg_score', 0.0)}"
            )
            self.kpi_guardrails.setText(
                f"{gr_info.get('blocked_events', 0)} engel · {hi_info.get('pending_checkpoints', 0)} HITL · {a2a_info.get('tasks', 0)} A2A"
            )

            self._hitl_pending = (data.get("hitl") or {}).get("checkpoints", [])
            self.hitl_list.clear()
            for cp in self._hitl_pending:
                self.hitl_list.addItem(
                    QListWidgetItem(
                        f"[HITL] {cp.get('plugin_id')}.{cp.get('action')} ({cp.get('checkpoint_id')}) — {cp.get('reason', '')[:70]}"
                    )
                )
            self.hitl_approve_btn.setEnabled(False)
            self.hitl_reject_btn.setEnabled(False)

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

    def _on_hitl_selected(self, row: int) -> None:
        valid = 0 <= row < len(self._hitl_pending)
        self.hitl_approve_btn.setEnabled(valid)
        self.hitl_reject_btn.setEnabled(valid)
        if valid:
            self.harness_box.setPlainText(json.dumps(self._hitl_pending[row], ensure_ascii=False, indent=2))

    def approve_selected_hitl(self) -> None:
        row = self.hitl_list.currentRow()
        if not (0 <= row < len(self._hitl_pending)):
            return
        cp = self._hitl_pending[row]
        ans = QMessageBox.question(
            self,
            "HITL İnsan Onayı",
            f"{cp.get('plugin_id')}.{cp.get('action')} ({cp.get('checkpoint_id')}) kararını onaylayıp "
            "duraklatılmış Agent Harness akışını sürdürmek istiyor musunuz?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def work() -> dict[str, Any]:
            resolved = self.ctx.api.action(
                "agent_harness",
                "resolve_hitl_checkpoint",
                {"approved": True, "checkpoint_id": cp["checkpoint_id"], "decision": "approve"},
            )
            resumed = None
            if resolved.get("harness_run_id"):
                resumed = self.ctx.api.action(
                    "agent_harness", "resume_harness", {"harness_run_id": resolved["harness_run_id"]}
                )
            return {"resolved": resolved, "resumed_harness": resumed}

        run_background(
            work,
            lambda out: (
                self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
                self.refresh(),
            ),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def reject_selected_hitl(self) -> None:
        row = self.hitl_list.currentRow()
        if not (0 <= row < len(self._hitl_pending)):
            return
        cp = self._hitl_pending[row]

        def work() -> dict[str, Any]:
            resolved = self.ctx.api.action(
                "agent_harness",
                "resolve_hitl_checkpoint",
                {"approved": True, "checkpoint_id": cp["checkpoint_id"], "decision": "reject"},
            )
            resumed = None
            if resolved.get("harness_run_id"):
                resumed = self.ctx.api.action(
                    "agent_harness", "resume_harness", {"harness_run_id": resolved["harness_run_id"]}
                )
            return {"resolved": resolved, "resumed_harness": resumed}

        run_background(
            work,
            lambda out: (
                self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
                self.refresh(),
            ),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def show_traces_and_trajectories(self) -> None:
        def work() -> dict[str, Any]:
            traces = self.ctx.api.action("agent_harness", "list_traces", {"limit": 10})
            evals = self.ctx.api.action("agent_harness", "list_trajectory_evaluations", {"limit": 10})
            return {"recent_traces": traces.get("traces", []), "trajectory_evaluations": evals.get("evaluations", [])}

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def show_guardrails_and_hitl(self) -> None:
        def work() -> dict[str, Any]:
            guards = self.ctx.api.action("agent_harness", "list_guardrail_events", {"limit": 15})
            hitl = self.ctx.api.action("agent_harness", "list_hitl_checkpoints", {"limit": 15})
            return {"guardrail_events": guards.get("events", []), "hitl_checkpoints": hitl.get("checkpoints", [])}

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_live_harness_probe(self) -> None:
        def work() -> dict[str, Any]:
            return self.ctx.api.action(
                "agent_harness",
                "orchestrate",
                {
                    "pattern": "supervisor_critic",
                    "goal": "Sistem hazırlığını, politika matrisini ve vektör hafızayı denetle",
                    "tasks": [
                        {"plugin_id": "agentic_core", "action": "status", "payload": {}},
                        {"plugin_id": "memory", "action": "vector_status", "payload": {}},
                    ],
                },
            )

        run_background(
            work,
            lambda out: (
                self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
                self.refresh(),
            ),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def show_a2a_and_tools(self) -> None:
        def work() -> dict[str, Any]:
            card = self.ctx.api.action("agent_harness", "agent_card", {})
            schemas = self.ctx.api.action("agent_harness", "export_tool_schemas", {"format": "openai"})
            peers = self.ctx.api.action("agent_harness", "list_a2a_peers", {})
            return {
                "a2a_agent_card": card,
                "registered_a2a_peers": peers.get("peers", []),
                "exported_openai_tool_count": schemas.get("tool_count", 0),
                "sample_tools": (schemas.get("tools") or [])[:5],
            }

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def show_poc_lab_overview(self) -> None:
        def work() -> dict[str, Any]:
            st = self.ctx.api.action("poc_lab", "status", {})
            pocs = self.ctx.api.action("poc_lab", "list_pocs", {"limit": 10})
            anti = self.ctx.api.action("poc_lab", "list_anti_patterns", {"limit": 10})
            return {
                "poc_lab_status": st,
                "recent_pocs": pocs.get("pocs", []),
                "known_anti_patterns": anti.get("anti_patterns", []),
            }

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_sample_ab_poc(self) -> None:
        def work() -> dict[str, Any]:
            ab = self.ctx.api.action(
                "poc_lab",
                "compare_approaches",
                {
                    "approved": True,
                    "domain": "pricing_math",
                    "title": "Decimal vs Float Kâr Marjı Hesabı",
                    "hypothesis": "Decimal tabanlı hesaplama yuvarlama sapmasını sıfırlar ve hızlı çalışır",
                    "test_code": "assert compute_net('29.90', '19.95') == '9.95'",
                    "candidates": [
                        {
                            "label": "decimal_exact",
                            "implementation_code": (
                                "from decimal import Decimal\n"
                                "def compute_net(sale: str, cost: str) -> str:\n"
                                "    return str((Decimal(sale) - Decimal(cost)).quantize(Decimal('0.01')))\n"
                            ),
                        },
                        {
                            "label": "naive_float_str",
                            "implementation_code": (
                                "def compute_net(sale: str, cost: str) -> str:\n"
                                "    return f'{float(sale) - float(cost):.2f}'\n"
                            ),
                        },
                    ],
                },
            )
            next_decision = self.ctx.api.action(
                "poc_lab",
                "decide_poc_strategy",
                {
                    "domain": "pricing_math",
                    "task": "Decimal tabanlı kâr marjı yuvarlama sapmasını sıfırla",
                },
            )
            return {"ab_poc_result": ab, "next_task_learning_decision": next_decision}

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def show_autonomous_engineer_v18(self) -> None:
        run_background(
            lambda: {
                "autonomous_engineer": self.ctx.api.action("deeppanda_native_brain", "engineer_status", {}),
                "onboarding": self.ctx.api.action("updater", "onboarding_status", {}),
            },
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_live_scada_telemetry(self) -> None:
        run_background(
            lambda: self.ctx.api.action(
                "scada_studio",
                "simulate_live_telemetry",
                {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station", "ticks": 18, "fault_mode": "normal_pid"},
            ),
            lambda out: self.harness_box.setPlainText(
                json.dumps({k: v for k, v in out.items() if k != "svg_chart"}, ensure_ascii=False, indent=2)
            ),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_sbom_cra_check(self) -> None:
        run_background(
            lambda: {
                "cra_kvkk": self.ctx.api.action("sbom_compliance", "cra_kvkk_assessment", {}),
                "sbom_status": self.ctx.api.action("sbom_compliance", "status", {}),
            },
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_digital_twin_check(self) -> None:
        def work() -> dict[str, Any]:
            pid = self.ctx.api.action("digital_twin_sim", "tune_pid_controller", {"preset": "thermal_furnace"})
            if isinstance(pid.get("step_response"), dict):
                pid["step_response"] = {k: v for k, v in pid["step_response"].items() if k != "svg_chart"}
            rul = self.ctx.api.action("digital_twin_sim", "estimate_rul", {"failure_threshold": 20})
            return {"pid_tuning": pid, "remaining_useful_life": rul}

        run_background(
            work,
            lambda out: self.harness_box.setPlainText(json.dumps(out, ensure_ascii=False, indent=2)),
            lambda err: self.status.set(error_text(err), "error"),
        )

    def run_finops_roi_check(self) -> None:
        run_background(
            lambda: self.ctx.api.action(
                "finops_observatory",
                "estimate_roi_and_energy",
                {"reference_cloud_model": "claude_sonnet_4_6", "monthly_requests": 15000},
            ),
            lambda out: self.harness_box.setPlainText(
                json.dumps({k: v for k, v in out.items() if k != "svg_chart"}, ensure_ascii=False, indent=2)
            ),
            lambda err: self.status.set(error_text(err), "error"),
        )
