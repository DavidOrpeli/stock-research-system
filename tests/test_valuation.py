from __future__ import annotations

from datetime import date

from research.valuation import (
    dcf_enterprise_value,
    expected_value,
    finalize_scenarios,
    implied_growth_from_price,
    mechanical_scenario_specs,
    multiples,
    return_distribution,
    scenario_price,
)


def test_scenario_price_is_eps_times_multiple():
    assert scenario_price(7.55, 10) == 75.5


def test_finalize_and_ev_match_ttmi_shape():
    specs = [
        {"name": "Severe Bear", "probability": 0.10, "eps_2029": 0.99, "multiple": 7},
        {"name": "Bear", "probability": 0.25, "eps_2029": 2.68, "multiple": 11},
        {"name": "Base", "probability": 0.40, "eps_2029": 7.55, "multiple": 10},
        {"name": "Bull", "probability": 0.20, "eps_2029": 11.51, "multiple": 12},
        {"name": "Extreme Bull", "probability": 0.05, "eps_2029": 15.21, "multiple": 14},
    ]
    rows = finalize_scenarios(specs, price=59.95, as_of=date(2026, 12, 15))
    assert abs(rows[2]["price"] - 75.5) < 1e-9
    ev = expected_value(rows)
    assert ev is not None
    # 0.10*6.93 + 0.25*29.48 + 0.40*75.5 + 0.20*138.12 + 0.05*212.94
    assert 70 < ev < 85
    dist = return_distribution(rows, price=59.95, as_of=date(2026, 12, 15))
    assert dist["p_permanent_loss"] == 0.35  # severe + bear
    assert dist["expected_cagr"] is not None


def test_implied_growth_recovers_input():
    fcf0 = 100.0
    g = 0.08
    wacc = 0.11
    years = 5
    tg = 0.025
    ev = dcf_enterprise_value(fcf0, g, wacc, years, tg)
    shares = 10.0
    net_debt = 0.0
    price = ev / shares
    recovered = implied_growth_from_price(
        price=price, shares=shares, net_debt=net_debt, fcf0=fcf0, wacc=wacc, years=years, terminal_growth=tg
    )
    assert recovered is not None
    assert abs(recovered - g) < 0.005


def test_mechanical_specs_sum_to_one():
    specs = mechanical_scenario_specs(eps_fwd=5.0, trailing_pe=16.0)
    assert len(specs) == 5
    assert abs(sum(s["probability"] for s in specs) - 1.0) < 1e-9


def test_multiples_none_safe():
    m = multiples(
        price=10,
        eps_ttm=1,
        eps_fwd=None,
        ebitda=None,
        ebit=None,
        sales=None,
        fcf=None,
        shares=100,
        net_debt=0,
    )
    assert m["pe_ttm"] == 10
    assert m["pe_fwd"] is None
    assert m["market_cap"] == 1000
