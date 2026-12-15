"""OpenAI-compatible chat client with retries, token/step budgets, optional tools."""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from research.config import LLMSettings, llm_settings
from research.websearch import web_search


class LLMError(RuntimeError):
    pass


class LLMDisabled(LLMError):
    pass


class TokenBudgetExceeded(LLMError):
    pass


WEB_SEARCH_FN = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Keyless web search (DuckDuckGo). Use for news, competitors, industry context. Not a primary source.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 8},
            },
            "required": ["query"],
        },
    },
}


@dataclass
class LLMUsage:
    steps: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    calls: int = 0


class LLMClient:
    def __init__(
        self,
        settings: LLMSettings | None = None,
        http_post: Callable[[str, dict, dict], dict] | None = None,
    ) -> None:
        self.settings = settings or llm_settings()
        self.usage = LLMUsage()
        self._http_post = http_post or _http_post_json

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        json_mode: bool = False,
        label: str = "chat",
    ) -> dict[str, Any]:
        if not self.settings.enabled:
            raise LLMDisabled("LLM_API_KEY is not set")
        if self.usage.steps >= self.settings.max_steps:
            raise TokenBudgetExceeded(
                f"max_steps={self.settings.max_steps} reached at {label}"
            )
        if self.usage.tokens_in + self.usage.tokens_out >= self.settings.max_total_tokens:
            raise TokenBudgetExceeded(
                f"max_total_tokens={self.settings.max_total_tokens} reached at {label}"
            )

        body: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_tokens_per_call,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if tools:
            body["tools"] = tools
            if tool_choice:
                body["tool_choice"] = tool_choice

        url = f"{self.settings.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        data = self._post_with_retry(url, headers, body, label)
        self._account(data)
        return data

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        label: str,
        allow_search: bool = False,
    ) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        tools = None
        if allow_search and self.settings.web_search_tool:
            tools = [WEB_SEARCH_FN]
        for _ in range(6):
            raw = self.chat(messages, tools=tools, json_mode=True, label=label)
            choice = (raw.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            tcalls = msg.get("tool_calls") or []
            if tcalls:
                messages.append(msg)
                for tc in tcalls:
                    result = self._run_tool(tc)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id") or "",
                            "content": json.dumps(result, ensure_ascii=False)[:6000],
                        }
                    )
                continue
            content = msg.get("content") or ""
            return extract_json(content)
        raise LLMError(f"{label}: exceeded tool-call loop")

    def _run_tool(self, tc: dict[str, Any]) -> Any:
        fn = (tc.get("function") or {}).get("name")
        raw_args = (tc.get("function") or {}).get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except json.JSONDecodeError:
            args = {}
        if fn == "web_search":
            return web_search(args.get("query") or "", int(args.get("max_results") or 5))
        return {"error": f"unknown tool {fn}"}

    def _post_with_retry(
        self, url: str, headers: dict[str, str], body: dict[str, Any], label: str
    ) -> dict[str, Any]:
        last: Exception | None = None
        delay = 1.5
        for attempt in range(1, self.settings.retries + 1):
            try:
                return self._http_post(url, headers, body)
            except LLMError as exc:
                last = exc
                if "4" == str(exc)[:1] and "429" not in str(exc):
                    raise
                time.sleep(delay)
                delay *= 2
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(delay)
                delay *= 2
        raise LLMError(f"{label}: failed after retries: {last}") from last

    def _account(self, data: dict[str, Any]) -> None:
        self.usage.calls += 1
        self.usage.steps += 1
        usage = data.get("usage") or {}
        self.usage.tokens_in += int(usage.get("prompt_tokens") or 0)
        self.usage.tokens_out += int(usage.get("completion_tokens") or 0)


def _http_post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90, context=ssl.create_default_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:800]
        raise LLMError(f"HTTP {exc.code} {detail}") from exc


def extract_json(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        val = json.loads(text)
        return val if isinstance(val, dict) else {"value": val}
    except json.JSONDecodeError:
        pass
    fence = None
    if "```json" in text:
        fence = text.split("```json", 1)[1].split("```", 1)[0]
    elif "```" in text:
        fence = text.split("```", 1)[1].split("```", 1)[0]
    if fence:
        try:
            val = json.loads(fence.strip())
            return val if isinstance(val, dict) else {"value": val}
        except json.JSONDecodeError:
            pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            val = json.loads(text[start : end + 1])
            return val if isinstance(val, dict) else {"value": val}
        except json.JSONDecodeError:
            pass
    return {"raw_text": text[:4000]}
