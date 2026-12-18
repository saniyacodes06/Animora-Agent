"""LLM client protocol and result type."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class LLMResult:
    parsed: dict[str, Any]
    raw: str
    prompt_hash: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    cache_hit: bool = False
    cached_tokens: int = 0  # input tokens the provider read from its prompt cache (cheaper)


class LLMError(RuntimeError):
    """Hard LLM failure: HTTP error after retries, or output that is not a JSON object.

    `result` is set when the provider answered (and billed) but the output was unusable, so the run
    can still log the raw text and count the cost. Its `parsed` is empty.
    """

    def __init__(self, message: str, result: LLMResult | None = None):
        super().__init__(message)
        self.result = result


class LLMClient(Protocol):
    def complete_json(
        self, model: str, prompt: str, schema: dict[str, Any], *, temperature: float, max_tokens: int,
        reasoning: dict[str, Any] | None = None, system: str = "",
    ) -> LLMResult: ...


def sha256_text(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()


def parse_json_text(raw: str) -> dict[str, Any]:
    """Parse a JSON object from model text; tolerates ``` fences and text around the object."""
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("model output contains no JSON object")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"model output is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise LLMError("model output JSON is not an object")
    return data
