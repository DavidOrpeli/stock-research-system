"""Keyless SEC EDGAR fetch (companyfacts, submissions, filing index)."""

from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import quote

from research.market import MarketDataError

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{doc}"

_TICKER_MAP: dict[str, dict[str, Any]] | None = None

# Concepts we try, in order, when building annual series from companyfacts.
FACT_MAP = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasic"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PurchaseOfPropertyAndEquipment",
    ],
    "sbc": ["ShareBasedCompensation"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"],
    "debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "current_debt": ["LongTermDebtCurrent", "ShortTermBorrowings"],
    "assets": ["Assets"],
    "equity": ["StockholdersEquity"],
    "shares_diluted": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
    "shares_outstanding": ["CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
}


def edgar_headers() -> dict[str, str]:
    ua = os.environ.get("EDGAR_USER_AGENT") or (
        "stock-research-system/0.2 "
        "(https://github.com/DavidOrpeli/stock-research-system; "
        "edgar@users.noreply.github.com)"
    )
    return {"User-Agent": ua, "Accept": "application/json"}


def _get_json(url: str) -> Any:
    from research.market import TIMEOUT, _ssl_context
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers=edgar_headers())
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise MarketDataError(f"EDGAR GET failed for {url}: {exc}") from exc


def ticker_map() -> dict[str, dict[str, Any]]:
    global _TICKER_MAP
    if _TICKER_MAP is None:
        raw = _get_json(SEC_TICKERS_URL)
        out: dict[str, dict[str, Any]] = {}
        if isinstance(raw, dict):
            iterable = raw.values()
        else:
            iterable = raw
        for row in iterable:
            t = str(row.get("ticker") or "").upper()
            if t:
                out[t] = row
        _TICKER_MAP = out
    return _TICKER_MAP


def resolve_cik(ticker: str) -> dict[str, Any]:
    row = ticker_map().get(ticker.upper())
    if not row:
        raise MarketDataError(f"No SEC CIK for ticker {ticker}")
    cik = int(row["cik_str"])
    return {
        "ticker": ticker.upper(),
        "cik": f"{cik:010d}",
        "cik_int": cik,
        "name": row.get("title"),
    }


def fetch_submissions(cik: str) -> dict[str, Any]:
    return _get_json(SUBMISSIONS_URL.format(cik=cik))


def fetch_companyfacts(cik: str) -> dict[str, Any]:
    return _get_json(FACTS_URL.format(cik=cik))


def _usd_annual(fact_node: dict[str, Any]) -> dict[int, float]:
    units = (fact_node.get("units") or {}).get("USD") or (fact_node.get("units") or {}).get("USD/shares")
    if not units:
        # per-share facts
        for key, series in (fact_node.get("units") or {}).items():
            if "share" in key.lower() or key in {"USD/shares", "pure"}:
                units = series
                break
    if not units:
        return {}
    by_year: dict[int, tuple[str, float]] = {}
    for rec in units:
        form = rec.get("form") or ""
        if form not in {"10-K", "10-K/A", "20-F", "40-F"}:
            continue
        fy = rec.get("fy")
        if fy is None:
            continue
        try:
            year = int(fy)
            val = float(rec["val"])
        except (TypeError, ValueError, KeyError):
            continue
        end = rec.get("end") or ""
        prev = by_year.get(year)
        if prev is None or end > prev[0]:
            by_year[year] = (end, val)
    return {y: v[1] for y, v in by_year.items()}


def pick_fact(facts: dict[str, Any], names: list[str]) -> dict[int, float]:
    usgaap = (facts.get("facts") or {}).get("us-gaap") or {}
    dei = (facts.get("facts") or {}).get("dei") or {}
    for name in names:
        node = usgaap.get(name) or dei.get(name)
        if node:
            series = _usd_annual(node)
            if series:
                return series
    return {}


def annual_statements(companyfacts: dict[str, Any]) -> dict[str, Any]:
    series = {key: pick_fact(companyfacts, names) for key, names in FACT_MAP.items()}
    years = sorted({y for s in series.values() for y in s}, reverse=True)
    rows = []
    for y in years[:12]:
        ocf = series["ocf"].get(y)
        capex = series["capex"].get(y)
        fcf = None
        if ocf is not None and capex is not None:
            fcf = ocf - abs(capex)
        rev = series["revenue"].get(y)
        gp = series["gross_profit"].get(y)
        oi = series["operating_income"].get(y)
        rows.append(
            {
                "year": y,
                "revenue": rev,
                "gross_profit": gp,
                "gross_margin": (gp / rev) if gp is not None and rev else None,
                "operating_income": oi,
                "op_margin": (oi / rev) if oi is not None and rev else None,
                "net_income": series["net_income"].get(y),
                "eps_diluted": series["eps_diluted"].get(y),
                "ocf": ocf,
                "capex": capex,
                "fcf": fcf,
                "sbc": series["sbc"].get(y),
                "cash": series["cash"].get(y),
                "debt": series["debt"].get(y),
                "shares_diluted": series["shares_diluted"].get(y),
            }
        )
    return {"years": rows, "series": {k: series[k] for k in series}}


def recent_filings(submissions: dict[str, Any], limit: int = 40) -> list[dict[str, Any]]:
    recent = (submissions.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    acc = recent.get("accessionNumber") or []
    dates = recent.get("filingDate") or []
    reports = recent.get("reportDate") or []
    docs = recent.get("primaryDocument") or []
    descs = recent.get("primaryDocDescription") or []
    cik_int = int(submissions.get("cik") or 0)
    out = []
    for i, form in enumerate(forms[:limit]):
        accession = acc[i] if i < len(acc) else ""
        acc_nodash = accession.replace("-", "")
        doc = docs[i] if i < len(docs) else ""
        url = ARCHIVES.format(cik_int=cik_int, acc_nodash=acc_nodash, doc=quote(doc)) if doc else None
        out.append(
            {
                "form": form,
                "accession": accession,
                "filing_date": dates[i] if i < len(dates) else None,
                "report_date": reports[i] if i < len(reports) else None,
                "primary_doc": doc,
                "description": descs[i] if i < len(descs) else None,
                "url": url,
            }
        )
    return out


def is_earnings_filing(form: str, description: str | None = None) -> bool:
    f = (form or "").upper()
    if f in {"10-Q", "10-K", "10-Q/A", "10-K/A", "20-F"}:
        return True
    if f.startswith("8-K"):
        d = (description or "").lower()
        return any(x in d for x in ("2.02", "earnings", "results of operations", "ex-99"))
    return False


def fetch_filing_text(url: str, max_chars: int = 20000) -> str:
    """Best-effort HTML/text of a filing. Truncated for the LLM context."""
    from research.market import TIMEOUT, _ssl_context
    import urllib.request

    req = urllib.request.Request(url, headers=edgar_headers())
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
        raw = resp.read()
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]
