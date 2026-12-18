"""Response cache on disk, keyed by SHA-256 of (model, prompt, schema_version). Atomic writes."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .base import LLMClient, LLMResult, sha256_text

log = logging.getLogger(__name__)


def atomic_write_text(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, then rename. A reader never sees a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class LLMCache:
    def __init__(self, folder: Path):
        self.folder = Path(folder)

    @staticmethod
    def key(model: str, prompt: str, schema_version: str) -> str:
        return sha256_text(model, prompt, schema_version)

    def get(self, key: str) -> dict[str, Any] | None:
        try:
            return json.loads((self.folder / f"{key}.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def put(self, key: str, data: dict[str, Any]) -> None:
        atomic_write_text(self.folder / f"{key}.json", json.dumps(data, ensure_ascii=False))


class CachedClient:
    """Wraps a client. A hit returns the stored result with cost_usd = 0 and cache_hit = True."""

    def __init__(self, inner: LLMClient, cache: LLMCache):
        self.inner, self.cache = inner, cache

    def complete_json(
        self, model: str, prompt: str, schema: dict[str, Any], *, temperature: float, max_tokens: int,
        reasoning: dict[str, Any] | None = None, system: str = "",
    ) -> LLMResult:
        key = self.cache.key(model, prompt, str(schema.get("version", "")))
        if system:  # the static part of the prompt changes the output too
            key = sha256_text(key, system)
        if reasoning is not None:  # reasoning changes the output, so it is part of the key
            key = sha256_text(key, json.dumps(reasoning, sort_keys=True))
        hit = self.cache.get(key)
        if hit is not None:
            log.info("llm cache hit %s", key[:12])
            return LLMResult(**{**hit, "cost_usd": 0.0, "cache_hit": True})
        result = self.inner.complete_json(model, prompt, schema, temperature=temperature, max_tokens=max_tokens,
                                          reasoning=reasoning, system=system)
        self.cache.put(key, {k: v for k, v in asdict(result).items() if k != "cache_hit"})
        return result
