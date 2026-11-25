from __future__ import annotations

from app.llm.providers import BaseLLMProvider
from app.llm.schemas import JudgeReview, LLMComparison, LLMRequest, LLMResponse
from pydantic import ValidationError


class LLMComparisonError(ValueError):
    pass


class LLMComparator:
    def __init__(self, candidate: BaseLLMProvider, judge: BaseLLMProvider) -> None:
        self.candidate = candidate
        self.judge = judge

    async def compare(self, request: LLMRequest) -> LLMComparison:
        candidate = await self.candidate.complete(request)
        return await self.review(request, candidate)

    async def review(self, request: LLMRequest, candidate: LLMResponse) -> LLMComparison:
        review_prompt = (
            "Önceki çözümü bağımsız olarak doğrula. Yalnız JSON döndür. "
            "Şema: {\"approved\": boolean, \"summary\": string, "
            "\"risks\": [string], \"alternative\": string, \"confidence\": integer 0-100}. "
            "approved yalnız çözüm doğru, uygulanabilir ve güvenliyse true olmalı. "
            "Ret veya düşük güven durumunda alternative alanında çalıştırmadan uygulanmayacak, "
            "kısa ve düzeltilmiş bir öneri sun.\n\n"
            f"İstek:\n{request.message}\n\nÇözüm:\n{candidate.content}"
        )
        judge_response = await self.judge.complete(LLMRequest(
            message=review_prompt,
            model=request.model,
            system_prompt="Sıfır güven varsayımıyla çalışan bağımsız kod değerlendirme hakemisin.",
            response_schema=JudgeReview.model_json_schema(),
        ))
        try:
            review = JudgeReview.model_validate_json(judge_response.content)
        except (ValidationError, ValueError) as exc:
            raise LLMComparisonError(
                f"{self.judge.provider_id} hakem yanıtı doğrulanamadı; sonuç otomatik kabul edilmedi."
            ) from exc
        return LLMComparison(
            candidate=candidate,
            review=review,
            judge=judge_response,
            accepted=review.approved,
            confidence=review.confidence if review.approved else min(review.confidence, 49),
        )
