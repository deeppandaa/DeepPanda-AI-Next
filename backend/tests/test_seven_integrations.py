"""End-to-end tests for all 7 open-source integrations:
1. SQLGlot AST Rewriter & Transpiler (`sql_ast_analytics.py` / `database.rewrite_sql`)
2. PyModbus Live Async TCP PLC Server/Client + Antmicro Renode `.resc` (`scada_studio`)
3. ast-grep Multi-Language Structural AST Search, Security Scan & Codemod (`code_graph.py`)
4. Graphiti Bi-Temporal Knowledge Graph Memory with Time-Travel (`memory.py`)
5. DuckDB Air-Gapped Cross-Database OLAP Federation & ZSTD Parquet Export (`database.analytics_query`)
6. Microsoft MarkItDown Structured Table/HTML/Office Markdown Converter (`documents.convert_markdown`)
7. Hypothesis Property-Based Fuzzing & Minimal Counterexample Shrinking (`poc_lab.run_property_fuzz`)
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from app.plugins.code_graph import CodeGraphPlugin
from app.plugins.database import DatabasePlugin
from app.plugins.documents import DocumentsPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.memory import MemoryPlugin
from app.plugins.poc_lab import PocLabPlugin
from app.plugins.scada_studio import ScadaStudioPlugin


class TestSevenOpenSourceIntegrations:
    def test_1_sqlglot_ast_rewriter_not_in_and_transpile(self, tmp_path: Path) -> None:
        db_file = tmp_path / "app.db"
        conn = sqlite3.connect(db_file)
        conn.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer TEXT)")
        conn.execute("CREATE TABLE events (ev_id INTEGER PRIMARY KEY, order_id INTEGER)")
        conn.commit()
        conn.close()

        plugin = DatabasePlugin(data_dir=tmp_path)
        res = asyncio.run(
            plugin.invoke(
                "rewrite_sql",
                {
                    "database": "app.db",
                    "sql": (
                        "SELECT o.order_id FROM orders o "
                        "WHERE o.order_id IN (1, 2, 'bozuk_eleman', '3') "
                        "AND o.order_id NOT IN (SELECT order_id FROM events)"
                    ),
                    "read_dialect": "sqlite",
                    "write_dialect": "postgres",
                },
            )
        )
        assert res["changed"] is True
        assert res["rewrite_count"] == 2
        rewritten = res["rewritten_sql"].upper()
        assert "NOT EXISTS" in rewritten
        assert "BOZUK_ELEMAN" not in rewritten
        assert len(res["lineage"]["tables"]) >= 2

    def test_2_pymodbus_live_tcp_plc_roundtrip_and_renode_script(self, tmp_path: Path) -> None:
        scada = ScadaStudioPlugin(data_dir=tmp_path)
        # Normal healthy 12.0 mA (= 5.0 bar on 0..10 bar transmitter) + E-Stop NC healthy
        live_ok = asyncio.run(
            scada.invoke(
                "live_modbus_roundtrip",
                {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station", "sensor_ma": 12.0, "e_stop_nc": True},
            )
        )
        assert live_ok["hmi_snapshot"]["e_stop_healthy"] is True
        assert live_ok["hmi_snapshot"]["alarm_active"] is False
        assert live_ok["hmi_snapshot"]["gauges"][0]["value"] == 5.0
        assert live_ok["hmi_snapshot"]["relay_leds"][0]["energized"] is True

        # E-Stop pressed -> live Modbus TCP server forces pump coil OFF (`energized == False`) and `alarm_active == True`
        live_estop = asyncio.run(
            scada.invoke(
                "live_modbus_roundtrip",
                {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station", "sensor_ma": 12.0, "e_stop_nc": False},
            )
        )
        assert live_estop["hmi_snapshot"]["alarm_active"] is True
        assert live_estop["hmi_snapshot"]["relay_leds"][0]["energized"] is False

        renode = asyncio.run(scada.invoke("generate_renode_emulation", {"board_id": "stm32_rs485_rtu"}))
        assert "stm32f4.repl" in renode["resc_script"]
        assert "CreateServerSocketTerminal" in renode["resc_script"]

    def test_3_ast_grep_search_security_scan_and_codemod(self, tmp_path: Path) -> None:
        sample = tmp_path / "service.py"
        sample.write_text(
            "import os\ndef run_unsafe(user_input):\n    os.system(user_input)\n    return eval(user_input)\n",
            encoding="utf-8",
        )
        cg = CodeGraphPlugin(root=tmp_path, data_dir=tmp_path)

        found = asyncio.run(cg.invoke("ast_search", {"pattern": "eval($ARG)", "language": "python"}))
        assert found["count"] == 1
        assert found["matches"][0]["captures"]["ARG"] == "user_input"

        sec = asyncio.run(cg.invoke("ast_security_scan", {}))
        rule_ids = {f["rule_id"] for f in sec["findings"]}
        assert "AST-SEC-01-eval-call" in rule_ids
        assert "AST-SEC-03-os-system" in rule_ids

        codemod = asyncio.run(
            cg.invoke(
                "ast_rewrite_preview",
                {
                    "language": "python",
                    "code": "x = eval(raw_json)\ny = eval(other_data)\n",
                    "pattern": "eval($DATA)",
                    "rewrite": "ast.literal_eval($DATA)",
                },
            )
        )
        assert codemod["modified"] is True
        assert codemod["replacements"] == 2
        assert "ast.literal_eval(raw_json)" in codemod["rewritten_code"]
        assert "ast.literal_eval(other_data)" in codemod["rewritten_code"]

    def test_4_graphiti_bitemporal_knowledge_graph_time_travel(self, tmp_path: Path) -> None:
        mem = MemoryPlugin(database_path=tmp_path / "memory.db")

        f1 = asyncio.run(
            mem.invoke(
                "upsert_temporal_fact",
                {
                    "approved": True,
                    "entity": "supplier:cj_dropshipping",
                    "relation": "shipping_fee_usd",
                    "value": "4.50",
                    "valid_from": "2026-01-01T00:00:00Z",
                },
            )
        )
        assert f1["status"] == "inserted"

        # Price changes on June 1 -> old fact is invalidated, NOT deleted!
        f2 = asyncio.run(
            mem.invoke(
                "upsert_temporal_fact",
                {
                    "approved": True,
                    "entity": "supplier:cj_dropshipping",
                    "relation": "shipping_fee_usd",
                    "value": "7.90",
                    "valid_from": "2026-06-01T00:00:00Z",
                },
            )
        )
        assert f2["status"] == "superseded_and_inserted"
        assert f2["superseded_fact_id"] == f1["fact_id"]

        # Current truth is strictly 7.90 (zero stale contradiction!)
        active = asyncio.run(mem.invoke("query_temporal_facts", {"entity": "supplier:cj_dropshipping"}))
        assert active["count"] == 1
        assert active["facts"][0]["value"] == "7.90"

        # Time-travel query as of March 2026 returns 4.50!
        march = asyncio.run(
            mem.invoke(
                "query_temporal_facts",
                {"entity": "supplier:cj_dropshipping", "as_of": "2026-03-15T00:00:00Z"},
            )
        )
        assert march["count"] == 1
        assert march["facts"][0]["value"] == "4.50"

        hist = asyncio.run(mem.invoke("temporal_history", {"entity": "supplier:cj_dropshipping"}))
        assert len(hist["timeline"]) == 2

    def test_5_duckdb_cross_database_join_and_parquet_export(self, tmp_path: Path) -> None:
        c1 = sqlite3.connect(tmp_path / "sales.db")
        c1.execute("CREATE TABLE orders (sku TEXT, qty INTEGER)")
        c1.execute("INSERT INTO orders VALUES ('SKU-1', 3), ('SKU-2', 5)")
        c1.commit()
        c1.close()

        c2 = sqlite3.connect(tmp_path / "catalog.db")
        c2.execute("CREATE TABLE items (sku TEXT, unit_price REAL)")
        c2.execute("INSERT INTO items VALUES ('SKU-1', 20.0), ('SKU-2', 10.0)")
        c2.commit()
        c2.close()

        db_plugin = DatabasePlugin(data_dir=tmp_path)
        res = asyncio.run(
            db_plugin.invoke(
                "analytics_query",
                {
                    "approved": True,
                    "export_parquet_name": "revenue_report",
                    "sql": (
                        "SELECT o.sku, o.qty * i.unit_price AS revenue "
                        "FROM sales_db.orders o JOIN catalog_db.items i ON i.sku = o.sku "
                        "ORDER BY o.sku"
                    ),
                },
            )
        )
        assert res["rows"] == [["SKU-1", 60.0], ["SKU-2", 50.0]]
        assert res["parquet_export"]["size_bytes"] > 100
        pq_list = asyncio.run(db_plugin.invoke("list_parquet_exports", {}))
        assert pq_list["count"] == 1

    def test_6_markitdown_preserves_html_tables_as_markdown(self, tmp_path: Path) -> None:
        docs = DocumentsPlugin(data_dir=tmp_path)
        html = (
            "<h2>SCADA Basınç Tablosu</h2>"
            "<table><tr><th>Kanal</th><th>Aralık</th></tr><tr><td>PT-101</td><td>0-10 bar</td></tr></table>"
        )
        out = asyncio.run(
            docs.invoke("convert_markdown", {"filename": "datasheet.html", "content_text": html})
        )
        assert "| Kanal | Aralık |" in out["markdown"]
        assert "| PT-101 | 0-10 bar |" in out["markdown"]

    def test_7_hypothesis_property_fuzzing_and_counterexample_shrinking(self, tmp_path: Path) -> None:
        gw = PluginGateway()
        poc = PocLabPlugin(gw, database_path=tmp_path / "poc_lab.db")

        # Built-in SCADA + SQL list fuzzers prove invariants over random inputs
        scada_fuzz = asyncio.run(
            poc.invoke("run_property_fuzz", {"target": "scada_4_20ma_and_crc16", "max_examples": 60})
        )
        assert scada_fuzz["proven"] is True
        assert scada_fuzz["examples_executed"] >= 60

        sql_fuzz = asyncio.run(
            poc.invoke("run_property_fuzz", {"target": "sql_join_list_guard", "max_examples": 40})
        )
        assert sql_fuzz["proven"] is True

        # Custom intentionally buggy property -> Hypothesis shrinks counterexample and logs anti-pattern!
        buggy = asyncio.run(
            poc.invoke(
                "run_property_fuzz",
                {
                    "approved": True,
                    "target": "custom",
                    "domain": "math_guard",
                    "title": "Bozuk bölme özelliği",
                    "strategy": "st.integers(min_value=0, max_value=200)",
                    "code": "def check_property(x: int) -> None:\n    assert x < 50, f'Sınır aşıldı: {x}'\n",
                    "max_examples": 80,
                },
            )
        )
        assert buggy["proven"] is False
        assert "50" in str(buggy["shrunk_failure"])
        antis = asyncio.run(poc.invoke("list_anti_patterns", {"domain": "math_guard"}))
        assert len(antis["anti_patterns"]) == 1
