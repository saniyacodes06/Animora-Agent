import json

import httpx
import pytest

from jee_explainer.llm import openrouter
from jee_explainer.llm.base import LLMError
from jee_explainer.llm.openrouter import OpenRouterClient

PRICES = {"m": {"input": 1.0, "output": 2.0}}


def _ok(content: str, usage: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": usage})


def _client(monkeypatch, responses: list):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(openrouter.time, "sleep", lambda _s: None)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return OpenRouterClient(PRICES, transport=httpx.MockTransport(handler)), seen


def _ask(client):
    return client.complete_json("m", "prompt", {}, temperature=0, max_tokens=10)


def test_retries_then_succeeds_and_computes_cost(monkeypatch):
    client, seen = _client(monkeypatch, [
        httpx.Response(429), httpx.ReadTimeout("slow"), httpx.Response(502),
        _ok('```json\n{"a": 1}\n```', {"prompt_tokens": 1000, "completion_tokens": 500}),
    ])
    r = _ask(client)
    assert r.parsed == {"a": 1} and (r.tokens_in, r.tokens_out) == (1000, 500)
    assert r.cost_usd == pytest.approx((1000 * 1.0 + 500 * 2.0) / 1e6)
    assert len(seen) == 4
    assert seen[0].headers["Authorization"] == "Bearer test-key"
    assert json.loads(seen[0].content)["response_format"] == {"type": "json_object"}


def test_usage_cost_preferred(monkeypatch):
    client, _ = _client(monkeypatch, [_ok('{"a": 1}', {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.5})])
    assert _ask(client).cost_usd == 0.5


def test_gives_up_after_three_retries(monkeypatch):
    client, seen = _client(monkeypatch, [httpx.Response(503)] * 4)
    with pytest.raises(LLMError, match="after 3 retries"):
        _ask(client)
    assert len(seen) == 4


def test_non_retryable_error_and_bad_json(monkeypatch):
    client, seen = _client(monkeypatch, [httpx.Response(401, text="bad key"), _ok("not json", {})])
    with pytest.raises(LLMError, match="HTTP 401"):
        _ask(client)
    assert len(seen) == 1
    with pytest.raises(LLMError):
        _ask(client)


def test_missing_key(monkeypatch):
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        OpenRouterClient(PRICES)


def test_cut_off_output_is_a_clear_billed_error(monkeypatch):
    # DeepSeek V4 Flash, 2026-12-15: all output tokens spent on reasoning, empty content.
    cut = httpx.Response(200, json={
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.001,
                  "completion_tokens_details": {"reasoning_tokens": 10}}})
    client, _ = _client(monkeypatch, [cut])
    with pytest.raises(LLMError, match="cut off at max_tokens=10 .10 of 10 output tokens were reasoning") as e:
        _ask(client)
    assert e.value.result.cost_usd == 0.001 and e.value.result.tokens_out == 10


def test_bad_json_keeps_raw_and_cost(monkeypatch):
    client, _ = _client(monkeypatch, [_ok("not json", {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.5})])
    with pytest.raises(LLMError, match="no JSON object") as e:
        _ask(client)
    assert e.value.result.raw == "not json" and e.value.result.cost_usd == 0.5


def test_reasoning_is_sent_only_when_set(monkeypatch):
    client, seen = _client(monkeypatch, [_ok("{}", {}), _ok("{}", {})])
    client.complete_json("m", "p", {}, temperature=0, max_tokens=10, reasoning={"enabled": False})
    _ask(client)
    assert json.loads(seen[0].content)["reasoning"] == {"enabled": False}
    assert "reasoning" not in json.loads(seen[1].content)


def test_system_prompt_is_cached_and_cached_tokens_read(monkeypatch):
    client, seen = _client(monkeypatch, [_ok("{}", {"prompt_tokens_details": {"cached_tokens": 900}}),
                                         _ok("{}", {})])
    result = client.complete_json("m", "user part", {}, temperature=0, max_tokens=10, system="static rules")
    first = json.loads(seen[0].content)["messages"]
    assert first[0] == {"role": "system", "content": [
        {"type": "text", "text": "static rules", "cache_control": {"type": "ephemeral"}}]}
    assert first[1] == {"role": "user", "content": "user part"}
    assert result.cached_tokens == 900
    _ask(client)
    assert [m["role"] for m in json.loads(seen[1].content)["messages"]] == ["user"]  # no system: one message


def test_json_schema_mode_sends_the_schema(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    seen = []
    client = OpenRouterClient(PRICES, response_format="json_schema", transport=httpx.MockTransport(
        lambda r: seen.append(r) or _ok("{}", {})))
    schema = {"$schema": "x", "version": "1", "type": "object", "required": ["beats"]}
    client.complete_json("m", "p", schema, temperature=0, max_tokens=10)
    fmt = json.loads(seen[0].content)["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["schema"] == {"type": "object", "required": ["beats"]}
