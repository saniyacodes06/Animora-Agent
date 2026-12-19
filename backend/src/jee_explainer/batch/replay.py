"""The job's answer store and the ReplayClient the normal stages talk to.

A call is keyed by everything that shapes its answer (model, system, prompt, images, reasoning, max_tokens, and
the attempt). Same key in the store: the stored answer comes back with its real batch cost. Not there: the call
is added to `pending` as a ready Messages API body and the stage stops with Waiting.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..llm.base import LLMError, LLMResult, parse_json_text, sha256_text
from ..llm.cache import atomic_write_text

CACHE_WRITE_1H, CACHE_READ = 2.0, 0.1  # x input price (pricing page: 1 h write 2x; hit 0.1x Haiku, 0.05x Sonnet)


class Waiting(LLMError):
    """The answer is not in the store yet; the call went to `pending` for the next batch."""


@dataclass(frozen=True)
class BatchConfig:
    raw: dict[str, Any]

    @classmethod
    def load(cls, root: Path) -> BatchConfig:
        return cls(yaml.safe_load((Path(root) / "config" / "batch.yaml").read_text(encoding="utf-8")))

    def model(self, name: str) -> dict[str, Any]:
        if name not in self.raw["models"]:
            raise LLMError(f"config/batch.yaml models has no entry for {name!r}")
        return self.raw["models"][name]

    def cost_usd(self, name: str, usage: dict[str, Any]) -> float:
        p = self.model(name)["price"]
        units = (usage.get("input_tokens", 0) * p["input"] + usage.get("output_tokens", 0) * p["output"]
                 + usage.get("cache_creation_input_tokens", 0) * p["input"] * CACHE_WRITE_1H
                 + usage.get("cache_read_input_tokens", 0) * p["input"] * CACHE_READ)
        return units / 1_000_000 * self.raw.get("batch_discount", 0.5)

    def params(self, name: str, prompt: str, system: str, max_tokens: int, temperature: float,
               reasoning: dict[str, Any] | None, images: list[Path]) -> dict[str, Any]:
        """A Messages API body. Reasoning in models.yaml shape: {enabled: false} turns thinking off where the model
        allows it (Haiku), else low effort; {effort: x} is adaptive thinking at effort x; None keeps the defaults."""
        m = self.model(name)
        content: list[dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": mimetypes.guess_type(p.name)[0] or "image/png",
                                         "data": base64.b64encode(p.read_bytes()).decode()}} for p in images]
        content.append({"type": "text", "text": prompt})
        body: dict[str, Any] = {"model": m["id"], "max_tokens": max_tokens,
                                "messages": [{"role": "user", "content": content}]}
        if system:  # same rules for every question: cached for an hour, batches can take that long
            body["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
        if reasoning is not None and reasoning.get("enabled") is False and m.get("thinking_off_ok"):
            body["thinking"] = {"type": "disabled"}
            body["temperature"] = temperature  # sent only with thinking off, where it surely applies
        elif reasoning is not None:
            body["thinking"] = {"type": "adaptive"}
            body["output_config"] = {"effort": reasoning.get("effort", "low")}
        return body


class Store:
    """runs/_batch/<job>/answers/<key>.json: one file per answered call."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def get(self, key: str) -> dict[str, Any] | None:
        path = self.folder / f"{key}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        atomic_write_text(self.folder / f"{key}.json", json.dumps(record, ensure_ascii=False))

    def __contains__(self, key: str) -> bool:
        return (self.folder / f"{key}.json").is_file()


def record_from_live(model: str, result: LLMResult | None, error: str | None = None) -> dict[str, Any]:
    """A live (OpenRouter) answer -> the same store record a batch answer makes; cost is OpenRouter's own figure."""
    if result is None:
        return {"model": model, "error": error or "no answer", "cost_usd": 0.0}
    record = {"model": model, "raw": result.raw, "cost_usd": result.cost_usd, "live": True,
              "usage": {"input_tokens": result.tokens_in, "output_tokens": result.tokens_out,
                        "cache_read_input_tokens": result.cached_tokens}}
    if error:
        record["error"] = error
    return record


def record_from_result(line: dict[str, Any], model: str, config: BatchConfig) -> dict[str, Any]:
    """One results-file line -> what the store keeps. Errored, canceled and expired requests are not billed."""
    result = line.get("result") or {}
    if result.get("type") != "succeeded":
        return {"model": model, "error": f"batch request {result.get('type')}: "
                                         f"{json.dumps(result.get('error'))[:300]}", "cost_usd": 0.0}
    msg = result["message"]
    usage = msg.get("usage") or {}
    record = {"model": model, "raw": "".join(b.get("text", "") for b in msg.get("content") or []
                                             if b.get("type") == "text"),
              "stop_reason": msg.get("stop_reason"), "usage": usage, "cost_usd": config.cost_usd(model, usage)}
    if msg.get("stop_reason") == "max_tokens":
        record["error"] = f"output cut off at max_tokens ({usage.get('output_tokens')} tokens); raise it in the config"
    return record


@dataclass
class ReplayClient:
    """Implements LLMClient (plus images) over the store. `pending`: key -> {"model", "stage", "params"}."""

    store: Store
    config: BatchConfig
    pending: dict[str, dict[str, Any]]
    salt: str = ""  # the attempt: a fresh try must not get the failed answer back
    stage: str = ""  # label for the pending list and the report
    used: list[dict[str, Any]] = field(default_factory=list)  # answers served: stage, model, cost

    def complete_json(self, model: str, prompt: str, schema: dict[str, Any], *, temperature: float,
                      max_tokens: int, reasoning: dict[str, Any] | None = None, system: str = "",
                      images: list[Path] | None = None) -> LLMResult:
        images = list(images or [])
        digest = [hashlib.sha256(p.read_bytes()).hexdigest() for p in images]
        key = sha256_text(self.salt, model, system, prompt, json.dumps(reasoning, sort_keys=True), str(max_tokens),
                          *digest)
        hit = self.store.get(key)
        if hit is None:
            self.pending[key] = {"model": model, "stage": self.stage or _stage_of(prompt),
                                 "params": self.config.params(model, prompt, system, max_tokens, temperature,
                                                              reasoning, images),
                                 "args": {"prompt": prompt, "system": system, "max_tokens": max_tokens,
                                          "temperature": temperature, "reasoning": reasoning, "images": images}}
            raise Waiting("waiting for the next batch")
        usage = hit.get("usage") or {}
        result = LLMResult({}, hit.get("raw", ""), sha256_text(system, prompt), int(usage.get("input_tokens", 0)),
                           int(usage.get("output_tokens", 0)), float(hit.get("cost_usd", 0.0)),
                           cached_tokens=int(usage.get("cache_read_input_tokens", 0)))
        self.used.append({"stage": self.stage or _stage_of(prompt), "model": model, "cost_usd": result.cost_usd})
        if hit.get("error"):
            raise LLMError(hit["error"], result if hit.get("raw") is not None else None)
        try:
            result.parsed = parse_json_text(result.raw)
        except LLMError as e:
            raise LLMError(str(e), result) from e
        return result


def _stage_of(prompt: str) -> str:
    """Prompts start with 'TASK: WRITE_SCRIPT ...'; that names the step for the report."""
    first = prompt.split("\n", 1)[0]
    return first.removeprefix("TASK: ").split(" ")[0].lower() if first.startswith("TASK: ") else "call"
