"""Runtime config. Secrets come from the process env or a gitignored local .env — never from git."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from research import ROOT

CONFIG_PATH = ROOT / "config" / "research.json"
DOTENV_PATH = ROOT / ".env"


def load_local_env(path: Path | None = None) -> Path | None:
    """Load KEY=VALUE lines from a local .env into os.environ.

    Existing environment variables win (so CI and explicit exports are not overridden).
    The file is gitignored; this never prints values.
    """
    target = path or DOTENV_PATH
    if not target.is_file():
        return None
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key] = value
    return target

DEFAULTS: dict[str, Any] = {
    "llm": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-6-luna",
        "max_steps": 20,
        "max_tokens_per_call": 3500,
        "max_total_tokens": 60000,
        "retries": 3,
        "web_search_tool": True,
        "temperature": 0.2,
    },
    "refresh": {
        "cadence": "weekly",
        "auto_full_after_earnings": True,
        "forms": ["8-K", "10-Q", "10-K", "4", "DEF 14A"],
    },
    "valuation": {
        "horizon_year": 2029,
        "default_wacc": 0.11,
        "terminal_growth": 0.025,
        "explicit_years": 5,
    },
}


def load_file_config(path: Path | None = None) -> dict[str, Any]:
    target = path or CONFIG_PATH
    if not target.exists():
        return json.loads(json.dumps(DEFAULTS))
    data = json.loads(target.read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(DEFAULTS))
    for key, val in data.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key].update(val)
        else:
            merged[key] = val
    return merged


@dataclass(frozen=True)
class LLMSettings:
    api_key: str | None
    base_url: str
    model: str
    max_steps: int
    max_tokens_per_call: int
    max_total_tokens: int
    retries: int
    web_search_tool: bool
    temperature: float

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


def llm_settings(file_cfg: dict[str, Any] | None = None) -> LLMSettings:
    load_local_env()
    cfg = (file_cfg or load_file_config())["llm"]
    key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or None
    if key:
        key = key.strip() or None
    return LLMSettings(
        api_key=key,
        base_url=(os.environ.get("LLM_BASE_URL") or cfg["base_url"]).rstrip("/"),
        model=os.environ.get("LLM_MODEL") or os.environ.get("LLM_MODEL_ID") or cfg["model"],
        max_steps=int(os.environ.get("LLM_MAX_STEPS") or cfg["max_steps"]),
        max_tokens_per_call=int(
            os.environ.get("LLM_MAX_TOKENS_PER_CALL") or cfg["max_tokens_per_call"]
        ),
        max_total_tokens=int(
            os.environ.get("LLM_MAX_TOTAL_TOKENS") or cfg["max_total_tokens"]
        ),
        retries=int(os.environ.get("LLM_RETRIES") or cfg["retries"]),
        web_search_tool=bool(cfg.get("web_search_tool", True)),
        temperature=float(os.environ.get("LLM_TEMPERATURE") or cfg.get("temperature") or 0.2),
    )
