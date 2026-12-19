"""Build compact, consistent context blocks for C-to-Rust model calls.

The builder removes only empty metadata (None, empty strings, empty lists/maps).
It deliberately preserves False, 0, and all non-empty source/analysis values.
It never truncates source code or silently drops non-empty analysis fields.
"""

from __future__ import annotations

import json
import logging
from math import ceil
from typing import Any

logger = logging.getLogger(__name__)


class ModelContextBuilder:
    """Centralized context serialization for migration-model stages."""

    @classmethod
    def _to_data(cls, value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json", exclude_none=True)
        if hasattr(value, "dict") and callable(value.dict):
            return value.dict(exclude_none=True)
        return value

    @classmethod
    def _remove_empty_metadata(cls, value: Any) -> Any:
        """Prune empty containers while preserving meaningful false/zero values."""
        value = cls._to_data(value)
        if isinstance(value, dict):
            compacted = {}
            for key, item in value.items():
                cleaned = cls._remove_empty_metadata(item)
                # Keep empty lists/maps: they can explicitly mean "none detected".
                if cleaned is None or cleaned == "":
                    continue
                compacted[key] = cleaned
            return compacted
        if isinstance(value, (list, tuple)):
            # Preserve list positions and explicit null/empty entries; they may be meaningful.
            return [cls._remove_empty_metadata(item) for item in value]
        return value

    @classmethod
    def json_section(cls, title: str, value: Any) -> str:
        """Serialize a model/dict compactly without discarding non-empty facts."""
        compacted = cls._remove_empty_metadata(value)
        payload = json.dumps(compacted, ensure_ascii=False, separators=(",", ":"), default=str)
        return f"{title}:\n```json\n{payload}\n```"

    @staticmethod
    def code_section(title: str, code: str, language: str) -> str:
        """Wrap code exactly as supplied; source is never truncated."""
        return f"{title}:\n```{language}\n{code}\n```"

    @staticmethod
    def text_section(title: str, value: str) -> str:
        return f"{title}:\n{value}"

    @classmethod
    def compose(cls, stage: str, *sections: str) -> str:
        """Join unique non-empty context blocks and log a rough size estimate."""
        unique_sections = list(dict.fromkeys(section for section in sections if section))
        prompt_context = "\n\n".join(unique_sections)
        char_count = len(prompt_context)
        estimated_tokens = ceil(char_count / 4) if char_count else 0
        logger.info(
            "Model context prepared (stage=%s, chars=%d, estimated_tokens=%d)",
            stage,
            char_count,
            estimated_tokens,
        )
        return prompt_context
