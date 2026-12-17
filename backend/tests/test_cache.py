import os

import pytest

from jee_explainer.llm.cache import CachedClient, LLMCache, atomic_write_text
from jee_explainer.llm.fake import FakeClient

SCHEMA = {"version": "1"}


def _client(tmp_path):
    inner = FakeClient(lambda prompt: {"echo": prompt})
    return CachedClient(inner, LLMCache(tmp_path / "cache")), inner


def _ask(client, prompt, model="m"):
    return client.complete_json(model, prompt, SCHEMA, temperature=0, max_tokens=10)


def test_same_prompt_is_hit(tmp_path):
    client, inner = _client(tmp_path)
    first, second = _ask(client, "hello"), _ask(client, "hello")
    assert not first.cache_hit and second.cache_hit
    assert second.parsed == {"echo": "hello"} and second.cost_usd == 0
    assert len(inner.calls) == 1


def test_changed_prompt_or_model_is_miss(tmp_path):
    client, inner = _client(tmp_path)
    _ask(client, "hello")
    assert not _ask(client, "hello!").cache_hit
    assert not _ask(client, "hello", model="other").cache_hit
    assert len(inner.calls) == 3


def test_interrupted_write_leaves_no_partial_file(tmp_path, monkeypatch):
    target = tmp_path / "entry.json"

    def crash(*_a, **_k):
        raise OSError("disk died mid-write")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        atomic_write_text(target, '{"a": 1}')
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []  # temp file cleaned up too


def test_corrupt_entry_is_a_miss(tmp_path):
    client, inner = _client(tmp_path)
    _ask(client, "hello")
    for f in (tmp_path / "cache").glob("*.json"):
        f.write_text("{truncated")
    assert not _ask(client, "hello").cache_hit
    assert len(inner.calls) == 2


def test_reasoning_setting_is_part_of_the_key(tmp_path):
    client, inner = _client(tmp_path)
    _ask(client, "p")
    client.complete_json("m", "p", SCHEMA, temperature=0, max_tokens=10, reasoning={"enabled": False})
    assert len(inner.calls) == 2  # a reply made with reasoning on is never served when it is off
