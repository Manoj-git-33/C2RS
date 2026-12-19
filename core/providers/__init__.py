"""Provider contracts with lazy concrete-provider imports."""
from importlib import import_module

_BASE = {
    "LLMProvider": ("core.providers.base_provider", "LLMProvider"),
    "LLMProviderError": ("core.providers.base_provider", "LLMProviderError"),
    "LLMResponse": ("core.providers.base_provider", "LLMResponse"),
    "TokenUsage": ("core.providers.base_provider", "TokenUsage"),
}
_EXPORTS = {**_BASE, "GeminiProvider": ("core.providers.gemini_provider", "GeminiProvider")}
__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(name)
    module_name, attribute = _EXPORTS[name]
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value
