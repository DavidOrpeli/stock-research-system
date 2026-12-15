"""Keyless web-search fallback (DuckDuckGo HTML). Used when the provider has no search tool."""

from __future__ import annotations

import re
from html import unescape
from typing import Any
from urllib.parse import quote_plus, unquote

from research.market import TIMEOUT, USER_AGENT, _ssl_context

DDG = "https://html.duckduckgo.com/html/"


def web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
    import urllib.request

    body = f"q={quote_plus(query)}&kl=us-en".encode()
    req = urllib.request.Request(
        DDG,
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return [{"title": "search_failed", "url": "", "snippet": str(exc)}]
    return _parse_ddg(html, max_results)


def _parse_ddg(html: str, max_results: int) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    for m in re.finditer(
        r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</(?:a|td|div)',
        html,
        re.I | re.S,
    ):
        href, title, snip = m.group(1), m.group(2), m.group(3)
        title = unescape(re.sub(r"<[^>]+>", "", title)).strip()
        snip = unescape(re.sub(r"<[^>]+>", "", snip)).strip()
        url = _unwrap_ddg(href)
        if title and url:
            results.append({"title": title, "url": url, "snippet": snip[:400]})
        if len(results) >= max_results:
            break
    if results:
        return results
    # looser fallback
    for m in re.finditer(r'uddg=([^&"]+)', html):
        url = unquote(m.group(1))
        results.append({"title": url, "url": url, "snippet": ""})
        if len(results) >= max_results:
            break
    return results


def _unwrap_ddg(href: str) -> str:
    if "uddg=" in href:
        m = re.search(r"uddg=([^&]+)", href)
        if m:
            return unquote(m.group(1))
    return href
