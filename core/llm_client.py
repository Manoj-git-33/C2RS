"""Provider-independent LLM client used by all migration agents."""

from __future__ import annotations

import logging
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from config.settings import Settings
from core.providers.base_provider import (
    LLMProvider,
    LLMProviderError,
    LLMResponse,
    TokenUsage,
)

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)


class LLMClient:
    """Facade over an LLMProvider with cumulative token tracking."""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider
        self.total_usage = TokenUsage()
        self.models_used: list[str] = []

    @classmethod
    def from_settings(cls, settings: Settings) -> "LLMClient":
        """Instantiate an LLMClient based on application settings."""
        provider_name = settings.llm_provider.strip().lower()
        if provider_name == "gemini":
            from core.providers.gemini_provider import GeminiProvider

            provider: LLMProvider = GeminiProvider(
                api_key=settings.gemini_api_key,
                backup_api_key=settings.gemini_backup_api_key,
                model=settings.gemini_model,
                fallback_model=settings.gemini_fallback_model,
                timeout_seconds=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
            return cls(provider=provider)
        raise LLMProviderError(f"Unsupported LLM provider: {settings.llm_provider}")

    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Delegate prompt generation to the configured provider and accumulate usage."""
        response = self._provider.generate(
            prompt=prompt,
            response_schema=response_schema,
            system_instruction=system_instruction,
            temperature=temperature,
        )
        self.total_usage.prompt_tokens += response.usage.prompt_tokens
        self.total_usage.completion_tokens += response.usage.completion_tokens
        self.total_usage.total_tokens += response.usage.total_tokens
        if response.model and response.model not in self.models_used:
            self.models_used.append(response.model)
        return response

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        """Generate and return a validated Pydantic model instance."""
        response = self.generate(
            prompt=prompt,
            response_schema=response_schema,
            system_instruction=system_instruction,
            temperature=temperature,
        )
        if isinstance(response.parsed, response_schema):
            return response.parsed
        return response_schema.model_validate_json(response.text)
