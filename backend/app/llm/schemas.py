from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LLMMessage(_StrictModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: StrictStr = Field(max_length=100_000)


class LLMRequest(_StrictModel):
    message: StrictStr = Field(min_length=1, max_length=20_000)
    model: StrictStr | None = Field(default=None, max_length=200)
    system_prompt: StrictStr | None = Field(default=None, max_length=20_000)
    messages: list[LLMMessage] = Field(default_factory=list, max_length=100)
    response_schema: dict[str, object] | None = None


class LLMResponse(_StrictModel):
    provider: StrictStr = Field(min_length=1, max_length=80)
    model: StrictStr = Field(min_length=1, max_length=240)
    content: StrictStr = Field(min_length=1, max_length=100_000)
    usage: dict[str, int | float] | None = None


class JudgeReview(_StrictModel):
    approved: bool
    summary: StrictStr = Field(min_length=1, max_length=4_000)
    risks: list[StrictStr] = Field(default_factory=list, max_length=20)
    alternative: StrictStr = Field(default="", max_length=40_000)
    confidence: int = Field(default=70, ge=0, le=100)


class LLMComparison(_StrictModel):
    candidate: LLMResponse
    review: JudgeReview
    judge: LLMResponse
    accepted: bool
    confidence: int = Field(default=0, ge=0, le=100)


class JudgeAudit(_StrictModel):
    status: Literal["ok", "unavailable", "disabled"]
    provider: StrictStr = Field(min_length=1, max_length=80)
    model: StrictStr | None = Field(default=None, max_length=240)
    accepted: bool | None = None
    risk_count: int = Field(default=0, ge=0, le=100)
    confidence: int = Field(default=0, ge=0, le=100)
    repair_suggested: bool = False
    error_type: StrictStr | None = Field(default=None, max_length=120)
