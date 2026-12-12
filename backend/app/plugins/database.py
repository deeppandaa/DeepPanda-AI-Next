from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.integration_errors import IntegrationNotFoundError, require_approval
from app.plugins.worker_lifecycle import run_thread
from app.sql_ast_analytics import (
    ast_rewrite_and_transpile_sql,
    duckdb_cross_db_query,
    list_parquet_exports,
)
from app.sql_join_guard import (
    SqlJoinListError,
    analyze_sql_query_safety,
    audit_all_joins_and_lists,
    build_safe_numeric_in_clause,
    get_join_guard_telemetry,
    inspect_list_for_non_numeric,
    list_sql_repair_journals,
    repair_sql_anomalies,
    rollback_sql_repair,
)
from app.sqlite_hardening import (
    atomic_backup_all,
    harden_all_databases,
    list_backup_snapshots,
    restore_backup_snapshot,
    run_database_maintenance,
    verify_backup_snapshot,
)

logger = logging.getLogger(__name__)

_DB_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.(?:db|sqlite3?)")
_READ_PREFIX = re.compile(r"^\s*(?:--[^\n]*\n\s*)*(select|with|explain|values)\b", re.IGNORECASE)
_DENIED_ACTIONS = frozenset({
    sqlite3.SQLITE_ATTACH,
    sqlite3.SQLITE_DETACH,
    sqlite3.SQLITE_PRAGMA,
    sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE,
    sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_DROP_TABLE,
    sqlite3.SQLITE_ALTER_TABLE,
    sqlite3.SQLITE_TRANSACTION,
})


class DatabasePlugin:
    """Read-only inspector for the SQLite databases every plugin keeps under AI_DATA_DIR."""

    manifest = PluginManifest(
        plugin_id="database",
        display_name="Veritabanı (SQL)",
        description=(
            "AI_DATA_DIR altındaki SQLite veritabanlarını WAL kipinde sağlamlaştırır, tabloları ve bütünlüğü denetler, "
            "salt-okunur SQL çalıştırır ve SHA-256 doğrulamalı atomik tam yedek/geri yükleme yapar."
        ),
        actions=(
            "overview",
            "tables",
            "query",
            "check",
            "backup",
            "harden_all",
            "maintenance",
            "backup_all",
            "list_backups",
            "verify_backup",
            "restore_backup",
            "validate_list",
            "audit_joins",
            "repair_joins",
            "rollback_join_repair",
            "list_join_repairs",
            "rewrite_sql",
            "analytics_query",
            "list_parquet_exports",
            "audit_postgres_ddl_and_queries",
        ),
    )

    max_rows = 500

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = resolve_ai_data_dir(data_dir)
        self.manager_url = os.getenv("DB_MANAGER_URL", "http://127.0.0.1:8789")

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "overview": self.overview,
            "tables": self.tables,
            "query": self.query,
            "check": self.check,
            "backup": self.backup,
            "harden_all": self.harden_all,
            "maintenance": self.maintenance,
            "backup_all": self.backup_all,
            "list_backups": self.list_backups,
            "verify_backup": self.verify_backup,
            "restore_backup": self.restore_backup,
            "validate_list": self.validate_list,
            "audit_joins": self.audit_joins,
            "repair_joins": self.repair_joins,
            "rollback_join_repair": self.rollback_join_repair,
            "list_join_repairs": self.list_join_repairs,
            "rewrite_sql": self.rewrite_sql,
            "analytics_query": self.analytics_query,
            "list_parquet_exports": self.list_parquet_exports_action,
            "audit_postgres_ddl_and_queries": self.audit_postgres_ddl_and_queries,
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported database action: {action}")
        return await run_thread(partial(handler, payload), logger)

    def overview(self, _payload: dict[str, Any] | None = None) -> dict[str, Any]:
        databases = []
        if self.data_dir.is_dir():
            for path in sorted(self.data_dir.iterdir()):
                if not path.is_file() or path.is_symlink() or not _DB_NAME.fullmatch(path.name):
                    continue
                entry: dict[str, Any] = {
                    "name": path.name,
                    "size_bytes": path.stat().st_size,
                    "modified": int(path.stat().st_mtime),
                }
                try:
                    with self._connect(path) as connection:
                        entry["tables"] = len(self._table_names(connection))
                        entry["journal_mode"] = connection.execute("PRAGMA journal_mode").fetchone()[0]
                except sqlite3.Error as exc:
                    entry["error"] = str(exc)
                databases.append(entry)
        return {
            "data_dir": str(self.data_dir),
            "databases": databases,
            "manager_url": self.manager_url,
            "manager_hint": "docker compose --profile manager up -d db-manager",
        }

    def tables(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._database_path(payload.get("database"))
        with self._connect(path) as connection:
            tables = []
            for name in self._table_names(connection):
                quoted = _quote_identifier(name)
                columns = [
                    {"name": row[1], "type": row[2], "not_null": bool(row[3]), "primary_key": bool(row[5])}
                    for row in connection.execute(f"PRAGMA table_info({quoted})")
                ]
                rows = connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
                tables.append({"name": name, "rows": rows, "columns": columns})
        return {"database": path.name, "tables": tables}

    def query(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._database_path(payload.get("database"))
        sql = payload.get("sql")
        if not isinstance(sql, str) or not sql.strip() or len(sql) > 20_000:
            raise ValueError("sql must be non-empty text up to 20000 characters.")
        if not _READ_PREFIX.match(sql):
            raise ValueError("Yalnızca SELECT, WITH, EXPLAIN veya VALUES sorguları çalıştırılabilir.")
        limit = payload.get("limit", 200)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= self.max_rows:
            raise ValueError(f"limit must be an integer between 1 and {self.max_rows}.")
        started = time.monotonic()
        strict_guard = payload.get("strict_join_guard") is True
        with self._connect(path) as connection:
            diagnostics = analyze_sql_query_safety(
                connection,
                sql,
                run_live_join_probe=True,
                context_label=f"database.query:{path.name}",
            )
            if strict_guard and not diagnostics["safe"]:
                raise ValueError(diagnostics["warnings"][0]["message"])
            connection.set_authorizer(_read_only_authorizer)
            try:
                cursor = connection.execute(sql)
            except sqlite3.Warning as exc:
                raise ValueError("Tek seferde yalnızca bir SQL ifadesi çalıştırılabilir.") from exc
            except sqlite3.DatabaseError as exc:
                raise ValueError(f"SQL hatası: {exc}") from exc
            columns = [item[0] for item in cursor.description or []]
            rows = [[_json_value(value) for value in row] for row in cursor.fetchmany(limit + 1)]
        truncated = len(rows) > limit
        return {
            "database": path.name,
            "columns": columns,
            "rows": rows[:limit],
            "truncated": truncated,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "warnings": [w["message"] for w in diagnostics["warnings"]],
            "join_and_list_diagnostics": diagnostics,
        }

    def check(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._database_path(payload.get("database"))
        with self._connect(path) as connection:
            result = [row[0] for row in connection.execute("PRAGMA quick_check(20)")]
        return {"database": path.name, "ok": result == ["ok"], "messages": result}

    def backup(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._database_path(payload.get("database"))
        require_approval(payload, "Veritabanı yedeği almak için açık onay gerekir.")
        backup_dir = self.data_dir / "db-backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}"
        destination = sqlite3.connect(target)
        try:
            with self._connect(path) as source:
                source.backup(destination)
        finally:
            destination.close()
        return {"database": path.name, "backup": str(target), "size_bytes": target.stat().st_size}

    def harden_all(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        require_approval(data, "Tüm veritabanlarını WAL kipine alıp optimize etmek için açık onay gerekir.")
        return harden_all_databases(self.data_dir, run_quick_check=True, run_optimize=True)

    def maintenance(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._database_path(payload.get("database"))
        require_approval(payload, "Veritabanı WAL checkpoint / bakım işlemi için açık onay gerekir.")
        vacuum = payload.get("vacuum") is True
        return run_database_maintenance(path, vacuum=vacuum)

    def backup_all(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        require_approval(data, "Tüm veritabanlarının tam yedeğini almak için açık onay gerekir.")
        keep = data.get("keep_snapshots", 10)
        if isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= 100:
            raise ValueError("keep_snapshots must be an integer between 1 and 100.")
        label = str(data.get("label") or "manual")[:80]
        return atomic_backup_all(self.data_dir, keep_snapshots=keep, label=label)

    def list_backups(self, _payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return list_backup_snapshots(self.data_dir)

    def verify_backup(self, payload: dict[str, Any]) -> dict[str, Any]:
        snapshot_id = payload.get("snapshot_id")
        if not isinstance(snapshot_id, str) or not snapshot_id.strip():
            raise ValueError("snapshot_id zorunludur.")
        return verify_backup_snapshot(self.data_dir, snapshot_id.strip())

    def restore_backup(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_approval(payload, "Veritabanı yedeğini geri yüklemek için açık onay gerekir.")
        snapshot_id = payload.get("snapshot_id")
        if not isinstance(snapshot_id, str) or not snapshot_id.strip():
            raise ValueError("snapshot_id zorunludur.")
        databases = payload.get("databases")
        if databases is not None and (
            not isinstance(databases, list) or any(not isinstance(item, str) for item in databases)
        ):
            raise ValueError("databases isteğe bağlı metin listesi olmalıdır.")
        return restore_backup_snapshot(self.data_dir, snapshot_id.strip(), databases=databases)

    def validate_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        values = payload.get("values")
        if values is None:
            raise ValueError("values (liste veya virgüllü/JSON metin) zorunludur.")
        col_name = str(payload.get("column") or "id")[:120]
        mode = str(payload.get("mode") or "strict")
        if mode not in {"strict", "auto"}:
            raise ValueError("mode 'strict' veya 'auto' olmalıdır.")
        strict_int = payload.get("strict_integer", True) is True
        allow_str = payload.get("allow_numeric_strings", False) is True
        report = inspect_list_for_non_numeric(
            values,
            column_name=col_name,
            mode=mode,
            strict_integer=strict_int,
            allow_numeric_strings=allow_str,
            parse_csv_or_json=isinstance(values, str),
        )
        if payload.get("build_in_clause") is True:
            try:
                clause, bound, _ = build_safe_numeric_in_clause(
                    col_name,
                    values,
                    strict_integer=strict_int,
                    coerce_numeric_strings=allow_str,
                )
                report["sql_in_clause"] = clause
                report["bound_params"] = list(bound)
            except SqlJoinListError as exc:
                report["sql_in_error"] = str(exc)
        return report

    def audit_joins(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        db_name = data.get("database")
        if db_name is not None:
            self._database_path(db_name)
        include_cross = data.get("include_cross_db", True) is not False
        result = audit_all_joins_and_lists(self.data_dir, database=db_name, include_cross_db=include_cross)
        result["guard_telemetry"] = get_join_guard_telemetry()
        return result

    def repair_joins(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        dry_run = data.get("dry_run", True) is not False
        if not dry_run:
            require_approval(data, "SQL JOIN ve sayısal sütun onarımını uygulamak için açık onay (approved=true) gerekir.")
        db_name = data.get("database")
        if db_name is not None:
            self._database_path(db_name)
        return repair_sql_anomalies(
            self.data_dir,
            database=db_name,
            dry_run=dry_run,
            create_snapshot=data.get("create_snapshot", True) is not False,
            quarantine_corrupt=data.get("quarantine_corrupt", True) is not False,
            quarantine_orphans=data.get("quarantine_orphans", True) is not False,
        )

    def rollback_join_repair(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_approval(payload, "SQL onarımını geri almak (rollback) için açık onay (approved=true) gerekir.")
        repair_id = payload.get("repair_id")
        if not isinstance(repair_id, str) or not repair_id.strip():
            raise ValueError("repair_id zorunludur.")
        return rollback_sql_repair(self.data_dir, repair_id.strip())

    def list_join_repairs(self, _payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return list_sql_repair_journals(self.data_dir)

    def rewrite_sql(self, payload: dict[str, Any]) -> dict[str, Any]:
        sql = payload.get("sql")
        if not isinstance(sql, str) or not sql.strip() or len(sql) > 20_000:
            raise ValueError("sql zorunludur (en fazla 20000 karakter).")
        read_d = str(payload.get("read_dialect") or "sqlite")
        write_d = str(payload.get("write_dialect") or "sqlite")
        norm_casts = payload.get("normalize_join_casts") is True
        db_name = payload.get("database")
        if db_name:
            path = self._database_path(db_name)
            with self._connect(path) as conn:
                return ast_rewrite_and_transpile_sql(
                    sql,
                    read_dialect=read_d,
                    write_dialect=write_d,
                    connection=conn,
                    normalize_join_casts=norm_casts,
                )
        return ast_rewrite_and_transpile_sql(
            sql,
            read_dialect=read_d,
            write_dialect=write_d,
            normalize_join_casts=norm_casts,
        )

    def analytics_query(self, payload: dict[str, Any]) -> dict[str, Any]:
        sql = payload.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("Analitik DuckDB sorgusu ('sql') zorunludur.")
        limit = payload.get("limit", 200)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= self.max_rows:
            raise ValueError(f"limit 1..{self.max_rows} aralığında olmalıdır.")
        pq_name = payload.get("export_parquet_name")
        if pq_name is not None:
            require_approval(payload, "Analitik sorgu sonucunu Parquet dosyasına dışa aktarmak için approved=true gerekir.")
        return duckdb_cross_db_query(
            self.data_dir,
            sql,
            limit=limit,
            export_parquet_name=str(pq_name).strip() if pq_name else None,
        )

    def list_parquet_exports_action(self, _payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return list_parquet_exports(self.data_dir)

    def audit_postgres_ddl_and_queries(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Audit PostgreSQL/SQL DDL & queries for missing FK indexes, locks, float money, and scan hazards."""
        sql_text = str(payload.get("sql") or payload.get("ddl") or "").strip()
        if not sql_text or len(sql_text) > 80_000:
            raise ValueError("sql veya ddl alanı 1 ile 80000 karakter arasında olmalıdır.")

        findings: list[dict[str, str]] = []
        recommended_ddl: list[str] = []
        lower = sql_text.lower()

        if re.search(r"\bselect\s+\*\s+from\b", lower):
            findings.append({
                "rule": "PG-QUERY-01-SELECT-STAR",
                "severity": "medium",
                "detail": "SELECT * tüm sütunları çekerek I/O ve covering-index avantajını bozar; açık sütun listesi kullanın.",
            })
        if re.search(r"\bcreate\s+(?:unique\s+)?index\s+(?!concurrently\b)", lower):
            findings.append({
                "rule": "PG-LOCK-02-INDEX-CONCURRENTLY",
                "severity": "high",
                "detail": "Üretim PostgreSQL tablolarında yazma kilidini önlemek için CREATE INDEX CONCURRENTLY kullanın.",
            })
        if re.search(
            r"\b(?:amount|price|balance|total|salary|fee|cost|tax|currency)[a-z0-9_]*\s+(?:float|double\s+precision|real)\b",
            lower,
        ):
            findings.append({
                "rule": "PG-PRECISION-03-FLOAT-MONEY",
                "severity": "critical",
                "detail": "Parasal sütunlarda FLOAT/DOUBLE/REAL yerine NUMERIC(18,4) veya BIGINT (kuruş) kullanın.",
            })
        if re.search(r"\boffset\s+(?:[1-9]\d{2,})\b", lower):
            findings.append({
                "rule": "PG-PAGINATION-04-DEEP-OFFSET",
                "severity": "medium",
                "detail": "Büyük OFFSET taraması yavaşlar; WHERE (created_at, id) < ($1, $2) ile keyset sayfalama uygulayın.",
            })
        if re.search(r"\b(?:like|ilike)\s+['\"]%", lower):
            findings.append({
                "rule": "PG-SCAN-05-LEADING-WILDCARD",
                "severity": "medium",
                "detail": "Baştan jokerli LIKE '%...' B-Tree indeksini kullanamaz; pg_trgm GIN indeksi veya FTS gerekir.",
            })

        # Detect foreign keys without matching CREATE INDEX on that column
        for match in re.finditer(
            r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-z0-9_.\"']+).*?\((.*?)\);",
            sql_text,
            flags=re.IGNORECASE | re.DOTALL,
        ):
            tbl = match.group(1).strip('"`\'').split(".")[-1].lower()
            body = match.group(2)
            for fk_m in re.finditer(
                r"\b([a-z0-9_]+)\s+[a-z0-9_() ,]+?\breferences\b|\bforeign\s+key\s*\(\s*([a-z0-9_]+)\s*\)",
                body,
                flags=re.IGNORECASE,
            ):
                col = (fk_m.group(1) or fk_m.group(2) or "").lower()
                if col and not re.search(
                    rf"\bcreate\s+(?:unique\s+)?index\b[^;]*\bon\s+(?:[a-z0-9_]+\.)?{re.escape(tbl)}\s*\([^)]*\b{re.escape(col)}\b",
                    lower,
                ):
                    findings.append({
                        "rule": "PG-FK-06-MISSING-INDEX",
                        "severity": "high",
                        "detail": f"'{tbl}.{col}' yabancı anahtarında indeks yok; JOIN ve ON DELETE CASCADE kilitleme riski taşır.",
                    })
                    recommended_ddl.append(
                        f"CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_{tbl}_{col} ON {tbl} ({col});"
                    )

        weights = {"critical": 25, "high": 15, "medium": 8, "low": 3}
        penalty = sum(weights.get(f["severity"], 5) for f in findings)
        return {
            "engine": "postgresql",
            "score": max(0, 100 - penalty),
            "findings_count": len(findings),
            "findings": findings,
            "recommended_ddl": recommended_ddl,
            "migration_strategy": "expand_and_contract_online_ddl",
        }

    def _database_path(self, name: Any) -> Path:
        if not isinstance(name, str) or not _DB_NAME.fullmatch(name):
            raise ValueError("database must be a database file name such as memory.db.")
        path = (self.data_dir / name).resolve()
        if path.parent != self.data_dir or not path.is_file() or path.is_symlink():
            raise IntegrationNotFoundError(f"Veritabanı bulunamadı: {name}")
        return path

    @staticmethod
    def _connect(path: Path) -> _ClosingConnection:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        deadline = time.monotonic() + 5.0
        connection.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        return _ClosingConnection(connection)

    @staticmethod
    def _table_names(connection: sqlite3.Connection) -> list[str]:
        return [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]


class _ClosingConnection:
    """sqlite3.Connection's context manager only commits; this one also closes."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __enter__(self) -> sqlite3.Connection:
        return self._connection

    def __exit__(self, *_exc: object) -> None:
        self._connection.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


def _read_only_authorizer(action: int, _arg1: Any, _arg2: Any, _db: Any, _trigger: Any) -> int:
    return sqlite3.SQLITE_DENY if action in _DENIED_ACTIONS else sqlite3.SQLITE_OK


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return f"<{len(value)} bayt BLOB>"
    if isinstance(value, str) and len(value) > 4_000:
        return value[:4_000] + "…"
    return value
