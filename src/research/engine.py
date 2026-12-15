"""Agentic multi-stage research pipeline.

Numbers (financials, multiples, reverse DCF, scenario prices, EV, CAGRs) are
computed in Python from fetched data. The LLM does reasoning, qualitative
analysis, judgments and Hebrew writing.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Callable

from research import CLASSIFICATIONS, MEMOS_DIR
from research.config import load_file_config, llm_settings
from research.fundamentals import gather_facts
from research.ingest import insert_memo
from research.llm import LLMClient
from research.metrics import parse_date
from research.prompts import STAGES, stage_messages
from research.qualitative import record_run
from research.validate import MemoValidationError, validate_memo
from research.valuation import (
    finalize_scenarios,
    implied_growth_from_price,
    implied_margin_table,
    mechanical_scenario_specs,
    multiples,
    return_distribution,
)


GatherFn = Callable[[str], dict[str, Any]]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compact_facts(facts: dict[str, Any], max_filings: int = 15) -> dict[str, Any]:
    stmts = []
    for row in (facts.get("statements") or [])[:10]:
        stmts.append({k: row.get(k) for k in row if row.get(k) is not None})
    filings = []
    for f in (facts.get("filings") or [])[:max_filings]:
        filings.append(
            {
                "form": f.get("form"),
                "filing_date": f.get("filing_date"),
                "url": f.get("url"),
                "description": f.get("description"),
            }
        )
    y = facts.get("yahoo") or {}
    keep_y = {
        k: y.get(k)
        for k in (
            "name",
            "price",
            "market_cap",
            "shares",
            "trailing_pe",
            "forward_pe",
            "trailing_eps",
            "forward_eps",
            "forward_revenue",
            "ebitda",
            "total_cash",
            "total_debt",
            "free_cashflow",
            "operating_cashflow",
            "revenue_ttm",
            "gross_margins",
            "op_margins",
            "profit_margins",
            "recommendation",
            "target_mean",
            "beta",
        )
        if y.get(k) is not None
    }
    return {
        "ticker": facts.get("ticker"),
        "as_of": facts.get("as_of"),
        "company": facts.get("company"),
        "identity": facts.get("identity"),
        "price": facts.get("price"),
        "price_date": facts.get("price_date"),
        "shares": facts.get("shares"),
        "net_debt": facts.get("net_debt"),
        "yahoo": keep_y,
        "statements": stmts,
        "filings": filings,
        "last_earnings": facts.get("last_earnings"),
        "errors": facts.get("errors"),
        "sources": facts.get("sources"),
    }


def compute_valuation_pack(facts: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    vcfg = (cfg or load_file_config())["valuation"]
    y = facts.get("yahoo") or {}
    price = facts.get("price")
    shares = facts.get("shares")
    net_debt = facts.get("net_debt") or 0.0
    stmts = facts.get("statements") or []
    latest = stmts[0] if stmts else {}
    fcf0 = y.get("free_cashflow") or latest.get("fcf")
    revenue = y.get("revenue_ttm") or latest.get("revenue")
    wacc = float(vcfg.get("default_wacc") or 0.11)
    years = int(vcfg.get("explicit_years") or 5)
    tg = float(vcfg.get("terminal_growth") or 0.025)
    waccs = [wacc - 0.01, wacc, wacc + 0.015]
    implied_g = []
    if price and shares and fcf0:
        for w in waccs:
            g = implied_growth_from_price(
                price=float(price),
                shares=float(shares),
                net_debt=float(net_debt or 0),
                fcf0=float(fcf0),
                wacc=w,
                years=years,
                terminal_growth=tg,
            )
            implied_g.append(
                {
                    "wacc": round(w, 4),
                    "implied_explicit_fcf_cagr": None if g is None else round(g, 4),
                }
            )
    margin_rows = []
    if price and shares and revenue:
        margin_rows = implied_margin_table(
            price=float(price),
            shares=float(shares),
            net_debt=float(net_debt or 0),
            revenue=float(revenue),
            wacc=wacc,
            years=years,
            terminal_growth=tg,
        )
    mult = multiples(
        price=float(price or 0),
        eps_ttm=y.get("trailing_eps"),
        eps_fwd=y.get("forward_eps"),
        ebitda=y.get("ebitda"),
        ebit=latest.get("operating_income"),
        sales=revenue,
        fcf=fcf0,
        shares=float(shares) if shares else None,
        net_debt=float(net_debt) if net_debt is not None else None,
    )
    return {
        "computed_in": "python",
        "as_of": facts.get("as_of"),
        "price": price,
        "shares": shares,
        "net_debt": net_debt,
        "fcf0": fcf0,
        "revenue": revenue,
        "wacc_base": wacc,
        "terminal_growth": tg,
        "explicit_years": years,
        "implied_growth_by_wacc": implied_g,
        "implied_margin_table": margin_rows,
        "multiples": {k: (None if v is None else round(v, 4) if isinstance(v, float) else v) for k, v in mult.items()},
        "notes": (
            "Implied growth is the explicit-period FCF CAGR in a Gordon two-stage model "
            "that matches the current enterprise value. Not an LLM estimate."
        ),
    }


def _dumps(obj: Any, limit: int = 14000) -> str:
    text = json.dumps(obj, ensure_ascii=False, default=str, indent=2)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…[truncated]"


def _collect_claims(stage: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for ev in payload.get("claims") or []:
        if not isinstance(ev, dict):
            continue
        row = dict(ev)
        row["stage"] = stage
        out.append(row)
    return out


def mechanical_memo(facts: dict[str, Any], valuation: dict[str, Any], math: dict[str, Any]) -> dict[str, Any]:
    ticker = facts["ticker"]
    as_of = facts.get("as_of") or date.today().isoformat()
    price = facts.get("price")
    y = facts.get("yahoo") or {}
    dist = math.get("distribution") or {}
    scenarios = math.get("scenarios") or []
    ev = dist.get("expected_value")
    company = facts.get("company") or ticker
    markdown = _mechanical_markdown(ticker, company, facts, valuation, math)
    return {
        "schema_version": 1,
        "ticker": ticker,
        "company": company,
        "sector": None,
        "research_date": as_of,
        "price": price,
        "price_date": facts.get("price_date") or as_of,
        "stance": "Watch",
        "classification": "No identifiable edge",
        "classification_note": (
            "Dry-run / no LLM: mechanical numbers only. Qualitative judgments are Hypothesis, low confidence."
        ),
        "alpha_potential": 0,
        "confidence": "Low",
        "summary": (
            f"ריצה מכנית בלי LLM. מחיר {price}, תוחלת מחושבת "
            f"{None if ev is None else round(ev, 2)} מתוך תרחישי ברירת מחדל (Hypothesis). אין Alpha מזוהה."
        ),
        "horizon_months": "36",
        "expected_value": ev,
        "expected_cagr": dist.get("expected_cagr"),
        "probabilities": {
            "permanent_loss": dist.get("p_permanent_loss"),
            "gt15pct": dist.get("p_gt15"),
            "gt25pct": dist.get("p_gt25"),
        },
        "edge": {
            "market_believes": "Not assessed (dry-run).",
            "i_believe": "Mechanical placeholder — run with LLM_API_KEY for a real thesis.",
            "why": [
                "No LLM key or --dry-run: qualitative layer skipped.",
                "Scenario EPS/multiples are mechanical scales of forward EPS, labeled Hypothesis.",
            ],
            "probability": "n/a",
            "expected_financial_impact": "n/a",
            "expected_valuation_impact": f"Mechanical EV={None if ev is None else round(ev, 2)}",
            "expected_return": "n/a",
            "horizon": "n/a",
            "catalyst": "n/a",
            "invalidation": "n/a",
        },
        "scenarios": scenarios,
        "reverse_dcf": {
            "wacc": valuation.get("wacc_base"),
            "terminal_growth": valuation.get("terminal_growth"),
            "notes": valuation.get("notes"),
            "cases": [
                {"assumption": r["assumption"], "implied": r["implied"]}
                for r in (valuation.get("implied_margin_table") or [])
            ],
            "by_wacc": valuation.get("implied_growth_by_wacc") or [],
        },
        "market_implied": [
            {
                "metric": "Implied explicit FCF CAGR (Python reverse DCF)",
                "market_implied": _dumps(valuation.get("implied_growth_by_wacc") or [], 800),
                "my_forecast": "Not assessed (dry-run)",
                "delta": "n/a",
            }
        ],
        "catalysts": [],
        "triggers": [],
        "leading_indicators": [],
        "markdown_he": markdown,
        "research_log": {
            "sources_checked": facts.get("sources"),
            "primary_count": None,
            "key_sources": ["SEC EDGAR companyfacts/submissions", "Yahoo quoteSummary"],
            "questions_answered": [],
            "open_questions": ["Full qualitative research requires LLM_API_KEY"],
            "contradictions": [],
            "overall_confidence": "Low",
            "mode": "dry-run",
        },
        "evidence": [
            {
                "claim": f"Last price {price} on {facts.get('price_date')} from Yahoo/Stooq.",
                "source": "Yahoo Finance chart / quoteSummary",
                "tier": 3,
                "label": "Fact",
                "confidence": "High",
                "impact": "neutral",
            }
        ],
        "hypotheses": [
            {
                "code": "DRY",
                "statement": "Mechanical scenario paths are not an investment thesis.",
                "status": "open",
                "probability": 1.0,
                "evidence_for": "No LLM",
                "evidence_against": "",
            }
        ],
        "contradictions": [],
        "open_questions": ["Run with LLM_API_KEY for the full spec pipeline."],
    }


def _mechanical_markdown(
    ticker: str, company: str, facts: dict[str, Any], valuation: dict[str, Any], math: dict[str, Any]
) -> str:
    dist = math.get("distribution") or {}
    lines = [
        f"# {ticker} — {company}",
        "",
        "> ריצה מכנית (dry-run / אין מפתח LLM). כל השיפוט האיכותי הוא Hypothesis בביטחון נמוך.",
        "",
        "## THE INVESTMENT EDGE",
        "",
        "אין ניתוח איכותי. המספרים למטה חושבו בפייתון מנתוני SEC/Yahoo.",
        "",
        f"- מחיר: {facts.get('price')} ({facts.get('price_date')})",
        f"- תוחלת מכנית: {dist.get('expected_value')}",
        f"- CAGR לתוחלת: {dist.get('expected_cagr')}",
        f"- P(הפסד): {dist.get('p_permanent_loss')}",
        "",
        "## Reverse DCF (Python)",
        "",
        "```json",
        _dumps(
            {
                "implied_growth_by_wacc": valuation.get("implied_growth_by_wacc"),
                "multiples": valuation.get("multiples"),
            },
            4000,
        ),
        "```",
        "",
        "## תרחישים מכניים",
        "",
        "EPS ומכפילים הם סקייל של EPS קדימה — לא תזה.",
        "",
    ]
    for s in math.get("scenarios") or []:
        lines.append(
            f"- {s.get('name')}: p={s.get('probability')} EPS={s.get('eps_2029')} "
            f"× {s.get('multiple')} → ${s.get('price')} (CAGR {s.get('cagr')}%)"
        )
    lines += ["", "## Research log", "", "נדרש `LLM_API_KEY` כדי להריץ את הצינור המלא לפי המתודולוגיה."]
    return "\n".join(lines)


def _scenario_math(specs: list[dict[str, Any]], facts: dict[str, Any]) -> dict[str, Any]:
    price = float(facts.get("price") or 0)
    as_of = parse_date(facts.get("as_of")) or date.today()
    scenarios = finalize_scenarios(specs, price=price, as_of=as_of)
    dist = return_distribution(scenarios, price=price, as_of=as_of)
    return {"scenarios": scenarios, "distribution": dist}


def _normalize_edge(raw: dict[str, Any], math: dict[str, Any]) -> dict[str, Any]:
    why = raw.get("why") or []
    if isinstance(why, str):
        why = [why]
    why = [str(x) for x in why if str(x).strip()]
    if not why:
        why = ["See memo body."]
    dist = math.get("distribution") or {}
    ev = dist.get("expected_value")
    return {
        "market_believes": str(raw.get("market_believes") or "Not stated"),
        "i_believe": str(raw.get("i_believe") or "Not stated"),
        "why": why,
        "probability": raw.get("probability"),
        "expected_financial_impact": raw.get("expected_financial_impact"),
        "expected_valuation_impact": raw.get("expected_valuation_impact")
        or (f"EV={round(ev, 2)}" if ev is not None else None),
        "expected_return": raw.get("expected_return"),
        "horizon": raw.get("horizon"),
        "catalyst": raw.get("catalyst"),
        "invalidation": raw.get("invalidation"),
    }


def _normalize_classification(value: str | None) -> str:
    if value in CLASSIFICATIONS:
        return value
    return "No identifiable edge"


def assemble_from_stages(
    facts: dict[str, Any],
    valuation: dict[str, Any],
    math: dict[str, Any],
    stages: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    alpha_src = stages.get("forward_alpha") or {}
    edge_src = (stages.get("investment_edge") or {}).get("edge") or {}
    memo_src = stages.get("hebrew_memo") or {}
    log_src = stages.get("research_log") or {}
    dist = math.get("distribution") or {}
    as_of = facts.get("as_of") or date.today().isoformat()
    stance = alpha_src.get("stance") or "Hold"
    if stance not in {"Hold", "Buy", "Sell", "Avoid", "Watch"}:
        stance = "Hold"
    alpha = alpha_src.get("alpha_potential")
    try:
        alpha_i = int(alpha)
    except (TypeError, ValueError):
        alpha_i = 0
    alpha_i = max(0, min(100, alpha_i))
    catalysts = []
    for c in alpha_src.get("catalysts") or []:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        row = {
            "title": c["title"],
            "event_date": c.get("event_date") if c.get("event_date") and len(str(c.get("event_date"))) == 10 else None,
            "date_label": c.get("date_label") or c.get("event_date"),
            "date_precision": c.get("date_precision") if c.get("date_precision") in {"day", "month", "quarter", "half", "year", "unknown"} else "unknown",
            "expected_impact": c.get("expected_impact"),
            "priced_in": c.get("priced_in"),
            "status": c.get("status") if c.get("status") in {"upcoming", "occurred", "missed", "cancelled", "watch"} else "upcoming",
            "notes": c.get("notes"),
        }
        catalysts.append(row)
    triggers = []
    for t in alpha_src.get("triggers") or []:
        if not isinstance(t, dict) or not t.get("metric"):
            continue
        kind = t.get("kind") if t.get("kind") in {"bull_confirm", "bear_confirm", "kill"} else "kill"
        triggers.append(
            {
                "kind": kind,
                "metric": t["metric"],
                "threshold": t.get("threshold"),
                "direction": t.get("direction") if t.get("direction") in {"above", "below", "event", "either"} else "event",
                "status": "watch",
                "notes": t.get("notes"),
            }
        )
    indicators = []
    for li in alpha_src.get("leading_indicators") or []:
        if not isinstance(li, dict) or not li.get("name"):
            continue
        indicators.append(
            {
                "name": li["name"],
                "measures": li.get("measures"),
                "current_state": li.get("current_state"),
                "history": li.get("history"),
                "signal": li.get("signal"),
            }
        )
    market_implied = (stages.get("market_implied") or {}).get("market_implied") or []
    mi_rows = []
    for row in market_implied:
        if isinstance(row, dict) and row.get("metric"):
            mi_rows.append(
                {
                    "metric": row["metric"],
                    "market_implied": row.get("market_implied"),
                    "my_forecast": row.get("my_forecast"),
                    "delta": row.get("delta"),
                }
            )
    hyps = alpha_src.get("hypotheses") or (stages.get("disconfirm") or {}).get("hypotheses") or []
    cons = (stages.get("disconfirm") or {}).get("contradictions") or []
    questions = alpha_src.get("open_questions") or (log_src.get("research_log") or {}).get("open_questions") or []
    markdown = memo_src.get("markdown_he") or ""
    if not markdown:
        markdown = _mechanical_markdown(
            facts["ticker"], facts.get("company") or facts["ticker"], facts, valuation, math
        )
    claims: list[dict[str, Any]] = []
    for name, payload in stages.items():
        claims.extend(_collect_claims(name, payload))
    doc = {
        "schema_version": 1,
        "ticker": facts["ticker"],
        "company": facts.get("company") or facts["ticker"],
        "research_date": as_of,
        "price": facts.get("price"),
        "price_date": facts.get("price_date") or as_of,
        "stance": stance,
        "classification": _normalize_classification(alpha_src.get("classification")),
        "classification_note": alpha_src.get("classification_note"),
        "alpha_potential": alpha_i,
        "confidence": str(alpha_src.get("confidence") or "Medium"),
        "summary": alpha_src.get("summary") or alpha_src.get("final_judgment") or "",
        "horizon_months": (edge_src.get("horizon") if isinstance(edge_src, dict) else None) or "36",
        "expected_value": dist.get("expected_value"),
        "expected_cagr": dist.get("expected_cagr"),
        "probabilities": {
            "permanent_loss": dist.get("p_permanent_loss"),
            "gt15pct": dist.get("p_gt15"),
            "gt25pct": dist.get("p_gt25"),
        },
        "edge": _normalize_edge(edge_src if isinstance(edge_src, dict) else {}, math),
        "scenarios": math.get("scenarios") or [],
        "reverse_dcf": {
            "wacc": valuation.get("wacc_base"),
            "terminal_growth": valuation.get("terminal_growth"),
            "notes": valuation.get("notes"),
            "cases": [
                {"assumption": r.get("assumption"), "implied": r.get("implied")}
                for r in (valuation.get("implied_margin_table") or [])
                if r.get("assumption")
            ],
            "by_wacc": valuation.get("implied_growth_by_wacc") or [],
        },
        "market_implied": mi_rows,
        "catalysts": catalysts,
        "triggers": triggers,
        "leading_indicators": indicators,
        "markdown_he": markdown,
        "research_log": memo_src.get("research_log") or log_src.get("research_log") or {},
        "evidence": claims,
        "hypotheses": hyps,
        "contradictions": cons,
        "open_questions": questions,
    }
    return doc


SCENARIO_KEYS = {
    "name",
    "probability",
    "eps_2029",
    "multiple",
    "cagr",
    "price",
    "notes",
    "yearly",
}


def _drop_nones(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_nones(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_nones(v) for v in value if v is not None]
    return value


def schema_ready(doc: dict[str, Any]) -> dict[str, Any]:
    """Drop nulls and unknown keys so the memo matches schema.additionalProperties=false."""
    out = _drop_nones(doc)
    scenarios = []
    for s in out.get("scenarios") or []:
        row = {k: s[k] for k in SCENARIO_KEYS if k in s and s[k] is not None}
        if row.get("name") and row.get("probability") is not None and row.get("price") is not None:
            scenarios.append(row)
    out["scenarios"] = scenarios
    probs = out.get("probabilities")
    if isinstance(probs, dict):
        cleaned = {k: v for k, v in probs.items() if v is not None}
        if cleaned:
            out["probabilities"] = cleaned
        else:
            out.pop("probabilities", None)
    return out


def _call_stage(
    llm: LLMClient,
    stage: str,
    payload: str,
) -> dict[str, Any]:
    system, user = stage_messages(stage, payload)
    allow = bool(STAGES[stage]["search"])
    try:
        return llm.complete_json(system=system, user=user, label=stage, allow_search=allow)
    except (LLMError, json.JSONDecodeError):
        retry_user = user + "\n\nYour previous reply was invalid. Return ONLY a JSON object."
        return llm.complete_json(system=system, user=retry_user, label=f"{stage}-retry", allow_search=False)


def run_research(
    ticker: str,
    conn,
    *,
    dry_run: bool = False,
    llm: LLMClient | None = None,
    gather: GatherFn | None = None,
    persist: bool = True,
    write_json: bool = True,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ticker = ticker.upper().strip()
    started = _now_iso()
    settings = llm_settings()
    use_llm = (not dry_run) and (llm.enabled if llm is not None else settings.enabled)
    client = llm
    if use_llm and client is None:
        client = LLMClient(settings)
    mode = "dry-run" if not use_llm else "full"
    error = None
    memo_id = None
    status = "error"
    doc: dict[str, Any] | None = None
    try:
        facts_raw = facts if facts is not None else (gather or gather_facts)(ticker)
        facts_raw["ticker"] = ticker
        packed = compact_facts(facts_raw)
        valuation = compute_valuation_pack(facts_raw)
        y = facts_raw.get("yahoo") or {}
        stage_out: dict[str, dict[str, Any]] = {}
        if not use_llm:
            specs = mechanical_scenario_specs(
                eps_fwd=y.get("forward_eps") or y.get("trailing_eps"),
                trailing_pe=y.get("trailing_pe"),
            )
            math = _scenario_math(specs, facts_raw)
            doc = mechanical_memo(facts_raw, valuation, math)
        else:
            assert client is not None
            base = (
                "FACTS_PACK (fetched; numbers are not to be invented):\n"
                + _dumps(packed)
                + "\n\nVALUATION_PACK (Python):\n"
                + _dumps(valuation)
            )
            prior = ""
            for stage in STAGES:
                extra = ""
                if stage in {"scenarios", "market_implied", "forward_alpha", "investment_edge", "hebrew_memo", "research_log"}:
                    # scenario math injected after scenarios stage
                    pass
                payload = base + prior + extra
                if stage == "forward_alpha" and "scenarios" in stage_out:
                    math_preview = stage_out.get("_math")
                    payload += "\n\nSCENARIO_MATH (Python; do not recompute):\n" + _dumps(math_preview)
                if stage in {"investment_edge", "hebrew_memo", "research_log"}:
                    payload += "\n\nSCENARIO_MATH:\n" + _dumps(stage_out.get("_math"))
                    payload += "\n\nFORWARD_ALPHA:\n" + _dumps(stage_out.get("forward_alpha"), 8000)
                result = _call_stage(client, stage, payload)
                stage_out[stage] = result
                if stage == "scenarios":
                    specs = result.get("scenarios") or []
                    if len(specs) < 3:
                        specs = mechanical_scenario_specs(
                            eps_fwd=y.get("forward_eps"),
                            trailing_pe=y.get("trailing_pe"),
                        )
                    math = _scenario_math(specs, facts_raw)
                    stage_out["_math"] = math
                summary = {
                    k: result[k]
                    for k in result
                    if k != "claims" and k != "markdown_he"
                }
                prior += f"\n\nSTAGE {stage} SUMMARY:\n" + _dumps(summary, 3500)
            math = stage_out.get("_math") or _scenario_math(
                mechanical_scenario_specs(eps_fwd=y.get("forward_eps"), trailing_pe=y.get("trailing_pe")),
                facts_raw,
            )
            doc = assemble_from_stages(facts_raw, valuation, math, stage_out)

        doc = schema_ready(doc)
        errors = validate_memo(doc)
        if errors:
            raise MemoValidationError("Memo validation failed:\n- " + "\n- ".join(errors[:12]))

        if persist:
            memo_id = insert_memo(conn, doc)
        if write_json:
            MEMOS_DIR.mkdir(parents=True, exist_ok=True)
            out_path = MEMOS_DIR / f"{ticker}-{doc['research_date']}.json"
            out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        status = "ok"
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        status = "error"
        raise
    finally:
        usage = client.usage if client is not None else None
        if persist:
            try:
                record_run(
                    conn,
                    ticker=ticker,
                    mode=mode,
                    dry_run=not use_llm,
                    status=status,
                    model=settings.model,
                    steps=getattr(usage, "steps", None),
                    tokens_in=getattr(usage, "tokens_in", None),
                    tokens_out=getattr(usage, "tokens_out", None),
                    error=error,
                    memo_id=memo_id,
                    started_at=started,
                    finished_at=_now_iso(),
                )
            except Exception:
                pass
    return {
        "ticker": ticker,
        "mode": mode,
        "memo_id": memo_id,
        "doc": doc,
        "usage": {
            "steps": getattr(client.usage, "steps", 0) if client else 0,
            "tokens_in": getattr(client.usage, "tokens_in", 0) if client else 0,
            "tokens_out": getattr(client.usage, "tokens_out", 0) if client else 0,
        },
        "model": settings.model,
        "base_url": settings.base_url,
    }
