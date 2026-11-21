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

    default_provider: Literal["qwen", "gemini"] = "qwen"
    judge_provider: Literal["gemini"] = "gemini"
    judge_enabled: bool = False
    gemini_api_key: SecretStr | None = None
    qwen_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-3-flash-preview", min_length=1, max_length=200)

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
                "qwen_api_key": os.getenv("QWEN_API_KEY") or None,
                "gemini_model": os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip(),
            })
        except ValidationError as exc:
            raise LLMSettingsError(
                "LLM yapılandırması geçersiz: " + "; ".join(
                    f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                    for item in exc.errors(include_url=False, include_input=False)
                )
            ) from exc

    def judge_configured(self) -> bool:
        return bool(self.gemini_api_key.get_secret_value()) if self.gemini_api_key else False
