from __future__ import annotations

from pathlib import Path

from research.config import load_local_env, llm_settings


def test_dotenv_loads_without_overriding(tmp_path: Path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        'LLM_API_KEY="local-test-key-not-a-secret"\n'
        "LLM_MODEL=from-dotenv\n"
        "LLM_BASE_URL=https://example.invalid/v1\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://already-set.example/v1")
    loaded = load_local_env(env_file)
    assert loaded == env_file
    settings = llm_settings()
    assert settings.api_key == "local-test-key-not-a-secret"
    assert settings.model == "from-dotenv"
    # explicit env wins
    assert settings.base_url == "https://already-set.example/v1"
    assert settings.enabled is True


def test_missing_dotenv_is_ok(tmp_path: Path):
    assert load_local_env(tmp_path / "nope.env") is None
