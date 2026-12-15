from __future__ import annotations

from datetime import date

from research.metrics import (
    compute_ticker_metrics,
    days_to_catalyst,
    detect_alerts,
    expected_value_from_scenarios,
    implied_cagr,
    implied_upside,
    named_scenario_prices,
    staleness,
    years_to_horizon,
)

TTMI_SCENARIOS = [
    {"name": "Severe Bear", "probability": 0.10, "price": 12},
    {"name": "Bear", "probability": 0.25, "price": 30},
    {"name": "Base", "probability": 0.40, "price": 76},
    {"name": "Bull", "probability": 0.20, "price": 138},
    {"name": "Extreme Bull", "probability": 0.05, "price": 213},
]


def test_named_prices_ignore_extreme_variants():
    names = named_scenario_prices(TTMI_SCENARIOS)
    assert names["bear"] == 30
    assert names["base"] == 76
    assert names["bull"] == 138


def test_weighted_ev_matches_memo():
    ev = expected_value_from_scenarios(TTMI_SCENARIOS)
    assert ev is not None
    assert abs(ev - 77.35) < 0.05


def test_upside_and_cagr_ttmi_spot():
    price = 59.95
    ev = 77.0
    as_of = date(2026, 12, 15)
    up = implied_upside(ev, price)
    assert up is not None
    assert abs(up - (77 / 59.95 - 1)) < 1e-12
    years = years_to_horizon(as_of, 2029)
    cagr = implied_cagr(ev, price, as_of)
    assert cagr is not None
    assert abs(cagr - ((77 / 59.95) ** (1 / years) - 1)) < 1e-12
    # Roughly high-single-digit / year from the memo's 8.7% (end-2029 EV).
    assert 0.07 < cagr < 0.10


def test_cls_upside():
    up = implied_upside(268, 201.17)
    assert up is not None
    assert 0.30 < up < 0.35


def test_staleness_age_and_earnings():
    research = date(2026, 1, 1)
    as_of = date(2026, 5, 2)
    days, needs, reason = staleness(research, as_of)
    assert days == 121
    assert needs is True
    assert reason and "research_age" in reason

    days, needs, reason = staleness(date(2026, 12, 15), date(2026, 12, 15))
    assert days == 0
    assert needs is False

    days, needs, reason = staleness(
        date(2026, 12, 1),
        date(2026, 12, 15),
        last_earnings=date(2026, 12, 10),
    )
    assert needs is True
    assert "post_earnings" in (reason or "")


def test_days_to_next_catalyst():
    cats = [
        {"title": "past", "event_date": "2026-01-01", "status": "upcoming"},
        {"title": "Q4", "event_date": "2027-02-03", "status": "upcoming"},
        {"title": "later", "event_date": "2028-01-01", "status": "upcoming"},
        {"title": "done", "event_date": "2027-01-10", "status": "occurred"},
    ]
    days, title = days_to_catalyst(date(2026, 12, 15), cats)
    assert title == "Q4"
    assert days == (date(2027, 2, 3) - date(2026, 12, 15)).days


def test_compute_and_alerts_bear_cross():
    metrics = compute_ticker_metrics(
        price=28.0,
        as_of=date(2026, 12, 15),
        research_date=date(2026, 12, 15),
        expected_value=77,
        scenarios=TTMI_SCENARIOS,
        catalysts=[{"title": "capex", "event_date": "2026-12-20", "status": "upcoming"}],
    )
    assert metrics["below_bear"] is True
    assert metrics["catalyst_soon"] is True
    alerts = detect_alerts(metrics, None, "TTMI")
    types = {a["event_type"] for a in alerts}
    assert "price_at_or_below_bear" in types
    assert "catalyst_soon" in types

    crossed = detect_alerts(
        {**metrics, "current_price": 80, "below_bear": False, "above_ev": True, "below_ev": False},
        {"current_price": 70},
        "TTMI",
    )
    assert any(a["event_type"] == "price_cross_ev" for a in crossed)


def test_refresh_alert():
    metrics = compute_ticker_metrics(
        price=60,
        as_of=date(2027, 6, 1),
        research_date=date(2026, 12, 15),
        expected_value=77,
        scenarios=TTMI_SCENARIOS,
        catalysts=[],
    )
    assert metrics["needs_refresh"] is True
    alerts = detect_alerts(metrics, None, "TTMI")
    assert any(a["event_type"] == "needs_refresh" for a in alerts)
