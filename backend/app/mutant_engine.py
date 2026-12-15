"""Experimental DeepPanda Mutant Hybrid Engine (`deeppanda-mutant`).

Combines installed local specialists (fast draft + deep reasoning/code critic +
Qdrant 768-D + LiveModelArena) behind an explicit Self-Reflective Hallucination Gate:
if uncertainty, missing evidence, hallucinated claims, or false refusals are
detected, Mutant automatically backtracks, gathers read-only evidence via
`workspace` / `research.search` / `qdrant`, and re-synthesizes before replying.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

import httpx
from app.live_model_arena import get_live_arena
from app.model_routing import ModelRoutingPreferences, ModelRoutingUnavailableError
from app.persona import (
    build_live_facts,
    build_persona_prompt,
    detect_language,
    grade_answer,
)
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.ollama import OllamaProviderError
from app.plugins.research import ResearchProviderError

MUTANT_MODEL_ID = "deeppanda-mutant"

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_MUTANT_TRACE_PREFIX_RE = re.compile(r"^\*🧬\s*Mutant (?:Hibrit|Hybrid)[^\n]*\*\s*\n*", re.IGNORECASE)
_PURE_GREETING_RE = re.compile(
    r"^\s*(?:selam\w*|merhaba\w*|günaydın|iyi\s+(?:günler|akşamlar)|hey+|h[iİı]+|hello+|naber|nasılsın\w*|"
    r"مرحبا|مرحباً|أهلا|أهلاً|اهلا|السلام\s+عليكم|صباح\s+الخير|مساء\s+الخير|كيف\s+حالك)\s*[!?:dD\)]*\s*$",
    re.IGNORECASE,
)
_CAPABILITY_OR_GREETING_RE = re.compile(
    r"(?:\b(?:neler\s+yapabil\w*|ne\s+yapabil\w*|kimsin|nesin|yetene[kğ]\w*|hangi\s+model\w*|what\s+can\s+you\s+do|who\s+are\s+you|capabilities|features)\b|"
    r"(?:ماذا\s+تستطيع|ما\s+هي\s+قدراتك|من\s+أنت|من\s+انت|مرحبا|أهلا|السلام\s+عليكم|كيف\s+حالك)|"
    r"^\s*(?:selam\w*|merhaba\w*|günaydın|naber|nasılsın\w*|h[iİı]+|hello+|hey+)\s*[!?:dD\)]*\s*$)",
    re.IGNORECASE,
)
_NON_ANSWER_GREETING_RE = re.compile(
    r"^\s*(?:(?:merhaba|selam)[!.,]?\s*(?:size\s+)?nasıl\s+yardımcı\s+olabilirim|"
    r"(?:hello|hi)[!.,]?\s*how\s+(?:can|may)\s+i\s+help\s+you|"
    r"(?:مرحبا|مرحباً|أهلا)[!.,،]?\s*كيف\s+يمكنني\s+مساعدتك)[?!.؟]*\s*$",
    re.IGNORECASE,
)
_CODE_HINT_RE = re.compile(
    r"(?:```|\b(?:python|fastapi|sql|pytest|script|kod\w*|fonksiyon|class|def |hata\s+ayıkla|bug|refactor|regex|code|function|debug)\b|"
    r"(?:برمجة|كود|بايثون|سكربت|دالة|فحص\s+الأخطاء|اصلاح))",
    re.IGNORECASE,
)
_RESEARCH_HINT_RE = re.compile(
    r"(?:\b(?:araştır\w*|arastir\w*|internette|web'?de|güncel|son\s+sürüm|haber|link|url|site|github|kaynak|"
    r"search|lookup|latest|release|news|source|online|internet)\b|"
    r"(?:ابحث|بحث|انترنت|الويب|اخبار|مصدر|رابط|تحديث))",
    re.IGNORECASE,
)
_WORKSPACE_HINT_RE = re.compile(
    r"(?:\b(?:workspace|readme|proje\s+dosya\w*|klasör\w*|satır\w*|kod\s+taban\w*|project\s+files?|directory|folder|codebase|lines?)\b|"
    r"(?:مجلد|ملف|مشروع|سطر|مساحة\s+العمل|الشيفرة)|"
    r"[A-Za-z0-9_/-]+\.(?:py|js|ts|json|md|toml|yaml|yml)\b)",
    re.IGNORECASE,
)
_REL_FILE_CANDIDATE_RE = re.compile(r"\b([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|md|json|txt|toml|yaml|yml|js))\b")
_UNCERTAINTY_OR_HALLUCINATION_RE = re.compile(
    r"(?:emin\s+değilim|emin\s+degilim|bilmiyorum|kesin\s+değilim|doğrulayamam|dogrulayamam|"
    r"doğrulayamadım|dogrulayamadim|tahminimce|erişimim\s+yok|erisimim\s+yok|"
    r"dosya\s+okuma/yazma\s+yapamam|internete\s+çıkamam|komut\s+çalıştıramam|"
    r"yapamadığım\s+işler\s+şunlardır|detay\s+vermek\s+istemiyorum|"
    r"cp\s+dist/|~/Desktop/|pyinstaller\s+--onefile|"
    r"not\s+sure|i\s+(?:don't|do\s+not)\s+know|cannot\s+verify|"
    r"لا\s+أعرف|لست\s+متأكد|لا\s+أستطيع\s+التحقق|لا\s+يوجد\s+لدي\s+صلاحية)",
    re.IGNORECASE,
)
_FUTURE_TUTORIAL_RE = re.compile(
    r"(?:\bAdım\s+[12]\b|ekleyeceğiz|kayıt\s+edeceğiz|kaydedeceğiz|oluşturacağız|şimdi\s+oyunu\s+yapalım)",
    re.IGNORECASE,
)


def strip_thinking_blocks(text: str) -> str:
    """Remove `<think>...</think>` scratchpads emitted by reasoning models."""
    return _THINK_TAG_RE.sub("", str(text or "")).strip()


def _clean_prior_messages(prior_messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Strip Mutant trace banners from assistant turns so draft models do not anchor on metadata."""
    cleaned: list[dict[str, str]] = []
    for item in prior_messages[-6:]:
        role = item.get("role")
        content = str(item.get("content") or "")
        if role == "assistant":
            content = _MUTANT_TRACE_PREFIX_RE.sub("", content).strip()
        if role in {"user", "assistant"} and content:
            cleaned.append({"role": role, "content": content[:1200]})
    return cleaned


def classify_mutant_task(message: str) -> str:
    """Classify the prompt into `code`, `research`, `reasoning`, or `chat`."""
    clean = str(message or "").strip()
    explicit_code_action = bool(
        re.search(
            r"(?:```|\b(?:kod\w*\s+yaz|script\s+yaz|fonksiyon\s+yaz|uygulama\s+yap|oyun\w*\s+yap|def\s+|class\s+|"
            r"hata\s+ayıkla|bug\s+fix|refactor|pyinstaller|\.py\s+oluştur)\b)",
            clean,
            re.IGNORECASE,
        )
    )
    if _RESEARCH_HINT_RE.search(clean) and not explicit_code_action:
        return "research"
    if _CODE_HINT_RE.search(clean):
        return "code"
    if _RESEARCH_HINT_RE.search(clean):
        return "research"
    if len(clean) > 160 or re.search(r"\b(?:neden|nasıl|karşılaştır|analiz|mimari|kanıt|matematik)\b", clean, re.IGNORECASE):
        return "reasoning"
    return "chat"


def _installed_names(catalog: dict[str, Any] | None) -> list[str]:
    out: list[str] = []
    for item in (catalog or {}).get("models", []) if isinstance(catalog, dict) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if name and "embed" not in name.casefold() and not name.casefold().endswith((":cloud", "-cloud")):
            out.append(name)
    return out


def _pick_first_matching(installed: list[str], candidates: tuple[str, ...]) -> str | None:
    lowered = {name.casefold(): name for name in installed}
    for cand in candidates:
        hit = lowered.get(cand.casefold())
        if hit:
            return hit
    for cand in candidates:
        prefix = cand.split(":", 1)[0].casefold()
        for name in installed:
            if name.casefold().startswith(prefix):
                return name
    return None


def select_mutant_specialists(
    catalog: dict[str, Any] | None,
    task: str,
    routing: ModelRoutingPreferences | None = None,
) -> dict[str, str | None]:
    """Select complementary fast-draft, deep-critic, and tool-planner models from installed local models."""
    installed = _installed_names(catalog)
    if not installed:
        return {"draft": None, "critic": None, "tool_planner": None, "code_planner": None}

    if task == "code":
        draft_order = ("qwen2.5-coder:7b", "qwen2.5-fast:7b", "qwen2.5-coder:3b", "qwen2.5-coder:14b")
        critic_order = ("deepseek-r1:8b", "qwen2.5-coder:7b", "qwen2.5-rag-coder:7b", "deepseek-coder:6.7b", "qwen2.5-coder:14b")
    else:
        draft_order = ("qwen2.5-fast:7b", "qwen2.5-coder:7b", "gemma:7b", "qwen2.5-coder:3b")
        critic_order = ("deepseek-r1:8b", "qwen2.5-tool-agent:7b", "qwen2.5-coder:7b", "gemma:7b", "qwen2.5-coder:14b")

    draft = _pick_first_matching(installed, draft_order)
    if draft is None and routing is not None:
        with suppress(ModelRoutingUnavailableError):
            draft = routing.choose("code_change" if task == "code" else "answer", None, catalog)
    draft = draft or installed[0]

    critic = _pick_first_matching([m for m in installed if m != draft], critic_order)
    if critic is None:
        critic = _pick_first_matching(installed, critic_order) or draft

    tool_planner = _pick_first_matching(installed, ("qwen2.5-tool-agent:7b", "qwen2.5-coder:7b", "qwen2.5-fast:7b"))
    if tool_planner is None and routing is not None:
        with suppress(ModelRoutingUnavailableError):
            tool_planner = routing.choose("planning", None, catalog)
    tool_planner = tool_planner or draft
    code_planner = _pick_first_matching(
        installed,
        ("qwen2.5-coder:7b", "qwen2.5-rag-coder:7b", "deepseek-coder:6.7b", "qwen2.5-tool-agent:7b", "qwen2.5-coder:14b"),
    ) or tool_planner
    return {"draft": draft, "critic": critic, "tool_planner": tool_planner, "code_planner": code_planner}


def _compact_json(value: Any, limit: int = 2400) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _summarize_supplied_tools(supplied_tools: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract verified files, builds, test states, and deliverable EXE paths from client tools."""
    lines: list[str] = []
    delivered_paths: list[str] = []
    completed_build_or_write = False
    for item in supplied_tools:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "tool")
        status = str(item.get("status") or "unknown")
        res = item.get("result") if isinstance(item.get("result"), dict) else {}
        parts = [f"{name} ({status})"]
        if res.get("project"):
            parts.append(f"proje={res['project']}")
        written = res.get("written_files") or res.get("files")
        if isinstance(written, list) and written:
            parts.append("dosyalar=" + ", ".join(str(x) for x in written[:8]))
        for path_key in ("desktop_executable", "delivered_executable", "output_path", "path"):
            val = res.get(path_key)
            if isinstance(val, str) and val.strip():
                parts.append(f"{path_key}={val.strip()}")
                if path_key in {"desktop_executable", "delivered_executable", "output_path"}:
                    delivered_paths.append(val.strip())
        if "passed" in res:
            parts.append(f"test_passed={res['passed']}")
        if "packaged" in res:
            parts.append(f"packaged={res['packaged']} onefile={res.get('onefile')} windowed={res.get('windowed')}")
        smoke = res.get("smoke_test")
        if isinstance(smoke, dict) and "smoke_exit_code" in smoke:
            parts.append(f"smoke_exit_code={smoke['smoke_exit_code']}")
        if res.get("error"):
            parts.append(f"hata={str(res['error'])[:220]}")
        lines.append("- " + " | ".join(parts))
        if status == "completed" and (
            delivered_paths
            or res.get("packaged")
            or written
            or any(k in name for k in ("project_create", "project_package", "file_write", "workspace.write", "worker_bridge"))
        ):
            completed_build_or_write = True
    return {
        "summary": "Doğrulanmış İstemci Araç Sonuçları:\n" + "\n".join(lines) if lines else "",
        "delivered_paths": delivered_paths,
        "completed_build_or_write": completed_build_or_write,
    }


async def _gather_initial_grounding(
    gateway: PluginGateway,
    message: str,
    task: str,
    supplied_tools: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, str]]]:
    """Gather fast read-only local evidence (Qdrant, memory, codegraph, optional web search)."""
    evidence_blocks: list[str] = []
    tools_used: list[dict[str, str]] = []

    if supplied_tools:
        summary_info = _summarize_supplied_tools(supplied_tools)
        if summary_info["summary"]:
            evidence_blocks.append(summary_info["summary"])
        evidence_blocks.append("İstemciden gelen ham araç verisi:\n" + _compact_json(supplied_tools, 2800))

    async def _probe_qdrant() -> None:
        with suppress(PluginNotFoundError, PluginActionNotFoundError, ValueError, TypeError):
            res = await gateway.invoke(
                "deeppanda_native_brain",
                "search_qdrant_engineering_kb",
                {"query": message[:200], "limit": 3},
            )
            hits = res.get("results") if isinstance(res, dict) else None
            if isinstance(hits, list) and hits:
                snippets = [
                    f"- [{h.get('title', 'kb')}] {str(h.get('text') or '')[:350]}"
                    for h in hits
                    if isinstance(h, dict)
                ]
                if snippets:
                    evidence_blocks.append("768-D Mühendislik Qdrant Hafızası:\n" + "\n".join(snippets))
                    tools_used.append({"name": "mutant.qdrant_kb", "status": "completed"})

    async def _probe_memory() -> None:
        with suppress(PluginNotFoundError, PluginActionNotFoundError, ValueError, TypeError):
            res = await gateway.invoke("memory", "search", {"query": message[:200], "limit": 3})
            hits = res.get("results") if isinstance(res, dict) else None
            if isinstance(hits, list) and hits:
                snippets = [
                    f"- [{h.get('title', 'memory')}] {str(h.get('content') or '')[:300]}"
                    for h in hits
                    if isinstance(h, dict)
                ]
                if snippets:
                    evidence_blocks.append("Doğrulanmış Proje Hafızası:\n" + "\n".join(snippets))
                    tools_used.append({"name": "mutant.memory_search", "status": "completed"})

    probes = []
    if not supplied_tools:
        if not _CAPABILITY_OR_GREETING_RE.search(message):
            probes.extend([_probe_qdrant(), _probe_memory()])
        if task == "research":
            async def _probe_web() -> None:
                with suppress(PluginNotFoundError, PluginActionNotFoundError, ResearchProviderError, httpx.HTTPError, ValueError):
                    res = await gateway.invoke("research", "search", {"query": message[:250], "limit": 4})
                    hits = res.get("results") if isinstance(res, dict) else None
                    if isinstance(hits, list) and hits:
                        lines = [
                            f"- {h.get('title', '')} ({h.get('url', '')}): {str(h.get('snippet') or '')[:220]}"
                            for h in hits
                            if isinstance(h, dict)
                        ]
                        if lines:
                            evidence_blocks.append("Canlı Web Araması (ilk tarama):\n" + "\n".join(lines))
                            tools_used.append({"name": "mutant.web_search", "status": "completed"})

            probes.append(_probe_web())

    if probes:
        await asyncio.gather(*probes)
    return evidence_blocks, tools_used


def _deterministic_hallucination_check(
    message: str,
    draft: str,
    task: str,
    evidence_blocks: list[str],
    supplied_tools: list[dict[str, Any]],
    prior_messages: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Fast heuristic check for false refusals, echoed greetings, uncertainty, or missing evidence."""
    domain = "code" if task == "code" else "answer"
    score, flags = grade_answer(message, draft, domain)
    uncertain = bool(_UNCERTAINTY_OR_HALLUCINATION_RE.search(draft))
    has_cjk_leak = bool(re.search(r"[\u4e00-\u9fff]", draft))
    clean_draft = " ".join(draft.split()).casefold()
    is_pure_greeting = bool(_PURE_GREETING_RE.match(message))
    non_answer_echo = False
    if not is_pure_greeting and (
        _NON_ANSWER_GREETING_RE.match(draft)
        or (
            prior_messages
            and any(
                m.get("role") == "assistant"
                and clean_draft
                and clean_draft == " ".join(str(m.get("content") or "").split()).casefold()
                for m in prior_messages[-4:]
            )
        )
    ):
        non_answer_echo = True

    has_file_evidence = bool(supplied_tools) or any("Çalışma Alanı" in b for b in evidence_blocks)
    has_web_evidence = any("Web Araması" in b for b in evidence_blocks)
    wants_workspace = bool(_WORKSPACE_HINT_RE.search(message))
    wants_web = bool(_RESEARCH_HINT_RE.search(message))
    has_completed_supplied = any(
        isinstance(t, dict) and t.get("status") == "completed" for t in supplied_tools
    )
    supplied_info = _summarize_supplied_tools(supplied_tools) if supplied_tools else {
        "delivered_paths": [],
        "completed_build_or_write": False,
    }
    missed_delivery = bool(supplied_info["delivered_paths"]) and not any(
        p.casefold() in draft.casefold() for p in supplied_info["delivered_paths"]
    )
    future_tutorial = bool(supplied_info["completed_build_or_write"] and _FUTURE_TUTORIAL_RE.search(draft))
    has_failed_supplied = any(
        isinstance(t, dict) and t.get("status") == "failed" for t in supplied_tools
    )
    supplied_blob = json.dumps(supplied_tools, ensure_ascii=False, default=str).casefold() if supplied_tools else ""
    draft_hashes = re.findall(r"\b[0-9a-f]{24,64}\b", draft, re.IGNORECASE)
    fake_hash = any(h.casefold() not in supplied_blob for h in draft_hashes) if supplied_tools else False
    has_run_tool = any(
        isinstance(t, dict)
        and t.get("status") == "completed"
        and any(k in str(t.get("name") or "") for k in ("workspace.run", "python_run", "project_test", "project_package", "worker_bridge"))
        for t in supplied_tools
    )
    wants_exec_output = bool(re.search(r"\b(?:çalıştır\w*|calistir\w*|çıktısı\w*|ciktisi\w*|sonucunu)\b", message, re.IGNORECASE))
    missed_exec_claim = bool(
        supplied_tools
        and wants_exec_output
        and not has_run_tool
        and re.search(r"(?:işte\s+çıktısı|çalıştırıyorum|çalıştırıldı|çıktısını\s+(?:veriyorum|sunuyorum)|çalıştırıp\s+çıktısını)", draft, re.IGNORECASE)
    )
    false_completion_claim = bool(
        (
            supplied_tools
            and not supplied_info["completed_build_or_write"]
            and (
                fake_hash
                or (
                    has_failed_supplied
                    and re.search(
                        r"(?:başarıyla\s+tamamlandı|başarıyla\s+dönüştürüldü|başarıyla\s+kaydedildi|hesaplandı)",
                        draft,
                        re.IGNORECASE,
                    )
                )
            )
        )
        or missed_exec_claim
    )

    needs_workspace_read = bool(wants_workspace and not has_file_evidence)
    needs_web_search = bool(wants_web and not has_web_evidence and not has_completed_supplied) or bool(
        uncertain and not has_web_evidence and not supplied_tools
    )

    reasons: list[str] = []
    if flags:
        reasons.append(f"kalite={','.join(flags)}")
    if non_answer_echo:
        reasons.append("taslak soruyu yanıtlamadı / önceki mesajı tekrarladı")
    if uncertain:
        reasons.append("belirsizlik/ret ifadesi tespit edildi")
    from app.persona import detect_language
    user_lang = detect_language(message)
    if has_cjk_leak:
        if user_lang == "en":
            reasons.append("non-Latin/CJK character leak detected in draft")
        elif user_lang == "ar":
            reasons.append("تم رصد تسرب أحرف أجنبية/صينية غير عربية في المسودة")
        else:
            reasons.append("taslakta Türkçe dışı/CJK karakter sızıntısı tespit edildi")
    if missed_delivery:
        reasons.append("taslak üretilen dosya/EXE yolunu belirtmedi")
    if future_tutorial:
        reasons.append("araçlar tamamlandığı halde gelecek zamanlı örnek anlatım üretildi")
    if false_completion_claim:
        reasons.append("araç başarısız olduğu halde sahte tamamlanma/SHA-256 üretildi")
    if needs_workspace_read:
        reasons.append("çalışma alanı dosya kanıtı eksik")
    if needs_web_search:
        reasons.append("canlı web kanıtı eksik")

    hit_file = _REL_FILE_CANDIDATE_RE.search(message)
    return {
        "risk": bool(
            non_answer_echo
            or uncertain
            or has_cjk_leak
            or flags
            or score < 0.75
            or missed_delivery
            or future_tutorial
            or false_completion_claim
            or needs_workspace_read
            or needs_web_search
        ),
        "reason": "; ".join(reasons),
        "flags": flags,
        "needs_web_search": needs_web_search,
        "search_query": message[:240] if needs_web_search else "",
        "needs_workspace_read": needs_workspace_read,
        "workspace_path": hit_file.group(1) if hit_file else ".",
    }


async def _invoke_mutant_chat(
    gateway: PluginGateway,
    *,
    cloud_provider: str | None,
    cloud_model: str | None,
    ollama_model: str,
    message: str,
    system_prompt: str,
    messages: list[dict[str, str]],
    max_context_tokens: int = 16384,
    max_output_tokens: int = 1600,
    fmt: str | None = None,
    response_schema: dict[str, Any] | None = None,
    temperature: float | None = None,
    think: bool | None = None,
) -> dict[str, Any]:
    if cloud_provider:
        payload: dict[str, Any] = {
            "provider": cloud_provider,
            "model": cloud_model or "",
            "message": message,
            "system_prompt": system_prompt,
            "messages": messages,
        }
        if fmt:
            payload["format"] = fmt
        return await gateway.invoke("cloud_providers", "chat", payload)
    ol_payload: dict[str, Any] = {
        "model": ollama_model,
        "message": message,
        "max_context_tokens": max_context_tokens,
        "max_output_tokens": max_output_tokens,
        "system_prompt": system_prompt,
        "messages": messages,
    }
    if fmt:
        ol_payload["format"] = fmt
    if response_schema is not None:
        ol_payload["response_schema"] = response_schema
    if temperature is not None:
        ol_payload["temperature"] = temperature
    if think is not None:
        ol_payload["think"] = think
    return await gateway.invoke("ollama", "chat", ol_payload)


async def _critic_hallucination_gate(
    gateway: PluginGateway,
    critic_model: str,
    message: str,
    draft: str,
    task: str,
    evidence_blocks: list[str],
    supplied_tools: list[dict[str, Any]],
    prior_messages: list[dict[str, str]] | None = None,
    cloud_provider: str | None = None,
    cloud_model: str | None = None,
) -> dict[str, Any]:
    """Run deterministic check + lightweight neural critic JSON audit for relevance & hallucinations."""
    base = _deterministic_hallucination_check(
        message, draft, task, evidence_blocks, supplied_tools, prior_messages=prior_messages,
    )
    schema = {
        "type": "object",
        "properties": {
            "answers_question": {"type": "boolean"},
            "hallucination_risk": {"type": "boolean"},
            "reason": {"type": "string", "maxLength": 240},
            "needs_web_search": {"type": "boolean"},
            "search_query": {"type": "string", "maxLength": 200},
            "needs_workspace_read": {"type": "boolean"},
            "workspace_path": {"type": "string", "maxLength": 200},
        },
        "required": [
            "answers_question",
            "hallucination_risk",
            "reason",
            "needs_web_search",
            "search_query",
            "needs_workspace_read",
            "workspace_path",
        ],
        "additionalProperties": False,
    }
    supplied_note = (
        "ÖNEMLİ: İstemci araçları zaten çalıştırıldı ve sonuçları 'Mevcut kanıtlar' içinde yer alıyor. "
        "Web araması veya dosya okuma önermek yerine yalnız taslağın bu gerçek araç çıktılarını doğru raporlayıp "
        "raporlamadığını denetle.\n\n"
        if supplied_tools
        else ""
    )
    prompt = (
        f"Kullanıcı isteği: {message[:600]}\n\n"
        f"Taslak yanıt: {draft[:1500]}\n\n"
        f"Mevcut kanıtlar: {chr(10).join(evidence_blocks)[:1200] or 'Yok'}\n\n"
        f"{supplied_note}"
        "Denetle:\n"
        "1) `answers_question`: Taslak gerçekten kullanıcının sorusunu yanıtlıyor mu (sadece 'Merhaba nasıl yardımcı olabilirim' gibi alakasız/boş selamlamaysa false ver)?\n"
        "2) `hallucination_risk`: Taslakta doğrulanmamış iddia, sahte ret ('dosya/internet/komut yapamam') veya eksik araştırma var mı?\n"
        "Yalnızca JSON döndür."
    )
    with suppress(Exception):
        res = await _invoke_mutant_chat(
            gateway,
            cloud_provider=cloud_provider,
            cloud_model=cloud_model,
            ollama_model=critic_model,
            message=prompt,
            system_prompt=(
                "Sen halüsinasyon ve yanıt kalite denetçisisin. Sadece geçerli JSON döndür. "
                "Taslak soruyu yanıtlamıyorsa (`answers_question=false`), eksik kanıt varsa veya sahte ret içeriyorsa "
                "`hallucination_risk=true` işaretle."
            ),
            messages=[],
            max_output_tokens=260,
            max_context_tokens=8192,
            fmt="json",
            response_schema=schema,
            temperature=0.0,
            think=False,
        )
        raw = strip_thinking_blocks((res.get("message") or {}).get("content") or "")
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            unanswered = parsed.get("answers_question") is False
            base["risk"] = bool(base["risk"] or parsed.get("hallucination_risk") or unanswered)
            if parsed.get("reason") and str(parsed["reason"]).strip():
                base["reason"] = f"{base['reason']}; {str(parsed['reason']).strip()}".strip("; ")
            elif unanswered and not base["reason"]:
                base["reason"] = "taslak soruyu doğrudan yanıtlamadı"
            if not supplied_tools:
                if parsed.get("needs_web_search") and not base["needs_web_search"]:
                    base["needs_web_search"] = True
                    base["search_query"] = str(parsed.get("search_query") or message)[:200]
                if parsed.get("needs_workspace_read") and not base["needs_workspace_read"]:
                    base["needs_workspace_read"] = True
                    base["workspace_path"] = str(parsed.get("workspace_path") or ".")[:200]
    return base


async def _backtrack_and_research(
    gateway: PluginGateway,
    audit: dict[str, Any],
    evidence_blocks: list[str],
    tools_used: list[dict[str, str]],
) -> None:
    """Pause output and gather missing workspace or live web evidence on hallucination trigger."""
    if audit.get("needs_workspace_read"):
        target = str(audit.get("workspace_path") or ".").strip() or "."
        with suppress(PluginNotFoundError, PluginActionNotFoundError, ValueError, TypeError):
            ls_res = await gateway.invoke("workspace", "list", {"path": "."})
            evidence_blocks.append("Çalışma Alanı Dosya Listesi (`workspace.list`):\n" + _compact_json(ls_res, 1500))
            tools_used.append({"name": "mutant.backtrack_workspace_list", "status": "completed"})
        if target not in {".", ""}:
            with suppress(PluginNotFoundError, PluginActionNotFoundError, ValueError, TypeError):
                rd_res = await gateway.invoke("workspace", "read", {"path": target})
                evidence_blocks.append(f"Çalışma Alanı Dosya İçeriği (`{target}`):\n" + _compact_json(rd_res, 2400))
                tools_used.append({"name": "mutant.backtrack_workspace_read", "status": "completed"})

    if audit.get("needs_web_search"):
        query = str(audit.get("search_query") or "").strip()
        if query:
            try:
                web_res = await gateway.invoke("research", "search", {"query": query[:280], "limit": 5})
                hits = web_res.get("results") if isinstance(web_res, dict) else None
                if isinstance(hits, list) and hits:
                    lines = [
                        f"- {h.get('title', '')} ({h.get('url', '')}): {str(h.get('snippet') or '')[:260]}"
                        for h in hits
                        if isinstance(h, dict)
                    ]
                    evidence_blocks.append("Geri Dönüşlü Web Araştırması (`research.search`):\n" + "\n".join(lines))
                    tools_used.append({"name": "mutant.backtrack_web_search", "status": "completed"})
            except (PluginNotFoundError, PluginActionNotFoundError, ResearchProviderError, httpx.HTTPError, ValueError) as exc:
                tools_used.append({"name": "mutant.backtrack_web_search", "status": "failed"})
                evidence_blocks.append(f"Web araması notu: {str(exc)[:200]}")


async def run_mutant_turn(
    gateway: PluginGateway,
    routing: ModelRoutingPreferences,
    *,
    message: str,
    prior_messages: list[dict[str, str]],
    supplied_tools: list[dict[str, Any]],
    capabilities_text: str,
    progress: Callable[[str, str], Awaitable[None]] | None = None,
    allow_cloud_fallback: bool = True,
) -> dict[str, Any]:
    """Execute the full Mutant Hybrid draft -> hallucination gate -> backtrack -> synthesis turn."""
    async def _step(stage: str, text: str) -> None:
        if progress is not None:
            await progress(stage, text)

    await _step("mutant", "Mutant Hibrit: kurulu uzmanlar ve hafıza kanıtları hazırlanıyor.")
    user_lang = detect_language(message)
    try:
        catalog = await gateway.invoke("ollama", "models", {})
    except (PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError, OllamaProviderError):
        catalog = {"models": []}
    task = classify_mutant_task(message)
    specialists = select_mutant_specialists(catalog, task, routing)
    draft_model = specialists["draft"]
    cloud_provider_id: str | None = None
    cloud_model_id: str | None = None
    if not draft_model and allow_cloud_fallback:
        with suppress(PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError, ValueError):
            c_res = await gateway.invoke("cloud_providers", "catalog", {})
            c_list = [p for p in (c_res.get("providers") or []) if isinstance(p, dict) and p.get("configured")]
            picked = next(
                (p for pid in ("gemini", "anthropic", "openai") for p in c_list if p.get("id") == pid),
                c_list[0] if c_list else None,
            )
            if picked:
                cloud_provider_id = str(picked["id"])
                cloud_model_id = str(picked.get("default_model") or picked.get("model") or "")
                draft_model = f"{cloud_provider_id}:{cloud_model_id or 'default'}"
    if not draft_model:
        raise OllamaProviderError(
            "Mutant Hibrit için en az bir kurulu yerel Ollama modeli (veya açık Bulut API bağlantısı) gereklidir."
        )
    critic_model = draft_model if cloud_provider_id else (specialists["critic"] or draft_model)

    evidence_blocks, tools_used = await _gather_initial_grounding(gateway, message, task, supplied_tools)
    arena = get_live_arena()
    plugins_list = gateway.list_plugins()

    def _system_for(stage_note: str, active_model: str) -> str:
        return "\n\n".join(
            part
            for part in (
                build_persona_prompt(message),
                build_live_facts(
                    plugins_list,
                    catalog,
                    answering_model=(
                        f"DeepPanda Mutant Hybrid ({draft_model} + {critic_model})"
                        if user_lang == "en"
                        else f"DeepPanda Mutant الهجين ({draft_model} + {critic_model})"
                        if user_lang == "ar"
                        else f"DeepPanda Mutant Hibrit ({draft_model} + {critic_model})"
                    ),
                    selection_reason=(
                        f"Task={task} · self-reflective multi-model synthesis"
                        if user_lang == "en"
                        else f"المهمة={task} · تركيب ذاتي التحقق متعدد النماذج"
                        if user_lang == "ar"
                        else f"Görev={task} · özdüşünümlü çoklu model sentezi"
                    ),
                    language=user_lang,
                ),
                capabilities_text,
                stage_note,
            )
            if part
        )

    cleaned_prior = [] if supplied_tools else _clean_prior_messages(prior_messages)
    evidence_hdr = (
        "Additional Context/Evidence"
        if user_lang == "en"
        else "سياق وأدلة إضافية"
        if user_lang == "ar"
        else "Ek Bağlam/Kanıtlar"
    )
    draft_prompt = (
        f"{message}\n\n{evidence_hdr}:\n" + "\n\n".join(evidence_blocks)
        if evidence_blocks
        else message
    )
    await _step("draft", f"Hızlı taslak üretiliyor ({draft_model}).")
    t0 = time.monotonic()
    if user_lang == "en":
        draft_instruction = (
            "You are the Draft Specialist of DeepPanda Mutant Hybrid. Tool results in `supplied_tools` were already executed; "
            "report the real outcomes (paths, test results, EXE delivery status, remaining steps) clearly in 100% fluent English."
            if supplied_tools
            else "You are the Draft Specialist of DeepPanda Mutant Hybrid. NEVER repeat prior messages; "
            "answer the user's latest prompt directly, accurately, and 100% in fluent English. Never reply in Turkish."
        )
    elif user_lang == "ar":
        draft_instruction = (
            "أنت متخصص المسودة في DeepPanda Mutant الهجين. تم تنفيذ نتائج الأدوات في `supplied_tools` بالفعل؛ "
            "قدم النتائج الحقيقية (المسارات، نتائج الاختبارات، حالة التسليم، والخطوات المتبقية) بوضوح تام باللغة العربية الفصحى 100%."
            if supplied_tools
            else "أنت متخصص المسودة في DeepPanda Mutant الهجين. لا تكرر الرسائل السابقة أبداً؛ "
            "أجب عن طلب المستخدم الأخير مباشرة وبدقة باللغة العربية الفصحى 100% ولا تخلطها بالتركية."
        )
    else:
        draft_instruction = (
            "Sen DeepPanda Mutant Hibrit'in Taslak Uzmanısın. İstemciden gelen `supplied_tools` / güncel araç sonuçları "
            "zaten yürütüldü; sıfırdan uydurma örnek kod yazmak yerine gerçek araç sonuçlarını (yazılan proje/dosya yolları, "
            "test durumu, EXE teslim durumu ve varsa kalan adımlar) net ve doğru Türkçe ile raporla."
            if supplied_tools
            else "Sen DeepPanda Mutant Hibrit'in Taslak Uzmanısın. Önceki mesajları ASLA tekrarlama; "
            "doğrudan kullanıcının son sorusunu kanıta dayalı, net ve Türkçe yanıtla."
        )
    draft_res = await _invoke_mutant_chat(
        gateway,
        cloud_provider=cloud_provider_id,
        cloud_model=cloud_model_id,
        ollama_model=draft_model,
        message=draft_prompt,
        system_prompt=_system_for(draft_instruction, draft_model),
        messages=cleaned_prior,
        max_context_tokens=16384,
        max_output_tokens=1600,
    )
    draft_text = strip_thinking_blocks((draft_res.get("message") or {}).get("content") or "")
    d_score, d_flags = grade_answer(message, draft_text, "code" if task == "code" else "answer")
    if not cloud_provider_id:
        arena.record(draft_model, task if task in {"code", "research"} else "answer", time.monotonic() - t0, d_score, d_flags)

    await _step("critic", f"Halüsinasyon ve kanıt denetimi çalıştırılıyor ({critic_model}).")
    audit = await _critic_hallucination_gate(
        gateway, critic_model, message, draft_text, task, evidence_blocks, supplied_tools,
        prior_messages=cleaned_prior,
        cloud_provider=cloud_provider_id,
        cloud_model=cloud_model_id,
    )

    backtracked = False
    final_text = draft_text
    if audit["risk"]:
        backtracked = True
        await _step("research", f"Eksik kanıt/risk saptandı ({audit['reason'] or 'denetim'}); geri dönülüp araştırılıyor.")
        await _backtrack_and_research(gateway, audit, evidence_blocks, tools_used)

        fresh_evidence = "\n\n".join(evidence_blocks) if evidence_blocks else "Ek harici kanıt gerekmedi; yukarıdaki canlı sistem bilgilerini ve yetenekleri kullan."
        await _step("synthesize", f"Doğrulanmış sentez üretiliyor ({critic_model}).")
        t1 = time.monotonic()
        if user_lang == "en":
            synth_instruction = (
                "You are the Self-Regulating Synthesis Layer of DeepPanda Mutant Hybrid. Remove repetition, ambiguity, "
                "Turkish/foreign-language leaks, and false refusals from the draft; answer the user's question directly in 100% fluent English "
                "using verified evidence and approved plugin capabilities. If web search evidence is present, cite at least 1-2 [Title](URL) links. "
                + (
                    "CRITICAL RULE: If tools failed, NEVER claim completion or invent SHA-256 hashes or file paths; report exact real tool results honestly."
                    if supplied_tools
                    else ""
                )
            )
        elif user_lang == "ar":
            synth_instruction = (
                "أنت طبقة التركيب ذاتية التنظيم في DeepPanda Mutant الهجين. أزل التكرار والغموض وتسرب اللغات الأخرى والرفض الكاذب من المسودة؛ "
                "أجب عن سؤال المستخدم مباشرة باللغة العربية الفصحى 100% استناداً إلى الأدلة الموثقة وقدرات الإضافات المعتمدة. "
                + (
                    "قاعدة حرجة: إذا فشلت الأدوات فلا تدّعِ الإنجاز أبداً ولا تخترع مسارات ملفات أو بصمات SHA-256؛ اعرض نتيجة الأداة الحقيقية بصدق."
                    if supplied_tools
                    else ""
                )
            )
        else:
            synth_instruction = (
                "Sen DeepPanda Mutant Hibrit'in Öz-Düzenleyici Sentez Katmanısın. İlk taslaktaki tekrarları, belirsizliği, "
                "Çince/yabancı karakter sızıntılarını ve sahte retleri temizle; doğrudan kullanıcının sorusunu doğrulanmış "
                "kanıt ve onaylı eklenti yetenekleriyle %100 akıcı Türkçe yanıtla. Web araması kanıtları varsa en az 1–2 "
                "kaynağı [Başlık](URL) biçiminde ekle. "
                + (
                    "KRİTİK KURAL: Eğer araçlar başarısız olduysa (`failed`) ASLA tamamlandı deme ve SHA-256 veya dosya yolu uydurma; "
                    "yalnızca gerçek araç sonucunu ve hata nedenini dürüstçe raporla. "
                    "Ayrıca kanıtlarda workspace.run/python_run/project_test yoksa kodu çalıştırdığını veya canlı çıktı aldığını iddia etme."
                    if supplied_tools
                    else ""
                )
            )
        synth_res = await _invoke_mutant_chat(
            gateway,
            cloud_provider=cloud_provider_id,
            cloud_model=cloud_model_id,
            ollama_model=critic_model,
            message=(
                f"Kullanıcının Asıl Sorusu: {message}\n\n"
                f"İlk Taslak (düzeltilmesi gerekiyor): {draft_text[:1200]}\n\n"
                f"Denetim Gerekçesi: {audit['reason']}\n\n"
                f"Kanıtlar:\n{fresh_evidence}"
            ),
            system_prompt=_system_for(synth_instruction, critic_model),
            messages=[],
            max_context_tokens=16384,
            max_output_tokens=1800,
        )
        revised = strip_thinking_blocks((synth_res.get("message") or {}).get("content") or "")
        if revised:
            r_score, r_flags = grade_answer(message, revised, "code" if task == "code" else "answer")
            if not cloud_provider_id:
                arena.record(critic_model, "answer", time.monotonic() - t1, r_score, r_flags)
            final_text = revised
        tools_used.append({"name": "mutant.hallucination_backtrack", "status": "completed"})
    else:
        tools_used.append({"name": "mutant.hallucination_gate_passed", "status": "completed"})

    if supplied_tools:
        delivered_paths = _summarize_supplied_tools(supplied_tools)["delivered_paths"]
        missing_paths = [p for p in delivered_paths if p.casefold() not in final_text.casefold()]
        if missing_paths:
            delivery_lbl = (
                "Verified Delivery"
                if user_lang == "en"
                else "التسليم الموثق"
                if user_lang == "ar"
                else "Doğrulanmış Teslimat"
            )
            final_text = (final_text + f"\n\n**{delivery_lbl}:** " + ", ".join(f"`{p}`" for p in missing_paths)).strip()

    if user_lang == "en":
        mode_label = (
            f"Backtracked Research & Revision (`{audit['reason'] or 'evidence verified'}`)"
            if backtracked
            else "Verified"
        )
        badge = (
            f"*🧬 Mutant Hybrid · Draft:* `{draft_model}` · *Critic:* `{critic_model}` · "
            f"*Hallucination Gate:* {mode_label}"
        )
    elif user_lang == "ar":
        mode_label = (
            f"بحث عكسي ومراجعة (`{audit['reason'] or 'تم التحقق من الأدلة'}`)"
            if backtracked
            else "معتمد مباشرة"
        )
        badge = (
            f"*🧬 Mutant الهجين · المسودة:* `{draft_model}` · *الناقد:* `{critic_model}` · "
            f"*بوابة الهلوسة:* {mode_label}"
        )
    else:
        mode_label = (
            f"Geri Dönüşlü Araştırma & Revizyon (`{audit['reason'] or 'kanıt doğrulandı'}`)"
            if backtracked
            else "Doğrudan Onaylandı"
        )
        badge = (
            f"*🧬 Mutant Hibrit · Taslak:* `{draft_model}` · *Denetçi:* `{critic_model}` · "
            f"*Halüsinasyon Kapısı:* {mode_label}"
        )
    content = f"{badge}\n\n{final_text}" if final_text else badge
    return {
        "content": content,
        "draft_model": draft_model,
        "critic_model": critic_model,
        "tool_planner_model": specialists["tool_planner"],
        "task": task,
        "backtracked": backtracked,
        "audit": audit,
        "tools_used": tools_used,
    }
