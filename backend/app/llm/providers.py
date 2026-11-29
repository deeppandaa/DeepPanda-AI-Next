from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.llm.schemas import LLMRequest, LLMResponse


class BaseLLMProvider(ABC):
    provider_id: str

    @abstractmethod
    async def list_models(self) -> list[str]:
        """Return the models currently available to this provider."""

    @abstractmethod
    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Complete one validated request without executing tools."""


class OllamaQwenLLMProvider(BaseLLMProvider):
    provider_id = "qwen"

    def __init__(self, plugin: Any) -> None:
        self._plugin = plugin

    async def list_models(self) -> list[str]:
        result = await self._plugin.invoke("models", {})
        models = result.get("models", [])
        return sorted(
            {
                str(item.get("name") or item.get("model"))
                for item in models
                if isinstance(item, dict) and (item.get("name") or item.get("model"))
            }
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        payload: dict[str, Any] = {
            "message": request.message,
            "model": request.model,
            "system_prompt": request.system_prompt,
            "messages": [message.model_dump() for message in request.messages],
        }
        if request.response_schema is not None:
            payload["format"] = "json"
            payload["response_schema"] = request.response_schema
        result = await self._plugin.invoke("chat", payload)
        message = result.get("message", {}) if isinstance(result, dict) else {}
        return LLMResponse.model_validate({
            "provider": self.provider_id,
            "model": str(result.get("model", request.model or "qwen")),
            "content": message.get("content"),
            "usage": result.get("usage"),
        })


class CloudLLMProvider(BaseLLMProvider):
    provider_id = "gemini"

    def __init__(self, plugin: Any, provider_id: str | None = None, *, gateway: bool = False) -> None:
        if provider_id is not None:
            self.provider_id = provider_id
        self._plugin = plugin
        self._gateway = gateway

    async def _invoke(self, action: str, payload: dict[str, Any]) -> Any:
        if self._gateway:
            return await self._plugin.invoke("cloud_providers", action, payload)
        return await self._plugin.invoke(action, payload)

    async def list_models(self) -> list[str]:
        result = await self._invoke("models", {"provider": self.provider_id})
        if result.get("status") == "auth_required":
            return []
        return list(result.get("models", []))

    async def complete(self, request: LLMRequest) -> LLMResponse:
        chat_payload: dict[str, Any] = {
            "provider": self.provider_id,
            "message": request.message,
            "model": request.model,
            "system_prompt": request.system_prompt,
            "messages": [message.model_dump() for message in request.messages],
        }
        if request.response_schema is not None:
            chat_payload["format"] = "json"
            chat_payload["response_schema"] = request.response_schema
        result = await self._invoke("chat", chat_payload)
        message = result.get("message", {}) if isinstance(result, dict) else {}
        return LLMResponse.model_validate({
            "provider": self.provider_id,
            "model": str(result.get("model", request.model or self.provider_id)),
            "content": message.get("content"),
            "usage": result.get("usage"),
        })


class GeminiLLMProvider(CloudLLMProvider):
    provider_id = "gemini"

    def __init__(self, plugin: Any, *, gateway: bool = False) -> None:
        super().__init__(plugin, "gemini", gateway=gateway)


class AnthropicClaudeLLMProvider(CloudLLMProvider):
    provider_id = "anthropic"

    def __init__(self, plugin: Any, *, gateway: bool = False) -> None:
        super().__init__(plugin, "anthropic", gateway=gateway)


class OpenAIGPTLLMProvider(CloudLLMProvider):
    provider_id = "openai"

    def __init__(self, plugin: Any, *, gateway: bool = False) -> None:
        super().__init__(plugin, "openai", gateway=gateway)
