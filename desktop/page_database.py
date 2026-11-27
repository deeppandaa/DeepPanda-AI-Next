from __future__ import annotations

import json
from typing import Any

import httpx
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop.context import AppContext, confirm, error_text
from desktop.tasks import run_background
from desktop.widgets import StatusLabel, mono_font


class DatabasePage(QWidget):
    """Read-only SQL browser for the SQLite databases in the API's /data volume, plus the sqlite-web manager."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.manager_url = ctx.settings.db_manager_url
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        title = QLabel("Yerel SQLite Gezgini")
        title.setObjectName("formTitle")
        layout.addWidget(title)
        bar_frame = QFrame()
        bar_frame.setObjectName("toolbarCard")
        bar_outer = QVBoxLayout(bar_frame)
        bar_outer.setContentsMargins(10, 8, 10, 8)
        bar_outer.setSpacing(6)
        db_row = QHBoxLayout()
        db_row.setSpacing(8)
        db_row.addWidget(QLabel("Veritabanı"))
        self.db_box = QComboBox()
        self.db_box.setMinimumWidth(180)
        self.db_box.currentIndexChanged.connect(lambda _index: self.load_tables())
        db_row.addWidget(self.db_box, 1)
        refresh_btn = QPushButton("Yenile")
        refresh_btn.setObjectName("primary")
        refresh_btn.clicked.connect(self.refresh)
        db_row.addWidget(refresh_btn)
        bar_outer.addLayout(db_row)

        bar = QGridLayout()
        bar.setHorizontalSpacing(6)
        bar.setVerticalSpacing(6)
        for idx, (text, slot) in enumerate((
            ("Bütünlük kontrolü", self.check),
            ("WAL Sağlamlaştır", self.harden_all),
            ("Tekil Yedek", self.backup),
            ("Tam Yedek (SHA-256)", self.backup_all),
            ("sqlite-web aç", self.open_manager),
        )):
            button = QPushButton(text)
            button.clicked.connect(slot)
            bar.addWidget(button, idx // 3, idx % 3)
        bar_outer.addLayout(bar)
        layout.addWidget(bar_frame)

        self.tables = QTreeWidget()
        self.tables.setHeaderLabels(["Tablo / sütun", "Tür / satır"])
        self.tables.itemDoubleClicked.connect(self._table_clicked)

        editor_panel = QWidget()
        editor_layout = QVBoxLayout(editor_panel)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        self.sql = QPlainTextEdit()
        self.sql.setFont(mono_font())
        self.sql.setPlaceholderText("SELECT * FROM memories LIMIT 50   (salt okunur; Ctrl+Enter çalıştırır)")
        self.sql.setFixedHeight(120)
        editor_layout.addWidget(self.sql)
        run_row = QHBoxLayout()
        run = QPushButton("Sorguyu çalıştır")
        run.setObjectName("primary")
        run.clicked.connect(self.run_query)
        run_row.addWidget(run)
        run_row.addWidget(QLabel("Satır sınırı"))
        self.limit = QSpinBox()
        self.limit.setRange(1, 500)
        self.limit.setValue(200)
        run_row.addWidget(self.limit)
        run_row.addStretch(1)
        editor_layout.addLayout(run_row)
        self.grid = QTableWidget(0, 0)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setAlternatingRowColors(True)
        editor_layout.addWidget(self.grid, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.tables)
        splitter.addWidget(editor_panel)
        splitter.setSizes([300, 900])
        layout.addWidget(splitter, 1)
        self.status = StatusLabel("Tabloya çift tıklayınca örnek sorgu hazırlanır.")
        layout.addWidget(self.status)
        QShortcut(QKeySequence("Ctrl+Return"), self.sql, activated=self.run_query)

    def activate(self) -> None:
        if self.db_box.count() == 0:
            self.refresh()

    def refresh(self) -> None:
        def done(result: dict[str, Any]) -> None:
            self.manager_url = self.ctx.settings.db_manager_url or result.get("manager_url") or self.manager_url
            current = self.db_box.currentData()
            self.db_box.blockSignals(True)
            self.db_box.clear()
            for database in result.get("databases", []):
                size_kb = int(database.get("size_bytes", 0)) // 1024
                jmode = str(database.get("journal_mode") or "?").upper()
                self.db_box.addItem(
                    f"{database['name']}  ({database.get('tables', '?')} tablo, {size_kb} KB, {jmode})",
                    database["name"],
                )
            index = self.db_box.findData(current)
            self.db_box.setCurrentIndex(max(index, 0))
            self.db_box.blockSignals(False)
            self.status.set(f"{self.db_box.count()} veritabanı · klasör: {result.get('data_dir')}", "ok")
            self.load_tables()

        self.ctx.call_action(self, "database", "overview", {}, on_done=done)

    def load_tables(self) -> None:
        database = self.db_box.currentData()
        if not database:
            return

        def done(result: dict[str, Any]) -> None:
            self.tables.clear()
            for table in result.get("tables", []):
                parent = QTreeWidgetItem([table["name"], f"{table.get('rows', 0)} satır"])
                parent.setData(0, Qt.ItemDataRole.UserRole, table["name"])
                for column in table.get("columns", []):
                    flags = " · PK" if column.get("primary_key") else ""
                    parent.addChild(QTreeWidgetItem([column["name"], f"{column.get('type', '')}{flags}"]))
                self.tables.addTopLevelItem(parent)
            self.tables.resizeColumnToContents(0)

        self.ctx.call_action(self, "database", "tables", {"database": database}, on_done=done)

    def _table_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        table = item.data(0, Qt.ItemDataRole.UserRole)
        if table:
            quoted = '"' + str(table).replace('"', '""') + '"'
            self.sql.setPlainText(f"SELECT * FROM {quoted} LIMIT 100")
            self.run_query()

    def run_query(self) -> None:
        database, sql = self.db_box.currentData(), self.sql.toPlainText().strip()
        if not database or not sql:
            self.status.set("Veritabanı seç ve bir SELECT sorgusu yaz.", "warn")
            return
        self.status.set("Sorgu çalışıyor…", "busy")

        def done(result: dict[str, Any]) -> None:
            columns, rows = result.get("columns", []), result.get("rows", [])
            self.grid.clear()
            self.grid.setColumnCount(len(columns))
            self.grid.setRowCount(len(rows))
            self.grid.setHorizontalHeaderLabels(columns)
            for row_index, row in enumerate(rows):
                for column_index, value in enumerate(row):
                    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    item = QTableWidgetItem(text[:2000])
                    item.setToolTip(text[:4000])
                    self.grid.setItem(row_index, column_index, item)
            self.grid.resizeColumnsToContents()
            more = " (daha fazla satır var)" if result.get("truncated") else ""
            self.status.set(f"{len(rows)} satır · {result.get('elapsed_ms')} ms{more}", "ok")

        self.ctx.call_action(self, "database", "query", {"database": database, "sql": sql, "limit": self.limit.value()},
                             on_done=done, on_error=lambda error: self.status.set(error_text(error), "error"))

    def check(self) -> None:
        database = self.db_box.currentData()
        if database:
            self.ctx.call_action(self, "database", "check", {"database": database}, on_done=lambda result: self.status.set(
                "Bütünlük: sorun yok." if result.get("ok") else "Bütünlük sorunları: " + "; ".join(result.get("messages", [])),
                "ok" if result.get("ok") else "error"))

    def backup(self) -> None:
        database = self.db_box.currentData()
        if database:
            self.ctx.call_action(
                self, "database", "backup", {"database": database},
                approval=f"{database} için /data/db-backups altına yedek alınsın mı?",
                on_done=lambda result: self.status.set(f"Yedek alındı: {result.get('backup')}", "ok"),
            )

    def harden_all(self) -> None:
        def done(result: dict[str, Any]) -> None:
            healthy = result.get("healthy", 0)
            total = result.get("total", 0)
            self.status.set(f"WAL sağlamlaştırma tamamlandı: {healthy}/{total} veritabanı sağlıklı (WAL + Optimize).", "ok")
            self.refresh()

        self.ctx.call_action(
            self,
            "database",
            "harden_all",
            {},
            approval="Tüm SQLite veritabanları WAL kipine geçirilip bütünlük ve indeks optimizasyonu çalıştırılsın mı?",
            on_done=done,
        )

    def backup_all(self) -> None:
        def done(result: dict[str, Any]) -> None:
            kb = int(result.get("total_bytes", 0)) // 1024
            self.status.set(
                f"Tam yedek alındı: {result.get('snapshot_id')} ({result.get('database_count', 0)} DB · {kb} KB · SHA-256 doğrulandı)",
                "ok",
            )

        self.ctx.call_action(
            self,
            "database",
            "backup_all",
            {"label": "qt-studio", "keep_snapshots": 10},
            approval="Tüm SQLite veritabanlarının SHA-256 manifestli tam çevrimiçi yedeği alınsın mı?",
            on_done=done,
        )

    def open_manager(self) -> None:
        url = self.ctx.settings.db_manager_url or self.manager_url

        def reachable() -> bool:
            try:
                return httpx.get(url, timeout=3).status_code < 500
            except httpx.HTTPError:
                return False

        def after_probe(ok: bool) -> None:
            if ok:
                self.ctx.open_url(url)
                return
            if not confirm(self, "Veritabanı yöneticisi (sqlite-web) çalışmıyor. Docker'da başlatılsın mı?\n"
                                 "(docker compose --profile manager up -d db-manager — varsayılan salt okunur)"):
                return
            self.status.set("db-manager başlatılıyor…", "busy")

            def started(result: dict[str, Any]) -> None:
                if result["ok"]:
                    self.status.set("db-manager başlatıldı.", "ok")
                    self.ctx.open_url(url)
                else:
                    self.status.set(result["output"][-600:], "error")

            self.ctx.run_command(["docker", "compose", "--profile", "manager", "up", "-d", "db-manager"], started)

        run_background(reachable, after_probe, lambda _error: after_probe(False))
