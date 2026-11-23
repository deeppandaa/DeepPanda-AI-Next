from __future__ import annotations

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

_TRUE_VALUES = {"1", "true", "on", "yes"}
_FALSE_VALUES = {"", "0", "false", "off", "no"}


class LLMSettingsError(ValueError):
    pass


class DeepPandaLLMSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    default_provider: Literal["qwen", "gemini", "anthropic", "openai"] = "qwen"
    judge_provider: Literal["gemini", "anthropic", "openai", "qwen"] = "gemini"
    judge_enabled: bool = False
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    qwen_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-2.5-flash", min_length=1, max_length=200)
    openai_model: str = Field(default="gpt-4.1", min_length=1, max_length=200)
    anthropic_model: str = Field(default="claude-sonnet-4-6", min_length=1, max_length=200)

    @classmethod
    def from_env(cls) -> DeepPandaLLMSettings:
        raw_enabled = os.getenv("ENABLE_JUDGE_MODE", "false").strip().casefold()
        if raw_enabled in _TRUE_VALUES:
            judge_enabled = True
        elif raw_enabled in _FALSE_VALUES:
            judge_enabled = False
        else:
            raise LLMSettingsError(
                "ENABLE_JUDGE_MODE yalnız true/false, on/off, yes/no veya 1/0 olabilir."
            )
        try:
            return cls.model_validate({
                "default_provider": os.getenv("DEFAULT_PROVIDER", "qwen").strip().casefold(),
                "judge_provider": os.getenv("JUDGE_PROVIDER", "gemini").strip().casefold(),
                "judge_enabled": judge_enabled,
                "gemini_api_key": os.getenv("GEMINI_API_KEY") or None,
                "openai_api_key": os.getenv("OPENAI_API_KEY") or None,
                "anthropic_api_key": os.getenv("ANTHROPIC_API_KEY") or None,
                "qwen_api_key": os.getenv("QWEN_API_KEY") or None,
                "gemini_model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
                "openai_model": os.getenv("OPENAI_MODEL", "gpt-4.1").strip(),
                "anthropic_model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6").strip(),
            })
        except ValidationError as exc:
            raise LLMSettingsError(
                "LLM yapılandırması geçersiz: " + "; ".join(
                    f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                    for item in exc.errors(include_url=False, include_input=False)
                )
            ) from exc

    def judge_configured(self) -> bool:
        if self.judge_provider == "qwen":
            return True
        key_map = {
            "gemini": self.gemini_api_key,
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
        }
        secret = key_map.get(self.judge_provider)
        return bool(secret.get_secret_value()) if secret else False
