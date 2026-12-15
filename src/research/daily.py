"""Daily market update: snapshots, metrics, alerts."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from research.alerts import log_event, publish_alerts
from research.db import current_memos
from research.market import MarketDataError, fetch_earnings_date, fetch_history
from research.metrics import compute_ticker_metrics, detect_alerts, parse_date


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _as_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def store_bars(conn: sqlite3.Connection, ticker: str, bars: list[dict[str, Any]]) -> int:
    n = 0
    for bar in bars:
        conn.execute(
            """
            INSERT INTO price_snapshots(ticker, as_of, close, open, high, low, volume, source)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(ticker, as_of, source) DO UPDATE SET
                close = excluded.close,
                open = excluded.open,
                high = excluded.high,
                low = excluded.low,
                volume = excluded.volume
            """,
            (
                ticker,
                bar["as_of"],
                bar["close"],
                bar.get("open"),
                bar.get("high"),
                bar.get("low"),
                bar.get("volume"),
                bar.get("source") or "yahoo",
            ),
        )
        n += 1
    conn.commit()
    return n


def previous_metrics(conn: sqlite3.Connection, ticker: str, as_of: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT * FROM daily_metrics
        WHERE ticker = ? AND as_of < ?
        ORDER BY as_of DESC LIMIT 1
        """,
        (ticker, as_of),
    ).fetchone()
    return dict(row) if row else None


def run_daily(
    conn: sqlite3.Connection,
    *,
    as_of: date | None = None,
    publish_github: bool = False,
    fetch: bool = True,
) -> dict[str, Any]:
    as_of = as_of or _today()
    as_of_s = as_of.isoformat()
    memos = current_memos(conn)
    results: list[dict[str, Any]] = []
    all_alerts: list[dict[str, Any]] = []
    errors: list[str] = []

    for memo in memos:
        ticker = memo["ticker"]
        bars: list[dict[str, Any]] = []
        last_earnings = None
        if fetch:
            try:
                bars = fetch_history(ticker)
                store_bars(conn, ticker, bars)
            except MarketDataError as exc:
                errors.append(str(exc))
                log_event(
                    conn,
                    ticker=ticker,
                    event_type="market_fetch_failed",
                    severity="warning",
                    message=str(exc),
                )
            try:
                last_earnings = fetch_earnings_date(ticker)
            except Exception:
                last_earnings = None

        snap = conn.execute(
            """
            SELECT * FROM price_snapshots
            WHERE ticker = ?
            ORDER BY as_of DESC, id DESC
            LIMIT 1
            """,
            (ticker,),
        ).fetchone()
        if snap is None:
            errors.append(f"{ticker}: no price snapshot available")
            continue

        price = float(snap["close"])
        scenarios = _as_dicts(
            conn.execute(
                "SELECT * FROM scenarios WHERE memo_id = ? ORDER BY sort_order",
                (memo["id"],),
            ).fetchall()
        )
        catalysts = _as_dicts(
            conn.execute(
                "SELECT * FROM catalysts WHERE memo_id = ? ORDER BY event_date IS NULL, event_date",
                (memo["id"],),
            ).fetchall()
        )
        research_date = parse_date(memo["research_date"])
        if research_date is None:
            errors.append(f"{ticker}: bad research_date")
            continue

        metrics = compute_ticker_metrics(
            price=price,
            as_of=as_of,
            research_date=research_date,
            expected_value=memo["expected_value"],
            scenarios=scenarios,
            catalysts=catalysts,
            last_earnings=last_earnings,
        )
        prev = previous_metrics(conn, ticker, as_of_s)
        alerts = detect_alerts(metrics, prev, ticker)
        all_alerts.extend(alerts)

        conn.execute(
            """
            INSERT INTO daily_metrics(
                ticker, as_of, memo_id, current_price, expected_value,
                implied_upside_to_ev, implied_cagr_to_2029,
                dist_to_bear, dist_to_base, dist_to_bull,
                bear_price, base_price, bull_price,
                days_to_next_catalyst, next_catalyst_title,
                staleness_days, needs_refresh, refresh_reason, details_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(ticker, as_of) DO UPDATE SET
                memo_id = excluded.memo_id,
                current_price = excluded.current_price,
                expected_value = excluded.expected_value,
                implied_upside_to_ev = excluded.implied_upside_to_ev,
                implied_cagr_to_2029 = excluded.implied_cagr_to_2029,
                dist_to_bear = excluded.dist_to_bear,
                dist_to_base = excluded.dist_to_base,
                dist_to_bull = excluded.dist_to_bull,
                bear_price = excluded.bear_price,
                base_price = excluded.base_price,
                bull_price = excluded.bull_price,
                days_to_next_catalyst = excluded.days_to_next_catalyst,
                next_catalyst_title = excluded.next_catalyst_title,
                staleness_days = excluded.staleness_days,
                needs_refresh = excluded.needs_refresh,
                refresh_reason = excluded.refresh_reason,
                details_json = excluded.details_json
            """,
            (
                ticker,
                as_of_s,
                memo["id"],
                metrics["current_price"],
                metrics["expected_value"],
                metrics["implied_upside_to_ev"],
                metrics["implied_cagr_to_2029"],
                metrics["dist_to_bear"],
                metrics["dist_to_base"],
                metrics["dist_to_bull"],
                metrics["bear_price"],
                metrics["base_price"],
                metrics["bull_price"],
                metrics["days_to_next_catalyst"],
                metrics["next_catalyst_title"],
                metrics["staleness_days"],
                1 if metrics["needs_refresh"] else 0,
                metrics["refresh_reason"],
                json.dumps(
                    {
                        "source": snap["source"],
                        "price_as_of": snap["as_of"],
                        "last_earnings": last_earnings.isoformat() if last_earnings else None,
                        "bars_stored": len(bars),
                    }
                ),
            ),
        )
        conn.commit()
        results.append({"ticker": ticker, "metrics": metrics, "alerts": alerts})

    published: list[dict[str, Any]] = []
    if publish_github:
        published = publish_alerts(conn, all_alerts)
    else:
        for alert in all_alerts:
            from research.alerts import log_event as _log

            _log(
                conn,
                ticker=alert["key"].split(":")[0],
                event_type=f"alert_{alert['event_type']}",
                severity=alert.get("severity") or "info",
                message=alert["message"],
                payload=alert,
            )

    log_event(
        conn,
        ticker=None,
        event_type="daily_run",
        severity="info" if not errors else "warning",
        message=f"Daily run {as_of_s}: {len(results)} tickers, {len(all_alerts)} alerts",
        payload={"errors": errors, "tickers": [r["ticker"] for r in results]},
    )
    return {
        "as_of": as_of_s,
        "tickers": results,
        "alerts": published or all_alerts,
        "errors": errors,
    }
