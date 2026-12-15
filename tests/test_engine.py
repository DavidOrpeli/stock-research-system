from __future__ import annotations

from pathlib import Path

from research.config import LLMSettings
from research.db import init_db
from research.engine import compact_facts, compute_valuation_pack, run_research, schema_ready
from research.llm import LLMClient
from research.validate import validate_memo

FACTS = {
    "ticker": "FAKE",
    "as_of": "2026-12-15",
    "company": "Fake Corp",
    "price": 50.0,
    "price_date": "2026-12-14",
    "shares": 100_000_000,
    "net_debt": 500_000_000,
    "yahoo": {
        "forward_eps": 4.0,
        "trailing_eps": 3.5,
        "trailing_pe": 14.0,
        "free_cashflow": 400_000_000,
        "revenue_ttm": 5_000_000_000,
        "ebitda": 800_000_000,
        "shares": 100_000_000,
    },
    "statements": [
        {
            "year": 2025,
            "revenue": 4_800_000_000,
            "fcf": 350_000_000,
            "operating_income": 600_000_000,
            "eps_diluted": 3.2,
        }
    ],
    "filings": [
        {
            "form": "10-K",
            "accession": "000-1",
            "filing_date": "2026-02-01",
            "url": "https://www.sec.gov/example",
            "description": "10-K",
        }
    ],
    "sources": [{"name": "SEC", "tier": 1}],
    "errors": {},
}


def test_dry_run_no_llm(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    conn = init_db(tmp_path / "t.db")
    result = run_research(
        "FAKE",
        conn,
        dry_run=True,
        facts=FACTS,
        persist=True,
        write_json=False,
    )
    assert result["mode"] == "dry-run"
    doc = result["doc"]
    assert doc["classification"] == "No identifiable edge"
    assert doc["stance"] == "Watch"
    assert len(doc["scenarios"]) == 5
    # prices computed in Python
    for s in doc["scenarios"]:
        assert s["price"] == s["eps_2029"] * s["multiple"]
    assert doc["expected_value"] is not None
    assert "Hypothesis" in (doc["markdown_he"] or "") or "dry-run" in (doc.get("research_log") or {}).get("mode", "")
    assert validate_memo(doc) == []
    n = conn.execute("SELECT COUNT(*) AS n FROM memos WHERE ticker='FAKE'").fetchone()["n"]
    assert n == 1
    ev = conn.execute("SELECT COUNT(*) AS n FROM evidence_log WHERE ticker='FAKE'").fetchone()["n"]
    assert ev >= 1


def test_mocked_llm_pipeline(tmp_path: Path):
    canned = {
        "facts": {"claims": [{"claim": "Filed a 10-K", "source": "SEC", "tier": 1, "label": "Fact", "confidence": "High", "impact": "neutral"}]},
        "business": {"business_model": "Widgets", "claims": []},
        "financials": {"accounting_quality": "Medium", "claims": []},
        "industry": {"industry": "Widgets", "competitors": [], "claims": []},
        "growth": {"engines": [{"name": "core", "probability": 0.5}], "claims": []},
        "risks": {"risks": [{"title": "cycle", "detail": "downturn", "severity": "high"}], "claims": []},
        "market_implied": {
            "implied_judgment": "optimistic",
            "market_implied": [{"metric": "FCF CAGR", "market_implied": "python", "my_forecast": "lower", "delta": "-"}],
            "claims": [],
        },
        "scenarios": {
            "scenarios": [
                {"name": "Severe Bear", "probability": 0.10, "eps_2029": 1.0, "multiple": 8, "notes": "x"},
                {"name": "Bear", "probability": 0.20, "eps_2029": 2.0, "multiple": 10, "notes": "x"},
                {"name": "Base", "probability": 0.40, "eps_2029": 4.0, "multiple": 12, "notes": "x"},
                {"name": "Bull", "probability": 0.22, "eps_2029": 6.0, "multiple": 14, "notes": "x"},
                {"name": "Extreme Bull", "probability": 0.08, "eps_2029": 8.0, "multiple": 16, "notes": "x"},
            ],
            "claims": [],
        },
        "disconfirm": {
            "contradictions": [{"title": "guide vs miss", "detail": "both true", "resolution": "mix"}],
            "claims": [{"claim": "Short thesis unverified", "label": "Hypothesis", "confidence": "Low", "impact": "weakens", "source": "tier4"}],
        },
        "forward_alpha": {
            "classification": "No identifiable edge",
            "classification_note": "gap too small",
            "alpha_potential": 20,
            "stance": "Hold",
            "confidence": "Medium",
            "summary": "אין Alpha מזוהה במחיר הנוכחי.",
            "final_judgment": "The market prices X. I estimate Y with 40% probability.",
            "catalysts": [{"title": "Q4", "date_label": "Q1", "date_precision": "quarter", "status": "upcoming"}],
            "triggers": [{"kind": "kill", "metric": "FCF", "threshold": "<0", "direction": "below"}],
            "leading_indicators": [{"name": "book-to-bill", "measures": "demand"}],
            "hypotheses": [{"code": "H1", "statement": "cycle peaks", "status": "open", "probability": 0.5, "evidence_for": "a", "evidence_against": "b"}],
            "open_questions": ["Who is the 20% customer?"],
            "claims": [],
        },
        "investment_edge": {
            "edge": {
                "market_believes": "growth forever",
                "i_believe": "cycle peak",
                "why": ["capacity coming", "FCF absorbed"],
                "probability": "55%",
                "expected_financial_impact": "EPS below consensus",
                "expected_valuation_impact": "use Python EV",
                "expected_return": "below cost of capital",
                "horizon": "36",
                "catalyst": "Q4",
                "invalidation": "guide raise",
            },
            "claims": [],
        },
        "hebrew_memo": {
            "markdown_he": "# FAKE\n\n## THE INVESTMENT EDGE\n\nאין Alpha מזוהה.\n",
            "research_log": {"overall_confidence": "Medium", "primary_count": 1},
        },
        "research_log": {"research_log": {"overall_confidence": "Medium", "open_questions": ["capex split"]}},
    }

    def fake_post(url, headers, body):
        assert "Authorization" in headers
        label_hint = ""
        # last user message contains stage instructions; map by stage titles in system
        msgs = body.get("messages") or []
        blob = " ".join(str(m.get("content") or "") for m in msgs)
        key = "facts"
        for name in canned:
            if f"Current stage:" in blob and name.replace("_", " ") in blob.lower():
                key = name
        # more reliable: match STAGES title fragments
        mapping = [
            ("14. Research log", "research_log"),
            ("13. Hebrew memo", "hebrew_memo"),
            ("12. THE INVESTMENT EDGE", "investment_edge"),
            ("10-11. Forward-Looking", "forward_alpha"),
            ("9. Disconfirming", "disconfirm"),
            ("8. Scenarios", "scenarios"),
            ("7. What the market", "market_implied"),
            ("6. Risks", "risks"),
            ("5. Growth engines", "growth"),
            ("4. Industry", "industry"),
            ("3. Financials", "financials"),
            ("2. Business picture", "business"),
            ("1. Facts", "facts"),
        ]
        for needle, name in mapping:
            if needle in blob:
                key = name
                break
        import json as _json

        payload = canned[key]
        return {
            "choices": [{"message": {"content": _json.dumps(payload)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        }

    settings = LLMSettings(
        api_key="test-key-not-a-real-secret",
        base_url="https://example.invalid/v1",
        model="gpt-6-luna",
        max_steps=30,
        max_tokens_per_call=2000,
        max_total_tokens=100000,
        retries=1,
        web_search_tool=False,
        temperature=0.0,
    )
    llm = LLMClient(settings, http_post=fake_post)
    conn = init_db(tmp_path / "t.db")
    result = run_research(
        "FAKE",
        conn,
        dry_run=False,
        llm=llm,
        facts=FACTS,
        persist=True,
        write_json=False,
    )
    doc = result["doc"]
    assert result["mode"] == "full"
    assert doc["stance"] == "Hold"
    assert doc["alpha_potential"] == 20
    base = next(s for s in doc["scenarios"] if s["name"] == "Base")
    assert base["price"] == 4.0 * 12
    assert abs(sum(s["probability"] for s in doc["scenarios"]) - 1) < 0.02
    assert "אין Alpha" in doc["markdown_he"]
    assert validate_memo(schema_ready(doc)) == []
    assert llm.usage.steps >= 10
    n_h = conn.execute("SELECT COUNT(*) AS n FROM hypotheses WHERE ticker='FAKE'").fetchone()["n"]
    assert n_h >= 1
    n_c = conn.execute("SELECT COUNT(*) AS n FROM contradictions WHERE ticker='FAKE'").fetchone()["n"]
    assert n_c >= 1


def test_valuation_pack_not_llm():
    pack = compute_valuation_pack(FACTS)
    assert pack["computed_in"] == "python"
    assert pack["implied_growth_by_wacc"]
    compact = compact_facts(FACTS)
    assert compact["yahoo"]["forward_eps"] == 4.0
    assert "filings" in compact
