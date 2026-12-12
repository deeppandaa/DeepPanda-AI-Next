from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx
from app.chat_streaming import completion_streaming, emit, progress
from app.dynamic_shapes import snap_ollama_ctx_bucket
from app.plugins.contracts import PluginManifest


class OllamaApprovalRequired(Exception):
    pass


class OllamaProviderError(Exception):
    pass


class OllamaPlugin:
    manifest = PluginManifest(
        plugin_id="ollama",
        display_name="Ollama",
        description="Yerel Ollama modelleriyle sohbet, görsel analiz, model listeleme ve onaylı model indirme.",
        actions=("models", "chat", "embed", "pull"),
    )

    def __init__(self, base_url: str | None = None, default_model: str | None = None) -> None:
        self.base_url = (base_url or os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")).rstrip("/")
        self.default_model = default_model or os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")

    async def invoke(self, action: str, payload: dict[str, Any]) -> Any:
        timeout = httpx.Timeout(600.0, connect=5.0)
        async with httpx.AsyncClient(base_url=self.base_url, timeout=timeout) as client:
            if action == "models":
                response = await client.get("/api/tags")
                response.raise_for_status()
                catalog = self._decode(response)
                return {
                    "default_model": self.default_model,
                    "models": catalog.get("models", []),
                }
            if action == "pull":
                if payload.get("approved") is not True:
                    raise OllamaApprovalRequired("Downloading an Ollama model requires approved=true.")
                model = payload.get("model")
                if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,150}(?::[A-Za-z0-9._-]{1,80})?", model):
                    raise ValueError("model must be a valid Ollama model name.")
                if model.casefold().endswith(("-cloud", ":cloud")):
                    raise ValueError("Only local Ollama models can be pulled.")
                response = await client.post(
                    "/api/pull", json={"model": model, "stream": False}, timeout=httpx.Timeout(7_200.0, connect=5.0),
                )
                response.raise_for_status()
                result = self._decode(response)
                return {"model": model, "status": result.get("status", "unknown")}
            if action == "embed":
                model = payload.get("model")
                input_value = payload.get("input")
                if not isinstance(model, str) or not model.strip() or len(model) > 200:
                    raise ValueError("model must name an installed local embedding model.")
                if model.casefold().endswith(("-cloud", ":cloud")):
                    raise ValueError("Only local Ollama embedding models are allowed.")
                inputs = [input_value] if isinstance(input_value, str) else input_value
                if (
                    not isinstance(inputs, list)
                    or not 1 <= len(inputs) <= 64
                    or any(not isinstance(text, str) or not text.strip() or len(text) > 2_000 for text in inputs)
                ):
                    raise ValueError("input must contain 1 to 64 non-empty strings up to 2000 characters each.")
                if model.strip().lower() in {"intel-igpu-embed:768", "intel-igpu-embed"} or os.getenv("DP_EMBED_ON_INTEL_IGPU") == "1":
                    from app.intel_igpu_coprocessor import get_intel_igpu_dream_engine

                    igpu_eng = get_intel_igpu_dream_engine()
                    if igpu_eng.is_onnx_up_to_date():
                        res_igpu = igpu_eng.embed_texts(inputs, auto_export=False)
                        return {
                            "model": model,
                            "backend": res_igpu["backend"],
                            "embeddings": res_igpu["embeddings"],
                            "dimensions": res_igpu["dimensions"],
                        }
                response = await client.post("/api/embed", json={"model": model, "input": inputs})
                response.raise_for_status()
                result = self._decode(response)
                embeddings = result.get("embeddings")
                if not isinstance(embeddings, list) or len(embeddings) != len(inputs):
                    raise ValueError("Ollama returned an invalid embedding batch.")
                if any(not isinstance(vector, list) or not vector or any(not isinstance(value, (int, float)) for value in vector) for vector in embeddings):
                    raise ValueError("Ollama returned an invalid embedding vector.")
                dimensions = len(embeddings[0])
                if any(len(vector) != dimensions for vector in embeddings):
                    raise ValueError("Ollama returned inconsistent embedding dimensions.")
                return {"model": model, "embeddings": embeddings, "dimensions": dimensions}
            if action == "chat":
                raw_model = payload.get("model") or self.default_model
                if not isinstance(raw_model, str) or not raw_model.strip() or len(raw_model) > 200:
                    raise ValueError("model must be a non-empty string up to 200 characters.")
                chat_model = raw_model.strip()
                if "-cloud" in chat_model.casefold() or ":cloud" in chat_model.casefold():
                    raise ValueError("Ollama Cloud models are disabled; choose a local model.")
                messages = payload.get("messages", [])
                if (
                    not isinstance(messages, list)
                    or len(messages) > 120
                    or any(
                        not isinstance(item, dict)
                        or item.get("role") not in {"system", "user", "assistant", "tool"}
                        or not isinstance(item.get("content", ""), str)
                        or len(item.get("content", "")) > 200_000
                        for item in messages
                    )
                ):
                    raise ValueError("messages must contain valid chat messages.")
                messages = list(messages)
                system_prompt = payload.get("system_prompt")
                if isinstance(system_prompt, str) and system_prompt.strip():
                    if len(system_prompt) > 200_000:
                        raise ValueError("system_prompt exceeds the size limit.")
                    messages.insert(0, {"role": "system", "content": system_prompt})
                message = payload.get("message")
                if message is not None:
                    if not isinstance(message, str) or not message.strip() or len(message) > 200_000:
                        raise ValueError("message must be non-empty text when supplied.")
                    user_message: dict[str, Any] = {"role": "user", "content": message}
                elif not messages:
                    raise ValueError("message or messages must be provided.")
                images = payload.get("images")
                if images is not None and message is None:
                    raise ValueError("images require a new user message.")
                if images is not None:
                    if (
                        not isinstance(images, list)
                        or not 1 <= len(images) <= 4
                        or any(not isinstance(image, str) or not image or len(image) > 15_000_000 for image in images)
                    ):
                        raise ValueError("images must contain 1 to 4 base64 strings.")
                    user_message["images"] = images
                if message is not None:
                    messages.append(user_message)
                request_body = {
                    "model": chat_model,
                    "messages": messages,
                    "stream": False,
                }
                tools = payload.get("tools")
                if tools is not None:
                    if not isinstance(tools, list) or any(not isinstance(tool, dict) for tool in tools):
                        raise ValueError("tools must be a list of function tool definitions.")
                    request_body["tools"] = tools
                json_chat = payload.get("format") == "json"
                if json_chat:
                    response_schema = payload.get("response_schema")
                    if response_schema is not None and not isinstance(response_schema, dict):
                        raise ValueError("response_schema must be a JSON Schema object.")
                    request_body["format"] = response_schema or "json"
                options: dict[str, int | float] = {}
                if json_chat or "max_output_tokens" in payload:
                    max_output_tokens = payload.get("max_output_tokens", 700)
                    if (
                        isinstance(max_output_tokens, bool)
                        or not isinstance(max_output_tokens, int)
                        or not 1 <= max_output_tokens <= 8_192
                    ):
                        raise ValueError("max_output_tokens must be an integer from 1 to 8192.")
                    options.update(num_predict=max_output_tokens, temperature=0.2)
                max_context_tokens = payload.get("max_context_tokens")
                if max_context_tokens is not None:
                    if (
                        isinstance(max_context_tokens, bool)
                        or not isinstance(max_context_tokens, int)
                        or not 1_024 <= max_context_tokens <= 32_768
                    ):
                        raise ValueError("max_context_tokens must be an integer from 1024 to 32768.")
                    raw_floor = os.getenv("OLLAMA_CTX_BUCKET_FLOOR", "").strip()
                    ctx_floor = int(raw_floor) if raw_floor.isdigit() else 0
                    options["num_ctx"] = (
                        snap_ollama_ctx_bucket(max_context_tokens, floor_ctx=ctx_floor)
                        if ctx_floor > 0
                        else max_context_tokens
                    )
                if "temperature" in payload and payload["temperature"] is not None:
                    temp = payload["temperature"]
                    if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not 0.0 <= float(temp) <= 2.0:
                        raise ValueError("temperature must be a number from 0.0 to 2.0.")
                    options["temperature"] = float(temp)
                if "top_p" in payload and payload["top_p"] is not None:
                    top_p = payload["top_p"]
                    if isinstance(top_p, bool) or not isinstance(top_p, (int, float)) or not 0.0 < float(top_p) <= 1.0:
                        raise ValueError("top_p must be a number in (0.0, 1.0].")
                    options["top_p"] = float(top_p)
                if "repeat_penalty" in payload and payload["repeat_penalty"] is not None:
                    rp = payload["repeat_penalty"]
                    if isinstance(rp, bool) or not isinstance(rp, (int, float)) or not 0.5 <= float(rp) <= 2.0:
                        raise ValueError("repeat_penalty must be a number from 0.5 to 2.0.")
                    options["repeat_penalty"] = float(rp)
                if "num_keep" in payload and payload["num_keep"] is not None:
                    nk = payload["num_keep"]
                    if isinstance(nk, bool) or not isinstance(nk, int) or not 0 <= nk <= 4_096:
                        raise ValueError("num_keep must be an integer from 0 to 4096.")
                    options["num_keep"] = nk
                if "num_gpu" in payload and payload["num_gpu"] is not None:
                    ng = payload["num_gpu"]
                    if isinstance(ng, bool) or not isinstance(ng, int) or not 0 <= ng <= 999:
                        raise ValueError("num_gpu must be an integer from 0 to 999.")
                    options["num_gpu"] = ng
                if options:
                    request_body["options"] = options
                think = payload.get("think")
                if think is not None:
                    if not isinstance(think, bool):
                        raise TypeError("think must be a boolean when supplied with chat.")
                    request_body["think"] = think
                if completion_streaming() and payload.get("format") != "json":
                    request_body["stream"] = True
                    content_parts: list[str] = []
                    tool_calls: list[dict[str, Any]] = []
                    total_chars = 0
                    last_think_emit = 0.0
                    async with client.stream("POST", "/api/chat", json=request_body) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if not line:
                                continue
                            if len(line) > 1_000_000:
                                raise OllamaProviderError("Ollama stream frame exceeded the size limit.")
                            try:
                                chunk = json.loads(line)
                            except ValueError as exc:
                                raise OllamaProviderError("Ollama returned invalid streaming JSON.") from exc
                            if not isinstance(chunk, dict):
                                raise OllamaProviderError("Ollama returned an invalid streaming object.")
                            if chunk.get("error"):
                                raise OllamaProviderError(str(chunk["error"])[:500])
                            message_chunk = chunk.get("message", {})
                            if not isinstance(message_chunk, dict):
                                raise OllamaProviderError("Ollama returned an invalid streamed message.")
                            thinking_text = message_chunk.get("thinking", "")
                            if isinstance(thinking_text, str) and thinking_text:
                                now_m = time.monotonic()
                                if now_m - last_think_emit >= 1.5:
                                    last_think_emit = now_m
                                    await progress("thinking", "Model düşünüyor / Reasoning...")
                            text = message_chunk.get("content", "")
                            if not isinstance(text, str):
                                raise OllamaProviderError("Ollama returned invalid streamed content.")
                            total_chars += len(text)
                            if total_chars > 1_000_000:
                                raise OllamaProviderError("Ollama streamed answer exceeded the size limit.")
                            if text:
                                content_parts.append(text)
                                await emit({"type": "token", "content": text})
                            calls = message_chunk.get("tool_calls", [])
                            if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
                                raise OllamaProviderError("Ollama returned invalid streamed tool calls.")
                            tool_calls.extend(calls)
                            if len(tool_calls) > 64:
                                raise OllamaProviderError("Ollama streamed too many tool calls.")
                            if chunk.get("done") is True:
                                completed_message: dict[str, Any] = {
                                    "role": "assistant", "content": "".join(content_parts),
                                }
                                if tool_calls:
                                    completed_message["tool_calls"] = tool_calls
                                result = {**chunk, "message": completed_message}
                                result.pop("thinking", None)
                                return result
                    raise OllamaProviderError("Ollama stream ended before completion.")
                response = await client.post("/api/chat", json=request_body)
                response.raise_for_status()
                result = self._decode(response)
                result.pop("thinking", None)
                return result
        raise ValueError(f"Unsupported Ollama action: {action}")

    @staticmethod
    def _decode(response: httpx.Response) -> dict[str, Any]:
        try:
            result = response.json()
        except ValueError as exc:
            raise OllamaProviderError("Ollama returned invalid JSON.") from exc
        if not isinstance(result, dict):
            raise OllamaProviderError("Ollama returned an invalid response object.")
        return result