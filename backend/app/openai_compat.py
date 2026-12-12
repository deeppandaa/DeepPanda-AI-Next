"""OpenAI-compatible `/v1/models` and `/v1/chat/completions` local IDE bridge for DeepPanda.

Allows external local developer tools (VS Code Continue, Cline, Cursor, OpenAI SDKs) to point
`base_url="http://127.0.0.1:8787/v1"` directly at DeepPanda's local/hybrid model router.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from app.model_routing import ModelRoutingPreferences, ModelRoutingUnavailableError
from app.mutant_engine import MUTANT_MODEL_ID, run_mutant_turn
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.ollama import OllamaProviderError
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    canonicalize_to_dp_purecode,
    classify_sovereign_intent,
    detect_sovereign_readonly_tool,
    detect_sovereign_synthesis_proposal,
    execute_dp_purecode_sandbox,
    get_shadow_harvester,
    normalize_chat_prompt_key,
    verify_native_chat_relevance,
    verify_native_code_relevance,
    verify_native_plan_relevance,
)
from app.sovereign_system_one import evaluate_system_one_decisions
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

MAX_OPENAI_MESSAGES = 64
MAX_MESSAGE_CHARS = 60_000
CODE_HINT_TOKENS = ("```", "def ", "class ", "function ", "import ", "SELECT ", "traceback", "pytest")


class OpenAIMessage(BaseModel):
    role: str = Field(..., min_length=1, max_length=24)
    content: str | list[dict[str, Any]] | None = None


class OpenAIChatCompletionRequest(BaseModel):
    model: str | None = Field(default="deeppanda-auto", max_length=160)
    messages: list[OpenAIMessage] = Field(..., min_length=1, max_length=MAX_OPENAI_MESSAGES)
    stream: bool = False
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=32_768)


def _flatten_content(raw: str | list[dict[str, Any]] | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw[:MAX_MESSAGE_CHARS]
    parts: list[str] = []
    for item in raw:
        if isinstance(item, dict) and item.get("type") in {None, "text"} and isinstance(item.get("text"), str):
            parts.append(item["text"])
    return "\n".join(parts)[:MAX_MESSAGE_CHARS]


def _normalize_messages(messages: list[OpenAIMessage]) -> list[dict[str, str]]:
    allowed_roles = {"system", "user", "assistant", "developer", "tool"}
    normalized: list[dict[str, str]] = []
    for msg in messages:
        role = msg.role.strip().lower()
        if role not in allowed_roles:
            raise HTTPException(status_code=422, detail=f"Unsupported message role: {msg.role!r}")
        mapped_role = "system" if role == "developer" else ("user" if role == "tool" else role)
        text = _flatten_content(msg.content).strip()
        if text:
            normalized.append({"role": mapped_role, "content": text})
    if not normalized or not any(m["role"] == "user" for m in normalized):
        raise HTTPException(status_code=422, detail="At least one non-empty user message is required.")
    return normalized


def _infer_routing_area(normalized: list[dict[str, str]]) -> str:
    last_user = next((m["content"] for m in reversed(normalized) if m["role"] == "user"), "")
    lower = last_user.lower()
    if any(tok.lower() in lower for tok in CODE_HINT_TOKENS):
        return "code_change"
    return "answer"


async def _select_target_model(
    gateway: PluginGateway,
    routing: ModelRoutingPreferences | None,
    requested_model: str | None,
    area: str,
) -> str | None:
    clean = (requested_model or "").strip()
    if clean and clean.lower() not in {"auto", "deeppanda-auto", "default"}:
        return clean
    if routing is not None:
        try:
            catalog = await gateway.invoke("ollama", "models", {})
            selected = routing.choose(area, None, catalog if isinstance(catalog, dict) else None)
            if isinstance(selected, str) and selected.strip():
                return selected.strip()
        except (ModelRoutingUnavailableError, OllamaProviderError, PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError, ValueError):
            pass
    return None


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def build_openai_compat_router() -> APIRouter:
    router = APIRouter(tags=["openai-compat"])

    @router.get("/v1/models")
    async def list_v1_models(request: Request) -> dict[str, Any]:
        gateway: PluginGateway = request.app.state.plugin_gateway
        now_ts = int(time.time())
        data: list[dict[str, Any]] = [
            {
                "id": "deeppanda-auto",
                "object": "model",
                "created": now_ts,
                "owned_by": "deeppanda-router",
            },
            {
                "id": "deeppanda-sovereign",
                "object": "model",
                "created": now_ts,
                "owned_by": "deeppanda-sovereign-titan",
            },
            {
                "id": MUTANT_MODEL_ID,
                "object": "model",
                "created": now_ts,
                "owned_by": "deeppanda-mutant-hybrid",
            },
        ]
        try:
            res = await gateway.invoke("ollama", "models", {})
            models = res.get("models", []) if isinstance(res, dict) else []
            seen = {"deeppanda-auto", "deeppanda-sovereign", MUTANT_MODEL_ID}
            for item in models:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or item.get("model") or "").strip()
                if name and name not in seen:
                    seen.add(name)
                    data.append(
                        {
                            "id": name,
                            "object": "model",
                            "created": now_ts,
                            "owned_by": "deeppanda-local",
                        }
                    )
        except (OllamaProviderError, PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=503, detail=f"Model list unavailable: {exc}") from exc
        return {"object": "list", "data": data}

    @router.post("/v1/chat/completions", response_model=None)
    async def create_v1_chat_completion(
        body: OpenAIChatCompletionRequest,
        request: Request,
    ) -> JSONResponse | StreamingResponse:
        gateway: PluginGateway = request.app.state.plugin_gateway
        routing: ModelRoutingPreferences | None = getattr(request.app.state, "model_routing", None)
        normalized = _normalize_messages(body.messages)
        area = _infer_routing_area(normalized)
        target_model = await _select_target_model(gateway, routing, body.model, area)

        system_parts = [m["content"] for m in normalized if m["role"] == "system"]
        convo = [m for m in normalized if m["role"] != "system"]
        last_user = convo[-1]["content"]
        history = convo[:-1]

        if target_model == MUTANT_MODEL_ID:
            mutant_out = await run_mutant_turn(
                gateway,
                routing or ModelRoutingPreferences(),
                message=last_user,
                prior_messages=history,
                supplied_tools=[],
                capabilities_text="",
            )
            reply_text = mutant_out["content"]
            resolved_model = MUTANT_MODEL_ID
        elif target_model in {"deeppanda-sovereign", "native-brain"}:
            sov_intent = classify_sovereign_intent(last_user, "agent")
            max_new = min(int(body.max_tokens or 640), 1024)
            temp_val = float(body.temperature or 0.0)
            reply_text = ""
            synth_prop = detect_sovereign_synthesis_proposal(last_user)
            ro_tool = None if synth_prop is not None else detect_sovereign_readonly_tool(last_user)
            if synth_prop is not None:
                preview_json = ""
                try:
                    prev = await gateway.invoke(
                        synth_prop["preview_plugin"],
                        synth_prop["preview_action"],
                        synth_prop["preview_args"],
                    )
                    preview_json = f"\n\n```json\n{json.dumps(prev, ensure_ascii=False, indent=2)[:1200]}\n```"
                except Exception:  # noqa: BLE001
                    preview_json = ""
                reply_text = (
                    f"### 🧬 {synth_prop['title_tr']}\n\n"
                    f"Bu işlem diske sentezlenmiş mühendislik paketi yazacağı için onay kapısı (`approved=true`) gerektirir. "
                    f"Hedef eylem: `{synth_prop['plugin']}.{synth_prop['action']}` (`{json.dumps(synth_prop['args'], ensure_ascii=False)}`)."
                    f"{preview_json}"
                )
            elif ro_tool is not None:
                try:
                    t_res = await gateway.invoke(ro_tool[0], ro_tool[1], ro_tool[2])
                    reply_text = (
                        f"### ⚡ `{ro_tool[0]}.{ro_tool[1]}` Canlı Çıktısı\n\n"
                        f"```json\n{json.dumps(t_res, ensure_ascii=False, indent=2)[:1600]}\n```"
                    )
                except Exception:  # noqa: BLE001
                    reply_text = ""
            if not reply_text and sov_intent == "chat":
                norm_q = normalize_chat_prompt_key(last_user)
                r_chat = await gateway.invoke(
                    "deeppanda_native_brain",
                    "infer",
                    {"task": "CHAT", "input": f"mesaj={norm_q[:180]}", "max_new_tokens": min(max_new, 220), "temperature": temp_val},
                )
                cand = str(r_chat.get("output") or "").strip()
                if verify_native_chat_relevance(last_user, cand):
                    reply_text = cand
            elif sov_intent == "plan":
                r_plan = await gateway.invoke(
                    "deeppanda_native_brain",
                    "infer",
                    {"task": "PLAN", "input": f"gorev={last_user[:180]}", "max_new_tokens": min(max_new, 260), "temperature": temp_val},
                )
                cand = str(r_plan.get("output") or "").strip()
                if verify_native_plan_relevance(last_user, cand):
                    reply_text = cand
            else:
                r_code = await gateway.invoke(
                    "deeppanda_native_brain",
                    "infer",
                    {"task": "PURECODE", "input": f"gorev={last_user[:180]}", "max_new_tokens": max_new, "temperature": temp_val},
                )
                cand = str(r_code.get("output") or "").strip()
                if verify_native_code_relevance(last_user, cand):
                    pure = canonicalize_to_dp_purecode(cand, task_hint=last_user[:80]) or cand
                    sbx = execute_dp_purecode_sandbox(pure)
                    sig = analyze_dp_code_signature(pure)
                    badge = f"# [Sovereign Titan | Signature={round(sig['signature_score']*100)}% | Selftest={'PASS' if sbx.get('passed') else 'STATIC'}]\n"
                    reply_text = f"```python\n{badge}{pure}\n```"
            if not reply_text:
                # Executive fallback via local specialist
                fb_mdl = await _select_target_model(gateway, routing, "deeppanda-auto", area)
                fb_payload: dict[str, Any] = {"message": last_user, "messages": history}
                if fb_mdl:
                    fb_payload["model"] = fb_mdl
                fb_res = await gateway.invoke("ollama", "chat", fb_payload)
                fb_raw = str(((fb_res.get("message") or {}).get("content")) or "")
                if sov_intent == "code":
                    conv = canonicalize_to_dp_purecode(fb_raw, task_hint=last_user[:80])
                    reply_text = f"```python\n{conv}\n```" if conv else fb_raw
                else:
                    reply_text = fb_raw
            resolved_model = "deeppanda-sovereign"
        else:
            ollama_payload: dict[str, Any] = {
                "message": last_user,
                "messages": history,
            }
            if target_model:
                ollama_payload["model"] = target_model
            if system_parts:
                ollama_payload["system_prompt"] = "\n\n".join(system_parts)[:MAX_MESSAGE_CHARS]
            options: dict[str, Any] = {}
            if body.temperature is not None:
                options["temperature"] = body.temperature
            if body.max_tokens is not None:
                options["num_predict"] = body.max_tokens
            if options:
                ollama_payload["options"] = options

            try:
                result = await gateway.invoke("ollama", "chat", ollama_payload)
            except (OllamaProviderError, PluginNotFoundError, PluginActionNotFoundError, httpx.HTTPError) as exc:
                raise HTTPException(status_code=503, detail=f"Local model inference failed: {exc}") from exc

            msg_obj = result.get("message") if isinstance(result, dict) else {}
            reply_text = str((msg_obj or {}).get("content") or "") if isinstance(msg_obj, dict) else ""
            resolved_model = str(result.get("model") or target_model or body.model or "deeppanda-local")
        try:
            asyncio.create_task(
                asyncio.to_thread(
                    get_shadow_harvester().observe_turn,
                    provider="openai_v1_ide_bridge",
                    model=resolved_model,
                    user_prompt=last_user,
                    assistant_reply=reply_text,
                )
            )
        except Exception as exc:  # noqa: BLE001
            _ = exc
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
        created_ts = int(time.time())

        if body.stream:
            async def _sse_chunks() -> AsyncIterator[str]:
                role_chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": resolved_model,
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                }
                yield f"data: {json.dumps(role_chunk, ensure_ascii=False)}\n\n"
                step = 256
                for offset in range(0, max(1, len(reply_text)), step):
                    piece = reply_text[offset : offset + step]
                    content_chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created_ts,
                        "model": resolved_model,
                        "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(content_chunk, ensure_ascii=False)}\n\n"
                stop_chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": resolved_model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
                yield f"data: {json.dumps(stop_chunk, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(
                _sse_chunks(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        prompt_tokens = sum(_estimate_tokens(m["content"]) for m in normalized)
        completion_tokens = _estimate_tokens(reply_text)
        return JSONResponse(
            content={
                "id": completion_id,
                "object": "chat.completion",
                "created": created_ts,
                "model": resolved_model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": reply_text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
            }
        )

    @router.post("/v1/systemone")
    async def system_one_decision_endpoint(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Geçerli bir JSON gövdesi bekleniyor.") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON gövdesi bir nesne (object) olmalıdır.")
        try:
            result = await asyncio.to_thread(evaluate_system_one_decisions, body)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return JSONResponse(content=result)

    return router
