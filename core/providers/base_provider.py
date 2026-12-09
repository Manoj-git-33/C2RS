"""Abstract base interface for LLM providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class TokenUsage:
    """Tracks token consumption for a single LLM call."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class LLMResponse:
    """Standardized response returned by any LLM provider."""

    text: str
    parsed: Optional[Any] = None
    model: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider fails after retries."""


class LLMProvider(ABC):
    """Provider-independent interface for all LLM backends."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Send a prompt to the LLM and return a standardized LLMResponse."""
        raise NotImplementedError
