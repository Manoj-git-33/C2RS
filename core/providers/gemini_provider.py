"""Google Gemini LLM provider implementation using the official google-genai SDK."""

from __future__ import annotations

import json
import logging
import time
from typing import Optional, Type, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from core.providers.base_provider import (
    LLMProvider,
    LLMProviderError,
    LLMResponse,
    TokenUsage,
)

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)


class GeminiProvider(LLMProvider):
    """Gemini backend supporting structured JSON output, retries, timeouts, and token tracking."""

    def __init__(
        self,
        api_key: Optional[str],
        model: str = "gemini-2.5-flash",
        fallback_model: Optional[str] = "gemini-3.5-flash-lite",
        timeout_seconds: int = 60,
        max_retries: int = 3,
    ) -> None:
        if not api_key or api_key == "your_gemini_api_key_here":
            raise LLMProviderError(
                "GEMINI_API_KEY is not configured. Set it in your .env file or environment."
            )
        self.model = model
        self.fallback_model = fallback_model if fallback_model != model else None
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Generate content via Gemini with optional Pydantic structured output."""
        effective_prompt = prompt
        config_kwargs: dict = {"temperature": temperature}
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if response_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            schema_dict = response_schema.model_json_schema()
            if self._schema_has_additional_properties(schema_dict):
                effective_prompt = (
                    f"{prompt}\n\n"
                    "Respond with valid JSON strictly conforming to this JSON Schema:\n"
                    f"```json\n{json.dumps(schema_dict, indent=2)}\n```"
                )
            else:
                config_kwargs["response_schema"] = response_schema

        config = types.GenerateContentConfig(**config_kwargs)

        models_to_try = [self.model]
        if self.fallback_model:
            models_to_try.append(self.fallback_model)

        last_exc: Optional[Exception] = None
        for active_model in models_to_try:
            for attempt in range(1, self.max_retries + 2):
                try:
                    response = self._client.models.generate_content(
                        model=active_model,
                        contents=effective_prompt,
                        config=config,
                    )
                    text = response.text or ""
                    parsed = None
                    if response_schema is not None:
                        if getattr(response, "parsed", None) is not None:
                            parsed = response.parsed
                        elif text:
                            # Remove optional Markdown JSON code fences before validation.
                            json_lines = text.strip().splitlines()

                            if json_lines and json_lines[0].strip().startswith("```"):
                                json_lines = json_lines[1:]

                            if json_lines and json_lines[-1].strip() == "```":
                                json_lines = json_lines[:-1]

                            json_text = "\n".join(json_lines).strip()

                            parsed = response_schema.model_validate_json(json_text)

                    usage = self._extract_usage(response)
                    logger.debug(
                        "Gemini call succeeded (model=%s, tokens=%d)",
                        active_model,
                        usage.total_tokens,
                    )
                    return LLMResponse(
                        text=text,
                        parsed=parsed,
                        model=active_model,
                        usage=usage,
                    )
                except ValueError as exc:
                    raise LLMProviderError(f"Invalid Gemini request/schema: {exc}") from exc
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    logger.warning(
                        "Gemini API call failed on %s attempt %d/%d: %s",
                        active_model,
                        attempt,
                        self.max_retries + 1,
                        exc,
                    )
                    if attempt <= self.max_retries:
                        delay = min(2 ** attempt, 20)
                        time.sleep(delay)
            if active_model != models_to_try[-1]:
                logger.warning(
                    "Primary model %s exhausted retries; falling back to %s",
                    active_model,
                    models_to_try[-1],
                )

        raise LLMProviderError(
            f"Gemini API call failed after retries on {models_to_try}: {last_exc}"
        ) from last_exc

    @classmethod
    def _schema_has_additional_properties(cls, obj: object) -> bool:
        if isinstance(obj, dict):
            if "additionalProperties" in obj:
                return True
            return any(cls._schema_has_additional_properties(v) for v in obj.values())
        if isinstance(obj, list):
            return any(cls._schema_has_additional_properties(item) for item in obj)
        return False

    @staticmethod
    def _extract_usage(response: object) -> TokenUsage:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return TokenUsage()
        prompt_tokens = getattr(meta, "prompt_token_count", 0) or 0
        completion_tokens = getattr(meta, "candidates_token_count", 0) or 0
        total_tokens = getattr(meta, "total_token_count", 0) or (
            prompt_tokens + completion_tokens
        )
        return TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )
