"""Anthropic Message Batches API: submit, wait, read results. Plain httpx, no SDK."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from ..llm.base import LLMError

log = logging.getLogger(__name__)


class BatchAPI:
    def __init__(self, url: str, version: str, *, key: str | None = None, transport: httpx.BaseTransport | None = None):
        key = key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set (put it in backend/.env)")
        self.url = url.rstrip("/")
        self._http = httpx.Client(timeout=120, transport=transport, headers={
            "x-api-key": key, "anthropic-version": version, "content-type": "application/json"})

    def _check(self, resp: httpx.Response) -> httpx.Response:
        if resp.status_code != 200:
            raise LLMError(f"Batches API HTTP {resp.status_code}: {resp.text[:500]}")
        return resp

    def submit(self, requests: list[dict[str, Any]]) -> str:
        """requests: [{"custom_id": ..., "params": {Messages API body}}]. Returns the batch id."""
        return self._check(self._http.post(self.url, json={"requests": requests})).json()["id"]

    def status(self, batch_id: str) -> dict[str, Any]:
        return self._check(self._http.get(f"{self.url}/{batch_id}")).json()

    def wait(self, batch_id: str, poll_seconds: float, max_hours: float,
             sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
        deadline = time.monotonic() + max_hours * 3600
        while True:
            info = self.status(batch_id)
            if info.get("processing_status") == "ended":
                return info
            log.info("batch %s: %s %s", batch_id, info.get("processing_status"), info.get("request_counts"))
            if time.monotonic() > deadline:
                raise LLMError(f"batch {batch_id} has not ended after {max_hours} h")
            sleep(poll_seconds)

    def results(self, batch_id: str) -> Iterator[dict[str, Any]]:
        """One dict per request: {"custom_id", "result": {"type": succeeded|errored|canceled|expired, ...}}.
        Order is not the submit order; match on custom_id."""
        resp = self._check(self._http.get(f"{self.url}/{batch_id}/results"))
        for line in resp.text.splitlines():
            if line.strip():
                yield json.loads(line)
