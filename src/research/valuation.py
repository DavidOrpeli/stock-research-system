"""Deterministic valuation, reverse-DCF, and scenario math (no LLM)."""

from __future__ import annotations

from datetime import date
from typing import Any

from research.metrics import implied_cagr, implied_upside, years_to_horizon


def dcf_enterprise_value(
    fcf0: float,
    growth: float,
    wacc: float,
    years: int = 5,
    terminal_growth: float = 0.025,
) -> float:
    """Explicit FCF growing at `growth`, then Gordon terminal on the last explicit year."""
    if wacc <= terminal_growth:
        raise ValueError("WACC must exceed terminal growth")
    pv = 0.0
    fcf = fcf0
    last = fcf0
    for t in range(1, years + 1):
        fcf = fcf0 * (1 + growth) ** t
        last = fcf
        pv += fcf / (1 + wacc) ** t
    terminal = last * (1 + terminal_growth) / (wacc - terminal_growth)
    pv += terminal / (1 + wacc) ** years
    return pv


def equity_value_per_share(ev: float, net_debt: float, shares: float) -> float | None:
    if shares is None or shares <= 0:
        return None
    return (ev - net_debt) / shares


def implied_growth_from_price(
    *,
    price: float,
    shares: float,
    net_debt: float,
    fcf0: float,
    wacc: float,
    years: int = 5,
    terminal_growth: float = 0.025,
    lo: float = -0.5,
    hi: float = 0.8,
    tol: float = 1e-4,
) -> float | None:
    """Binary-search the explicit-period FCF CAGR that matches the current price."""
    if price <= 0 or shares <= 0 or fcf0 == 0:
        return None
    target_ev = price * shares + net_debt
    if fcf0 < 0 and target_ev > 0:
        return None

    def gap(g: float) -> float:
        return dcf_enterprise_value(fcf0, g, wacc, years, terminal_growth) - target_ev

    glo, ghi = lo, hi
    if gap(glo) > 0 and gap(ghi) > 0:
        return lo
    if gap(glo) < 0 and gap(ghi) < 0:
        return hi
    for _ in range(60):
        mid = (glo + ghi) / 2
        if gap(mid) > 0:
            ghi = mid
        else:
            glo = mid
        if abs(ghi - glo) < tol:
            break
    return (glo + ghi) / 2


def implied_margin_table(
    *,
    price: float,
    shares: float,
    net_debt: float,
    revenue: float,
    wacc: float,
    tax: float = 0.21,
    conversion: float = 0.7,
    growth_rates: tuple[float, ...] = (-0.10, -0.05, 0.0, 0.05, 0.10),
    years: int = 5,
    terminal_growth: float = 0.025,
) -> list[dict[str, Any]]:
    """For each post-year-0 growth, the EBIT margin that justifies the price.

    FCF ≈ EBIT * (1-tax) * conversion, with EBIT = margin * revenue growing at g.
    """
    if price <= 0 or shares <= 0 or revenue <= 0:
        return []
    target_ev = price * shares + net_debt
    rows = []
    for g in growth_rates:
        lo, hi = 0.0, 0.8
        best = None
        for _ in range(40):
            m = (lo + hi) / 2
            ebit = revenue * m
            fcf0 = ebit * (1 - tax) * conversion
            ev = dcf_enterprise_value(fcf0, g, wacc, years, terminal_growth)
            if ev > target_ev:
                hi = m
            else:
                lo = m
            best = m
        rows.append(
            {
                "assumption": f"after year 0, growth {g*100:.0f}%/yr",
                "implied": f"EBIT margin {best*100:.1f}% (FCF conversion {conversion:.0%}, tax {tax:.0%})",
                "growth": g,
                "ebit_margin": round(best, 4) if best is not None else None,
            }
        )
    return rows


def scenario_price(eps_2029: float, multiple: float) -> float:
    return float(eps_2029) * float(multiple)


def finalize_scenarios(
    specs: list[dict[str, Any]],
    *,
    price: float,
    as_of: date,
) -> list[dict[str, Any]]:
    """Fill price and CAGR from EPS × multiple. Does not invent EPS or probabilities."""
    out = []
    for spec in specs:
        row = dict(spec)
        eps = row.get("eps_2029")
        mult = row.get("multiple")
        if row.get("price") is None and eps is not None and mult is not None:
            row["price"] = scenario_price(float(eps), float(mult))
        px = row.get("price")
        if px is not None and price > 0:
            cagr = implied_cagr(float(px), price, as_of)
            if cagr is not None:
                row["cagr"] = round(cagr * 100, 1)
        out.append(row)
    return out


def expected_value(scenarios: list[dict[str, Any]]) -> float | None:
    acc = 0.0
    psum = 0.0
    for s in scenarios:
        if s.get("price") is None or s.get("probability") is None:
            continue
        acc += float(s["probability"]) * float(s["price"])
        psum += float(s["probability"])
    if psum <= 0:
        return None
    return acc / psum


def return_distribution(
    scenarios: list[dict[str, Any]],
    *,
    price: float,
    as_of: date,
) -> dict[str, Any]:
    ev = expected_value(scenarios)
    p_loss = 0.0
    p15 = 0.0
    p25 = 0.0
    for s in scenarios:
        p = float(s.get("probability") or 0)
        px = s.get("price")
        if px is None:
            continue
        cagr = implied_cagr(float(px), price, as_of) or 0.0
        if float(px) < price:
            p_loss += p
        if cagr >= 0.15:
            p15 += p
        if cagr >= 0.25:
            p25 += p
    cagr_ev = implied_cagr(ev, price, as_of) if ev is not None else None
    return {
        "expected_value": ev,
        "expected_cagr": cagr_ev,
        "p_permanent_loss": p_loss,
        "p_gt15": p15,
        "p_gt25": p25,
        "implied_upside_to_ev": implied_upside(ev, price),
        "years_to_2029": years_to_horizon(as_of),
    }


def multiples(
    *,
    price: float,
    eps_ttm: float | None,
    eps_fwd: float | None,
    ebitda: float | None,
    ebit: float | None,
    sales: float | None,
    fcf: float | None,
    shares: float | None,
    net_debt: float | None,
) -> dict[str, Any]:
    mkt = price * shares if shares else None
    ev = (mkt + net_debt) if (mkt is not None and net_debt is not None) else mkt

    def ratio(num: float | None, den: float | None) -> float | None:
        if num is None or den is None or den == 0:
            return None
        return num / den

    fcf_yield = ratio(fcf, mkt) if mkt else None
    return {
        "market_cap": mkt,
        "enterprise_value": ev,
        "pe_ttm": ratio(price, eps_ttm),
        "pe_fwd": ratio(price, eps_fwd),
        "ev_ebitda": ratio(ev, ebitda),
        "ev_ebit": ratio(ev, ebit),
        "ev_sales": ratio(ev, sales),
        "p_fcf": ratio(mkt, fcf),
        "fcf_yield": fcf_yield,
    }


def mechanical_scenario_specs(
    *,
    eps_fwd: float | None,
    trailing_pe: float | None,
) -> list[dict[str, Any]]:
    """Placeholder 5-scenario skeleton when the LLM is absent.

    EPS paths are scaled from forward EPS (or 1.0). Multiples fade from the
    trailing multiple. Labeled Hypothesis / low confidence by the engine.
    """
    base_eps = float(eps_fwd) if eps_fwd and eps_fwd > 0 else 1.0
    base_mult = float(trailing_pe) if trailing_pe and 4 < trailing_pe < 40 else 14.0
    return [
        {"name": "Severe Bear", "probability": 0.10, "eps_2029": round(base_eps * 0.35, 2), "multiple": round(max(6.0, base_mult * 0.5), 1)},
        {"name": "Bear", "probability": 0.20, "eps_2029": round(base_eps * 0.65, 2), "multiple": round(max(8.0, base_mult * 0.7), 1)},
        {"name": "Base", "probability": 0.40, "eps_2029": round(base_eps * 1.05, 2), "multiple": round(base_mult * 0.85, 1)},
        {"name": "Bull", "probability": 0.22, "eps_2029": round(base_eps * 1.45, 2), "multiple": round(base_mult, 1)},
        {"name": "Extreme Bull", "probability": 0.08, "eps_2029": round(base_eps * 2.0, 2), "multiple": round(min(28.0, base_mult * 1.2), 1)},
    ]
