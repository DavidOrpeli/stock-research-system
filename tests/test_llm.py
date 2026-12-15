from __future__ import annotations

import pytest

from research.config import llm_settings, load_file_config
from research.llm import LLMClient, LLMDisabled, TokenBudgetExceeded, extract_json
from research.config import LLMSettings


def test_extract_json_plain_and_fenced():
    assert extract_json('{"a": 1}')["a"] == 1
    assert extract_json("```json\n{\"b\": 2}\n```")["b"] == 2
    assert extract_json("noise {\"c\": 3} trailing")["c"] == 3
    assert "raw_text" in extract_json("not json at all")


def test_disabled_without_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = LLMClient(llm_settings())
    assert client.enabled is False
    with pytest.raises(LLMDisabled):
        client.chat([{"role": "user", "content": "hi"}])


def test_retries_and_budget():
    calls = {"n": 0}

    def flaky(url, headers, body):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("temp")
        return {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        }

    settings = LLMSettings(
        api_key="test-key-not-a-real-secret",
        base_url="https://example.invalid/v1",
        model="gpt-6-luna",
        max_steps=2,
        max_tokens_per_call=100,
        max_total_tokens=200,
        retries=3,
        web_search_tool=False,
        temperature=0.0,
    )
    client = LLMClient(settings, http_post=flaky)
    out = client.complete_json(system="s", user="u", label="t")
    assert out["ok"] is True
    assert client.usage.steps == 1
    with pytest.raises(TokenBudgetExceeded):
        # second call hits max_steps=2 then third would exceed — actually max_steps 2 allows one more
        client.chat([{"role": "user", "content": "x"}])
        client.chat([{"role": "user", "content": "y"}])


def test_token_budget_total():
    def huge(url, headers, body):
        return {
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 20},
        }

    settings = LLMSettings(
        api_key="test-key-not-a-real-secret",
        base_url="https://example.invalid/v1",
        model="gpt-6-luna",
        max_steps=20,
        max_tokens_per_call=50,
        max_total_tokens=100,
        retries=1,
        web_search_tool=False,
        temperature=0.0,
    )
    client = LLMClient(settings, http_post=huge)
    client.chat([{"role": "user", "content": "a"}])
    with pytest.raises(TokenBudgetExceeded):
        client.chat([{"role": "user", "content": "b"}])


def test_config_model_override(monkeypatch):
    cfg = load_file_config()
    assert cfg["llm"]["model"] == "gpt-6-luna"
    assert "api_key" not in cfg["llm"]
    monkeypatch.setenv("LLM_MODEL", "my-custom-luna")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = llm_settings(cfg)
    assert s.model == "my-custom-luna"
    assert s.base_url == "https://example.invalid/v1"
    assert s.enabled is False
