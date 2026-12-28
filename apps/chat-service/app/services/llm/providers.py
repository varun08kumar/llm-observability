"""Provider / model catalogue.

Adding a new provider is intentionally trivial: append an entry here and set the
corresponding API key env var. LiteLLM handles the actual routing, so no code
changes are needed elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelInfo:
    id: str  # LiteLLM model identifier, e.g. "gpt-4o-mini" or "claude-3-5-sonnet-latest"
    label: str
    context_window: int


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    label: str
    api_key_setting: str  # attribute name on Settings holding the key
    models: list[ModelInfo] = field(default_factory=list)


# Registry of supported providers. OpenAI is enabled out of the box; the others
# light up automatically once their API key is configured.
PROVIDERS: dict[str, ProviderInfo] = {
    "openai": ProviderInfo(
        id="openai",
        label="OpenAI",
        api_key_setting="openai_api_key",
        models=[
            ModelInfo("gpt-4o-mini", "GPT-4o mini", 128_000),
            ModelInfo("gpt-4o", "GPT-4o", 128_000),
            ModelInfo("gpt-4.1-mini", "GPT-4.1 mini", 1_000_000),
        ],
    ),
    "groq": ProviderInfo(
        id="groq",
        label="Groq",
        api_key_setting="groq_api_key",
        models=[
            ModelInfo("groq/openai/gpt-oss-20b", "GPT-OSS 20B", 131_072),
            ModelInfo("groq/openai/gpt-oss-120b", "GPT-OSS 120B", 131_072),
            ModelInfo("groq/qwen/qwen3.8-27b", "Qwen 3.8 27B", 131_072),
        ],
    ),
    "gemini": ProviderInfo(
        id="gemini",
        label="Google Gemini",
        api_key_setting="gemini_api_key",
        models=[
            ModelInfo("gemini/gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", 1_048_576),
            ModelInfo("gemini/gemini-3.5-flash", "Gemini 3.5 Flash", 1_048_576),
        ],
    ),
    "anthropic": ProviderInfo(
        id="anthropic",
        label="Anthropic",
        api_key_setting="anthropic_api_key",
        models=[
            ModelInfo("anthropic/claude-sonnet-5-6", "Claude Sonnet 5.6", 1_000_000),
            ModelInfo("anthropic/claude-haiku-5-5", "Claude Haiku 5.5", 1_000_000),
            ModelInfo("anthropic/claude-opus-5-6", "Claude Opus 5.6", 1_000_000),
        ],
    ),
    "xai": ProviderInfo(
        id="xai",
        label="xAI Grok",
        api_key_setting="xai_api_key",
        models=[
            ModelInfo("xai/grok-2-latest", "Grok 2", 131_072),
        ],
    ),
}


def provider_for_model(model: str) -> str:
    """Resolve the provider id for a given model id."""

    if "/" in model:
        prefix = model.split("/", 1)[0]
        if prefix in PROVIDERS:
            return prefix
    for provider in PROVIDERS.values():
        if any(m.id == model for m in provider.models):
            return provider.id
    return "openai"  # sensible default for bare OpenAI model names
