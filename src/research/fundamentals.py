"""Assemble a facts pack from EDGAR + Yahoo (numbers only, no LLM)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from research.edgar import (
    annual_statements,
    fetch_companyfacts,
    fetch_submissions,
    recent_filings,
    resolve_cik,
)
from research.market import (
    MarketDataError,
    fetch_earnings_date,
    fetch_history,
    fetch_yahoo_quote_meta,
    http_get,
)


def fetch_yahoo_quote_summary(ticker: str) -> dict[str, Any]:
    modules = ",".join(
        [
            "price",
            "summaryDetail",
            "defaultKeyStatistics",
            "financialData",
            "earningsTrend",
            "calendarEvents",
            "incomeStatementHistory",
            "balanceSheetHistory",
            "cashflowStatementHistory",
            "recommendationTrend",
        ]
    )
    url = (
        "https://query2.finance.yahoo.com/v10/finance/quoteSummary/"
        f"{ticker}?modules={modules}"
    )
    payload = json.loads(http_get(url).decode("utf-8"))
    result = (payload.get("quoteSummary") or {}).get("result") or []
    if not result:
        err = (payload.get("quoteSummary") or {}).get("error")
        raise MarketDataError(f"Yahoo quoteSummary empty for {ticker}: {err}")
    return result[0]


def _raw(node: Any) -> Any:
    if isinstance(node, dict) and "raw" in node:
        return node["raw"]
    return node


def parse_yahoo_summary(summary: dict[str, Any]) -> dict[str, Any]:
    price_n = summary.get("price") or {}
    ks = summary.get("defaultKeyStatistics") or {}
    fd = summary.get("financialData") or {}
    sd = summary.get("summaryDetail") or {}
    trend = ((summary.get("earningsTrend") or {}).get("trend") or [])
    fwd_eps = None
    fwd_rev = None
    for row in trend:
        if row.get("period") in {"0y", "+1y"} and fwd_eps is None:
            grow = (row.get("earningsEstimate") or {}).get("avg")
            fwd_eps = _raw(grow)
            fwd_rev = _raw((row.get("revenueEstimate") or {}).get("avg"))
            if row.get("period") == "0y":
                break
    return {
        "name": price_n.get("longName") or price_n.get("shortName"),
        "currency": price_n.get("currency"),
        "exchange": price_n.get("exchangeName"),
        "price": _raw(price_n.get("regularMarketPrice")),
        "market_cap": _raw(price_n.get("marketCap")),
        "shares": _raw(ks.get("sharesOutstanding")) or _raw(ks.get("impliedSharesOutstanding")),
        "float_shares": _raw(ks.get("floatShares")),
        "beta": _raw(ks.get("beta")),
        "enterprise_value": _raw(ks.get("enterpriseValue")),
        "trailing_pe": _raw(sd.get("trailingPE")) or _raw(ks.get("trailingPE")),
        "forward_pe": _raw(sd.get("forwardPE")) or _raw(ks.get("forwardPE")),
        "trailing_eps": _raw(ks.get("trailingEps")),
        "forward_eps": fwd_eps or _raw(ks.get("forwardEps")),
        "forward_revenue": fwd_rev,
        "ebitda": _raw(fd.get("ebitda")),
        "total_cash": _raw(fd.get("totalCash")),
        "total_debt": _raw(fd.get("totalDebt")),
        "free_cashflow": _raw(fd.get("freeCashflow")),
        "operating_cashflow": _raw(fd.get("operatingCashflow")),
        "revenue_ttm": _raw(fd.get("totalRevenue")),
        "gross_margins": _raw(fd.get("grossMargins")),
        "op_margins": _raw(fd.get("operatingMargins")),
        "profit_margins": _raw(fd.get("profitMargins")),
        "recommendation": (fd.get("recommendationKey")),
        "target_mean": _raw(fd.get("targetMeanPrice")),
    }


def gather_facts(ticker: str) -> dict[str, Any]:
    ticker = ticker.upper().strip()
    as_of = datetime.now(timezone.utc).date().isoformat()
    ident = None
    submissions = None
    facts_raw = None
    statements: dict[str, Any] = {"years": []}
    filings: list[dict[str, Any]] = []
    edgar_error = None
    try:
        ident = resolve_cik(ticker)
        submissions = fetch_submissions(ident["cik"])
        facts_raw = fetch_companyfacts(ident["cik"])
        statements = annual_statements(facts_raw)
        filings = recent_filings(submissions, limit=50)
    except MarketDataError as exc:
        edgar_error = str(exc)

    yahoo_error = None
    ysum: dict[str, Any] = {}
    try:
        ysum = parse_yahoo_summary(fetch_yahoo_quote_summary(ticker))
    except (MarketDataError, json.JSONDecodeError, KeyError) as exc:
        yahoo_error = str(exc)
        try:
            meta = fetch_yahoo_quote_meta(ticker)
            ysum = {"price": meta.get("regular_market_price")}
        except MarketDataError as exc2:
            yahoo_error = f"{yahoo_error}; {exc2}"

    bars: list[dict[str, Any]] = []
    try:
        bars = fetch_history(ticker, range_spec="5y")
    except MarketDataError:
        bars = []

    last_earnings = None
    try:
        last_earnings = fetch_earnings_date(ticker)
    except Exception:
        last_earnings = None

    cash = ysum.get("total_cash")
    debt = ysum.get("total_debt")
    net_debt = None
    if cash is not None or debt is not None:
        net_debt = (debt or 0) - (cash or 0)

    shares = ysum.get("shares")
    if not shares and statements["years"]:
        shares = statements["years"][0].get("shares_diluted")

    return {
        "ticker": ticker,
        "as_of": as_of,
        "identity": ident,
        "company": (ident or {}).get("name") or ysum.get("name") or ticker,
        "yahoo": ysum,
        "price": ysum.get("price"),
        "price_date": bars[-1]["as_of"] if bars else as_of,
        "shares": shares,
        "net_debt": net_debt,
        "statements": statements["years"],
        "filings": filings,
        "bars_tail": bars[-12:] if bars else [],
        "last_earnings": last_earnings.isoformat() if last_earnings else None,
        "errors": {"edgar": edgar_error, "yahoo": yahoo_error},
        "sources": [
            {"name": "SEC companyfacts / submissions", "tier": 1, "url": "https://www.sec.gov/"},
            {"name": "Yahoo Finance quoteSummary / chart", "tier": 3, "url": f"https://finance.yahoo.com/quote/{ticker}/"},
        ],
    }
