"""SQL JOIN & Non-Numeric List Guard, Multi-DB Relational Auditor, and Reversible Repair Engine.

Catches silent SQLite type-affinity traps across JOINs, IN (...) lists, numeric columns, and NOT IN subqueries:
1. Non-numeric items inside numeric or mixed lists (e.g. `WHERE id IN (1, 2, 'abc')`, `[10, 'bozuk']`, CSV `'1,2,3'`).
2. Storage-class mismatches in JOIN keys (`101` integer vs `'101'` text -> SQLite silently drops matching rows).
3. Non-numeric strings stored inside non-STRICT `INTEGER` / `REAL` / `NUMERIC` columns.
4. Nullable `NOT IN (SELECT ...)` three-valued logic trap (a single `NULL` makes `NOT IN` return 0 rows).
5. Orphan child rows across explicit `FOREIGN KEY` and implicit `*_id` relational JOIN pairs.
6. 100% reversible repair with SHA-256 pre-snapshots, per-row pre-image journals, `dry_run` preview, and 1-click rollback.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import json
import math
import re
import sqlite3
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.sqlite_hardening import (
    atomic_backup_all,
    connect_hardened,
    discover_database_files,
    tighten_db_permissions,
)

REPAIR_ID_PATTERN = re.compile(r"sqlrep-\d{8}-\d{6}-[a-f0-9]{6}")
_INT_LITERAL_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_LITERAL_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$")
_CSV_NUMERIC_PACKED_RE = re.compile(r"^\s*[+-]?\d+(?:\s*,\s*[+-]?\d+)+\s*$")
_UUID_OR_PREFIXED_ID_RE = re.compile(
    r"^(?:[a-z][a-z0-9_]{1,15}-[a-z0-9_-]{4,64}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32,64})$",
    re.IGNORECASE,
)
_NUMERIC_METRIC_COL_RE = re.compile(
    r"(?:^|_)(?:pct|percent|amount|price|cost|margin|rate|score|total|qty|quantity|count|ms|seconds|bytes)$",
    re.IGNORECASE,
)

# Fine-tuned domain rules learned from DeepPanda's 16-DB schema:
# Optional empty-string ('') foreign keys that represent "not attached" rather than a broken orphan reference.
OPTIONAL_EMPTY_FK_COLUMNS: frozenset[str] = frozenset(
    {
        "parent_span_id",
        "parent_job_id",
        "trace_id",
        "harness_run_id",
        "active_checkpoint_id",
        "promoted_playbook_id",
        "playbook_used",
        "readme_document_id",
    }
)

# Columns whose names match another table's PK (`session_id`), but carry an independent protocol namespace
# (`a2asess-*` in `a2a_tasks.session_id` is an A2A conversation context ID, not `chat_sessions.session_id`).
EXCLUDED_IMPLICIT_JOINS: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("agent_harness.db", "a2a_tasks", "session_id"),
    }
)

# Curated cross-database logical JOIN links across `/data/*.db`
CROSS_DB_JOIN_SPECS: tuple[dict[str, str], ...] = (
    {
        "child_db": "repo_watch.db",
        "child_table": "repository_snapshot_files",
        "child_col": "document_id",
        "parent_db": "documents.db",
        "parent_table": "documents",
        "parent_col": "document_id",
    },
    {
        "child_db": "repo_watch.db",
        "child_table": "watched_repositories",
        "child_col": "readme_document_id",
        "parent_db": "documents.db",
        "parent_table": "documents",
        "parent_col": "document_id",
    },
    {
        "child_db": "poc_lab.db",
        "child_table": "poc_runs",
        "child_col": "promoted_playbook_id",
        "parent_db": "memory.db",
        "parent_table": "memory_playbooks",
        "parent_col": "playbook_id",
    },
    {
        "child_db": "agentic_core.db",
        "child_table": "agentic_goals",
        "child_col": "playbook_used",
        "parent_db": "memory.db",
        "parent_table": "memory_playbooks",
        "parent_col": "playbook_id",
    },
)


class SqlJoinListError(ValueError):
    """Raised when a strict SQL list or JOIN validation fails."""

    def __init__(self, message: str, *, diagnostics: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or {}


@dataclass
class _GuardTelemetry:
    total_queries_checked: int = 0
    total_lists_checked: int = 0
    warnings_emitted: int = 0
    total_check_ms: float = 0.0


_TELEMETRY = _GuardTelemetry()
_RECENT_EVENTS: collections.deque[dict[str, Any]] = collections.deque(maxlen=60)


def get_join_guard_telemetry() -> dict[str, Any]:
    avg_ms = (
        round(_TELEMETRY.total_check_ms / _TELEMETRY.total_queries_checked, 4)
        if _TELEMETRY.total_queries_checked
        else 0.0
    )
    return {
        "total_queries_checked": _TELEMETRY.total_queries_checked,
        "total_lists_checked": _TELEMETRY.total_lists_checked,
        "warnings_emitted": _TELEMETRY.warnings_emitted,
        "avg_overhead_ms": avg_ms,
        "recent_events": list(_RECENT_EVENTS),
    }


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def column_affinity(declared_type: str | None, column_name: str = "") -> str:
    """Return SQLite 3 type affinity ('INTEGER', 'REAL', 'NUMERIC', 'TEXT', 'BLOB')."""
    if column_name.lower() in {"rowid", "oid", "_rowid_"}:
        return "INTEGER"
    upper = (declared_type or "").strip().upper()
    if not upper:
        return "BLOB"
    if "INT" in upper:
        return "INTEGER"
    if any(tok in upper for tok in ("CHAR", "CLOB", "TEXT")):
        return "TEXT"
    if "BLOB" in upper:
        return "BLOB"
    if any(tok in upper for tok in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    return "NUMERIC"


def is_numeric_affinity(affinity: str) -> bool:
    return affinity in {"INTEGER", "REAL", "NUMERIC"}


def _classify_scalar(
    item: Any,
    *,
    strict_integer: bool = False,
    allow_numeric_strings: bool = False,
) -> tuple[str, int | float | None, str]:
    """Classify a single list item as valid_number, coercible_numeric_string, or specific non-numeric error."""
    if isinstance(item, bool):
        return ("boolean_in_numeric_list", None, f"Boolean değer ({item!r}) sayısal listede kullanılamaz.")
    if item is None:
        return ("null_in_numeric_list", None, "NULL/None değeri sayısal listede veya NOT IN içinde sessiz hata üretir.")
    if isinstance(item, int):
        return ("valid_number", item, "")
    if isinstance(item, float):
        if not math.isfinite(item):
            return ("non_finite_float", None, f"Sonlu olmayan sayı ({item!r}) SQL listesinde kullanılamaz.")
        if strict_integer and not item.is_integer():
            return ("float_in_integer_list", None, f"Tam sayı beklenen listede ondalıklı değer ({item!r}) bulundu.")
        return ("valid_number", int(item) if strict_integer and item.is_integer() else item, "")
    if isinstance(item, str):
        stripped = item.strip()
        if not stripped:
            return ("empty_string_in_numeric_list", None, "Boş metin ('') sayısal listede geçersizdir.")
        if _CSV_NUMERIC_PACKED_RE.match(stripped):
            return (
                "csv_packed_string_in_list",
                None,
                f"Virgülle birleştirilmiş tekil metin ({item!r}) SQL IN listesinde sayı eşleştirmez; ayrı elemanlara bölünmelidir.",
            )
        if _INT_LITERAL_RE.match(stripped):
            coerced_i = int(stripped)
            if allow_numeric_strings:
                return ("valid_number", coerced_i, "")
            return (
                "quoted_numeric_string",
                coerced_i,
                f"Sayısal değer metin olarak tırnaklanmış ({item!r}); JOIN/IN tip uyuşmazlığına yol açabilir.",
            )
        if _FLOAT_LITERAL_RE.match(stripped):
            coerced_f = float(stripped)
            if not math.isfinite(coerced_f):
                return ("non_finite_float", None, f"Sonlu olmayan sayı metni ({item!r}).")
            if strict_integer and not coerced_f.is_integer():
                return (
                    "float_string_in_integer_list",
                    None,
                    f"Tam sayı beklenen listede ondalıklı metin ({item!r}) bulundu.",
                )
            final_num: int | float = int(coerced_f) if strict_integer and coerced_f.is_integer() else coerced_f
            if allow_numeric_strings:
                return ("valid_number", final_num, "")
            return (
                "quoted_numeric_string",
                final_num,
                f"Ondalık sayı metin olarak verilmiş ({item!r}); sayısal tipe dönüştürülmelidir.",
            )
        return ("non_numeric_value", None, f"Sayısal olmayan liste elemanı tespit edildi: {item!r}")
    return ("unsupported_item_type", None, f"Desteklenmeyen liste eleman türü ({type(item).__name__}): {item!r}")


def inspect_list_for_non_numeric(
    values: Sequence[Any] | str,
    *,
    column_name: str = "list",
    mode: str = "strict",
    strict_integer: bool = False,
    allow_numeric_strings: bool = False,
    parse_csv_or_json: bool = False,
) -> dict[str, Any]:
    """Inspect a list (or CSV/JSON list) for non-numeric elements.

    Modes:
    - 'strict': Column is known to be numeric (`INTEGER`/`REAL`/`NUMERIC`). Every element must be numeric.
    - 'auto': Fine-tuned mode for untyped lists / JSON arrays / generic SQL `IN (...)` clauses:
      - Pure text identifier lists (`['running', 'done']`, `['doc-a1b2', 'doc-c3d4']`, UUIDs) pass cleanly (0 false positives).
      - Mixed numeric + non-numeric lists (`[1, 2, 'abc']`, `[10, '20', 'hatali']`) or CSV-packed `'1,2,3'` are caught!
    """
    _TELEMETRY.total_lists_checked += 1
    parsed_items: list[Any]
    source_kind = "sequence"

    if isinstance(values, str):
        raw_str = values.strip()
        if parse_csv_or_json:
            if raw_str.startswith("[") and raw_str.endswith("]"):
                try:
                    loaded = json.loads(raw_str)
                    if isinstance(loaded, list):
                        parsed_items = loaded
                        source_kind = "json_array"
                    else:
                        parsed_items = [values]
                except ValueError:
                    parsed_items = [part.strip() for part in raw_str.split(",")]
                    source_kind = "csv_string"
            else:
                parsed_items = [part.strip() for part in raw_str.split(",")] if raw_str else []
                source_kind = "csv_string"
        else:
            parsed_items = [values]
            source_kind = "scalar_string"
    elif isinstance(values, Sequence) and not isinstance(values, (bytes, bytearray)):
        parsed_items = list(values)
    else:
        raise SqlJoinListError(f"{column_name} geçerli bir dizi/liste olmalıdır.")

    classifications = [
        _classify_scalar(
            item,
            strict_integer=strict_integer,
            allow_numeric_strings=allow_numeric_strings or source_kind == "csv_string",
        )
        for item in parsed_items
    ]

    valid_num_count = sum(1 for kind, _, _ in classifications if kind == "valid_number")
    coercible_count = sum(1 for kind, _, _ in classifications if kind == "quoted_numeric_string")
    csv_packed_count = sum(1 for kind, _, _ in classifications if kind == "csv_packed_string_in_list")
    numeric_like_count = valid_num_count + coercible_count

    if mode == "strict":
        numeric_expected = True
    elif mode == "auto":
        # Fine-tuned rule:
        # 1. If every item is a non-numeric string (e.g. UUIDs, prefixed IDs 'trc-...', status enums), it's a legitimate text list!
        # 2. If there is at least one genuine number (int/float) mixed with non-numbers, OR >=50% numeric strings mixed with non-numeric strings, OR a CSV-packed number string -> flag!
        total = len(parsed_items)
        if total == 0:
            numeric_expected = False
        elif (
            csv_packed_count > 0
            or (valid_num_count > 0 and valid_num_count < total)
            or (coercible_count >= 2 and numeric_like_count < total and (numeric_like_count / total) >= 0.6)
        ):
            # Fine-tuned threshold:
            # - Any native int/float mixed with non-numbers (`[1, 'bozuk']` or CSV `'10, bozuk'`) -> caught!
            # - Pure string arrays require >=2 numeric strings and >=60% ratio (`['10', '20', 'bozuk']`) so 2-item string tag lists
            #   like `['admin', '2026']` or `['v1', '100']` never trigger false positives!
            numeric_expected = True
        else:
            numeric_expected = False
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    invalid_items: list[dict[str, Any]] = []
    coercible_items: list[dict[str, Any]] = []
    clean_numbers: list[int | float] = []

    if numeric_expected:
        for idx, (raw_val, (kind, coerced, reason)) in enumerate(zip(parsed_items, classifications, strict=True)):
            if kind == "valid_number" and coerced is not None:
                clean_numbers.append(coerced)
            elif kind == "quoted_numeric_string" and coerced is not None:
                coercible_items.append(
                    {"index": idx, "value": raw_val, "coerced_value": coerced, "issue": kind, "message": reason}
                )
                clean_numbers.append(coerced)
            else:
                # Special detail if someone put a prefixed ID like 'doc-123' inside a numeric ID list
                extra = ""
                if isinstance(raw_val, str) and _UUID_OR_PREFIXED_ID_RE.match(raw_val.strip()):
                    extra = " (Metin tabanlı UUID/önekli kimlik sayısal sütun/liste ile karıştırılmış.)"
                invalid_items.append(
                    {
                        "index": idx,
                        "value": raw_val,
                        "type": type(raw_val).__name__,
                        "issue": kind,
                        "message": reason + extra,
                    }
                )

    has_hard_errors = len(invalid_items) > 0
    has_type_warnings = len(coercible_items) > 0 and not allow_numeric_strings
    if has_hard_errors or has_type_warnings:
        _TELEMETRY.warnings_emitted += 1

    return {
        "column": column_name,
        "mode": mode,
        "source_kind": source_kind,
        "total_items": len(parsed_items),
        "numeric_expected": numeric_expected,
        "valid": not has_hard_errors and not has_type_warnings,
        "hard_error": has_hard_errors,
        "invalid_count": len(invalid_items),
        "coercible_string_count": len(coercible_items),
        "invalid_items": invalid_items,
        "coercible_items": coercible_items,
        "normalized_numbers": clean_numbers if numeric_expected else [],
    }


def build_safe_numeric_in_clause(
    column_expr: str,
    values: Sequence[Any] | str,
    *,
    strict_integer: bool = True,
    coerce_numeric_strings: bool = False,
) -> tuple[str, tuple[int | float, ...], dict[str, Any]]:
    """Validate a numeric list and build a safe parameterized SQL `col IN (?, ...)` fragment."""
    report = inspect_list_for_non_numeric(
        values,
        column_name=column_expr,
        mode="strict",
        strict_integer=strict_integer,
        allow_numeric_strings=coerce_numeric_strings,
        parse_csv_or_json=isinstance(values, str),
    )
    if report["hard_error"] or (report["coercible_string_count"] > 0 and not coerce_numeric_strings):
        bad_preview = ", ".join(repr(item["value"]) for item in (report["invalid_items"] + report["coercible_items"])[:5])
        raise SqlJoinListError(
            f"SQL sayısal liste doğrulama hatası ({column_expr}): sayısal olmayan elemanlar yakalandı [{bad_preview}].",
            diagnostics=report,
        )
    nums = tuple(report["normalized_numbers"])
    if not nums:
        return ("1 = 0", (), report)
    placeholders = ", ".join("?" for _ in nums)
    return (f"{column_expr} IN ({placeholders})", nums, report)


def _strip_comments_and_extract_strings(sql: str) -> tuple[str, list[str]]:
    """Replace SQL single-quoted strings with `__SQLSTR_i__` and strip `--` / `/* */` comments."""
    strings: list[str] = []
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            nl = sql.find("\n", i + 2)
            if nl == -1:
                break
            out.append(" ")
            i = nl + 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
            continue
        if ch == "'":
            j = i + 1
            buf: list[str] = []
            while j < n:
                if sql[j] == "'" and j + 1 < n and sql[j + 1] == "'":
                    buf.append("'")
                    j += 2
                elif sql[j] == "'":
                    j += 1
                    break
                else:
                    buf.append(sql[j])
                    j += 1
            idx = len(strings)
            strings.append("".join(buf))
            out.append(f"__SQLSTR_{idx}__")
            i = j
            continue
        if ch == '"':
            j = i + 1
            while j < n:
                if sql[j] == '"' and j + 1 < n and sql[j + 1] == '"':
                    j += 2
                elif sql[j] == '"':
                    j += 1
                    break
                else:
                    j += 1
            out.append(sql[i:j])
            i = j
            continue
        out.append(ch)
        i += 1
    return ("".join(out), strings)


def _unquote_ident(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1].replace('""', '"')
    if len(s) >= 2 and s[0] == "`" and s[-1] == "`":
        return s[1:-1]
    return s


_SQL_RESERVED = frozenset(
    {
        "ON",
        "USING",
        "WHERE",
        "GROUP",
        "ORDER",
        "LIMIT",
        "LEFT",
        "INNER",
        "RIGHT",
        "FULL",
        "CROSS",
        "NATURAL",
        "JOIN",
        "OUTER",
        "SET",
        "VALUES",
        "UNION",
        "EXCEPT",
        "INTERSECT",
        "HAVING",
        "AS",
    }
)


_SCHEMA_CACHE: collections.OrderedDict[tuple[str, int], dict[str, dict[str, dict[str, Any]]]] = (
    collections.OrderedDict()
)


def _load_schema_map(connection: sqlite3.Connection) -> dict[str, dict[str, dict[str, Any]]]:
    """Return `{table_lower: {col_lower: {name, table, type, affinity, not_null, pk}}}` with `PRAGMA schema_version` caching."""
    cache_key: tuple[str, int] | None = None
    with contextlib.suppress(sqlite3.Error):
        db_list = connection.execute("PRAGMA database_list").fetchone()
        db_file = str(db_list[2]) if db_list and len(db_list) > 2 else ""
        if db_file and db_file != ":memory:":
            sver = int(connection.execute("PRAGMA schema_version").fetchone()[0])
            cache_key = (db_file, sver)
            cached = _SCHEMA_CACHE.get(cache_key)
            if cached is not None:
                _SCHEMA_CACHE.move_to_end(cache_key)
                return cached

    schema: dict[str, dict[str, dict[str, Any]]] = {}
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    for tbl in tables:
        col_map: dict[str, dict[str, Any]] = {}
        with contextlib.suppress(sqlite3.Error):
            for cid, cname, ctype, notnull, dflt, pk in connection.execute(f"PRAGMA table_info({_quote_ident(tbl)})"):
                col_map[cname.lower()] = {
                    "cid": cid,
                    "name": cname,
                    "table": tbl,
                    "type": ctype or "",
                    "affinity": column_affinity(ctype, cname),
                    "not_null": bool(notnull) or bool(pk),
                    "pk": int(pk),
                    "default": dflt,
                }
        col_map["rowid"] = {
            "cid": -1,
            "name": "rowid",
            "table": tbl,
            "type": "INTEGER",
            "affinity": "INTEGER",
            "not_null": True,
            "pk": 1,
            "default": None,
        }
        schema[tbl.lower()] = col_map
    if cache_key is not None:
        _SCHEMA_CACHE[cache_key] = schema
        if len(_SCHEMA_CACHE) > 64:
            _SCHEMA_CACHE.popitem(last=False)
    return schema


def _extract_alias_map(masked_sql: str, schema: dict[str, dict[str, dict[str, Any]]]) -> dict[str, str]:
    """Map table aliases (and table names themselves) to lowercase real table names."""
    alias_map: dict[str, str] = {}
    ident_pat = r'(?:"[^"]+"|`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)'
    pattern = re.compile(
        rf"\b(?:FROM|JOIN|UPDATE|INTO)\s+({ident_pat})(?:\s+(?:AS\s+)?({ident_pat}))?",
        re.IGNORECASE,
    )
    for m in pattern.finditer(masked_sql):
        tbl = _unquote_ident(m.group(1)).lower()
        if tbl not in schema:
            continue
        alias_map[tbl] = tbl
        raw_alias = m.group(2)
        if raw_alias:
            cand = _unquote_ident(raw_alias)
            if cand.upper() not in _SQL_RESERVED:
                alias_map[cand.lower()] = tbl
    return alias_map


def _resolve_column_meta(
    expr: str,
    alias_map: dict[str, str],
    schema: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    cleaned = expr.strip()
    if "." in cleaned:
        parts = [ _unquote_ident(p) for p in cleaned.split(".", 1) ]
        tbl_key = alias_map.get(parts[0].lower(), parts[0].lower())
        cols = schema.get(tbl_key)
        if cols:
            return cols.get(parts[1].lower())
        return None
    col_key = _unquote_ident(cleaned).lower()
    matches = []
    for tbl_key in set(alias_map.values()):
        cols = schema.get(tbl_key, {})
        if col_key in cols:
            matches.append(cols[col_key])
    if len(matches) == 1:
        return matches[0]
    return None


def _extract_balanced_parens(text: str, open_pos: int) -> tuple[str, int] | None:
    if open_pos >= len(text) or text[open_pos] != "(":
        return None
    depth = 0
    for idx in range(open_pos, len(text)):
        if text[idx] == "(":
            depth += 1
        elif text[idx] == ")":
            depth -= 1
            if depth == 0:
                return (text[open_pos + 1 : idx], idx)
    return None


def _split_top_level_commas(content: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in content:
        if ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def analyze_sql_query_safety(
    connection: sqlite3.Connection,
    sql: str,
    params: Sequence[Any] | dict[str, Any] = (),
    *,
    run_live_join_probe: bool = True,
    context_label: str = "",
) -> dict[str, Any]:
    """Analyze a SQL query's `JOIN`s, `IN (...)` lists, and `NOT IN` subqueries for silent SQLite bugs."""
    started = time.perf_counter()
    _TELEMETRY.total_queries_checked += 1
    masked_sql, extracted_strings = _strip_comments_and_extract_strings(sql)
    schema = _load_schema_map(connection)
    alias_map = _extract_alias_map(masked_sql, schema)
    seq_params = list(params) if isinstance(params, Sequence) and not isinstance(params, (str, bytes)) else []

    # Map every `?` position in masked_sql to its parameter index
    qmark_positions = [m.start() for m in re.finditer(r"\?", masked_sql)]
    pos_to_param_idx = {pos: idx for idx, pos in enumerate(qmark_positions)}

    warnings: list[dict[str, Any]] = []
    checked_joins: list[dict[str, Any]] = []
    checked_in_lists: list[dict[str, Any]] = []

    # 1. Inspect all `[NOT] IN (...)` clauses (both in WHERE and inside JOIN ON!)
    in_pat = re.compile(
        r'((?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*)(?:\s*\.\s*(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*))?)\s+(NOT\s+)?IN\s*\(',
        re.IGNORECASE,
    )
    for m in in_pat.finditer(masked_sql):
        lhs_expr = m.group(1).strip()
        if lhs_expr.upper() in _SQL_RESERVED:
            continue
        is_not_in = bool(m.group(2))
        open_paren = m.end() - 1
        extracted = _extract_balanced_parens(masked_sql, open_paren)
        if extracted is None:
            continue
        inner, _close_paren = extracted
        lhs_meta = _resolve_column_meta(lhs_expr, alias_map, schema)
        lhs_affinity = lhs_meta["affinity"] if lhs_meta else column_affinity("", lhs_expr)
        lhs_is_numeric = is_numeric_affinity(lhs_affinity)

        if re.match(r"^\s*SELECT\b", inner, re.IGNORECASE):
            # Subquery inside IN / NOT IN
            sub_aliases = _extract_alias_map(inner, schema)
            sel_m = re.match(
                r"^\s*SELECT\s+(?:DISTINCT\s+)?((?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_]*)(?:\s*\.\s*(?:\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_]*))?)",
                inner,
                re.IGNORECASE,
            )
            sub_col_meta = _resolve_column_meta(sel_m.group(1), sub_aliases, schema) if sel_m else None
            if lhs_meta and sub_col_meta and lhs_meta["affinity"] != sub_col_meta["affinity"]:
                warnings.append(
                    {
                        "code": "in_subquery_affinity_mismatch",
                        "severity": "high",
                        "column": lhs_expr,
                        "message": (
                            f"`{lhs_expr}` ({lhs_meta['affinity']}) ile alt sorgu sütunu "
                            f"`{sub_col_meta['table']}.{sub_col_meta['name']}` ({sub_col_meta['affinity']}) tip afinitesi uyuşmuyor."
                        ),
                    }
                )
            if is_not_in and sub_col_meta and not sub_col_meta["not_null"]:
                has_is_not_null = bool(re.search(r"\bIS\s+NOT\s+NULL\b", inner, re.IGNORECASE))
                if not has_is_not_null:
                    null_rows = 0
                    if run_live_join_probe:
                        with contextlib.suppress(sqlite3.Error):
                            qt = _quote_ident(sub_col_meta["table"])
                            qc = _quote_ident(sub_col_meta["name"])
                            null_rows = int(
                                connection.execute(f"SELECT COUNT(*) FROM {qt} WHERE {qc} IS NULL").fetchone()[0]
                            )
                    warnings.append(
                        {
                            "code": "not_in_nullable_subquery_trap",
                            "severity": "critical" if null_rows > 0 else "medium",
                            "column": lhs_expr,
                            "subquery_table": sub_col_meta["table"],
                            "subquery_column": sub_col_meta["name"],
                            "live_null_count": null_rows,
                            "message": (
                                f"`{lhs_expr} NOT IN (SELECT {sub_col_meta['name']} FROM {sub_col_meta['table']})` "
                                f"NULL tuzağına açık! Alt tabloda {null_rows} NULL kayıt var; tek bir NULL bile tüm sonucu 0 satıra düşürür. "
                                "`NOT EXISTS` veya `WHERE col IS NOT NULL` kullanın."
                            ),
                        }
                    )
            checked_in_lists.append(
                {
                    "column": lhs_expr,
                    "affinity": lhs_affinity,
                    "kind": "subquery",
                    "not_in": is_not_in,
                }
            )
            continue

        # Value list inside IN (...)
        raw_tokens = _split_top_level_commas(inner)
        resolved_values: list[Any] = []
        cursor_search = open_paren + 1
        for tok in raw_tokens:
            tok_s = tok.strip()
            str_m = re.fullmatch(r"__SQLSTR_(\d+)__", tok_s)
            if str_m:
                resolved_values.append(extracted_strings[int(str_m.group(1))])
            elif tok_s == "?":
                qpos = masked_sql.find("?", cursor_search)
                if qpos != -1:
                    cursor_search = qpos + 1
                    pidx = pos_to_param_idx.get(qpos)
                    if pidx is not None and pidx < len(seq_params):
                        resolved_values.append(seq_params[pidx])
            elif tok_s.upper() == "NULL":
                resolved_values.append(None)
            elif _INT_LITERAL_RE.match(tok_s):
                resolved_values.append(int(tok_s))
            elif _FLOAT_LITERAL_RE.match(tok_s):
                resolved_values.append(float(tok_s))
            else:
                resolved_values.append(tok_s)

        mode = "strict" if lhs_is_numeric else "auto"
        list_report = inspect_list_for_non_numeric(
            resolved_values,
            column_name=lhs_expr,
            mode=mode,
            strict_integer=(lhs_affinity == "INTEGER"),
            allow_numeric_strings=False,
        )
        checked_in_lists.append(
            {
                "column": lhs_expr,
                "affinity": lhs_affinity,
                "kind": "value_list",
                "not_in": is_not_in,
                "report": list_report,
            }
        )

        if is_not_in and any(v is None for v in resolved_values):
            warnings.append(
                {
                    "code": "null_in_not_in_list",
                    "severity": "critical",
                    "column": lhs_expr,
                    "message": f"`{lhs_expr} NOT IN (..., NULL)` ifadesi SQL 3-değerli mantığı nedeniyle her zaman 0 satır döndürür!",
                }
            )

        if list_report["hard_error"]:
            bad_vals = [item["value"] for item in list_report["invalid_items"]]
            warnings.append(
                {
                    "code": "non_numeric_items_in_sql_list",
                    "severity": "high",
                    "column": lhs_expr,
                    "column_affinity": lhs_affinity,
                    "invalid_items": list_report["invalid_items"],
                    "normalized_numbers": list_report["normalized_numbers"],
                    "message": (
                        f"`{lhs_expr} IN (...)` listesinde sayısal olmayan elemanlar yakalandı: {bad_vals!r}. "
                        f"(Beklenen afinite: {lhs_affinity}, geçerli sayılar: {list_report['normalized_numbers']})"
                    ),
                }
            )
        elif list_report["coercible_string_count"] > 0:
            quoted_vals = [item["value"] for item in list_report["coercible_items"]]
            warnings.append(
                {
                    "code": "quoted_numbers_in_numeric_list",
                    "severity": "medium",
                    "column": lhs_expr,
                    "column_affinity": lhs_affinity,
                    "coercible_items": list_report["coercible_items"],
                    "message": (
                        f"`{lhs_expr} IN (...)` sayısal sütununda metin tırnaklı sayılar var: {quoted_vals!r}. "
                        "Doğrudan sayısal parametre kullanılması önerilir."
                    ),
                }
            )

    # 2. Inspect all `JOIN` clauses
    ident_pat = r'(?:"[^"]+"|`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)'
    join_pat = re.compile(
        rf"\b((?:LEFT|RIGHT|FULL|INNER|CROSS|NATURAL)(?:\s+OUTER)?\s+)?JOIN\s+({ident_pat})(?:\s+(?:AS\s+)?({ident_pat}))?(.*?)(?=\b(?:LEFT|RIGHT|FULL|INNER|CROSS|NATURAL)\b\s+(?:OUTER\s+)?JOIN\b|\bJOIN\b|\bWHERE\b|\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|\bUNION\b|;|$)",
        re.IGNORECASE | re.DOTALL,
    )
    for jm in join_pat.finditer(masked_sql):
        join_kind = " ".join((jm.group(1) or "INNER").upper().split())
        raw_tbl = _unquote_ident(jm.group(2))
        raw_alias = _unquote_ident(jm.group(3)) if jm.group(3) else ""
        clause_tail = jm.group(4) or ""
        if raw_alias.upper() in _SQL_RESERVED:
            clause_tail = f"{raw_alias} {clause_tail}"
            raw_alias = ""

        has_on = bool(re.search(r"\bON\b", clause_tail, re.IGNORECASE))
        has_using = bool(re.search(r"\bUSING\s*\(", clause_tail, re.IGNORECASE))
        join_entry: dict[str, Any] = {
            "join_type": join_kind,
            "table": raw_tbl,
            "alias": raw_alias or raw_tbl,
            "has_condition": has_on or has_using or ("CROSS" in join_kind) or ("NATURAL" in join_kind),
            "pairs": [],
        }

        if not join_entry["has_condition"]:
            warnings.append(
                {
                    "code": "join_missing_on_clause",
                    "severity": "high",
                    "table": raw_tbl,
                    "message": f"`JOIN {raw_tbl}` için `ON` veya `USING` koşulu yok; istenmeyen Kartezyen çarpım oluşur.",
                }
            )

        # Extract equality pairs `a.col1 = b.col2` inside ON
        eq_pat = re.compile(
            rf"({ident_pat}\s*\.\s*{ident_pat})\s*=\s*({ident_pat}\s*\.\s*{ident_pat})",
            re.IGNORECASE,
        )
        pairs_to_check: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for eqm in eq_pat.finditer(clause_tail):
            left_meta = _resolve_column_meta(eqm.group(1), alias_map, schema)
            right_meta = _resolve_column_meta(eqm.group(2), alias_map, schema)
            if left_meta and right_meta:
                pairs_to_check.append((left_meta, right_meta))

        using_m = re.search(r"\bUSING\s*\(([^)]+)\)", clause_tail, re.IGNORECASE)
        if using_m and raw_tbl.lower() in schema:
            right_cols = schema[raw_tbl.lower()]
            for ucol_raw in using_m.group(1).split(","):
                ucol = _unquote_ident(ucol_raw).lower()
                if ucol in right_cols:
                    for other_tbl in set(alias_map.values()):
                        if other_tbl != raw_tbl.lower() and ucol in schema.get(other_tbl, {}):
                            pairs_to_check.append((schema[other_tbl][ucol], right_cols[ucol]))

        for lmeta, rmeta in pairs_to_check:
            pair_info: dict[str, Any] = {
                "left": f"{lmeta['table']}.{lmeta['name']}",
                "left_affinity": lmeta["affinity"],
                "right": f"{rmeta['table']}.{rmeta['name']}",
                "right_affinity": rmeta["affinity"],
            }
            if lmeta["affinity"] != rmeta["affinity"]:
                warnings.append(
                    {
                        "code": "join_column_affinity_mismatch",
                        "severity": "high",
                        "left": pair_info["left"],
                        "right": pair_info["right"],
                        "left_affinity": lmeta["affinity"],
                        "right_affinity": rmeta["affinity"],
                        "message": (
                            f"JOIN sütun tip uyuşmazlığı: `{pair_info['left']}` ({lmeta['affinity']}) = "
                            f"`{pair_info['right']}` ({rmeta['affinity']}). SQLite `123 = '123'` eşleşmesini sessizce düşürebilir!"
                        ),
                    }
                )

            if run_live_join_probe and lmeta["table"] != rmeta["table"]:
                lt, lc = _quote_ident(lmeta["table"]), _quote_ident(lmeta["name"])
                rt, rc = _quote_ident(rmeta["table"]), _quote_ident(rmeta["name"])
                with contextlib.suppress(sqlite3.Error):
                    # Check 1: Non-numeric values inside numeric JOIN columns
                    for side_meta, qt, qc in ((lmeta, lt, lc), (rmeta, rt, rc)):
                        if is_numeric_affinity(side_meta["affinity"]):
                            bad_rows = connection.execute(
                                f"SELECT rowid, {qc}, typeof({qc}) FROM {qt} "
                                f"WHERE {qc} IS NOT NULL AND typeof({qc}) NOT IN ('integer', 'real') LIMIT 5"
                            ).fetchall()
                            if bad_rows:
                                warnings.append(
                                    {
                                        "code": "non_numeric_value_in_join_column",
                                        "severity": "critical",
                                        "table": side_meta["table"],
                                        "column": side_meta["name"],
                                        "samples": [
                                            {"rowid": r[0], "value": r[1], "typeof": r[2]} for r in bad_rows
                                        ],
                                        "message": (
                                            f"JOIN sütunu `{side_meta['table']}.{side_meta['name']}` ({side_meta['affinity']}) "
                                            f"içinde sayısal olmayan metin kayıtları bulundu: {[r[1] for r in bad_rows]!r}!"
                                        ),
                                    }
                                )

                    # Check 2: Silent type/whitespace drop in real table JOIN (`TRIM(CAST AS TEXT)` matches, raw `=` fails!)
                    type_drops = connection.execute(
                        f"SELECT l.{lc}, typeof(l.{lc}), r.{rc}, typeof(r.{rc}) "
                        f"FROM {lt} l JOIN {rt} r "
                        f"ON TRIM(CAST(l.{lc} AS TEXT)) = TRIM(CAST(r.{rc} AS TEXT)) "
                        f"WHERE l.{lc} IS NOT NULL AND r.{rc} IS NOT NULL AND NOT (l.{lc} = r.{rc}) LIMIT 5"
                    ).fetchall()
                    if type_drops:
                        pair_info["silent_type_drops"] = len(type_drops)
                        warnings.append(
                            {
                                "code": "join_silent_type_drop",
                                "severity": "critical",
                                "left": pair_info["left"],
                                "right": pair_info["right"],
                                "samples": [
                                    {
                                        "left_val": r[0],
                                        "left_typeof": r[1],
                                        "right_val": r[2],
                                        "right_typeof": r[3],
                                    }
                                    for r in type_drops
                                ],
                                "message": (
                                    f"Sessiz JOIN veri kaybı yakalandı! `{pair_info['left']}` ({type_drops[0][1]}={type_drops[0][0]!r}) "
                                    f"ile `{pair_info['right']}` ({type_drops[0][3]}={type_drops[0][2]!r}) metin olarak aynı olduğu halde "
                                    "tip farkı yüzünden JOIN dışında kalıyor!"
                                ),
                            }
                        )
            join_entry["pairs"].append(pair_info)
        checked_joins.append(join_entry)

    # 3. Inspect `VALUES (...), (...)` CTE / inline table lists (often joined via `WITH ids(x) AS (VALUES ...)`!)
    for vm in re.finditer(r"\bVALUES\s*(\([^;]+)", masked_sql, re.IGNORECASE):
        tail = vm.group(1)
        tuples_vals: list[list[Any]] = []
        pos = 0
        while pos < len(tail):
            while pos < len(tail) and tail[pos].isspace():
                pos += 1
            if pos >= len(tail) or tail[pos] != "(":
                break
            tup = _extract_balanced_parens(tail, pos)
            if tup is None:
                break
            inner_t, close_idx = tup
            row_items: list[Any] = []
            for raw_tok in _split_top_level_commas(inner_t):
                ts = raw_tok.strip()
                sm = re.fullmatch(r"__SQLSTR_(\d+)__", ts)
                if sm:
                    row_items.append(extracted_strings[int(sm.group(1))])
                elif ts.upper() == "NULL":
                    row_items.append(None)
                elif _INT_LITERAL_RE.match(ts):
                    row_items.append(int(ts))
                elif _FLOAT_LITERAL_RE.match(ts):
                    row_items.append(float(ts))
                else:
                    row_items.append(ts)
            tuples_vals.append(row_items)
            pos = close_idx + 1
            while pos < len(tail) and tail[pos].isspace():
                pos += 1
            if pos < len(tail) and tail[pos] == ",":
                pos += 1
            else:
                break
        if len(tuples_vals) >= 2 and len({len(r) for r in tuples_vals}) == 1:
            col_cnt = len(tuples_vals[0])
            for cidx in range(col_cnt):
                col_slice = [r[cidx] for r in tuples_vals]
                vrep = inspect_list_for_non_numeric(col_slice, column_name=f"VALUES.col_{cidx + 1}", mode="auto")
                if vrep["hard_error"]:
                    bad_v = [it["value"] for it in vrep["invalid_items"]]
                    warnings.append(
                        {
                            "code": "non_numeric_items_in_values_cte_list",
                            "severity": "high",
                            "column": f"VALUES.col_{cidx + 1}",
                            "invalid_items": vrep["invalid_items"],
                            "message": (
                                f"`VALUES (...)` tablo listesinin {cidx + 1}. sütununda sayısal olmayan elemanlar yakalandı: {bad_v!r}!"
                            ),
                        }
                    )

    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    _TELEMETRY.total_check_ms += elapsed_ms
    if warnings:
        _TELEMETRY.warnings_emitted += len(warnings)
        _RECENT_EVENTS.append(
            {
                "context": context_label or "sql_query",
                "warning_count": len(warnings),
                "codes": [w["code"] for w in warnings],
                "elapsed_ms": elapsed_ms,
                "ts": round(time.time(), 2),
            }
        )

    return {
        "safe": len(warnings) == 0,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checked_joins": checked_joins,
        "checked_in_lists": checked_in_lists,
        "analysis_ms": elapsed_ms,
    }


def execute_guarded_join_query(
    connection: sqlite3.Connection,
    sql: str,
    params: Sequence[Any] = (),
    *,
    context_label: str = "",
    run_live_join_probe: bool = False,
    strict: bool = False,
) -> tuple[list[Any], dict[str, Any]]:
    """Execute a codebase JOIN query while validating its JOIN & IN list safety."""
    diagnostics = analyze_sql_query_safety(
        connection,
        sql,
        params,
        run_live_join_probe=run_live_join_probe,
        context_label=context_label,
    )
    if strict and not diagnostics["safe"]:
        first_msg = diagnostics["warnings"][0]["message"]
        raise SqlJoinListError(first_msg, diagnostics=diagnostics)
    rows = connection.execute(sql, tuple(params)).fetchall()
    return rows, diagnostics


def _discover_join_edges(
    db_name: str,
    schema: dict[str, dict[str, dict[str, Any]]],
    connection: sqlite3.Connection,
) -> list[dict[str, Any]]:
    """Discover both explicit `FOREIGN KEY` edges and implicit `*_id` / PK relational JOIN pairs in a DB."""
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...], str, tuple[str, ...]]] = set()

    # 1. Explicit PRAGMA foreign_key_list (supports composite keys like legacy_memory_chunks)
    for cols in schema.values():
        real_tbl = next(iter(cols.values()))["table"]
        grouped: dict[int, list[tuple[int, str, str, str]]] = collections.defaultdict(list)
        with contextlib.suppress(sqlite3.Error):
            for row in connection.execute(f"PRAGMA foreign_key_list({_quote_ident(real_tbl)})").fetchall():
                # (id, seq, table, from, to, on_update, on_delete, match)
                grouped[int(row[0])].append((int(row[1]), str(row[2]), str(row[3]), str(row[4])))
        for fk_items in grouped.values():
            fk_items.sort(key=lambda x: x[0])
            parent_tbl = fk_items[0][1]
            if parent_tbl.lower() not in schema:
                continue
            from_cols = tuple(item[2] for item in fk_items)
            to_cols = tuple(
                item[3] if item[3] else next((c["name"] for c in schema[parent_tbl.lower()].values() if c["pk"] == 1), item[2])
                for item in fk_items
            )
            sig = (real_tbl.lower(), tuple(c.lower() for c in from_cols), parent_tbl.lower(), tuple(c.lower() for c in to_cols))
            if sig not in seen:
                seen.add(sig)
                edges.append(
                    {
                        "source": "explicit_fk",
                        "child_table": real_tbl,
                        "child_cols": list(from_cols),
                        "parent_table": schema[parent_tbl.lower()][to_cols[0].lower()]["table"],
                        "parent_cols": list(to_cols),
                    }
                )

    # 2. Implicit single-column `*_id` (or exact PK name like `repository`) relational pairs
    single_pk_tables: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for cols in schema.values():
        real_tbl = next(iter(cols.values()))["table"]
        pk_cols = [c for c in cols.values() if c["pk"] > 0 and c["name"] != "rowid"]
        if len(pk_cols) == 1:
            pk_name = pk_cols[0]["name"]
            if pk_name.endswith("_id") or pk_name in {"repository"}:
                single_pk_tables[pk_name.lower()].append((real_tbl, pk_name))

    # Specific aliases like `parent_span_id -> agent_spans.span_id`, `active_checkpoint_id -> hitl_checkpoints.checkpoint_id`
    alias_fk_targets: dict[str, tuple[str, str]] = {
        "parent_span_id": ("agent_spans", "span_id"),
        "active_checkpoint_id": ("hitl_checkpoints", "checkpoint_id"),
        "user_email": ("saas_users", "email"),
    }

    for cols in schema.values():
        real_tbl = next(iter(cols.values()))["table"]
        for col_lower, cmeta in cols.items():
            if col_lower == "rowid" or cmeta["pk"] == 1 and len([c for c in cols.values() if c["pk"] > 0 and c["name"] != "rowid"]) == 1:
                continue
            cname = cmeta["name"]
            if (db_name, real_tbl, cname) in EXCLUDED_IMPLICIT_JOINS:
                continue

            candidates: list[tuple[str, str]] = []
            if col_lower in single_pk_tables:
                candidates.extend(single_pk_tables[col_lower])
            elif col_lower in alias_fk_targets:
                ptbl, pcol = alias_fk_targets[col_lower]
                if ptbl.lower() in schema and pcol.lower() in schema[ptbl.lower()]:
                    candidates.append((schema[ptbl.lower()][pcol.lower()]["table"], pcol))

            for parent_tbl, parent_col in candidates:
                if parent_tbl.lower() == real_tbl.lower() and parent_col.lower() == cname.lower():
                    continue
                sig = (real_tbl.lower(), (cname.lower(),), parent_tbl.lower(), (parent_col.lower(),))
                if sig not in seen:
                    seen.add(sig)
                    edges.append(
                        {
                            "source": "implicit_join_key",
                            "child_table": real_tbl,
                            "child_cols": [cname],
                            "parent_table": parent_tbl,
                            "parent_cols": [parent_col],
                        }
                    )
    return edges


def audit_database_joins_and_lists(db_path: str | Path) -> dict[str, Any]:
    """Audit one SQLite database for numeric column corruptions, mixed JSON lists, and JOIN anomalies."""
    path = Path(db_path).expanduser().resolve()
    started = time.perf_counter()
    anomalies: list[dict[str, Any]] = []
    advisories: list[dict[str, Any]] = []

    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5.0)
    try:
        conn.execute("PRAGMA query_only = ON")
        schema = _load_schema_map(conn)
        edges = _discover_join_edges(path.name, schema, conn)

        # Pass 1: Numeric column storage-class & non-numeric value scan + JSON list scan + TEXT numeric-metric advisory
        for _tbl_lower, cols in sorted(schema.items()):
            real_tbl = next(iter(cols.values()))["table"]
            qt = _quote_ident(real_tbl)
            for col_lower, cmeta in cols.items():
                if col_lower == "rowid":
                    continue
                cname = cmeta["name"]
                qc = _quote_ident(cname)
                aff = cmeta["affinity"]

                if is_numeric_affinity(aff):
                    bad_rows = conn.execute(
                        f"SELECT rowid, {qc}, typeof({qc}) FROM {qt} "
                        f"WHERE {qc} IS NOT NULL AND typeof({qc}) NOT IN ('integer', 'real') LIMIT 50"
                    ).fetchall()
                    if bad_rows:
                        total_bad = int(
                            conn.execute(
                                f"SELECT COUNT(*) FROM {qt} "
                                f"WHERE {qc} IS NOT NULL AND typeof({qc}) NOT IN ('integer', 'real')"
                            ).fetchone()[0]
                        )
                        coercible_samples = []
                        corrupt_samples = []
                        for rid, val, tname in bad_rows:
                            kind, coerced, _msg = _classify_scalar(
                                val,
                                strict_integer=(aff == "INTEGER"),
                                allow_numeric_strings=False,
                            )
                            sample = {"rowid": rid, "value": val, "typeof": tname}
                            if kind == "quoted_numeric_string" and coerced is not None:
                                sample["coerced"] = coerced
                                coercible_samples.append(sample)
                            else:
                                corrupt_samples.append(sample)

                        if coercible_samples:
                            anomalies.append(
                                {
                                    "database": path.name,
                                    "category": "coercible_numeric_text_in_column",
                                    "severity": "medium",
                                    "repairable": True,
                                    "repair_strategy": "coerce_to_numeric",
                                    "table": real_tbl,
                                    "column": cname,
                                    "declared_type": cmeta["type"],
                                    "affinity": aff,
                                    "count": len(coercible_samples),
                                    "total_non_numeric_storage": total_bad,
                                    "samples": coercible_samples[:10],
                                    "message": (
                                        f"`{path.name}:{real_tbl}.{cname}` ({aff}) içinde metin olarak saklanan sayısal değerler var; "
                                        "JOIN sırasında `123 != '123'` sessiz veri kaybına yol açar."
                                    ),
                                }
                            )
                        if corrupt_samples:
                            anomalies.append(
                                {
                                    "database": path.name,
                                    "category": "corrupt_non_numeric_in_column",
                                    "severity": "critical",
                                    "repairable": True,
                                    "repair_strategy": "quarantine_corrupt_rows",
                                    "table": real_tbl,
                                    "column": cname,
                                    "declared_type": cmeta["type"],
                                    "affinity": aff,
                                    "count": len(corrupt_samples),
                                    "total_non_numeric_storage": total_bad,
                                    "samples": corrupt_samples[:10],
                                    "message": (
                                        f"`{path.name}:{real_tbl}.{cname}` ({aff}) sayısal sütununda sayı olmayan bozuk değerler yakalandı: "
                                        f"{[s['value'] for s in corrupt_samples[:5]]!r}!"
                                    ),
                                }
                            )

                elif aff == "TEXT" and _NUMERIC_METRIC_COL_RE.search(cname):
                    sample_row = conn.execute(
                        f"SELECT {qc} FROM {qt} WHERE {qc} IS NOT NULL AND {qc} != '' LIMIT 5"
                    ).fetchall()
                    if sample_row and all(_FLOAT_LITERAL_RE.match(str(r[0]).strip()) for r in sample_row):
                        advisories.append(
                            {
                                "database": path.name,
                                "category": "decimal_stored_as_text_advisory",
                                "severity": "info",
                                "table": real_tbl,
                                "column": cname,
                                "sample_value": sample_row[0][0],
                                "message": (
                                    f"`{path.name}:{real_tbl}.{cname}` ondalık kesinlik için `TEXT` olarak tutuluyor "
                                    f"(ör. {sample_row[0][0]!r}); SQL sıralama/karşılaştırma ve JOIN ifadelerinde "
                                    f"`CAST({cname} AS REAL)` kullanılmalıdır (`'65.55' > '100'` sözlüksel tuzağını önler)."
                                ),
                            }
                        )

                if cname.endswith("_json"):
                    jrows = conn.execute(
                        f"SELECT rowid, {qc} FROM {qt} WHERE {qc} LIKE '[%' LIMIT 200"
                    ).fetchall()
                    bad_json_rows = []
                    for rid, raw_json in jrows:
                        try:
                            parsed = json.loads(raw_json)
                        except (TypeError, ValueError):
                            bad_json_rows.append({"rowid": rid, "issue": "invalid_json", "preview": str(raw_json)[:80]})
                            continue
                        if isinstance(parsed, list) and parsed and all(
                            not isinstance(el, (dict, list)) for el in parsed
                        ):
                            rep = inspect_list_for_non_numeric(parsed, column_name=f"{real_tbl}.{cname}", mode="auto")
                            if rep["hard_error"]:
                                bad_json_rows.append(
                                    {
                                        "rowid": rid,
                                        "issue": "mixed_non_numeric_json_list",
                                        "invalid_items": rep["invalid_items"][:5],
                                    }
                                )
                    if bad_json_rows:
                        anomalies.append(
                            {
                                "database": path.name,
                                "category": "json_list_non_numeric_anomaly",
                                "severity": "high",
                                "repairable": True,
                                "repair_strategy": "sanitize_json_numeric_list",
                                "table": real_tbl,
                                "column": cname,
                                "count": len(bad_json_rows),
                                "samples": bad_json_rows[:10],
                                "message": (
                                    f"`{path.name}:{real_tbl}.{cname}` JSON listesinde sayısal olmayan/bozuk elemanlar tespit edildi."
                                ),
                            }
                        )

        # Pass 2: Explicit & Implicit JOIN Integrity + Silent Type-Mismatch Drop Check
        for edge in edges:
            ctbl, ccols = edge["child_table"], edge["child_cols"]
            ptbl, pcols = edge["parent_table"], edge["parent_cols"]
            qct, qpt = _quote_ident(ctbl), _quote_ident(ptbl)

            on_eq = " AND ".join(
                f"p.{_quote_ident(pc)} = c.{_quote_ident(cc)}" for cc, pc in zip(ccols, pcols, strict=True)
            )
            non_empty_conds = []
            for cc in ccols:
                qcc = _quote_ident(cc)
                if cc in OPTIONAL_EMPTY_FK_COLUMNS or edge["source"] == "implicit_join_key":
                    non_empty_conds.append(f"(c.{qcc} IS NOT NULL AND CAST(c.{qcc} AS TEXT) != '')")
                else:
                    non_empty_conds.append(f"c.{qcc} IS NOT NULL")
            where_child_present = " AND ".join(non_empty_conds)
            parent_missing = f"p.{_quote_ident(pcols[0])} IS NULL"

            orphan_rows = conn.execute(
                f"SELECT c.rowid, {', '.join('c.' + _quote_ident(cc) for cc in ccols)} "
                f"FROM {qct} c LEFT JOIN {qpt} p ON {on_eq} "
                f"WHERE {where_child_present} AND {parent_missing} LIMIT 25"
            ).fetchall()

            if orphan_rows:
                total_orphans = int(
                    conn.execute(
                        f"SELECT COUNT(*) FROM {qct} c LEFT JOIN {qpt} p ON {on_eq} "
                        f"WHERE {where_child_present} AND {parent_missing}"
                    ).fetchone()[0]
                )
                # Check how many of those orphans are actually silent type-mismatch drops (`101` vs `'101'`)!
                cast_on_eq = " AND ".join(
                    f"TRIM(CAST(p.{_quote_ident(pc)} AS TEXT)) = TRIM(CAST(c.{_quote_ident(cc)} AS TEXT))"
                    for cc, pc in zip(ccols, pcols, strict=True)
                )
                type_drop_rows = conn.execute(
                    f"SELECT c.rowid, c.{_quote_ident(ccols[0])}, typeof(c.{_quote_ident(ccols[0])}), "
                    f"p.{_quote_ident(pcols[0])}, typeof(p.{_quote_ident(pcols[0])}) "
                    f"FROM {qct} c JOIN {qpt} p ON {cast_on_eq} "
                    f"WHERE {where_child_present} AND NOT ({on_eq}) LIMIT 20"
                ).fetchall()

                if type_drop_rows:
                    anomalies.append(
                        {
                            "database": path.name,
                            "category": "join_silent_type_drop",
                            "severity": "critical",
                            "repairable": True,
                            "repair_strategy": "normalize_join_key_types",
                            "join_source": edge["source"],
                            "child_table": ctbl,
                            "child_cols": ccols,
                            "parent_table": ptbl,
                            "parent_cols": pcols,
                            "count": len(type_drop_rows),
                            "samples": [
                                {
                                    "child_rowid": r[0],
                                    "child_val": r[1],
                                    "child_typeof": r[2],
                                    "parent_val": r[3],
                                    "parent_typeof": r[4],
                                }
                                for r in type_drop_rows[:10]
                            ],
                            "message": (
                                f"`{path.name}:{ctbl}.{ccols[0]} -> {ptbl}.{pcols[0]}` JOIN eşleşmesinde tip uyuşmazlığı "
                                f"(`{type_drop_rows[0][2]}` vs `{type_drop_rows[0][4]}`) nedeniyle {len(type_drop_rows)} satır sessizce düşüyor!"
                            ),
                        }
                    )

                pure_orphan_count = max(0, total_orphans - len(type_drop_rows))
                if pure_orphan_count > 0:
                    # Fine-tuned severity: historical completed/executed audit log referencing a deleted trigger is advisory/low
                    # if INNER JOIN isn't used, whereas pending/explicit FK orphans are high severity!
                    is_historical_audit = False
                    if path.name == "agentic_core.db" and ctbl == "agentic_approval_queue" and ccols == ["trigger_id"]:
                        pending_orphans = int(
                            conn.execute(
                                "SELECT COUNT(*) FROM agentic_approval_queue c "
                                "LEFT JOIN agentic_triggers p ON p.trigger_id = c.trigger_id "
                                "WHERE c.trigger_id != '' AND p.trigger_id IS NULL AND c.status = 'pending'"
                            ).fetchone()[0]
                        )
                        is_historical_audit = pending_orphans == 0

                    if is_historical_audit:
                        advisories.append(
                            {
                                "database": path.name,
                                "category": "historical_audit_deleted_parent_ref",
                                "severity": "low",
                                "child_table": ctbl,
                                "child_cols": ccols,
                                "parent_table": ptbl,
                                "parent_cols": pcols,
                                "count": pure_orphan_count,
                                "samples": [{"rowid": r[0], "keys": list(r[1:])} for r in orphan_rows[:5]],
                                "message": (
                                    f"`{path.name}:{ctbl}.{ccols[0]}` içinde tamamlanmış (`executed`) {pure_orphan_count} geçmiş onay kaydı "
                                    f"silinmiş `{ptbl}` kaydına işaret ediyor; sorgularda `INNER JOIN` yerine `LEFT JOIN` kullanılmalıdır."
                                ),
                            }
                        )
                    else:
                        anomalies.append(
                            {
                                "database": path.name,
                                "category": "orphan_join_rows",
                                "severity": "high" if edge["source"] == "explicit_fk" else "medium",
                                "repairable": True,
                                "repair_strategy": "quarantine_orphan_rows",
                                "join_source": edge["source"],
                                "child_table": ctbl,
                                "child_cols": ccols,
                                "parent_table": ptbl,
                                "parent_cols": pcols,
                                "count": pure_orphan_count,
                                "samples": [{"rowid": r[0], "keys": list(r[1:])} for r in orphan_rows[:10]],
                                "message": (
                                    f"`{path.name}:{ctbl}({', '.join(ccols)}) -> {ptbl}({', '.join(pcols)})` JOIN ilişkisinde "
                                    f"karşılığı olmayan {pure_orphan_count} yetim (orphan) kayıt bulundu."
                                ),
                            }
                        )

        return {
            "database": path.name,
            "tables_scanned": len(schema),
            "join_edges_checked": len(edges),
            "anomaly_count": len(anomalies),
            "advisory_count": len(advisories),
            "anomalies": anomalies,
            "advisories": advisories,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    finally:
        conn.close()


def audit_all_joins_and_lists(
    data_dir: str | Path,
    *,
    database: str | None = None,
    include_cross_db: bool = True,
) -> dict[str, Any]:
    """Audit all (or one) SQLite databases under `data_dir` for JOIN & non-numeric list/column issues."""
    started = time.perf_counter()
    root = Path(data_dir).expanduser().resolve()
    db_files = discover_database_files(root)
    if database:
        db_files = [p for p in db_files if p.name == database]
        if not db_files:
            raise FileNotFoundError(f"Veritabanı bulunamadı: {database}")

    db_reports: list[dict[str, Any]] = []
    all_anomalies: list[dict[str, Any]] = []
    all_advisories: list[dict[str, Any]] = []
    total_edges = 0

    for db_file in db_files:
        rep = audit_database_joins_and_lists(db_file)
        db_reports.append(rep)
        total_edges += rep["join_edges_checked"]
        all_anomalies.extend(rep["anomalies"])
        all_advisories.extend(rep["advisories"])

    cross_db_checked = 0
    if include_cross_db and database is None:
        for spec in CROSS_DB_JOIN_SPECS:
            cdb = root / spec["child_db"]
            pdb = root / spec["parent_db"]
            if not (cdb.is_file() and pdb.is_file()):
                continue
            cross_db_checked += 1
            cconn = sqlite3.connect(f"{cdb.as_uri()}?mode=ro", uri=True, timeout=5.0)
            pconn = sqlite3.connect(f"{pdb.as_uri()}?mode=ro", uri=True, timeout=5.0)
            try:
                ct, cc = _quote_ident(spec["child_table"]), _quote_ident(spec["child_col"])
                pt, pc = _quote_ident(spec["parent_table"]), _quote_ident(spec["parent_col"])
                with contextlib.suppress(sqlite3.Error):
                    parent_keys = {str(r[0]) for r in pconn.execute(f"SELECT {pc} FROM {pt} WHERE {pc} IS NOT NULL")}
                    child_rows = cconn.execute(
                        f"SELECT rowid, {cc} FROM {ct} WHERE {cc} IS NOT NULL AND CAST({cc} AS TEXT) != ''"
                    ).fetchall()
                    missing = [{"rowid": r[0], "key": r[1]} for r in child_rows if str(r[1]) not in parent_keys]
                    if missing:
                        all_anomalies.append(
                            {
                                "database": f"{spec['child_db']} -> {spec['parent_db']}",
                                "category": "cross_db_orphan_join_rows",
                                "severity": "medium",
                                "repairable": False,
                                "child_table": f"{spec['child_db']}:{spec['child_table']}.{spec['child_col']}",
                                "parent_table": f"{spec['parent_db']}:{spec['parent_table']}.{spec['parent_col']}",
                                "count": len(missing),
                                "samples": missing[:10],
                                "message": (
                                    f"Veritabanları arası JOIN (`{spec['child_db']}:{spec['child_table']}.{spec['child_col']}` -> "
                                    f"`{spec['parent_db']}:{spec['parent_table']}.{spec['parent_col']}`) içinde {len(missing)} kopuk referans var."
                                ),
                            }
                        )
            finally:
                pconn.close()
                cconn.close()

    return {
        "data_dir": str(root),
        "databases_scanned": len(db_reports),
        "join_edges_checked": total_edges,
        "cross_db_links_checked": cross_db_checked,
        "ok": len(all_anomalies) == 0,
        "anomaly_count": len(all_anomalies),
        "advisory_count": len(all_advisories),
        "anomalies": all_anomalies,
        "advisories": all_advisories,
        "databases": db_reports,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def _table_content_sha256(conn: sqlite3.Connection, table: str) -> str:
    qt = _quote_ident(table)
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({qt})").fetchall()]
    select_parts = ["rowid"] + [f"{_quote_ident(c)}, typeof({_quote_ident(c)})" for c in cols]
    digest = hashlib.sha256()
    for row in conn.execute(f"SELECT {', '.join(select_parts)} FROM {qt} ORDER BY rowid"):
        digest.update(json.dumps(list(row), ensure_ascii=False, default=str).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _capture_row_preimage(conn: sqlite3.Connection, table: str, rowid: int, cols: list[str]) -> dict[str, Any]:
    qt = _quote_ident(table)
    exprs = ", ".join(f"{_quote_ident(c)}, typeof({_quote_ident(c)})" for c in cols)
    row = conn.execute(f"SELECT {exprs} FROM {qt} WHERE rowid = ?", (rowid,)).fetchone()
    if row is None:
        raise LookupError(f"Row {rowid} not found in {table}")
    values: dict[str, Any] = {}
    storage_types: dict[str, str] = {}
    for idx, col in enumerate(cols):
        val = row[idx * 2]
        tname = str(row[idx * 2 + 1])
        storage_types[col] = tname
        values[col] = val.hex() if isinstance(val, bytes) else val
    return {"rowid": int(rowid), "values": values, "typeof": storage_types}


def repair_sql_anomalies(
    data_dir: str | Path,
    *,
    database: str | None = None,
    dry_run: bool = True,
    create_snapshot: bool = True,
    quarantine_corrupt: bool = True,
    quarantine_orphans: bool = True,
) -> dict[str, Any]:
    """Reversibly repair SQL JOIN & numeric column/list anomalies with pre-image journal and optional dry_run."""
    started = time.perf_counter()
    root = Path(data_dir).expanduser().resolve()
    audit_before = audit_all_joins_and_lists(root, database=database, include_cross_db=False)
    if audit_before["anomaly_count"] == 0:
        return {
            "status": "clean_noop",
            "dry_run": dry_run,
            "repair_id": None,
            "snapshot_id": None,
            "repaired_count": 0,
            "actions": [],
            "audit_before": audit_before,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        }

    snapshot_info: dict[str, Any] | None = None
    if not dry_run and create_snapshot:
        snapshot_info = atomic_backup_all(root, keep_snapshots=12, label="pre-sql-join-repair")

    repair_id = f"sqlrep-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    journal_entries: list[dict[str, Any]] = []
    action_summaries: list[dict[str, Any]] = []
    total_repaired = 0

    # Group repairable anomalies by database
    by_db: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for anom in audit_before["anomalies"]:
        if anom.get("repairable") and "::" not in anom["database"] and "->" not in anom["database"]:
            by_db[anom["database"]].append(anom)

    for db_name, db_anoms in sorted(by_db.items()):
        db_path = root / db_name
        conn = connect_hardened(db_path)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("SAVEPOINT dp_sql_join_repair")
        try:
            schema = _load_schema_map(conn)
            for anom in db_anoms:
                cat = anom["category"]

                if cat in {"coercible_numeric_text_in_column", "corrupt_non_numeric_in_column"}:
                    tbl = anom["table"]
                    col = anom["column"]
                    aff = anom["affinity"]
                    qt, qc = _quote_ident(tbl), _quote_ident(col)
                    cols = [c["name"] for c in schema[tbl.lower()].values() if c["name"] != "rowid"]
                    pre_sha = _table_content_sha256(conn, tbl)
                    rows = conn.execute(
                        f"SELECT rowid, {qc} FROM {qt} WHERE {qc} IS NOT NULL AND typeof({qc}) NOT IN ('integer', 'real')"
                    ).fetchall()
                    changed_rows: list[dict[str, Any]] = []
                    for rid, val in rows:
                        kind, coerced, _ = _classify_scalar(
                            val,
                            strict_integer=(aff == "INTEGER"),
                            allow_numeric_strings=False,
                        )
                        if cat == "coercible_numeric_text_in_column" and kind == "quoted_numeric_string" and coerced is not None:
                            pre_img = _capture_row_preimage(conn, tbl, rid, cols)
                            conn.execute(f"UPDATE {qt} SET {qc} = ? WHERE rowid = ?", (coerced, rid))
                            changed_rows.append({"op": "update", "before": pre_img, "after_value": coerced})
                        elif cat == "corrupt_non_numeric_in_column" and kind != "quoted_numeric_string" and quarantine_corrupt:
                            pre_img = _capture_row_preimage(conn, tbl, rid, cols)
                            conn.execute(
                                "CREATE TABLE IF NOT EXISTS _dp_sql_quarantine ("
                                "quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                                "repair_id TEXT NOT NULL, source_table TEXT NOT NULL, source_rowid INTEGER NOT NULL, "
                                "reason TEXT NOT NULL, row_json TEXT NOT NULL, created_at REAL NOT NULL)"
                            )
                            conn.execute(
                                "INSERT INTO _dp_sql_quarantine (repair_id, source_table, source_rowid, reason, row_json, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?)",
                                (repair_id, tbl, rid, cat, json.dumps(pre_img, ensure_ascii=False), time.time()),
                            )
                            conn.execute(f"DELETE FROM {qt} WHERE rowid = ?", (rid,))
                            changed_rows.append({"op": "delete_quarantine", "before": pre_img})

                    if changed_rows:
                        post_sha = _table_content_sha256(conn, tbl)
                        total_repaired += len(changed_rows)
                        journal_entries.append(
                            {
                                "database": db_name,
                                "table": tbl,
                                "columns": cols,
                                "category": cat,
                                "pre_sha256": pre_sha,
                                "post_sha256": post_sha,
                                "changes": changed_rows,
                            }
                        )
                        action_summaries.append(
                            {
                                "database": db_name,
                                "table": tbl,
                                "column": col,
                                "category": cat,
                                "rows_affected": len(changed_rows),
                                "pre_sha256": pre_sha[:16],
                                "post_sha256": post_sha[:16],
                            }
                        )

                elif cat == "json_list_non_numeric_anomaly":
                    tbl = anom["table"]
                    col = anom["column"]
                    qt, qc = _quote_ident(tbl), _quote_ident(col)
                    cols = [c["name"] for c in schema[tbl.lower()].values() if c["name"] != "rowid"]
                    pre_sha = _table_content_sha256(conn, tbl)
                    jrows = conn.execute(f"SELECT rowid, {qc} FROM {qt} WHERE {qc} LIKE '[%'").fetchall()
                    changed_rows = []
                    for rid, raw_json in jrows:
                        try:
                            parsed = json.loads(raw_json)
                        except (TypeError, ValueError):
                            continue
                        if isinstance(parsed, list) and parsed and all(not isinstance(el, (dict, list)) for el in parsed):
                            rep = inspect_list_for_non_numeric(parsed, column_name=f"{tbl}.{col}", mode="auto")
                            if rep["hard_error"]:
                                pre_img = _capture_row_preimage(conn, tbl, rid, cols)
                                sanitized = json.dumps(rep["normalized_numbers"], ensure_ascii=False)
                                conn.execute(f"UPDATE {qt} SET {qc} = ? WHERE rowid = ?", (sanitized, rid))
                                changed_rows.append({"op": "update", "before": pre_img, "after_value": sanitized})
                    if changed_rows:
                        post_sha = _table_content_sha256(conn, tbl)
                        total_repaired += len(changed_rows)
                        journal_entries.append(
                            {
                                "database": db_name,
                                "table": tbl,
                                "columns": cols,
                                "category": cat,
                                "pre_sha256": pre_sha,
                                "post_sha256": post_sha,
                                "changes": changed_rows,
                            }
                        )
                        action_summaries.append(
                            {
                                "database": db_name,
                                "table": tbl,
                                "column": col,
                                "category": cat,
                                "rows_affected": len(changed_rows),
                            }
                        )

                elif cat == "join_silent_type_drop":
                    ctbl, ccol = anom["child_table"], anom["child_cols"][0]
                    ptbl, pcol = anom["parent_table"], anom["parent_cols"][0]
                    qct, qcc = _quote_ident(ctbl), _quote_ident(ccol)
                    qpt, qpc = _quote_ident(ptbl), _quote_ident(pcol)
                    cols = [c["name"] for c in schema[ctbl.lower()].values() if c["name"] != "rowid"]
                    pre_sha = _table_content_sha256(conn, ctbl)
                    mismatched = conn.execute(
                        f"SELECT c.rowid, p.{qpc} FROM {qct} c JOIN {qpt} p "
                        f"ON TRIM(CAST(p.{qpc} AS TEXT)) = TRIM(CAST(c.{qcc} AS TEXT)) "
                        f"WHERE NOT (p.{qpc} = c.{qcc})"
                    ).fetchall()
                    changed_rows = []
                    seen_rids: set[int] = set()
                    for rid, target_val in mismatched:
                        if rid in seen_rids:
                            continue
                        seen_rids.add(rid)
                        pre_img = _capture_row_preimage(conn, ctbl, rid, cols)
                        conn.execute(f"UPDATE {qct} SET {qcc} = ? WHERE rowid = ?", (target_val, rid))
                        changed_rows.append({"op": "update", "before": pre_img, "after_value": target_val})
                    if changed_rows:
                        post_sha = _table_content_sha256(conn, ctbl)
                        total_repaired += len(changed_rows)
                        journal_entries.append(
                            {
                                "database": db_name,
                                "table": ctbl,
                                "columns": cols,
                                "category": cat,
                                "pre_sha256": pre_sha,
                                "post_sha256": post_sha,
                                "changes": changed_rows,
                            }
                        )
                        action_summaries.append(
                            {
                                "database": db_name,
                                "table": ctbl,
                                "column": ccol,
                                "category": cat,
                                "rows_affected": len(changed_rows),
                            }
                        )

                elif cat == "orphan_join_rows" and quarantine_orphans:
                    ctbl, ccols = anom["child_table"], anom["child_cols"]
                    ptbl, pcols = anom["parent_table"], anom["parent_cols"]
                    qct, qpt = _quote_ident(ctbl), _quote_ident(ptbl)
                    cols = [c["name"] for c in schema[ctbl.lower()].values() if c["name"] != "rowid"]
                    pre_sha = _table_content_sha256(conn, ctbl)
                    on_eq = " AND ".join(
                        f"p.{_quote_ident(pc)} = c.{_quote_ident(cc)}" for cc, pc in zip(ccols, pcols, strict=True)
                    )
                    non_empty = " AND ".join(
                        f"(c.{_quote_ident(cc)} IS NOT NULL AND CAST(c.{_quote_ident(cc)} AS TEXT) != '')"
                        for cc in ccols
                    )
                    orphan_rids = [
                        int(r[0])
                        for r in conn.execute(
                            f"SELECT c.rowid FROM {qct} c LEFT JOIN {qpt} p ON {on_eq} "
                            f"WHERE {non_empty} AND p.{_quote_ident(pcols[0])} IS NULL"
                        ).fetchall()
                    ]
                    changed_rows = []
                    for rid in orphan_rids:
                        pre_img = _capture_row_preimage(conn, ctbl, rid, cols)
                        conn.execute(
                            "CREATE TABLE IF NOT EXISTS _dp_sql_quarantine ("
                            "quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                            "repair_id TEXT NOT NULL, source_table TEXT NOT NULL, source_rowid INTEGER NOT NULL, "
                            "reason TEXT NOT NULL, row_json TEXT NOT NULL, created_at REAL NOT NULL)"
                        )
                        conn.execute(
                            "INSERT INTO _dp_sql_quarantine (repair_id, source_table, source_rowid, reason, row_json, created_at) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (repair_id, ctbl, rid, cat, json.dumps(pre_img, ensure_ascii=False), time.time()),
                        )
                        conn.execute(f"DELETE FROM {qct} WHERE rowid = ?", (rid,))
                        changed_rows.append({"op": "delete_quarantine", "before": pre_img})
                    if changed_rows:
                        post_sha = _table_content_sha256(conn, ctbl)
                        total_repaired += len(changed_rows)
                        journal_entries.append(
                            {
                                "database": db_name,
                                "table": ctbl,
                                "columns": cols,
                                "category": cat,
                                "pre_sha256": pre_sha,
                                "post_sha256": post_sha,
                                "changes": changed_rows,
                            }
                        )
                        action_summaries.append(
                            {
                                "database": db_name,
                                "table": ctbl,
                                "column": ",".join(ccols),
                                "category": cat,
                                "rows_affected": len(changed_rows),
                            }
                        )

            if dry_run:
                conn.execute("ROLLBACK TO dp_sql_join_repair")
                conn.execute("RELEASE dp_sql_join_repair")
            else:
                conn.execute("RELEASE dp_sql_join_repair")
                conn.commit()
        except Exception:
            if conn.in_transaction:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK TO dp_sql_join_repair")
                    conn.execute("RELEASE dp_sql_join_repair")
            raise
        finally:
            conn.close()

    journal_path: Path | None = None
    if not dry_run and journal_entries:
        journals_dir = root / "sql-repair-journals"
        journals_dir.mkdir(parents=True, exist_ok=True)
        journal_path = journals_dir / f"{repair_id}.json"
        payload = {
            "version": 1,
            "repair_id": repair_id,
            "created_at": round(time.time(), 2),
            "snapshot_id": snapshot_info["snapshot_id"] if snapshot_info else None,
            "repaired_count": total_repaired,
            "rolled_back": False,
            "entries": journal_entries,
        }
        journal_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tighten_db_permissions(journal_path)

    audit_after = audit_all_joins_and_lists(root, database=database, include_cross_db=False) if not dry_run else None
    return {
        "status": "dry_run_preview" if dry_run else "repaired",
        "dry_run": dry_run,
        "repair_id": None if dry_run else repair_id,
        "journal_path": str(journal_path) if journal_path else None,
        "snapshot_id": snapshot_info["snapshot_id"] if snapshot_info else None,
        "repaired_count": total_repaired,
        "actions": action_summaries,
        "audit_before_anomalies": audit_before["anomaly_count"],
        "audit_after_anomalies": audit_after["anomaly_count"] if audit_after else audit_before["anomaly_count"],
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def _restore_typed_value(raw_val: Any, storage_type: str) -> Any:
    if storage_type == "null" or raw_val is None:
        return None
    if storage_type == "blob" and isinstance(raw_val, str):
        return bytes.fromhex(raw_val)
    if storage_type == "integer":
        return int(raw_val)
    if storage_type == "real":
        return float(raw_val)
    if storage_type == "text":
        return str(raw_val)
    return raw_val


def rollback_sql_repair(data_dir: str | Path, repair_id: str) -> dict[str, Any]:
    """Atomically roll back a `repair_sql_anomalies` operation and verify bit-exact pre-repair table SHA-256."""
    if not isinstance(repair_id, str) or not REPAIR_ID_PATTERN.fullmatch(repair_id.strip()):
        raise ValueError("Geçerli bir repair_id (sqlrep-YYYYMMDD-HHMMSS-xxxxxx) belirtilmelidir.")
    root = Path(data_dir).expanduser().resolve()
    journal_path = root / "sql-repair-journals" / f"{repair_id.strip()}.json"
    if not journal_path.is_file() or journal_path.is_symlink():
        raise FileNotFoundError(f"Geri alma günlüğü bulunamadı: {repair_id}")

    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    if journal.get("rolled_back") is True:
        raise ValueError(f"{repair_id} onarımı zaten geri alınmış.")

    entries: list[dict[str, Any]] = list(journal.get("entries", []))
    by_db: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for entry in reversed(entries):
        by_db[entry["database"]].append(entry)

    restored_tables: list[dict[str, Any]] = []
    restored_rows = 0

    for db_name, db_entries in by_db.items():
        db_path = root / db_name
        conn = connect_hardened(db_path)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("SAVEPOINT dp_sql_join_rollback")
        try:
            for entry in db_entries:
                tbl = entry["table"]
                cols: list[str] = entry["columns"]
                qt = _quote_ident(tbl)

                for change in reversed(entry["changes"]):
                    pre = change["before"]
                    rid = int(pre["rowid"])
                    vals_map: dict[str, Any] = pre["values"]
                    types_map: dict[str, str] = pre["typeof"]

                    # When SQLite column has INTEGER/REAL affinity, binding a Python `str` that looks numeric ('42')
                    # gets coerced to INTEGER by SQLite column affinity unless wrapped with CAST(? AS TEXT) / BLOB->TEXT trick?
                    # Note: In SQLite, an INTEGER-affinity column ALWAYS converts `'42'` to `42` on INSERT/UPDATE
                    # UNLESS `'abc'` (non-numeric text, which stays `'text'`)! Wait: in SQLite, how can `'42'` be `'text'` in an INTEGER column?
                    # It CANNOT in SQLite unless the column has TEXT/BLOB/NONE affinity! Non-numeric `'abc'` stays `'text'` in INTEGER column,
                    # and `'42'` stays `'text'` in a TEXT/NONE column! Restoring exact Python `str` / `int` / `float` reproduces the exact SQLite storage class!
                    bound_values = [_restore_typed_value(vals_map[c], types_map[c]) for c in cols]

                    if change["op"] == "update":
                        set_clause = ", ".join(f"{_quote_ident(c)} = ?" for c in cols)
                        conn.execute(f"UPDATE {qt} SET {set_clause} WHERE rowid = ?", (*bound_values, rid))
                        restored_rows += 1
                    elif change["op"] == "delete_quarantine":
                        tbl_info = conn.execute(f"PRAGMA table_info({qt})").fetchall()
                        pk_cols = [r for r in tbl_info if int(r[5]) > 0]
                        ddl_row = conn.execute(
                            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
                        ).fetchone()
                        is_without_rowid = bool(
                            ddl_row and ddl_row[0] and re.search(r"(?i)\bWITHOUT\s+ROWID\b", str(ddl_row[0]))
                        )
                        has_rowid_alias_or_without_rowid = is_without_rowid or (
                            len(pk_cols) == 1 and str(pk_cols[0][2] or "").strip().upper() == "INTEGER"
                        )
                        if has_rowid_alias_or_without_rowid:
                            col_list = ", ".join(_quote_ident(c) for c in cols)
                            ph = ", ".join("?" for _ in cols)
                            conn.execute(f"INSERT OR REPLACE INTO {qt} ({col_list}) VALUES ({ph})", bound_values)
                        else:
                            col_list = ", ".join(["rowid", *(_quote_ident(c) for c in cols)])
                            ph = ", ".join("?" for _ in range(len(cols) + 1))
                            conn.execute(
                                f"INSERT OR REPLACE INTO {qt} ({col_list}) VALUES ({ph})",
                                (rid, *bound_values),
                            )
                        restored_rows += 1

                has_q = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_dp_sql_quarantine'"
                ).fetchone()
                if has_q:
                    conn.execute("DELETE FROM _dp_sql_quarantine WHERE repair_id = ?", (repair_id,))
                    rem = int(conn.execute("SELECT COUNT(*) FROM _dp_sql_quarantine").fetchone()[0])
                    if rem == 0:
                        conn.execute("DROP TABLE _dp_sql_quarantine")

                verified_sha = _table_content_sha256(conn, tbl)
                restored_tables.append(
                    {
                        "database": db_name,
                        "table": tbl,
                        "expected_pre_sha256": entry["pre_sha256"],
                        "restored_sha256": verified_sha,
                        "exact_match": verified_sha == entry["pre_sha256"],
                    }
                )

            conn.execute("RELEASE dp_sql_join_rollback")
            conn.commit()
        except Exception:
            if conn.in_transaction:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK TO dp_sql_join_rollback")
                    conn.execute("RELEASE dp_sql_join_rollback")
            raise
        finally:
            conn.close()

    journal["rolled_back"] = True
    journal["rolled_back_at"] = round(time.time(), 2)
    journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "status": "rolled_back",
        "repair_id": repair_id,
        "restored_rows": restored_rows,
        "all_sha256_verified": all(item["exact_match"] for item in restored_tables),
        "tables": restored_tables,
    }


def list_sql_repair_journals(data_dir: str | Path) -> dict[str, Any]:
    root = Path(data_dir).expanduser().resolve()
    journals_dir = root / "sql-repair-journals"
    items: list[dict[str, Any]] = []
    if journals_dir.is_dir():
        for jfile in sorted(journals_dir.glob("sqlrep-*.json"), reverse=True):
            with contextlib.suppress(OSError, ValueError):
                data = json.loads(jfile.read_text(encoding="utf-8"))
                items.append(
                    {
                        "repair_id": data.get("repair_id"),
                        "created_at": data.get("created_at"),
                        "snapshot_id": data.get("snapshot_id"),
                        "repaired_count": data.get("repaired_count", 0),
                        "rolled_back": bool(data.get("rolled_back")),
                    }
                )
    return {"count": len(items), "journals": items}
