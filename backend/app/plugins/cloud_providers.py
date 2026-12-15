from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from app.chat_streaming import completion_streaming, emit
from app.data_paths import cloud_providers_shared_config_path, resolve_ai_data_dir
from app.plugins.contracts import PluginManifest


class CloudProviderError(Exception):
    pass


class CloudProviderAuthRequired(CloudProviderError):
    def __init__(self, provider: CloudProvider) -> None:
        super().__init__(f"{provider.name} için oturum açılmamış.")
        self.provider = provider


@dataclass(frozen=True)
class CloudProvider:
    provider_id: str
    name: str
    base_url: str
    default_model: str
    key_url: str
    signup_url: str
    free_tier: bool
    aliases: tuple[str, ...] = ()
    extra_headers: dict[str, str] = field(default_factory=dict)
    key_header: str | None = None

    @property
    def env_prefix(self) -> str:
        return self.provider_id.upper().replace("-", "_")


PROVIDERS: dict[str, CloudProvider] = {
    provider.provider_id: provider
    for provider in (
        CloudProvider(
            "nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1",
            "meta/llama-3.1-8b-instruct", "https://build.nvidia.com/", "https://build.nvidia.com/",
            False, ("nvidia", "nim"),
        ),
        CloudProvider(
            "gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-3.5-flash", "https://aistudio.google.com/apikey", "https://aistudio.google.com/",
            True, ("gemini", "google"),
        ),
        CloudProvider(
            "kimi", "Moonshot Kimi", "https://api.moonshot.ai/v1", "kimi-k2-turbo-preview",
            "https://platform.moonshot.ai/console/api-keys", "https://platform.moonshot.ai/",
            True, ("kimi", "moonshot"),
        ),
        CloudProvider(
            "openai", "OpenAI GPT", "https://api.openai.com/v1", "gpt-4.1",
            "https://platform.openai.com/api-keys", "https://platform.openai.com/signup",
            False, ("gpt", "openai", "chatgpt"),
        ),
        CloudProvider(
            "anthropic", "Anthropic Claude", "https://api.anthropic.com/v1", "claude-sonnet-4-6",
            "https://console.anthropic.com/settings/keys", "https://console.anthropic.com/",
            False, ("claude", "anthropic"),
            extra_headers={"anthropic-version": "2023-06-01"}, key_header="x-api-key",
        ),
        CloudProvider(
            "groq", "Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile",
            "https://console.groq.com/keys", "https://console.groq.com/", True, ("groq",),
        ),
        CloudProvider(
            "openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "openrouter/auto",
            "https://openrouter.ai/settings/keys", "https://openrouter.ai/", True, ("openrouter",),
        ),
        CloudProvider(
            "deepseek", "DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat",
            "https://platform.deepseek.com/api_keys", "https://platform.deepseek.com/",
            False, ("deepseek",),
        ),
        CloudProvider(
            "mistral", "Mistral", "https://api.mistral.ai/v1", "mistral-small-latest",
            "https://console.mistral.ai/api-keys", "https://console.mistral.ai/", True,
            ("mistral", "codestral"),
        ),
        CloudProvider(
            "xai", "xAI Grok", "https://api.x.ai/v1", "grok-3",
            "https://console.x.ai/", "https://console.x.ai/", False, ("grok", "xai"),
        ),
        CloudProvider(
            "cerebras", "Cerebras", "https://api.cerebras.ai/v1", "llama-3.3-70b",
            "https://cloud.cerebras.ai/", "https://cloud.cerebras.ai/", True, ("cerebras",),
        ),
        CloudProvider(
            "github", "GitHub Models", "https://models.github.ai/inference", "openai/gpt-4.1-mini",
            "https://github.com/settings/personal-access-tokens", "https://github.com/marketplace/models",
            True, ("github models", "github"),
        ),
        CloudProvider(
            "huggingface", "Hugging Face", "https://router.huggingface.co/v1", "openai/gpt-oss-120b",
            "https://huggingface.co/settings/tokens", "https://huggingface.co/join", True,
            ("huggingface", "hugging face"),
        ),
        CloudProvider(
            "together", "Together AI", "https://api.together.ai/v1",
            "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free", "https://api.together.ai/settings/api-keys",
            "https://api.together.ai/", True, ("together",),
        ),
    )
}

CONSULT_TASKS: dict[str, str] = {
    "info": "Soruyu doğru, kısa ve kaynağı belirsiz noktaları belirterek yanıtla.",
    "code": "İstenen kodu eksiksiz, çalışır ve açıklamalı olarak yaz. Varsayımları belirt.",
    "review": (
        "Verilen kodu veya önceki yanıtı revize et: hataları, eksikleri ve iyileştirmeleri "
        "önem sırasıyla yaz, ardından düzeltilmiş sürümü ver."
    ),
    "debug": (
        "Hatanın kök nedenini bul. Önce olası nedeni ve kanıtını açıkla, sonra en küçük düzeltmeyi "
        "ve doğrulama adımını ver. Emin değilsen bunu açıkça söyle."
    ),
}

_ASK_VERBS = r"(sor|soralım|danış|danis|kullan|gönder|gonder|ask|ile\s+(cevapla|yanıtla|yanitla))"
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._\-:/+=]{16,512}$")
_MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._\-:/@]{1,200}$")
MAX_CONSULT_PROVIDERS = 6
_PROVIDER_FALLBACK_MODELS: dict[str, str] = {
    "gemini": "gemini-3.5-flash",
}
_RETIRED_PROVIDER_MODELS: dict[str, frozenset[str]] = {
    "gemini": frozenset({
        "gemini-1.5-flash",
        "gemini-1.5-pro",
        "gemini-2.0-flash",
        "models/gemini-1.5-flash",
        "models/gemini-2.0-flash",
    }),
}


def _sanitize_api_key(raw: Any) -> str:
    """Clean pasted API keys (strip whitespace, quotes, Bearer prefix, or ENV_VAR= assignment)."""
    if not isinstance(raw, str):
        return ""
    cleaned = raw.replace("\u200b", "").replace("\u00a0", " ").strip()
    if "=" in cleaned:
        left, _, right = cleaned.partition("=")
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{2,40}", left.strip()):
            cleaned = right.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"', "`"}:
        cleaned = cleaned[1:-1].strip()
    if cleaned.casefold().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"', "`"}:
        cleaned = cleaned[1:-1].strip()
    return cleaned


def auth_prompt(provider: CloudProvider) -> dict[str, Any]:
    return {
        "status": "auth_required",
        "provider": provider.provider_id,
        "provider_name": provider.name,
        "key_url": provider.key_url,
        "signup_url": provider.signup_url,
        "free_tier": provider.free_tier,
        "question": (
            f"{provider.name} için oturum açılmamış, bu yüzden istek gönderilmedi. "
            f"{provider.name} hesabında oturum açıp API anahtarı alabilir misiniz?"
        ),
    }


def detect_requested_provider(message: str) -> str | None:
    """Return a provider only when the user explicitly asks to use it, e.g. "gemini'ye sor"."""
    text = message.casefold()
    for provider in PROVIDERS.values():
        for alias in provider.aliases:
            pattern = rf"\b{re.escape(alias)}\b[\w'’]*\s+(?:\w+\s+){{0,2}}{_ASK_VERBS}\b"
            if re.search(pattern, text):
                return provider.provider_id
    return None


class CloudProvidersPlugin:
    manifest = PluginManifest(
        plugin_id="cloud_providers",
        display_name="Bulut API sağlayıcıları",
        description=(
            "Gemini, Kimi, GPT, Claude ve diğer OpenAI uyumlu API'lere yalnızca kullanıcı "
            "açıkça seçtiğinde soru gönderir; oturum yoksa durur ve oturum açmaya yönlendirir."
        ),
        actions=("catalog", "save_key", "remove_key", "models", "chat", "consult"),
    )

    def __init__(
        self,
        store_path: Path | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        data_dir = resolve_ai_data_dir()
        self._default_store = store_path is None
        self.store_path = store_path or data_dir / "cloud-providers.json"
        self.transport = transport
        self._lock = asyncio.Lock()

    def _shared_store_path(self) -> Path | None:
        if not self._default_store or os.getenv("PYTEST_CURRENT_TEST"):
            return None
        import sys as _sys

        if "pytest" in _sys.modules:
            return None
        shared = cloud_providers_shared_config_path()
        return None if shared == self.store_path else shared

    @staticmethod
    def _read_store_file(path: Path) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise CloudProviderError("Bulut sağlayıcı ayar dosyası okunamadı.") from exc
        return data if isinstance(data, dict) else {}

    def _read_store(self) -> dict[str, dict[str, str]]:
        shared = self._shared_store_path()
        merged: dict[str, dict[str, str]] = {}
        if shared is not None and shared.is_file():
            try:
                merged.update(self._read_store_file(shared))
            except CloudProviderError:
                pass
        local_data = self._read_store_file(self.store_path)
        for pid, entry in local_data.items():
            if isinstance(entry, dict) and (entry.get("api_key") or pid not in merged):
                merged[pid] = entry
        return merged

    @staticmethod
    def _write_store_file(path: Path, data: dict[str, dict[str, str]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".cloud-providers-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def _write_store(self, data: dict[str, dict[str, str]]) -> None:
        self._write_store_file(self.store_path, data)
        shared = self._shared_store_path()
        if shared is not None:
            try:
                self._write_store_file(shared, data)
            except OSError:
                pass

    @staticmethod
    def _provider(provider_id: Any) -> CloudProvider:
        if not isinstance(provider_id, str) or provider_id not in PROVIDERS:
            raise ValueError("Bilinmeyen bulut sağlayıcı.")
        return PROVIDERS[provider_id]

    @staticmethod
    def _normalize_configured_model(provider: CloudProvider, candidate: str | None) -> str:
        if not candidate:
            return provider.default_model
        retired = _RETIRED_PROVIDER_MODELS.get(provider.provider_id, frozenset())
        if candidate in retired:
            return provider.default_model
        return candidate

    @staticmethod
    def _fallback_model(provider: CloudProvider, attempted_model: str) -> str | None:
        bare = attempted_model.removeprefix("models/")
        if provider.provider_id == "gemini":
            if bare == "gemini-3.5-flash-lite":
                return None
            if bare == "gemini-3.5-flash":
                return "gemini-2.5-flash"
            return "gemini-3.5-flash"
        fallback = _PROVIDER_FALLBACK_MODELS.get(provider.provider_id)
        if not fallback or attempted_model == fallback or bare == fallback:
            return None
        return fallback

    def _credentials(self, provider: CloudProvider) -> tuple[str, str]:
        stored = self._read_store().get(provider.provider_id, {})
        key = stored.get("api_key", "") or os.getenv(f"{provider.env_prefix}_API_KEY") or ""
        raw_model = stored.get("model") or os.getenv(f"{provider.env_prefix}_MODEL")
        model = self._normalize_configured_model(provider, raw_model)
        return key, model

    def _headers(self, provider: CloudProvider, key: str) -> dict[str, str]:
        if provider.key_header:
            return {provider.key_header: key, **provider.extra_headers}
        return {"Authorization": f"Bearer {key}", **provider.extra_headers}

    @staticmethod
    def auth_prompt(provider: CloudProvider) -> dict[str, Any]:
        return auth_prompt(provider)

    def _catalog_entry(self, provider: CloudProvider, store: dict[str, dict[str, str]]) -> dict[str, Any]:
        stored = store.get(provider.provider_id, {})
        ui_key = bool(stored.get("api_key"))
        env_key = bool(os.getenv(f"{provider.env_prefix}_API_KEY"))
        raw_model = stored.get("model") or os.getenv(f"{provider.env_prefix}_MODEL")
        return {
            "id": provider.provider_id,
            "name": provider.name,
            "configured": ui_key or env_key,
            "key_source": "ui" if ui_key else ("env" if env_key else None),
            "model": self._normalize_configured_model(provider, raw_model),
            "free_tier": provider.free_tier,
            "key_url": provider.key_url,
            "signup_url": provider.signup_url,
        }

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "catalog":
            store = self._read_store()
            return {
                "providers": [self._catalog_entry(provider, store) for provider in PROVIDERS.values()],
                "tasks": list(CONSULT_TASKS),
            }
        if action == "save_key":
            return await self._save_key(payload)
        if action == "remove_key":
            provider = self._provider(payload.get("provider"))
            async with self._lock:
                store = self._read_store()
                removed_entry = store.pop(provider.provider_id, None)
                removed = removed_entry is not None
                self._write_store(store)
                if self._default_store and isinstance(removed_entry, dict):
                    env_name = f"{provider.env_prefix}_API_KEY"
                    if os.environ.get(env_name) == removed_entry.get("api_key"):
                        os.environ.pop(env_name, None)
            return {"provider": provider.provider_id, "removed": removed}
        if action == "models":
            return await self._models(self._provider(payload.get("provider")))
        if action == "chat":
            return await self._chat(payload)
        if action == "consult":
            return await self._consult(payload)
        raise ValueError(f"Unsupported cloud provider action: {action}")

    async def _save_key(self, payload: dict[str, Any]) -> dict[str, Any]:
        provider = self._provider(payload.get("provider"))
        clean_key = _sanitize_api_key(payload.get("api_key"))
        if not clean_key or not _KEY_PATTERN.fullmatch(clean_key):
            raise ValueError(
                "API anahtarı biçimi geçersiz görünüyor (boşluk/tırnak olmadan 16–512 karakter olmalıdır)."
            )
        model = payload.get("model")
        if isinstance(model, str):
            model = model.strip()
        if model and (not isinstance(model, str) or not _MODEL_PATTERN.fullmatch(model)):
            raise ValueError("Model adı geçersiz.")
        if model is not None and not isinstance(model, str):
            raise ValueError("Model adı geçersiz.")
        async with self._lock:
            store = self._read_store()
            entry = {"api_key": clean_key}
            if model:
                entry["model"] = model
            store[provider.provider_id] = entry
            self._write_store(store)
            if self._default_store:
                os.environ[f"{provider.env_prefix}_API_KEY"] = clean_key
        return self._catalog_entry(provider, self._read_store())

    def _client(self, provider: CloudProvider, timeout: float = 120.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=provider.base_url,
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=self.transport,
        )

    async def _models(self, provider: CloudProvider) -> dict[str, Any]:
        key, model = self._credentials(provider)
        if not key:
            return self.auth_prompt(provider)
        async with self._client(provider, 30.0) as client:
            response = await client.get("/models", headers=self._headers(provider, key))
            if provider.provider_id == "gemini" and response.status_code == 404:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(30.0, connect=10.0), transport=self.transport
                ) as fb_client:
                    response = await fb_client.get(
                        "https://generativelanguage.googleapis.com/v1beta/models",
                        headers={"x-goog-api-key": key},
                    )
        if response.status_code in {400, 401, 403}:
            self._check_response_status(provider, model, response.status_code, response.text)
        response.raise_for_status()
        data = response.json()
        items = (
            data.get("data") or data.get("models")
            if isinstance(data, dict)
            else data
        )
        names = sorted(
            {
                str(raw_id).removeprefix("models/")
                for item in items or []
                if isinstance(item, dict)
                for raw_id in (item.get("id") or item.get("name"),)
                if isinstance(raw_id, str) and raw_id.strip()
            }
        )
        return {"provider": provider.provider_id, "default_model": model, "models": names[:500]}

    async def _chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        provider = self._provider(payload.get("provider"))
        key, default_model = self._credentials(provider)
        if not key:
            raise CloudProviderAuthRequired(provider)
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be non-empty text.")
        model = payload.get("model") or default_model
        if not isinstance(model, str) or not _MODEL_PATTERN.fullmatch(model):
            raise ValueError("Model adı geçersiz.")
        chat_messages: list[dict[str, str]] = []
        system_prompt = payload.get("system_prompt")
        clean_system = system_prompt.strip() if isinstance(system_prompt, str) and system_prompt.strip() else ""
        if clean_system and provider.provider_id != "anthropic":
            chat_messages.append({"role": "system", "content": clean_system})
        for item in payload.get("messages") or []:
            if (
                isinstance(item, dict)
                and item.get("role") in {"user", "assistant"}
                and isinstance(item.get("content"), str)
            ):
                chat_messages.append({"role": item["role"], "content": item["content"]})
        chat_messages.append({"role": "user", "content": message})

        want_stream = completion_streaming() and payload.get("format") != "json"
        if want_stream:
            return await self._stream_or_json_chat(provider, key, model, clean_system, chat_messages, payload)

        async with self._client(provider) as client:
            if provider.provider_id == "anthropic":
                anthropic_body: dict[str, Any] = {
                    "model": model,
                    "max_tokens": int(payload.get("max_tokens") or 4096),
                    "messages": chat_messages,
                }
                if clean_system:
                    anthropic_body["system"] = clean_system
                response = await client.post(
                    "/messages",
                    headers=self._headers(provider, key),
                    json=anthropic_body,
                )
            else:
                candidates = [model]
                while len(candidates) < 3:
                    nxt = self._fallback_model(provider, candidates[-1])
                    if nxt and nxt not in candidates:
                        candidates.append(nxt)
                    elif provider.provider_id == "gemini" and "gemini-3.5-flash-lite" not in candidates:
                        candidates.append("gemini-3.5-flash-lite")
                    else:
                        break
                for idx_c, cand_mdl in enumerate(candidates):
                    model = cand_mdl
                    response = await client.post(
                        "/chat/completions",
                        headers=self._headers(provider, key),
                        json={"model": model, "messages": chat_messages, "stream": False},
                    )
                    if (
                        response.status_code == 404
                        or (provider.provider_id == "gemini" and response.status_code == 429)
                    ) and idx_c + 1 < len(candidates):
                        continue
                    break
        return self._parse_json_chat_response(provider, model, response)

    def _check_response_status(
        self, provider: CloudProvider, model: str, status_code: int, body_text: str = ""
    ) -> None:
        low_body = (body_text or "").casefold()
        if status_code in {401, 403} or (
            status_code == 400
            and any(cue in low_body for cue in ("api key not valid", "valid api key", "api_key_invalid", "invalid key"))
        ):
            raise CloudProviderError(
                f"{provider.name} API anahtarı geçersiz veya reddedildi; lütfen Google AI Studio/sağlayıcı anahtarını kontrol edin."
            )
        if status_code == 429:
            raise CloudProviderError(f"{provider.name} kota/limit aşıldı (429).")
        if status_code >= 400:
            raise CloudProviderError(
                f"{provider.name} isteği başarısız oldu (HTTP {status_code}); model adı '{model}' "
                "bu sağlayıcıda geçerli olmayabilir."
            )

    def _parse_json_chat_response(
        self, provider: CloudProvider, model: str, response: httpx.Response
    ) -> dict[str, Any]:
        self._check_response_status(provider, model, response.status_code, response.text)
        try:
            result = response.json()
        except ValueError as exc:
            raise CloudProviderError(f"{provider.name} geçersiz JSON döndürdü.") from exc

        content: str | None = None
        finish_reason: str | None = None
        if isinstance(result, dict) and isinstance(result.get("content"), list):
            parts = [
                block.get("text", "")
                for block in result["content"]
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
            ]
            content = "".join(parts)
            raw_stop = result.get("stop_reason")
            finish_reason = "stop" if raw_stop in {"end_turn", "stop_sequence", None} else str(raw_stop)
        else:
            choices = result.get("choices") if isinstance(result, dict) else None
            choice = choices[0] if isinstance(choices, list) and choices else None
            reply = choice.get("message") if isinstance(choice, dict) else None
            content = reply.get("content") if isinstance(reply, dict) else None
            finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise CloudProviderError(f"{provider.name} metin yanıtı döndürmedi.")
        normalized: dict[str, Any] = {
            "model": f"{provider.provider_id}:{result.get('model', model) if isinstance(result, dict) else model}",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": finish_reason,
            "provider": provider.provider_id,
        }
        if isinstance(result, dict) and isinstance(result.get("usage"), dict):
            normalized["usage"] = result["usage"]
        return normalized

    async def _stream_or_json_chat(
        self,
        provider: CloudProvider,
        key: str,
        model: str,
        clean_system: str,
        chat_messages: list[dict[str, str]],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        endpoint = "/messages" if provider.provider_id == "anthropic" else "/chat/completions"
        if provider.provider_id == "anthropic":
            req_body: dict[str, Any] = {
                "model": model,
                "max_tokens": int(payload.get("max_tokens") or 4096),
                "messages": chat_messages,
                "stream": True,
            }
            if clean_system:
                req_body["system"] = clean_system
        else:
            req_body = {"model": model, "messages": chat_messages, "stream": True}

        chunks: list[str] = []
        actual_model = model
        finish_reason: str | None = "stop"

        candidates = [model]
        while len(candidates) < 3:
            nxt = self._fallback_model(provider, candidates[-1])
            if nxt and nxt not in candidates:
                candidates.append(nxt)
            elif provider.provider_id == "gemini" and "gemini-3.5-flash-lite" not in candidates:
                candidates.append("gemini-3.5-flash-lite")
            else:
                break
        async with self._client(provider) as client:
            for idx, candidate in enumerate(candidates):
                req_body["model"] = candidate
                actual_model = candidate
                async with client.stream(
                    "POST", endpoint, headers=self._headers(provider, key), json=req_body
                ) as response:
                    if (
                        response.status_code == 404
                        or (provider.provider_id == "gemini" and response.status_code == 429)
                    ) and idx + 1 < len(candidates):
                        await response.aread()
                        continue
                    if response.status_code >= 400:
                        await response.aread()
                        self._check_response_status(provider, candidate, response.status_code, response.text)
                    content_type = response.headers.get("content-type", "").lower()
                    if "text/event-stream" not in content_type:
                        await response.aread()
                        parsed = self._parse_json_chat_response(provider, candidate, response)
                        text = parsed["message"]["content"]
                        if text:
                            await emit({"type": "token", "content": text})
                        return parsed

                    async for raw_line in response.aiter_lines():
                        line = raw_line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if not data_str or data_str == "[DONE]":
                            continue
                        try:
                            evt = json.loads(data_str)
                        except ValueError:
                            continue
                        if not isinstance(evt, dict):
                            continue
                        if isinstance(evt.get("model"), str) and evt["model"]:
                            actual_model = evt["model"]
                        if provider.provider_id == "anthropic":
                            evt_type = evt.get("type")
                            if evt_type == "message_start" and isinstance(evt.get("message"), dict):
                                m_name = evt["message"].get("model")
                                if isinstance(m_name, str) and m_name:
                                    actual_model = m_name
                            elif evt_type == "content_block_delta":
                                delta = evt.get("delta")
                                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                                    piece = delta.get("text")
                                    if isinstance(piece, str) and piece:
                                        chunks.append(piece)
                                        await emit({"type": "token", "content": piece})
                            elif evt_type == "message_delta" and isinstance(evt.get("delta"), dict):
                                sr = evt["delta"].get("stop_reason")
                                if sr:
                                    finish_reason = "stop" if sr in {"end_turn", "stop_sequence"} else str(sr)
                        else:
                            choices = evt.get("choices")
                            choice = choices[0] if isinstance(choices, list) and choices else None
                            if isinstance(choice, dict):
                                delta = choice.get("delta")
                                piece = delta.get("content") if isinstance(delta, dict) else None
                                if isinstance(piece, str) and piece:
                                    chunks.append(piece)
                                    await emit({"type": "token", "content": piece})
                                if choice.get("finish_reason"):
                                    finish_reason = str(choice["finish_reason"])
                    break

        full_text = "".join(chunks)
        if not full_text.strip():
            raise CloudProviderError(f"{provider.name} akışından metin yanıtı alınamadı.")
        return {
            "model": f"{provider.provider_id}:{actual_model}",
            "message": {"role": "assistant", "content": full_text},
            "done": True,
            "done_reason": finish_reason,
            "provider": provider.provider_id,
        }

    async def _consult(self, payload: dict[str, Any]) -> dict[str, Any]:
        providers = payload.get("providers")
        if (
            not isinstance(providers, list)
            or not providers
            or len(providers) > MAX_CONSULT_PROVIDERS
            or len(set(map(str, providers))) != len(providers)
        ):
            raise ValueError(f"1-{MAX_CONSULT_PROVIDERS} farklı sağlayıcı seçilmelidir.")
        resolved = [self._provider(item) for item in providers]
        task = payload.get("task", "info")
        if task not in CONSULT_TASKS:
            raise ValueError("Bilinmeyen danışma görevi.")
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > 20_000:
            raise ValueError("Soru 1-20000 karakter olmalıdır.")
        previous = payload.get("previous_answer")
        if previous is not None and (not isinstance(previous, str) or len(previous) > 40_000):
            raise ValueError("previous_answer en fazla 40000 karakter olabilir.")
        prompt = message
        if previous and previous.strip():
            prompt = f"{message}\n\n--- Yerel modelin önceki yanıtı (incele/revize et) ---\n{previous}"
        system_prompt = (
            "Bir DeepPanda kullanıcısına ikinci görüş veriyorsun. Türkçe yanıt ver. "
            f"Görev: {CONSULT_TASKS[task]}"
        )

        async def ask(provider: CloudProvider) -> dict[str, Any]:
            try:
                result = await self._chat(
                    {"provider": provider.provider_id, "message": prompt, "system_prompt": system_prompt}
                )
            except CloudProviderAuthRequired:
                return self.auth_prompt(provider)
            except (CloudProviderError, httpx.HTTPError) as exc:
                return {
                    "status": "error",
                    "provider": provider.provider_id,
                    "provider_name": provider.name,
                    "error": str(exc) or type(exc).__name__,
                }
            return {
                "status": "ok",
                "provider": provider.provider_id,
                "provider_name": provider.name,
                "model": result["model"],
                "content": result["message"]["content"],
            }

        results = await asyncio.gather(*(ask(provider) for provider in resolved))
        return {"task": task, "results": list(results)}
