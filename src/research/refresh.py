"""Ongoing qualitative monitoring: new filings + thesis impact."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

from research.config import load_file_config, llm_settings
from research.db import current_memos
from research.edgar import (
    fetch_filing_text,
    fetch_submissions,
    is_earnings_filing,
    recent_filings,
    resolve_cik,
)
from research.engine import run_research
from research.llm import LLMClient, LLMDisabled
from research.market import MarketDataError
from research.prompts import REFRESH_INSTRUCTION, REFRESH_SYSTEM
from research.qualitative import append_thesis_note
from research.websearch import web_search

WATCH_FORMS = {"8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A", "4", "4/A", "DEF 14A", "20-F"}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seen_accessions(conn: sqlite3.Connection, ticker: str) -> set[str]:
    rows = conn.execute(
        "SELECT accession FROM filings_seen WHERE ticker = ?", (ticker,)
    ).fetchall()
    return {r["accession"] for r in rows}


def store_filing(conn: sqlite3.Connection, ticker: str, filing: dict[str, Any], assessed: int = 0, assessment: str | None = None) -> None:
    conn.execute(
        """
        INSERT INTO filings_seen(ticker, accession, form, filing_date, report_date, primary_doc, url, assessed, assessment)
        VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(ticker, accession) DO UPDATE SET
            assessed = MAX(filings_seen.assessed, excluded.assessed),
            assessment = COALESCE(excluded.assessment, filings_seen.assessment)
        """,
        (
            ticker,
            filing.get("accession"),
            filing.get("form"),
            filing.get("filing_date"),
            filing.get("report_date"),
            filing.get("primary_doc"),
            filing.get("url"),
            assessed,
            assessment,
        ),
    )
    conn.commit()


def new_filings_for(ticker: str, conn: sqlite3.Connection, forms: list[str] | None = None) -> list[dict[str, Any]]:
    ident = resolve_cik(ticker)
    subs = fetch_submissions(ident["cik"])
    all_f = recent_filings(subs, limit=60)
    seen = _seen_accessions(conn, ticker)
    wanted = {f.upper() for f in (forms or list(WATCH_FORMS))}
    out = []
    for f in all_f:
        form = (f.get("form") or "").upper()
        base = form.split("/")[0] if form else ""
        if form not in wanted and base not in wanted and form not in WATCH_FORMS:
            continue
        if not f.get("accession") or f["accession"] in seen:
            continue
        out.append(f)
    return out


def _thesis_blob(conn: sqlite3.Connection, memo: sqlite3.Row) -> dict[str, Any]:
    edge = conn.execute(
        "SELECT * FROM investment_edges WHERE memo_id = ?", (memo["id"],)
    ).fetchone()
    triggers = [
        dict(r)
        for r in conn.execute(
            "SELECT kind, metric, threshold, direction, status FROM triggers WHERE memo_id = ?",
            (memo["id"],),
        )
    ]
    return {
        "ticker": memo["ticker"],
        "stance": memo["stance"],
        "classification": memo["classification"],
        "alpha_potential": memo["alpha_potential"],
        "summary": memo["summary"],
        "edge": dict(edge) if edge else {},
        "triggers": triggers,
    }


def assess_refresh(
    llm: LLMClient,
    thesis: dict[str, Any],
    items: list[dict[str, Any]],
    headlines: list[dict[str, str]],
) -> dict[str, Any]:
    payload = {
        "CURRENT_THESIS": thesis,
        "NEW_ITEMS": items,
        "HEADLINES": headlines,
    }
    return llm.complete_json(
        system=REFRESH_SYSTEM,
        user=REFRESH_INSTRUCTION + "\n\n" + json.dumps(payload, ensure_ascii=False, default=str)[:14000],
        label="refresh",
        allow_search=False,
    )


def run_refresh(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    llm: LLMClient | None = None,
    tickers: list[str] | None = None,
    fetch_filing_bodies: bool = True,
    auto_full: bool | None = None,
    search_news: bool = True,
    run_full: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cfg = load_file_config()
    if auto_full is None:
        auto_full = bool(cfg.get("refresh", {}).get("auto_full_after_earnings", True))
    settings = llm_settings()
    use_llm = (not dry_run) and (llm.enabled if llm is not None else settings.enabled)
    client = llm if use_llm else None
    if use_llm and client is None:
        client = LLMClient(settings)

    memos = current_memos(conn)
    if tickers:
        want = {t.upper() for t in tickers}
        memos = [m for m in memos if m["ticker"] in want]

    results: list[dict[str, Any]] = []
    full_runs: list[str] = []
    errors: list[str] = []

    for memo in memos:
        ticker = memo["ticker"]
        row: dict[str, Any] = {"ticker": ticker, "new_filings": 0, "llm": use_llm}
        try:
            filings = new_filings_for(ticker, conn)
        except MarketDataError as exc:
            errors.append(f"{ticker}: {exc}")
            row["error"] = str(exc)
            results.append(row)
            continue

        row["new_filings"] = len(filings)
        earnings = False
        items_for_llm: list[dict[str, Any]] = []
        for f in filings:
            snippet = None
            if fetch_filing_bodies and use_llm and f.get("url") and (f.get("form") or "").upper().startswith(("8-K", "10-Q", "10-K", "20-F")):
                try:
                    snippet = fetch_filing_text(f["url"], max_chars=8000)
                except Exception as exc:  # noqa: BLE001
                    snippet = f"(body fetch failed: {exc})"
            if is_earnings_filing(f.get("form") or "", f.get("description")):
                earnings = True
            items_for_llm.append({**f, "snippet": snippet})
            store_filing(conn, ticker, f, assessed=0)

        headlines: list[dict[str, str]] = []
        if search_news and use_llm:
            try:
                headlines = web_search(f"{ticker} {memo['company_name'] or ''} stock news", max_results=5)
            except Exception as exc:  # noqa: BLE001
                headlines = [{"title": "search_failed", "url": "", "snippet": str(exc)}]

        assessment = None
        if use_llm and client is not None and (filings or headlines):
            try:
                assessment = assess_refresh(client, _thesis_blob(conn, memo), items_for_llm, headlines)
            except (LLMDisabled, Exception) as exc:  # noqa: BLE001
                errors.append(f"{ticker} llm: {exc}")
                row["llm_error"] = str(exc)

        if assessment:
            impact = assessment.get("thesis_impact") or "neutral"
            note = assessment.get("note") or json.dumps(assessment, ensure_ascii=False)[:1500]
            append_thesis_note(
                conn,
                ticker,
                status=f"monitor:{impact}",
                note=note,
                stance=memo["stance"],
                classification=memo["classification"],
                alpha=memo["alpha_potential"],
                memo_id=memo["id"],
            )
            for ev in assessment.get("claims") or []:
                if not ev.get("claim"):
                    continue
                conn.execute(
                    """
                    INSERT INTO evidence_log(
                        ticker, memo_id, claim, source, source_url, source_date,
                        tier, label, confidence, impact, stage
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        ticker,
                        memo["id"],
                        ev.get("claim"),
                        ev.get("source") or "refresh",
                        ev.get("source_url"),
                        ev.get("source_date"),
                        ev.get("tier"),
                        ev.get("label") if ev.get("label") in {"Fact", "Inference", "Hypothesis"} else "Hypothesis",
                        ev.get("confidence"),
                        ev.get("impact") if ev.get("impact") in {"strengthens", "weakens", "neutral"} else impact,
                        "refresh",
                    ),
                )
            conn.commit()
            for f in filings:
                store_filing(conn, ticker, f, assessed=1, assessment=impact)
            row["thesis_impact"] = impact
            row["kill_hit"] = bool(assessment.get("kill_hit"))
            row["recommend_full_refresh"] = bool(assessment.get("recommend_full_refresh"))
            if assessment.get("earnings_event"):
                earnings = True
        else:
            row["thesis_impact"] = None
            if not use_llm:
                append_thesis_note(
                    conn,
                    ticker,
                    status="monitor:skipped_llm",
                    note=f"{len(filings)} new filings stored; LLM skipped (no key or dry-run).",
                    memo_id=memo["id"],
                )

        want_full = bool(earnings and auto_full) or bool(assessment and assessment.get("recommend_full_refresh"))
        row["earnings"] = earnings
        row["want_full"] = want_full
        if want_full and use_llm:
            try:
                fn = run_full or run_research
                fn(ticker, conn, dry_run=dry_run, llm=client)
                full_runs.append(ticker)
                row["full_refresh"] = True
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{ticker} full: {exc}")
                row["full_error"] = str(exc)
        results.append(row)

    return {
        "as_of": _now(),
        "llm": use_llm,
        "tickers": results,
        "full_runs": full_runs,
        "errors": errors,
    }
