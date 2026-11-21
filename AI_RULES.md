# DeepPanda AI Coding Rules

## Core principles

- Keep changes small, testable, and narrowly scoped.
- Preserve public function and class signatures unless backward compatibility is explicitly included.
- Prefer focused classes and modules over isolated, oversized scripts.
- Validate external data, plugin payloads, model output, and agent arguments with strict Pydantic models.
- Never hardcode API keys, credentials, tokens, or private configuration.
- Read secrets from environment variables or the existing protected local provider store.
- Do not log or return secret values.

## Architecture

- Add OOP abstractions only where multiple real implementations need the same contract.
- Keep provider-specific HTTP, authentication, and response parsing inside the provider implementation.
- Keep existing plugin APIs compatible; adapters should delegate instead of duplicating behavior.
- A model recommendation is not execution approval. Mutating operations still require the repository's existing approval gates.

## Model providers and judging

- LLM implementations derive from `BaseLLMProvider`.
- Provider requests and responses use strict Pydantic schemas.
- Gemini, Qwen/Ollama, and future providers must expose the same `complete` and `list_models` contract.
- A judge result must be parsed as structured JSON and validated before it can influence an accepted result.
- Judge failures remain explicit and do not silently replace the primary model's output.

## Validation and delivery

- Add focused tests for new behavior and relevant failure modes.
- Run the smallest useful test set, then the broader regression suite for cross-cutting changes.
- Keep installer, Docker, Web, and Qt behavior aligned when a shared contract changes.
- Do not weaken lint, type, approval, persistence, or security checks to make a change pass.
