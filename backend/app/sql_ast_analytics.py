"""SQLGlot AST Rewriter/Transpiler & Air-Gapped DuckDB Cross-Database OLAP Engine.

Integrates two permissive MIT open-source engines into DeepPanda's SQL layer:
1. `tobymao/sqlglot` (MIT): Full SQL Abstract Syntax Tree (AST) lineage extraction, cross-dialect
   transpilation (`sqlite` <-> `postgres` / `duckdb` / `mysql`), and automatic AST safety rewrites:
   - `NOT IN (SELECT ...)` -> NULL-safe correlated `NOT EXISTS (SELECT 1 ...)`
   - Numeric/mixed `IN (1, 2, 'bozuk')` -> sanitized numeric `IN (1, 2)` with audit trail
   - Mixed-affinity `JOIN ON a.k = b.k` -> `TRIM(CAST(a.k AS TEXT)) = TRIM(CAST(b.k AS TEXT))`
2. `duckdb/duckdb` (MIT): High-speed columnar OLAP federation across all `/data/*.db` SQLite databases
   in a single SQL query + zero-network native ZSTD Apache Parquet export/read.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from app.sql_join_guard import _load_schema_map, is_numeric_affinity
from app.sqlite_hardening import discover_database_files, tighten_db_permissions
from sqlglot import exp

SUPPORTED_DIALECTS: frozenset[str] = frozenset({"sqlite", "postgres", "duckdb", "mysql", "tsql"})
_PARQUET_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,63}$")
_INT_STR_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_STR_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def _db_stem_to_schema_name(filename: str) -> str:
    stem = re.sub(r"\.(?:db|sqlite3?)$", "", filename, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", stem).lower()
    return f"{cleaned}_db"


def ast_rewrite_and_transpile_sql(
    sql: str,
    *,
    read_dialect: str = "sqlite",
    write_dialect: str = "sqlite",
    connection: sqlite3.Connection | None = None,
    normalize_join_casts: bool = False,
) -> dict[str, Any]:
    """Parse SQL with SQLGlot, extract AST lineage, apply safety rewrites, and transpile dialect."""
    src_d = read_dialect.strip().lower()
    dst_d = write_dialect.strip().lower()
    if src_d not in SUPPORTED_DIALECTS or dst_d not in SUPPORTED_DIALECTS:
        raise ValueError(f"Desteklenmeyen SQL lehçesi. Seçenekler: {', '.join(sorted(SUPPORTED_DIALECTS))}")

    try:
        tree = sqlglot.parse_one(sql, read=src_d)
    except sqlglot.errors.ParseError as exc:
        raise ValueError(f"SQLGlot AST ayrıştırma hatası: {exc}") from exc

    schema_map = _load_schema_map(connection) if connection is not None else {}

    # 1. Extract AST Lineage before transformation
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}
    alias_to_table: dict[str, str] = {}
    tables_info: list[dict[str, str]] = []
    for tbl in tree.find_all(exp.Table):
        tname = tbl.name
        if not tname or tname.lower() in cte_names:
            continue
        talias = tbl.alias or tname
        alias_to_table[talias.lower()] = tname.lower()
        alias_to_table[tname.lower()] = tname.lower()
        tables_info.append({"table": tname, "alias": talias, "schema": tbl.db or ""})

    projections = [sel.sql(dialect=src_d) for sel in (tree.expressions if isinstance(tree, exp.Select) else [])]
    joins_info = [
        {
            "kind": " ".join(p for p in (j.side, j.kind, "JOIN") if p),
            "table": j.this.sql(dialect=src_d),
            "on": j.args.get("on").sql(dialect=src_d) if j.args.get("on") is not None else None,
        }
        for j in tree.find_all(exp.Join)
    ]

    def _col_is_numeric(col_node: exp.Expression) -> bool:
        if not isinstance(col_node, exp.Column) or not schema_map:
            return False
        cname = col_node.name.lower()
        if cname in {"rowid", "oid", "_rowid_"}:
            return True
        if col_node.table:
            real_t = alias_to_table.get(col_node.table.lower(), col_node.table.lower())
            meta = schema_map.get(real_t, {}).get(cname)
            return bool(meta and is_numeric_affinity(meta["affinity"]))
        matches = [cols[cname] for t, cols in schema_map.items() if t in alias_to_table.values() and cname in cols]
        return len(matches) == 1 and is_numeric_affinity(matches[0]["affinity"])

    def _col_affinity(col_node: exp.Expression) -> str | None:
        if not isinstance(col_node, exp.Column) or not schema_map:
            return None
        cname = col_node.name.lower()
        real_t = alias_to_table.get(col_node.table.lower(), col_node.table.lower()) if col_node.table else ""
        if real_t and real_t in schema_map and cname in schema_map[real_t]:
            return str(schema_map[real_t][cname]["affinity"])
        matches = [cols[cname]["affinity"] for t, cols in schema_map.items() if t in alias_to_table.values() and cname in cols]
        return str(matches[0]) if len(matches) == 1 else None

    applied_rewrites: list[dict[str, Any]] = []
    sub_counter = 0

    # Rewrite 1: `NOT (lhs IN (SELECT sub_col FROM ...))` -> `NOT EXISTS (SELECT 1 FROM (...) AS _dp_sub WHERE _dp_sub.col = lhs)`
    def _transform_node(node: exp.Expression) -> exp.Expression:
        nonlocal sub_counter
        if isinstance(node, exp.Not) and isinstance(node.this, exp.In):
            in_node = node.this
            subquery = in_node.args.get("query")
            sub_sel = subquery.this if isinstance(subquery, exp.Subquery) else subquery
            if isinstance(sub_sel, exp.Select) and len(sub_sel.expressions) == 1:
                sub_counter += 1
                sub_alias = f"_dp_not_in_{sub_counter}"
                proj_expr = sub_sel.expressions[0]
                lhs_copy = in_node.this.copy()

                # Direct correlated NOT EXISTS when subquery is a simple single-table SELECT without GROUP BY / LIMIT
                from_clause = sub_sel.args.get("from_") or sub_sel.args.get("from")
                if (
                    from_clause is not None
                    and isinstance(from_clause.this, exp.Table)
                    and not sub_sel.args.get("joins")
                    and not sub_sel.args.get("group")
                    and not sub_sel.args.get("limit")
                    and isinstance(proj_expr, (exp.Column, exp.Distinct))
                ):
                    inner_col = proj_expr.expressions[0] if isinstance(proj_expr, exp.Distinct) else proj_expr
                    if isinstance(inner_col, exp.Column):
                        base_tbl = from_clause.this.copy()
                        base_tbl.set("alias", exp.TableAlias(this=exp.to_identifier(sub_alias)))
                        corr_eq = exp.EQ(
                            this=exp.column(inner_col.name, table=sub_alias),
                            expression=lhs_copy,
                        )
                        existing_where = sub_sel.args.get("where")
                        combined_cond = exp.and_(existing_where.this.copy(), corr_eq) if existing_where else corr_eq
                        exists_sel = exp.select("1").from_(base_tbl).where(combined_cond)
                        applied_rewrites.append(
                            {
                                "rule": "not_in_subquery_to_not_exists",
                                "before": node.sql(dialect=src_d),
                                "reason": "Alt sorgudaki olası NULL değerlerin tüm sonucu 0 satıra düşürmesi engellendi.",
                            }
                        )
                        return exp.Not(this=exp.Exists(this=exists_sel))

        # Rewrite 2: Sanitize non-numeric literals inside numeric or mixed `IN (1, 2, 'bozuk')`
        if isinstance(node, exp.In) and node.expressions:
            exprs = list(node.expressions)
            lhs_num = _col_is_numeric(node.this)
            num_lits = [e for e in exprs if isinstance(e, exp.Literal) and e.is_number]
            str_lits = [e for e in exprs if isinstance(e, exp.Literal) and e.is_string]
            if lhs_num or (num_lits and str_lits):
                kept: list[exp.Expression] = []
                removed: list[str] = []
                coerced: list[str] = []
                for item in exprs:
                    if isinstance(item, exp.Literal) and item.is_number:
                        kept.append(item)
                    elif isinstance(item, exp.Literal) and item.is_string:
                        sval = item.this.strip()
                        if _INT_STR_RE.match(sval):
                            kept.append(exp.Literal.number(int(sval)))
                            coerced.append(sval)
                        elif _FLOAT_STR_RE.match(sval):
                            kept.append(exp.Literal.number(sval))
                            coerced.append(sval)
                        else:
                            removed.append(item.this)
                    elif isinstance(item, exp.Null):
                        removed.append("NULL")
                    else:
                        kept.append(item)
                if removed or coerced:
                    applied_rewrites.append(
                        {
                            "rule": "sanitize_numeric_in_list",
                            "column": node.this.sql(dialect=src_d),
                            "removed_non_numeric": removed,
                            "coerced_numeric_strings": coerced,
                        }
                    )
                    if not kept:
                        return exp.EQ(this=exp.Literal.number(1), expression=exp.Literal.number(0))
                    new_in = node.copy()
                    new_in.set("expressions", kept)
                    return new_in

        return node

    rewritten_tree = tree.transform(_transform_node)

    # Rewrite 3: Normalize mixed-affinity `JOIN ON a.k = b.k`
    for join_node in rewritten_tree.find_all(exp.Join):
        on_expr = join_node.args.get("on")
        if on_expr is None:
            continue
        for eq_node in on_expr.find_all(exp.EQ):
            if isinstance(eq_node.this, exp.Column) and isinstance(eq_node.expression, exp.Column):
                laff = _col_affinity(eq_node.this)
                raff = _col_affinity(eq_node.expression)
                mismatch = bool(laff and raff and laff != raff)
                if normalize_join_casts or mismatch:
                    left_sql = eq_node.this.sql(dialect=src_d)
                    right_sql = eq_node.expression.sql(dialect=src_d)
                    replacement = sqlglot.parse_one(
                        f"TRIM(CAST({left_sql} AS TEXT)) = TRIM(CAST({right_sql} AS TEXT))",
                        read=src_d,
                    )
                    eq_node.replace(replacement)
                    applied_rewrites.append(
                        {
                            "rule": "normalize_join_affinity_cast",
                            "pair": f"{left_sql} = {right_sql}",
                            "affinities": [laff, raff],
                        }
                    )

    output_sql = rewritten_tree.sql(dialect=dst_d)
    return {
        "original_sql": sql,
        "rewritten_sql": output_sql,
        "read_dialect": src_d,
        "write_dialect": dst_d,
        "changed": output_sql.strip() != sql.strip(),
        "rewrite_count": len(applied_rewrites),
        "applied_rewrites": applied_rewrites,
        "lineage": {
            "tables": tables_info,
            "ctes": sorted(cte_names),
            "projections": projections,
            "joins": joins_info,
        },
    }


def _sqlite_type_to_duckdb(declared_type: str) -> str:
    upper = (declared_type or "").upper()
    if "INT" in upper:
        return "BIGINT"
    if any(k in upper for k in ("REAL", "FLOA", "DOUB")):
        return "DOUBLE"
    if "BLOB" in upper:
        return "BLOB"
    return "VARCHAR"


def duckdb_cross_db_query(
    data_dir: str | Path,
    sql: str,
    *,
    limit: int = 200,
    export_parquet_name: str | None = None,
) -> dict[str, Any]:
    """Execute a read-only cross-database analytical OLAP query in DuckDB across all `/data/*.db` files."""
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 20_000:
        raise ValueError("sql 1..20000 karakter arası geçerli bir analitik sorgu olmalıdır.")

    try:
        parsed = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise ValueError(f"DuckDB SQL sözdizimi hatası: {exc}") from exc

    if parsed.key not in {"select", "union", "summarize", "describe"}:
        raise ValueError("DuckDB analitik motorunda yalnızca salt-okunur SELECT / UNION / SUMMARIZE / DESCRIBE çalıştırılabilir.")

    # Reject external file-reading functions in user SQL (`read_csv`, `read_parquet`, `read_json`, `glob`)
    lowered_sql = sql.lower()
    for blocked_fn in ("read_csv", "read_parquet", "read_json", "read_text", "sqlite_scan", "glob(", " parquet_scan"):
        if blocked_fn.strip() in lowered_sql:
            raise ValueError(f"Güvenlik sınırı: haricî dosya okuma fonksiyonu (`{blocked_fn.strip()}`) kullanılamaz; şema tablolarını sorgulayın.")

    started = time.perf_counter()
    root = Path(data_dir).expanduser().resolve()
    mounted_schemas: dict[str, list[str]] = {}

    duck = duckdb.connect(":memory:")
    try:
        for db_path in discover_database_files(root):
            schema_name = _db_stem_to_schema_name(db_path.name)
            duck.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
            tables_mounted: list[str] = []
            sconn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=5.0)
            try:
                sconn.execute("PRAGMA query_only = ON")
                tbls = [
                    r[0]
                    for r in sconn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    ).fetchall()
                ]
                for tbl in tbls:
                    qt = '"' + tbl.replace('"', '""') + '"'
                    col_defs = sconn.execute(f"PRAGMA table_info({qt})").fetchall()
                    if not col_defs:
                        continue
                    duck_cols = ", ".join(
                        f'"{c[1].replace(chr(34), chr(34)*2)}" {_sqlite_type_to_duckdb(c[2])}' for c in col_defs
                    )
                    duck.execute(f'CREATE TABLE "{schema_name}".{qt} ({duck_cols})')
                    rows = sconn.execute(f"SELECT * FROM {qt} LIMIT 50000").fetchall()
                    if rows:
                        ph = ", ".join("?" for _ in col_defs)
                        # Coerce stray non-numeric SQLite values safely so DuckDB typed insert never chokes
                        safe_rows = []
                        for row in rows:
                            converted = []
                            for val, cmeta in zip(row, col_defs, strict=True):
                                dtype = _sqlite_type_to_duckdb(cmeta[2])
                                if val is None:
                                    converted.append(None)
                                elif dtype == "BIGINT":
                                    try:
                                        converted.append(int(val))
                                    except (TypeError, ValueError):
                                        converted.append(None)
                                elif dtype == "DOUBLE":
                                    try:
                                        converted.append(float(val))
                                    except (TypeError, ValueError):
                                        converted.append(None)
                                elif dtype == "VARCHAR":
                                    converted.append(str(val))
                                else:
                                    converted.append(val)
                            safe_rows.append(tuple(converted))
                        duck.executemany(f'INSERT INTO "{schema_name}".{qt} VALUES ({ph})', safe_rows)
                    tables_mounted.append(tbl)
            finally:
                sconn.close()
            mounted_schemas[schema_name] = tables_mounted

        # Disable external host filesystem/network access BEFORE running any user SQL
        duck.execute("SET enable_external_access = false")

        rel = duck.execute(sql)
        columns = [desc[0] for desc in (rel.description or [])]
        max_fetch = max(limit + 1, 50_000 if export_parquet_name else limit + 1)
        fetched_all = rel.fetchmany(max_fetch)
        fetched = fetched_all[: limit + 1]
        truncated = len(fetched) > limit

        parquet_info: dict[str, Any] | None = None
        if export_parquet_name:
            clean_pq = export_parquet_name.strip().removesuffix(".parquet")
            if not _PARQUET_NAME_RE.match(clean_pq):
                raise ValueError("export_parquet_name yalnızca harf, rakam, tire ve alt çizgi içermelidir.")
            out_dir = (root / "analytics-exports").resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            pq_path = (out_dir / f"{clean_pq}.parquet").resolve()
            if pq_path.parent != out_dir:
                raise ValueError("Geçersiz Parquet çıktı yolu.")
            escaped_pq = pq_path.as_posix().replace("'", "''")
            export_duck = duckdb.connect(":memory:")
            try:
                if columns:
                    col_ddl = ", ".join(
                        f'"{str(col).replace(chr(34), chr(34) * 2)}" VARCHAR'
                        if not fetched_all
                        else f'"{str(col).replace(chr(34), chr(34) * 2)}" '
                        + (
                            "BIGINT"
                            if all(r[idx] is None or (isinstance(r[idx], int) and not isinstance(r[idx], bool)) for r in fetched_all)
                            else "DOUBLE"
                            if all(r[idx] is None or isinstance(r[idx], (int, float)) and not isinstance(r[idx], bool) for r in fetched_all)
                            else "BOOLEAN"
                            if all(r[idx] is None or isinstance(r[idx], bool) for r in fetched_all)
                            else "VARCHAR"
                        )
                        for idx, col in enumerate(columns)
                    )
                    export_duck.execute(f"CREATE TEMP TABLE _dp_out ({col_ddl})")
                    if fetched_all:
                        ph = ", ".join("?" for _ in columns)
                        norm_rows = [
                            tuple(
                                v.hex() if isinstance(v, (bytes, bytearray, memoryview)) else v
                                for v in r
                            )
                            for r in fetched_all
                        ]
                        export_duck.executemany(f"INSERT INTO _dp_out VALUES ({ph})", norm_rows)
                else:
                    export_duck.execute("CREATE TEMP TABLE _dp_out (empty VARCHAR)")
                export_duck.execute(f"COPY _dp_out TO '{escaped_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            finally:
                export_duck.close()
            tighten_db_permissions(pq_path)
            parquet_info = {
                "filename": pq_path.name,
                "path": str(pq_path),
                "size_bytes": pq_path.stat().st_size,
            }
        rows_json = [
            [
                f"<{len(v)} bayt BLOB>" if isinstance(v, (bytes, bytearray, memoryview)) else v
                for v in row
            ]
            for row in fetched[:limit]
        ]

        return {
            "engine": f"DuckDB {duckdb.__version__} (In-Memory Columnar OLAP)",
            "mounted_schemas": mounted_schemas,
            "columns": columns,
            "rows": rows_json,
            "row_count": len(rows_json),
            "truncated": truncated,
            "parquet_export": parquet_info,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    finally:
        duck.close()


def list_parquet_exports(data_dir: str | Path) -> dict[str, Any]:
    root = Path(data_dir).expanduser().resolve()
    out_dir = root / "analytics-exports"
    files = []
    if out_dir.is_dir():
        for f in sorted(out_dir.glob("*.parquet"), reverse=True):
            if f.is_file() and not f.is_symlink():
                files.append({"filename": f.name, "size_bytes": f.stat().st_size, "modified": int(f.stat().st_mtime)})
    return {"exports_dir": str(out_dir), "count": len(files), "exports": files}
