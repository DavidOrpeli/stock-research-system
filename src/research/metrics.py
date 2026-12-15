"""Pure metric calculations used by the daily job and tests."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable

from research import CATALYST_SOON_DAYS, HORIZON_YEAR, STALE_AFTER_DAYS


def parse_date(value: str | date | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def years_to_horizon(as_of: date, horizon_year: int = HORIZON_YEAR) -> float:
    end = date(horizon_year, 12, 31)
    days = (end - as_of).days
    if days <= 0:
        return 1 / 365.25
    return days / 365.25


def implied_upside(target: float | None, price: float) -> float | None:
    if target is None or price <= 0:
        return None
    return target / price - 1.0


def implied_cagr(target: float | None, price: float, as_of: date) -> float | None:
    if target is None or price <= 0:
        return None
    years = years_to_horizon(as_of)
    if target <= 0:
        return -1.0
    return (target / price) ** (1.0 / years) - 1.0


def named_scenario_prices(scenarios: Iterable[dict[str, Any]]) -> dict[str, float]:
    """Map canonical bear/base/bull names; ignore Severe/Extreme variants."""
    out: dict[str, float] = {}
    for sc in scenarios:
        name = str(sc.get("name") or "").strip().lower()
        price = sc.get("price")
        if price is None:
            continue
        if name == "bear":
            out["bear"] = float(price)
        elif name == "base":
            out["base"] = float(price)
        elif name == "bull":
            out["bull"] = float(price)
    if len(out) < 3:
        prices = sorted(
            float(s["price"]) for s in scenarios if s.get("price") is not None
        )
        if prices:
            out.setdefault("bear", prices[0])
            out.setdefault("base", prices[len(prices) // 2])
            out.setdefault("bull", prices[-1])
    return out


def expected_value_from_scenarios(scenarios: Iterable[dict[str, Any]]) -> float | None:
    total_p = 0.0
    acc = 0.0
    for sc in scenarios:
        p = sc.get("probability")
        px = sc.get("price")
        if p is None or px is None:
            continue
        total_p += float(p)
        acc += float(p) * float(px)
    if total_p <= 0:
        return None
    return acc / total_p


def staleness(
    research_date: date,
    as_of: date,
    last_earnings: date | None = None,
    stale_after: int = STALE_AFTER_DAYS,
) -> tuple[int, bool, str | None]:
    days = (as_of - research_date).days
    reasons: list[str] = []
    if days > stale_after:
        reasons.append(f"research_age_{days}d")
    if last_earnings is not None and last_earnings > research_date:
        reasons.append(f"post_earnings_{last_earnings.isoformat()}")
    needs = bool(reasons)
    return days, needs, ";".join(reasons) if reasons else None


def days_to_catalyst(
    as_of: date,
    catalysts: Iterable[dict[str, Any]],
) -> tuple[int | None, str | None]:
    upcoming: list[tuple[int, str]] = []
    for cat in catalysts:
        status = (cat.get("status") or "upcoming").lower()
        if status not in {"upcoming", "watch"}:
            continue
        d = parse_date(cat.get("event_date"))
        if d is None:
            continue
        delta = (d - as_of).days
        upcoming.append((delta, str(cat.get("title") or "")))
    if not upcoming:
        return None, None
    upcoming.sort(key=lambda x: (x[0] < 0, abs(x[0]) if x[0] < 0 else x[0]))
    # Prefer the next future date; if all past, return the most recent past (negative).
    future = [u for u in upcoming if u[0] >= 0]
    chosen = min(future, key=lambda x: x[0]) if future else max(upcoming, key=lambda x: x[0])
    return chosen[0], chosen[1]


def compute_ticker_metrics(
    *,
    price: float,
    as_of: date,
    research_date: date,
    expected_value: float | None,
    scenarios: list[dict[str, Any]],
    catalysts: list[dict[str, Any]],
    last_earnings: date | None = None,
) -> dict[str, Any]:
    names = named_scenario_prices(scenarios)
    ev = expected_value if expected_value is not None else expected_value_from_scenarios(scenarios)
    stale_days, needs_refresh, reason = staleness(research_date, as_of, last_earnings)
    days_cat, cat_title = days_to_catalyst(as_of, catalysts)
    return {
        "current_price": price,
        "expected_value": ev,
        "implied_upside_to_ev": implied_upside(ev, price),
        "implied_cagr_to_2029": implied_cagr(ev, price, as_of),
        "bear_price": names.get("bear"),
        "base_price": names.get("base"),
        "bull_price": names.get("bull"),
        "dist_to_bear": implied_upside(names.get("bear"), price),
        "dist_to_base": implied_upside(names.get("base"), price),
        "dist_to_bull": implied_upside(names.get("bull"), price),
        "days_to_next_catalyst": days_cat,
        "next_catalyst_title": cat_title,
        "staleness_days": stale_days,
        "needs_refresh": needs_refresh,
        "refresh_reason": reason,
        "catalyst_soon": (
            days_cat is not None and 0 <= days_cat <= CATALYST_SOON_DAYS
        ),
        "below_bear": names.get("bear") is not None and price <= names["bear"],
        "above_bull": names.get("bull") is not None and price >= names["bull"],
        "above_ev": ev is not None and price >= ev,
        "below_ev": ev is not None and price < ev,
    }


def detect_alerts(
    metrics: dict[str, Any],
    previous: dict[str, Any] | None,
    ticker: str,
) -> list[dict[str, Any]]:
    """Price-based and research-freshness alerts. Dedup is handled by the caller."""
    alerts: list[dict[str, Any]] = []
    price = metrics["current_price"]
    ev = metrics.get("expected_value")
    bear = metrics.get("bear_price")
    bull = metrics.get("bull_price")

    if metrics.get("below_bear") and bear is not None:
        alerts.append(
            {
                "key": f"{ticker}:price_at_or_below_bear",
                "event_type": "price_at_or_below_bear",
                "severity": "critical",
                "message": f"{ticker}: מחיר {price:.2f} על/מתחת לתרחיש הדובי ({bear:.2f})",
            }
        )
    if metrics.get("above_bull") and bull is not None:
        alerts.append(
            {
                "key": f"{ticker}:price_at_or_above_bull",
                "event_type": "price_at_or_above_bull",
                "severity": "info",
                "message": f"{ticker}: מחיר {price:.2f} על/מעל לתרחיש השורי ({bull:.2f})",
            }
        )

    if previous and ev is not None:
        prev_price = previous.get("current_price")
        if prev_price is not None:
            crossed_up = prev_price < ev <= price
            crossed_down = prev_price > ev >= price
            if crossed_up or crossed_down:
                direction = "מעל" if crossed_up else "מתחת"
                alerts.append(
                    {
                        "key": f"{ticker}:price_cross_ev:{'up' if crossed_up else 'down'}",
                        "event_type": "price_cross_ev",
                        "severity": "warning",
                        "message": (
                            f"{ticker}: המחיר חצה את הערך הצפוי ({ev:.2f}) — "
                            f"עכשיו {direction} EV במחיר {price:.2f}"
                        ),
                    }
                )
    elif ev is not None and previous is None:
        # First observation: surface if already through EV by a wide margin is noisy;
        # skip until we have a previous print.
        pass

    if metrics.get("needs_refresh"):
        alerts.append(
            {
                "key": f"{ticker}:needs_refresh",
                "event_type": "needs_refresh",
                "severity": "warning",
                "message": (
                    f"{ticker}: המחקר דורש רענון "
                    f"({metrics.get('refresh_reason')}; גיל {metrics.get('staleness_days')} ימים)"
                ),
            }
        )
    if metrics.get("catalyst_soon"):
        alerts.append(
            {
                "key": f"{ticker}:catalyst_soon",
                "event_type": "catalyst_soon",
                "severity": "info",
                "message": (
                    f"{ticker}: זרז קרוב בעוד {metrics.get('days_to_next_catalyst')} ימים — "
                    f"{metrics.get('next_catalyst_title')}"
                ),
            }
        )
    return alerts
