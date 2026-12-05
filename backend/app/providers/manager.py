"""Builds provider instances from settings. Orchestration asks this, never adapters directly."""
from app.core.config import Settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import Provider
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai_compat import SPECS, OpenAICompatProvider
from app.providers.openrouter import OpenRouterProvider


class ProviderManager:
    def __init__(self, providers: dict[str, Provider]):
        self._providers = providers

    @classmethod
    def from_settings(cls, s: Settings) -> "ProviderManager":
        def secret(v):
            return v.get_secret_value() if v else None

        providers: dict[str, Provider] = {
            "gemini": GeminiProvider(secret(s.gemini_api_key)),
            "openrouter": OpenRouterProvider(secret(s.openrouter_api_key), s.openrouter_base_url),
            "groq": GroqProvider(secret(s.groq_api_key)),
            "ollama": OllamaProvider(s.ollama_base_url),
        }
        for p in providers.values():
            p.max_retries = s.provider_max_retries
            p.default_timeout = max(p.default_timeout, s.provider_timeout_seconds) \
                if p.name == "ollama" else s.provider_timeout_seconds
        return cls(providers)

    @classmethod
    def for_keys(cls, s: Settings, keys: dict[str, str]) -> "ProviderManager":
        """Providers for one user: their own keys first; the server's env keys only if
        SERVER_KEYS_ENABLED. Ollama (a server-side endpoint) is shared; its URL is never user-set."""
        def pick(name: str, env):
            return keys.get(name) or (env.get_secret_value() if (s.server_keys_enabled and env) else None)

        providers: dict[str, Provider] = {
            "gemini": GeminiProvider(pick("gemini", s.gemini_api_key)),
            "openrouter": OpenRouterProvider(pick("openrouter", s.openrouter_api_key), s.openrouter_base_url),
            "groq": GroqProvider(pick("groq", s.groq_api_key)),
            "anthropic": AnthropicProvider(keys.get("anthropic")),
        }
        for spec in SPECS.values():  # OpenAI, Mistral, DeepSeek, xAI, Together: per-user keys only
            providers[spec.name] = OpenAICompatProvider(spec, keys.get(spec.name))
        if s.ollama_enabled:
            providers["ollama"] = OllamaProvider(s.ollama_base_url)
        for p in providers.values():
            p.max_retries = s.provider_max_retries
            p.default_timeout = max(p.default_timeout, s.provider_timeout_seconds) \
                if p.name == "ollama" else s.provider_timeout_seconds
        return cls(providers)

    def get(self, name: str) -> Provider:
        try:
            return self._providers[name]
        except KeyError:
            raise KeyError(f"Unknown provider: {name}") from None

    def names(self) -> list[str]:
        return list(self._providers)

    async def health(self):
        return [await p.health_check() for p in self._providers.values()]
