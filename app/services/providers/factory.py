"""Chooses the LLM provider from settings. Switching vendor = a new class + one line here + LLM_PROVIDER."""
from typing import Callable

from app.core.config import Settings
from app.services.providers.base import LLMProvider, ProviderError
from app.services.providers.state import ProviderState


def _anthropic(settings: Settings, state: ProviderState) -> LLMProvider:
    from app.services.providers.anthropic_provider import AnthropicProvider
    return AnthropicProvider(settings, state)


# Register new providers here, e.g. "acme": lambda s, st: AcmeProvider(s) (a ToolLoopProvider subclass).
PROVIDERS: dict[str, Callable[[Settings, ProviderState], LLMProvider]] = {
    "anthropic": _anthropic,
}


def make_provider(settings: Settings) -> LLMProvider:
    name = settings.llm_provider.strip().lower()
    factory = PROVIDERS.get(name)
    if factory is None:
        raise ProviderError(f"Unknown LLM_PROVIDER '{settings.llm_provider}'. Available: {', '.join(sorted(PROVIDERS))}")
    return factory(settings, ProviderState(settings.provider_state_file, name))
