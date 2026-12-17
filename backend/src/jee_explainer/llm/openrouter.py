"""OpenRouter chat-completions client with JSON output and retry."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

from .base import LLMError, LLMResult, parse_json_text, sha256_text
from .cost import cost_from_tokens

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
RETRY_STATUS = {429, 500, 502, 503}


class OpenRouterClient:
    def __init__(
        self,
        prices: dict[str, dict[str, float]],
        *,
        timeout: float = 120.0,
        retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ):
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self.prices, self.retries = prices, retries
        self._http = httpx.Client(timeout=timeout, transport=transport, headers={"Authorization": f"Bearer {key}"})

    def complete_json(
        self, model: str, prompt: str, schema: dict[str, Any], *, temperature: float, max_tokens: int,
        reasoning: dict[str, Any] | None = None,
    ) -> LLMResult:
        # The prompt already holds the schema; json_object mode is ignored by models that lack it.
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "usage": {"include": True},
        }
        if reasoning is not None:
            body["reasoning"] = reasoning
        for attempt in range(self.retries + 1):
            try:
                resp = self._http.post(URL, json=body)
                if resp.status_code not in RETRY_STATUS:
                    break
                reason = f"HTTP {resp.status_code}"
            except httpx.TimeoutException as e:
                reason = f"timeout ({type(e).__name__})"
            if attempt == self.retries:
                raise LLMError(f"OpenRouter failed after {self.retries} retries: {reason}")
            log.warning("OpenRouter %s, retry %d/%d", reason, attempt + 1, self.retries)
            time.sleep(2**attempt)

        if resp.status_code != 200:
            raise LLMError(f"OpenRouter HTTP {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        if not data.get("choices"):
            raise LLMError(f"OpenRouter returned no choices: {str(data.get('error') or data)[:500]}")
        choice = data["choices"][0]
        raw = choice["message"].get("content") or ""
        usage = data.get("usage") or {}
        tokens_in, tokens_out = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        cost = usage.get("cost")
        if cost is None:
            cost = cost_from_tokens(tokens_in, tokens_out, self.prices[model])
        billed = LLMResult({}, raw, sha256_text(prompt), tokens_in, tokens_out, float(cost))
        if choice.get("finish_reason") == "length":
            thinking = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
            raise LLMError(f"output cut off at max_tokens={max_tokens} ({thinking} of {tokens_out} output tokens "
                           f"were reasoning); raise max_tokens or turn reasoning off in models.yaml", billed)
        try:
            billed.parsed = parse_json_text(raw)
        except LLMError as e:
            raise LLMError(str(e), billed) from e
        return billed
