from __future__ import annotations

import asyncio
import os
import unittest
from unittest.mock import patch

from app.llm import (
    DeepPandaLLMSettings,
    GeminiLLMProvider,
    LLMComparator,
    LLMRequest,
    LLMSettingsError,
    OllamaQwenLLMProvider,
)
from app.llm.comparator import LLMComparisonError


class FakePlugin:
    def __init__(self, responses: dict[tuple[str, str], object]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def invoke(self, action: str, payload: dict[str, object]) -> object:
        self.calls.append((action, payload))
        value = self.responses[(payload.get("provider", ""), action)]
        if isinstance(value, Exception):
            raise value
        return value


class LLMProviderTests(unittest.TestCase):
    def test_llm_settings_validate_environment_without_exposing_secret_values(self) -> None:
        values = {
            "ENABLE_JUDGE_MODE": "on",
            "JUDGE_PROVIDER": "gemini",
            "DEFAULT_PROVIDER": "qwen",
            "GEMINI_API_KEY": "secret-value",
            "GEMINI_MODEL": "gemini-test",
        }
        with patch.dict(os.environ, values, clear=False):
            settings = DeepPandaLLMSettings.from_env()

        self.assertTrue(settings.judge_enabled)
        self.assertTrue(settings.judge_configured())
        self.assertNotIn("secret-value", settings.model_dump_json())

    def test_llm_settings_reject_invalid_judge_boolean(self) -> None:
        with (
            patch.dict(os.environ, {"ENABLE_JUDGE_MODE": "sometimes"}, clear=False),
            self.assertRaises(LLMSettingsError),
        ):
            DeepPandaLLMSettings.from_env()

    def test_qwen_adapter_preserves_plugin_contract_and_normalizes_response(self) -> None:
        plugin = FakePlugin({
            ("", "models"): {"models": [{"name": "qwen2.5-coder:7b"}]},
            ("", "chat"): {
                "model": "qwen2.5-coder:7b",
                "message": {"content": "answer"},
                "usage": {"total_tokens": 5},
            },
        })
        provider = OllamaQwenLLMProvider(plugin)

        models = asyncio.run(provider.list_models())
        response = asyncio.run(provider.complete(LLMRequest(message="hello")))

        self.assertEqual(models, ["qwen2.5-coder:7b"])
        self.assertEqual(response.provider, "qwen")
        self.assertEqual(response.content, "answer")
        self.assertIsNone(plugin.calls[1][1]["model"])

    def test_gemini_adapter_uses_existing_environment_backed_plugin(self) -> None:
        plugin = FakePlugin({
            ("gemini", "models"): {"provider": "gemini", "models": ["gemini-3.5-flash"]},
            ("gemini", "chat"): {
                "model": "gemini:gemini-3.5-flash",
                "message": {"content": "review"},
            },
        })
        provider = GeminiLLMProvider(plugin)

        models = asyncio.run(provider.list_models())
        response = asyncio.run(provider.complete(LLMRequest(message="review this")))

        self.assertEqual(models, ["gemini-3.5-flash"])
        self.assertEqual(response.provider, "gemini")
        self.assertEqual(plugin.calls[1][1]["provider"], "gemini")

    def test_comparator_requires_validated_judge_output(self) -> None:
        candidate_plugin = FakePlugin({
            ("", "chat"): {
                "model": "qwen2.5-coder:7b",
                "message": {"content": "candidate answer"},
            },
        })
        judge_plugin = FakePlugin({
            ("gemini", "chat"): {
                "model": "gemini:gemini-3.5-flash",
                "message": {
                    "content": '{"approved":true,"summary":"safe","risks":[],"alternative":"","confidence":88}'
                },
            },
        })
        comparator = LLMComparator(
            OllamaQwenLLMProvider(candidate_plugin),
            GeminiLLMProvider(judge_plugin),
        )

        result = asyncio.run(comparator.compare(LLMRequest(message="fix the issue")))

        self.assertTrue(result.accepted)
        self.assertEqual(result.candidate.content, "candidate answer")
        self.assertEqual(result.review.summary, "safe")
        self.assertEqual(result.confidence, 88)

    def test_comparator_rejects_unstructured_judge_output(self) -> None:
        candidate_plugin = FakePlugin({
            ("", "chat"): {"model": "qwen", "message": {"content": "candidate"}},
        })
        judge_plugin = FakePlugin({
            ("gemini", "chat"): {
                "model": "gemini",
                "message": {"content": "looks fine but this is not JSON"},
            },
        })
        comparator = LLMComparator(
            OllamaQwenLLMProvider(candidate_plugin),
            GeminiLLMProvider(judge_plugin),
        )

        with self.assertRaises(LLMComparisonError):
            asyncio.run(comparator.compare(LLMRequest(message="fix the issue")))

    def test_rejected_judge_caps_confidence_and_preserves_repair_alternative(self) -> None:
        candidate_plugin = FakePlugin({
            ("", "chat"): {"model": "qwen", "message": {"content": "risky candidate"}},
        })
        judge_plugin = FakePlugin({
            ("gemini", "chat"): {
                "model": "gemini",
                "message": {
                    "content": (
                        '{"approved":false,"summary":"unsafe","risks":["missing check"],'
                        '"alternative":"Add the missing validation first.","confidence":95}'
                    )
                },
            },
        })
        comparator = LLMComparator(
            OllamaQwenLLMProvider(candidate_plugin),
            GeminiLLMProvider(judge_plugin),
        )

        result = asyncio.run(comparator.compare(LLMRequest(message="fix the issue")))

        self.assertFalse(result.accepted)
        self.assertEqual(result.confidence, 49)
        self.assertEqual(result.review.alternative, "Add the missing validation first.")
