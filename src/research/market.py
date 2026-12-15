"""Keyless market-data fetchers (Yahoo chart API, Stooq CSV fallback)."""

from __future__ import annotations

import csv
import io
import json
import ssl
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (compatible; stock-research-system/0.1; "
    "+https://github.com/DavidOrpeli/stock-research-system)"
)
TIMEOUT = 25


class MarketDataError(RuntimeError):
    pass


def _ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
            return resp.read()
    except urllib.error.URLError as exc:
        raise MarketDataError(f"GET failed for {url}: {exc}") from exc


def _bars_from_yahoo_chart(payload: dict[str, Any]) -> list[dict[str, Any]]:
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        error = (payload.get("chart") or {}).get("error")
        raise MarketDataError(f"Yahoo chart empty: {error}")
    node = result[0]
    timestamps = node.get("timestamp") or []
    quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    volumes = quote.get("volume") or []
    bars: list[dict[str, Any]] = []
    for i, ts in enumerate(timestamps):
        close = closes[i] if i < len(closes) else None
        if close is None:
            continue
        as_of = datetime.fromtimestamp(int(ts), tz=timezone.utc).date().isoformat()
        bars.append(
            {
                "as_of": as_of,
                "close": float(close),
                "open": _opt_float(opens, i),
                "high": _opt_float(highs, i),
                "low": _opt_float(lows, i),
                "volume": _opt_float(volumes, i),
                "source": "yahoo",
            }
        )
    return bars


def _opt_float(series: list[Any], i: int) -> float | None:
    if i >= len(series) or series[i] is None:
        return None
    return float(series[i])


def fetch_yahoo_history(ticker: str, range_spec: str = "2y") -> list[dict[str, Any]]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{ticker}?interval=1d&range={range_spec}&events=div%7Csplit"
    )
    raw = http_get(url)
    payload = json.loads(raw.decode("utf-8"))
    return _bars_from_yahoo_chart(payload)


def fetch_yahoo_quote_meta(ticker: str) -> dict[str, Any]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{ticker}?interval=1d&range=5d"
    )
    raw = http_get(url)
    payload = json.loads(raw.decode("utf-8"))
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        raise MarketDataError(f"No Yahoo meta for {ticker}")
    meta = result[0].get("meta") or {}
    return {
        "regular_market_price": meta.get("regularMarketPrice"),
        "chart_previous_close": meta.get("chartPreviousClose"),
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName"),
        "timezone": meta.get("exchangeTimezoneName"),
    }


def fetch_earnings_date(ticker: str) -> date | None:
    """Best-effort earnings date from Yahoo quoteSummary; None if unavailable."""
    url = (
        "https://query2.finance.yahoo.com/v10/finance/quoteSummary/"
        f"{ticker}?modules=calendarEvents"
    )
    try:
        raw = http_get(url)
        payload = json.loads(raw.decode("utf-8"))
    except (MarketDataError, json.JSONDecodeError):
        return None
    try:
        result = payload["quoteSummary"]["result"][0]["calendarEvents"]
        dates = result.get("earnings", {}).get("earningsDate") or []
        if not dates:
            return None
        ts = dates[0].get("raw")
        if ts is None:
            return None
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).date()
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def fetch_stooq_last(ticker: str) -> dict[str, Any] | None:
    symbol = ticker.lower()
    if "." not in symbol:
        symbol = f"{symbol}.us"
    url = f"https://stooq.com/q/l/?s={symbol}&f=sd2t2ohlcv&h&e=csv"
    try:
        raw = http_get(url)
    except MarketDataError:
        return None
    text = raw.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    row = next(reader, None)
    if not row:
        return None
    close = row.get("Close") or row.get("close")
    as_of = row.get("Date") or row.get("date")
    if not close or close == "N/D" or not as_of or as_of == "N/D":
        return None
    try:
        as_of_iso = date.fromisoformat(as_of).isoformat()
    except ValueError:
        try:
            as_of_iso = datetime.strptime(as_of, "%Y-%m-%d").date().isoformat()
        except ValueError:
            return None
    return {
        "as_of": as_of_iso,
        "close": float(close),
        "open": _csv_float(row.get("Open")),
        "high": _csv_float(row.get("High")),
        "low": _csv_float(row.get("Low")),
        "volume": _csv_float(row.get("Volume")),
        "source": "stooq",
    }


def _csv_float(value: str | None) -> float | None:
    if value is None or value in {"", "N/D"}:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def fetch_history(ticker: str, range_spec: str = "2y") -> list[dict[str, Any]]:
    try:
        bars = fetch_yahoo_history(ticker, range_spec=range_spec)
        if bars:
            return bars
    except MarketDataError:
        pass
    last = fetch_stooq_last(ticker)
    if last:
        return [last]
    raise MarketDataError(f"No market data for {ticker} from Yahoo or Stooq")
