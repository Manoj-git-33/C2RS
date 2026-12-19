"""Google Gemini LLM provider implementation using the official google-genai SDK."""

from __future__ import annotations

import json
import logging
import time
import random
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
        backup_api_key: Optional[str] = None,
    ) -> None:

        if not api_key or api_key == "your_gemini_api_key_here":
            raise LLMProviderError(
                "GEMINI_API_KEY is not configured."
            )

        self.model = model
        self.fallback_model = (
            fallback_model if fallback_model != model else None
        )
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

        http_options = types.HttpOptions(
            timeout=timeout_seconds * 1000
        )

        self._clients = [
            ("primary", genai.Client(
                api_key=api_key,
                http_options=http_options,
            ))
        ]

        if backup_api_key and backup_api_key != api_key:
            self._clients.append(
                ("backup", genai.Client(
                    api_key=backup_api_key,
                    http_options=http_options,
                ))
            )

        logger.info(
            "Gemini configured: primary key available=%s, backup key available=%s",
            True,
            len(self._clients) > 1,
        )

    @staticmethod
    def _get_status_code(exc: Exception) -> Optional[int]:
        """Extract HTTP status code from Gemini SDK exceptions."""
        for attr in ("code", "status_code"):
            value = getattr(exc, attr, None)
            if value is not None:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    pass

        return None

    @staticmethod
    def _get_retry_after(exc: Exception) -> Optional[float]:
        """Extract Retry-After when exposed by the SDK response."""
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)

        if headers:
            value = headers.get("Retry-After")
            if value:
                try:
                    return max(0.0, float(value))
                except (TypeError, ValueError):
                    pass

        return None

    def _retry_delay(
        self,
        attempt: int,
        exc: Exception,
    ) -> float:
        """Calculate exponential backoff with jitter."""
        retry_after = self._get_retry_after(exc)

        if retry_after is not None:
            return min(retry_after, 60.0)

        base_delay = min(2 ** attempt, 30)
        jitter = random.uniform(0, 1.5)

        return base_delay + jitter
            
    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:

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

        retryable_status_codes = {
            408, 429, 500, 502, 503, 504
        }

        last_exc: Optional[Exception] = None

        for client_index, (key_name, active_client) in enumerate(self._clients):

            logger.info("Trying Gemini %s API key", key_name)

            switch_key = False

            for model_index, active_model in enumerate(models_to_try):

                for attempt in range(1, self.max_retries + 2):

                    try:
                        response = active_client.models.generate_content(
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
                                json_lines = text.strip().splitlines()

                                if (
                                    json_lines
                                    and json_lines[0].strip().startswith("```")
                                ):
                                    json_lines = json_lines[1:]

                                if (
                                    json_lines
                                    and json_lines[-1].strip() == "```"
                                ):
                                    json_lines = json_lines[:-1]

                                json_text = "\n".join(json_lines).strip()

                                parsed = response_schema.model_validate_json(
                                    json_text
                                )

                        usage = self._extract_usage(response)

                        logger.info(
                            "Gemini success: key=%s, model=%s, attempt=%d",
                            key_name,
                            active_model,
                            attempt,
                        )

                        return LLMResponse(
                            text=text,
                            parsed=parsed,
                            model=active_model,
                            usage=usage,
                        )

                    except ValueError as exc:
                        raise LLMProviderError(
                            f"Invalid Gemini response or schema: {exc}"
                        ) from exc

                    except Exception as exc:

                        last_exc = exc
                        status_code = self._get_status_code(exc)

                        logger.warning(
                            "Gemini failure: key=%s, model=%s, "
                            "attempt=%d/%d, HTTP=%s, error=%s",
                            key_name,
                            active_model,
                            attempt,
                            self.max_retries + 1,
                            status_code,
                            exc,
                        )

                        # Authentication failure: switch API key.
                        if status_code in {401, 403}:
                            logger.warning(
                                "Gemini %s key authentication failed.",
                                key_name,
                            )
                            switch_key = True
                            break

                        # Non-retryable error.
                        if status_code not in retryable_status_codes:
                            raise LLMProviderError(
                                f"Non-retryable Gemini error "
                                f"(HTTP {status_code}): {exc}"
                            ) from exc

                        # Retry temporary errors.
                        if attempt <= self.max_retries:

                            delay = self._retry_delay(attempt, exc)

                            logger.warning(
                                "Retrying %s model %s in %.2f seconds",
                                key_name,
                                active_model,
                                delay,
                            )

                            time.sleep(delay)

                if switch_key:
                    break

                if model_index < len(models_to_try) - 1:
                    logger.warning(
                        "Switching to fallback model: %s",
                        models_to_try[model_index + 1],
                    )

            # Move to backup key after primary key failure/exhaustion.
            if client_index < len(self._clients) - 1:
                logger.warning(
                    "Switching from Gemini %s key to backup key.",
                    key_name,
                )

        raise LLMProviderError(
            f"Gemini API failed with all configured keys and models. "
            f"Last error: {last_exc}"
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
