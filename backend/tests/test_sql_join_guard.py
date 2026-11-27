"""Comprehensive tests for SQL JOIN & Non-Numeric List Guard, Multi-DB Audit, and Reversible Repair."""

from __future__ import annotations

import asyncio
import base64
import json
import sqlite3
from pathlib import Path

import pytest
from app.cleanup_engine import run_selective_cleanup
from app.legacy_memory_browser import browse_legacy_memory
from app.legacy_memory_store import (
    LegacyMemory,
    create_legacy_tables,
    store_legacy_memory,
)
from app.plugins.database import DatabasePlugin
from app.plugins.documents import DocumentsPlugin
from app.plugins.memory import MemoryPlugin
from app.plugins.sessions import SessionsPlugin
from app.plugins.tasks import TasksPlugin
from app.sql_join_guard import (
    SqlJoinListError,
    analyze_sql_query_safety,
    audit_all_joins_and_lists,
    build_safe_numeric_in_clause,
    execute_guarded_join_query,
    get_join_guard_telemetry,
    inspect_list_for_non_numeric,
    repair_sql_anomalies,
    rollback_sql_repair,
)


class TestNonNumericListValidator:
    def test_strict_mode_catches_strings_booleans_nulls_and_csv_packed(self) -> None:
        rep = inspect_list_for_non_numeric(
            [10, 20, "abc", True, None, "", "1,2,3", "42"],
            column_name="message_id",
            mode="strict",
            strict_integer=True,
        )
        assert rep["valid"] is False
        assert rep["hard_error"] is True
        assert rep["invalid_count"] == 5
        assert rep["coercible_string_count"] == 1
        assert rep["normalized_numbers"] == [10, 20, 42]
        issues = {item["issue"] for item in rep["invalid_items"]}
        assert issues == {
            "non_numeric_value",
            "boolean_in_numeric_list",
            "null_in_numeric_list",
            "empty_string_in_numeric_list",
            "csv_packed_string_in_list",
        }

    def test_auto_mode_zero_false_positives_on_text_enums_and_prefixed_ids(self) -> None:
        for clean_text_list in (
            ["running", "cancel_requested", "completed"],
            ["trc-7c50a49657404935", "trc-9911aabbccdd0011"],
            ["doc-1a2b3c4d", "doc-9f8e7d6c"],
            ["550e8400-e29b-41d4-a716-446655440000", "6ba7b810-9dad-11d1-80b4-00c04fd430c8"],
            ["admin", "2026"],
            ["v1", "100"],
        ):
            rep = inspect_list_for_non_numeric(clean_text_list, column_name="id", mode="auto")
            assert rep["numeric_expected"] is False
            assert rep["valid"] is True
            assert rep["hard_error"] is False

    def test_auto_mode_catches_mixed_numeric_and_non_numeric_lists(self) -> None:
        rep = inspect_list_for_non_numeric([101, 102, "hatali_id", 104], column_name="order_id", mode="auto")
        assert rep["numeric_expected"] is True
        assert rep["hard_error"] is True
        assert rep["invalid_items"][0]["value"] == "hatali_id"
        assert rep["normalized_numbers"] == [101, 102, 104]

    def test_csv_and_json_list_parsing(self) -> None:
        csv_rep = inspect_list_for_non_numeric("1, 2, bozuk, 4", mode="auto", parse_csv_or_json=True)
        assert csv_rep["hard_error"] is True
        assert csv_rep["invalid_items"][0]["value"] == "bozuk"

        json_rep = inspect_list_for_non_numeric('[10, 20, "x"]', mode="auto", parse_csv_or_json=True)
        assert json_rep["hard_error"] is True
        assert json_rep["invalid_items"][0]["value"] == "x"

    def test_build_safe_numeric_in_clause_blocks_invalid_and_handles_empty(self) -> None:
        frag, params, _ = build_safe_numeric_in_clause("c.chunk_index", [0, 2, 5], strict_integer=True)
        assert frag == "c.chunk_index IN (?, ?, ?)"
        assert params == (0, 2, 5)

        empty_frag, empty_params, _ = build_safe_numeric_in_clause("c.chunk_index", [], strict_integer=True)
        assert empty_frag == "1 = 0"
        assert empty_params == ()

        with pytest.raises(SqlJoinListError):
            build_safe_numeric_in_clause("c.chunk_index", [1, "iki", 3], strict_integer=True)


class TestSqlQueryJoinAndListSafetyAnalyzer:
    def test_catches_non_numeric_in_list_and_join_anomalies(self, tmp_path: Path) -> None:
        db = tmp_path / "sample.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE orders (order_id TEXT PRIMARY KEY, amount INTEGER)")
        conn.execute("CREATE TABLE items (item_id INTEGER PRIMARY KEY, order_id, qty INTEGER)")
        conn.execute("INSERT INTO orders VALUES ('105', 500), ('106', 900)")
        # Untyped `order_id` (BLOB affinity) storing integer `105` -> silently drops on `JOIN orders ON p.order_id = c.order_id`!
        # Non-STRICT `qty INTEGER` storing `'bozuk_adet'`!
        conn.execute("INSERT INTO items VALUES (1, 105, 2), (2, '106', 'bozuk_adet')")
        conn.commit()

        # 1. Silent JOIN type-drop + non-numeric IN list inside JOIN query
        diag = analyze_sql_query_safety(
            conn,
            "SELECT i.item_id, o.amount FROM items i "
            "JOIN orders o ON o.order_id = i.order_id "
            "WHERE i.item_id IN (1, 2, 'ucuncu', '4,5')",
        )
        codes = {w["code"] for w in diag["warnings"]}
        assert "join_column_affinity_mismatch" in codes
        assert "join_silent_type_drop" in codes
        assert "non_numeric_items_in_sql_list" in codes

        # 2. Unconstrained Cartesian JOIN detection
        cart_diag = analyze_sql_query_safety(conn, "SELECT * FROM items i JOIN orders o WHERE i.qty > 0")
        assert any(w["code"] == "join_missing_on_clause" for w in cart_diag["warnings"])

        # 3. NOT IN nullable subquery trap detection
        conn.execute("INSERT INTO items VALUES (3, NULL, 1)")
        conn.commit()
        not_in_diag = analyze_sql_query_safety(
            conn,
            "SELECT * FROM orders WHERE order_id NOT IN (SELECT order_id FROM items)",
        )
        trap = next(w for w in not_in_diag["warnings"] if w["code"] == "not_in_nullable_subquery_trap")
        assert trap["severity"] == "critical"
        assert trap["live_null_count"] == 1
        # Confirm SQLite indeed returns 0 rows on raw NOT IN with NULL!
        assert conn.execute("SELECT COUNT(*) FROM orders WHERE order_id NOT IN (SELECT order_id FROM items)").fetchone()[0] == 0

        # 4. CTE `VALUES (...)` list joined to table catches non-numeric items + schema cache invalidates on ALTER TABLE
        cte_diag = analyze_sql_query_safety(
            conn,
            "WITH target_ids(id) AS (VALUES (1), (2), ('bozuk_cte')) "
            "SELECT i.item_id FROM items i JOIN target_ids t ON t.id = i.item_id",
        )
        assert any(w["code"] == "non_numeric_items_in_values_cte_list" for w in cte_diag["warnings"])

        conn.execute("ALTER TABLE orders ADD COLUMN discount_int INTEGER DEFAULT 0")
        conn.commit()
        alt_diag = analyze_sql_query_safety(conn, "SELECT * FROM orders WHERE discount_int IN (0, 'yanlis')")
        assert any(w["code"] == "non_numeric_items_in_sql_list" for w in alt_diag["warnings"])
        conn.close()


class TestReversibleMultiDbAuditAndRollback:
    def test_fault_injection_repair_and_bit_exact_sha256_rollback(self, tmp_path: Path) -> None:
        db_path = tmp_path / "commerce.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE parents (parent_id TEXT PRIMARY KEY, score INTEGER NOT NULL)")
        conn.execute(
            "CREATE TABLE children ("
            "child_id INTEGER PRIMARY KEY, parent_id, step_no INTEGER, tags_json TEXT, "
            "FOREIGN KEY(parent_id) REFERENCES parents(parent_id))"
        )
        conn.execute("INSERT INTO parents VALUES ('1001', 95), ('1002', 'bozuk_skor')")
        # Row 1: integer 1001 in BLOB-affinity `parent_id` -> silent JOIN drop against `'1001'`!
        # Row 2: orphan `'9999'` not in parents!
        # Row 3: mixed JSON list `[10, 20, "hatali"]`!
        conn.execute("INSERT INTO children VALUES (1, 1001, 1, '[1, 2, 3]')")
        conn.execute("INSERT INTO children VALUES (2, '9999', 2, '[\"ok\", \"clean\"]')")
        conn.execute("INSERT INTO children VALUES (3, '1001', 3, '[10, 20, \"hatali\"]')")
        conn.commit()

        # Verify broken state BEFORE repair: row 1 is silently dropped by JOIN!
        joined_before = conn.execute(
            "SELECT c.child_id FROM children c JOIN parents p ON p.parent_id = c.parent_id ORDER BY c.child_id"
        ).fetchall()
        assert joined_before == [(3,)]
        conn.close()

        # Step 1: Audit catches all 4 fault classes and 0 false positives on `["ok", "clean"]`
        audit = audit_all_joins_and_lists(tmp_path)
        cats = {a["category"] for a in audit["anomalies"]}
        assert cats == {
            "corrupt_non_numeric_in_column",
            "join_silent_type_drop",
            "orphan_join_rows",
            "json_list_non_numeric_anomaly",
        }

        # Step 2: Dry-run preview changes ZERO bytes on disk
        preview = repair_sql_anomalies(tmp_path, dry_run=True)
        assert preview["status"] == "dry_run_preview"
        assert preview["repaired_count"] == 4
        assert audit_all_joins_and_lists(tmp_path)["anomaly_count"] == 4

        # Step 3: Apply reversible repair (creates SHA-256 snapshot + pre-image journal)
        applied = repair_sql_anomalies(tmp_path, dry_run=False, create_snapshot=True)
        assert applied["status"] == "repaired"
        assert applied["repair_id"].startswith("sqlrep-")
        assert applied["snapshot_id"].startswith("snapshot-")
        assert applied["audit_after_anomalies"] == 0

        # Verify repaired JOIN now recovers child_id=1 AND child_id=3 (`'1001'` matches `'1001'`)!
        conn = sqlite3.connect(db_path)
        joined_after = conn.execute(
            "SELECT c.child_id FROM children c JOIN parents p ON p.parent_id = c.parent_id ORDER BY c.child_id"
        ).fetchall()
        assert joined_after == [(1,), (3,)]
        assert json.loads(conn.execute("SELECT tags_json FROM children WHERE child_id=3").fetchone()[0]) == [10, 20]
        conn.close()

        # Step 4: Rollback restores bit-exact pre-repair state (SHA-256 verified, including `'bozuk_skor'` text in INTEGER!)
        rb = rollback_sql_repair(tmp_path, applied["repair_id"])
        assert rb["status"] == "rolled_back"
        assert rb["all_sha256_verified"] is True

        conn = sqlite3.connect(db_path)
        raw_parents = conn.execute("SELECT parent_id, score, typeof(score) FROM parents ORDER BY parent_id").fetchall()
        assert raw_parents == [("1001", 95, "integer"), ("1002", "bozuk_skor", "text")]
        raw_children = conn.execute(
            "SELECT child_id, parent_id, typeof(parent_id), tags_json FROM children ORDER BY child_id"
        ).fetchall()
        assert raw_children == [
            (1, 1001, "integer", "[1, 2, 3]"),
            (2, "9999", "text", '["ok", "clean"]'),
            (3, "1001", "text", '[10, 20, "hatali"]'),
        ]
        conn.close()


class TestCodebasePluginsJoinAndListHardening:
    def test_database_plugin_query_warnings_and_actions(self, tmp_path: Path) -> None:
        db = tmp_path / "test.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE logs (id INTEGER PRIMARY KEY, msg TEXT)")
        conn.execute("INSERT INTO logs VALUES (1, 'ok'), (2, 'ready')")
        conn.commit()
        conn.close()

        plugin = DatabasePlugin(data_dir=tmp_path)
        res = asyncio.run(
            plugin.invoke(
                "query",
                {"database": "test.db", "sql": "SELECT * FROM logs WHERE id IN (1, 'bozuk')"},
            )
        )
        assert res["rows"] == [[1, "ok"]]
        assert len(res["warnings"]) == 1
        assert "bozuk" in res["warnings"][0]

        with pytest.raises(ValueError, match="bozuk"):
            asyncio.run(
                plugin.invoke(
                    "query",
                    {
                        "database": "test.db",
                        "sql": "SELECT * FROM logs WHERE id IN (1, 'bozuk')",
                        "strict_join_guard": True,
                    },
                )
            )

        vlist = asyncio.run(
            plugin.invoke(
                "validate_list",
                {"values": [1, 2, "x"], "column": "logs.id", "mode": "strict", "build_in_clause": True},
            )
        )
        assert vlist["hard_error"] is True
        assert "sql_in_error" in vlist

    def test_documents_tasks_sessions_memory_and_legacy_reject_non_numeric_lists(self, tmp_path: Path) -> None:
        docs = DocumentsPlugin(data_dir=tmp_path)
        asyncio.run(
            docs.invoke(
                "ingest",
                {
                    "approved": True,
                    "filename": "guide.txt",
                    "content_base64": base64.b64encode("DeepPanda SQL join test dokümanı".encode()).decode("ascii"),
                },
            )
        )
        ok_doc = asyncio.run(docs.invoke("search", {"query": "DeepPanda", "chunk_indices": [0]}))
        assert ok_doc["count"] == 1
        with pytest.raises(SqlJoinListError):
            asyncio.run(docs.invoke("search", {"query": "DeepPanda", "chunk_indices": [0, "bir"]}))

        tasks = TasksPlugin(database_path=tmp_path / "tasks.db")
        asyncio.run(tasks.invoke("create", {"request": "SQL kontrol", "steps": ["Adım 1", "Adım 2"]}))
        ok_tasks = asyncio.run(tasks.invoke("list", {"step_indices": [0, 1]}))
        assert len(ok_tasks["tasks"]) == 1
        with pytest.raises(SqlJoinListError):
            asyncio.run(tasks.invoke("list", {"step_indices": [0, "bozuk"]}))

        mem = MemoryPlugin(database_path=tmp_path / "memory.db")
        saved = asyncio.run(mem.invoke("remember", {"approved": True, "title": "Not", "content": "SQL test notu"}))
        ok_mem = asyncio.run(mem.invoke("search", {"query": "SQL", "ids": [saved["id"]]}))
        assert len(ok_mem["memories"]) == 1
        with pytest.raises(SqlJoinListError):
            asyncio.run(mem.invoke("search", {"query": "SQL", "ids": [saved["id"], "yanlis"]}))

        sessions = SessionsPlugin(database_path=tmp_path / "memory.db")
        with pytest.raises(SqlJoinListError):
            asyncio.run(sessions.invoke("judge_report", {"message_ids": [1, "iki"]}))

        # Legacy memory browser numeric list + JOIN chunk check
        leg_db = tmp_path / "legacy.db"
        conn = sqlite3.connect(leg_db)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN")
        create_legacy_tables(conn)
        digest = "a" * 64
        store_legacy_memory(conn, digest, LegacyMemory(7, "eski kayıt", "2026-01-01T00:00:00Z", "cat", "proj", "src"))
        conn.commit()
        conn.close()

        ok_leg = browse_legacy_memory(leg_db, "legacy_list", {"query": "", "offset": 0, "legacy_ids": [7]})
        assert len(ok_leg["records"]) == 1
        with pytest.raises(ValueError, match="sayısal olmayan"):
            browse_legacy_memory(leg_db, "legacy_list", {"query": "", "offset": 0, "legacy_ids": [7, "sekiz"]})

        assert get_join_guard_telemetry()["total_queries_checked"] >= 3

    def test_cleanup_engine_not_exists_survives_null_session_id(self, tmp_path: Path) -> None:
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        mem_db = data_dir / "memory.db"
        conn = sqlite3.connect(mem_db)
        conn.execute("CREATE TABLE chat_sessions (session_id TEXT PRIMARY KEY, title TEXT)")
        conn.execute("CREATE TABLE chat_messages (message_id INTEGER PRIMARY KEY, session_id TEXT, content TEXT)")
        conn.execute("INSERT INTO chat_sessions VALUES ('keep-sess', 'Dolu'), ('empty-sess', 'Boş')")
        # Inject a NULL session_id row — previously `NOT IN (SELECT DISTINCT session_id FROM chat_messages)`
        # returned 0 rows when ANY NULL existed! Now `NOT EXISTS` deletes `'empty-sess'` while keeping `'keep-sess'`.
        conn.execute("INSERT INTO chat_messages VALUES (1, 'keep-sess', 'selam'), (2, NULL, 'yetim_null')")
        conn.commit()
        conn.close()

        run_selective_cleanup(["sqlite_compact"], data_dir=data_dir, workspace_root=tmp_path)
        conn = sqlite3.connect(mem_db)
        remaining = [r[0] for r in conn.execute("SELECT session_id FROM chat_sessions ORDER BY session_id").fetchall()]
        conn.close()
        assert remaining == ["keep-sess"]
        # Ensure guard helper also works directly
        conn = sqlite3.connect(mem_db)
        rows, diag = execute_guarded_join_query(
            conn,
            "SELECT s.session_id, m.content FROM chat_sessions s JOIN chat_messages m ON m.session_id = s.session_id",
            context_label="test",
        )
        conn.close()
        assert rows == [("keep-sess", "selam")]
        assert diag["safe"] is True
