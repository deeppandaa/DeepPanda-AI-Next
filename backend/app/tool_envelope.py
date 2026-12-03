"""Standardized Tool Response Envelope (`wrap_tool_result`) & Per-Tool Call Budget Tracker.

Prevents 7B–14B local models from entering paraphrase-retry loops when a tool returns
empty (`[]`, `{}`, `results=[]`) or error results by:
1. Returning explicit `ok`, `has_data`, `status` (`"ok" | "not_found" | "error"`), `error`
   (sanitized without raw stack traces, `<= 300` chars), and actionable `next_action` guidance.
2. Tracking per-tool `call_counts` and consecutive empty/error outcomes (`ToolCallBudgetTracker`)
   so exhausted tools are pruned from subsequent `tools` schemas automatically.
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_ENVELOPE_CHARS = 12_000
MAX_ERROR_CHARS = 300

_EMPTY_COLLECTION_KEYS: tuple[str, ...] = (
    "results",
    "matches",
    "symbols",
    "jobs",
    "items",
    "memories",
    "workflows",
    "models",
    "documents",
)


def sanitize_tool_error(error: Any, max_len: int = MAX_ERROR_CHARS) -> str:
    """Strip noisy Python tracebacks down to a concise single-line actionable error summary."""
    raw = str(error or "Bilinmeyen araç hatası.").strip()
    if "Traceback (most recent call last):" in raw:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        raw = lines[-1] if lines else "Araç çalıştırma hatası."
    raw = re.sub(r"\s+", " ", raw).strip()
    if len(raw) > max_len:
        return raw[: max_len - 3].rstrip() + "..."
    return raw


def is_semantically_empty(raw_result: Any) -> bool:
    """Return True for bare empty values as well as plugin dicts wrapping an empty result list."""
    if raw_result is None or raw_result == "" or raw_result == [] or raw_result == {}:
        return True
    if isinstance(raw_result, dict):
        if raw_result.get("found") is False:
            return True
        if raw_result.get("count") == 0:
            return True
        present_lists = [raw_result[k] for k in _EMPTY_COLLECTION_KEYS if k in raw_result and isinstance(raw_result[k], list)]
        if present_lists and all(len(lst) == 0 for lst in present_lists):
            return True
    return False


def build_tool_envelope(
    tool_name: str,
    raw_result: Any = None,
    *,
    error: str | None = None,
    retry_hint: str | None = None,
    call_count: int = 1,
    max_calls_per_tool: int = 2,
    max_chars: int = MAX_ENVELOPE_CHARS,
) -> dict[str, Any]:
    """Build a structured tool response envelope (`ok`, `has_data`, `status`, `next_action`)."""
    exhausted = call_count >= max_calls_per_tool

    if error is not None:
        clean_err = sanitize_tool_error(error)
        default_err_action = (
            "Bu araç hata verdi ve çağrı sınırına ulaştı. Bu aracı tekrar ÇAĞIRMA; eldeki bilgiyle "
            "yanıt ver veya hatayı kullanıcıya açıkla."
            if exhausted
            else "Bu hatayı düzeltmek için aynı aracı aynı argümanlarla tekrar çağırma; alternatif araç "
            "varsa kullan veya hatayı kullanıcıya açıkla."
        )
        return {
            "ok": False,
            "has_data": False,
            "status": "error",
            "tool": tool_name,
            "call_count": call_count,
            "error": clean_err,
            "data": None,
            "next_action": retry_hint or default_err_action,
        }

    empty = is_semantically_empty(raw_result)
    if empty:
        default_empty_action = (
            "Kayıt bulunamadı ve bu araç için tekrar sınırına ulaşıldı. Bu aracı tekrar ÇAĞIRMA; "
            "elde veri olmadığını kullanıcıya açıkça belirt."
            if exhausted
            else "Kayıt bulunamadı. Aynı aracı ve aynı sorguyu tekrar çağırma; yalnızca gerekliyse "
            "tek seferlik farklı anahtar kelime dene veya elde veri olmadığını açıkça belirt."
        )
        envelope: dict[str, Any] = {
            "ok": True,
            "has_data": False,
            "status": "not_found",
            "tool": tool_name,
            "call_count": call_count,
            "error": None,
            "data": raw_result,
            "next_action": retry_hint or default_empty_action,
        }
    else:
        envelope = {
            "ok": True,
            "has_data": True,
            "status": "ok",
            "tool": tool_name,
            "call_count": call_count,
            "error": None,
            "data": raw_result,
            "next_action": retry_hint or "Veriyi kullanarak nihai yanıtı üret veya gerekirse farklı bir aracı çağır.",
        }

    # Ensure total serialized envelope stays within context budget without losing envelope metadata
    try:
        encoded = json.dumps(envelope, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        envelope["data"] = str(raw_result)[:2_000]
        encoded = json.dumps(envelope, ensure_ascii=False)

    if len(encoded) > max_chars:
        raw_preview = json.dumps(envelope["data"], ensure_ascii=False)[: max(256, max_chars - 600)]
        envelope["data"] = {
            "truncated": True,
            "message": "Araç çıktısı bağlam sınırında kısaltıldı.",
            "preview": raw_preview,
        }
    return envelope


def wrap_tool_result(
    tool_name: str,
    raw_result: Any = None,
    error: str | None = None,
    retry_hint: str | None = None,
    *,
    call_count: int = 1,
    max_calls_per_tool: int = 2,
    max_chars: int = MAX_ENVELOPE_CHARS,
) -> str:
    """Serialize the standardized Tool Response Envelope as compact UTF-8 JSON text."""
    envelope = build_tool_envelope(
        tool_name,
        raw_result,
        error=error,
        retry_hint=retry_hint,
        call_count=call_count,
        max_calls_per_tool=max_calls_per_tool,
        max_chars=max_chars,
    )
    return json.dumps(envelope, ensure_ascii=False, allow_nan=False)


class ToolCallBudgetTracker:
    """Tracks per-tool `call_counts` and consecutive empty/error outcomes to stop 7B retry loops."""

    def __init__(self, max_calls_per_tool: int = 2, max_consecutive_non_ok: int = 2) -> None:
        self.max_calls_per_tool = max(1, max_calls_per_tool)
        self.max_consecutive_non_ok = max(1, max_consecutive_non_ok)
        self.call_counts: dict[str, int] = {}
        self.consecutive_non_ok: dict[str, int] = {}
        self.exhausted_tools: set[str] = set()

    def register_outcome(
        self,
        tool_name: str,
        raw_result: Any = None,
        *,
        failed: bool = False,
        retry_hint: str | None = None,
    ) -> dict[str, Any]:
        count = self.call_counts.get(tool_name, 0) + 1
        self.call_counts[tool_name] = count

        err_msg: str | None = None
        if failed:
            if isinstance(raw_result, dict) and "error" in raw_result:
                err_msg = str(raw_result["error"])
            else:
                err_msg = str(raw_result or "Araç çağrısı başarısız oldu.")

        envelope = build_tool_envelope(
            tool_name,
            None if failed else raw_result,
            error=err_msg,
            retry_hint=retry_hint,
            call_count=count,
            max_calls_per_tool=self.max_calls_per_tool,
        )

        if envelope["status"] in {"error", "not_found"}:
            non_ok = self.consecutive_non_ok.get(tool_name, 0) + 1
            self.consecutive_non_ok[tool_name] = non_ok
            if non_ok >= self.max_consecutive_non_ok or count >= self.max_calls_per_tool:
                self.exhausted_tools.add(tool_name)
        else:
            self.consecutive_non_ok[tool_name] = 0
            if count >= self.max_calls_per_tool:
                self.exhausted_tools.add(tool_name)

        return envelope

    def filter_tools(self, schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Remove tools that have reached their per-tool call or empty/error retry cap."""
        return [
            schema
            for schema in schemas
            if schema.get("function", {}).get("name") not in self.exhausted_tools
        ]
