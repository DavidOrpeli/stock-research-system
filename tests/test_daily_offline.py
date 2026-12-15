from __future__ import annotations

from datetime import date
from pathlib import Path

from research.daily import run_daily
from research.dashboard import build_dashboard
from research.db import init_db
from research.ingest import ingest_memo
from research import MEMOS_DIR


def test_daily_without_fetch_and_dashboard(tmp_path: Path):
    conn = init_db(tmp_path / "t.db")
    ingest_memo(conn, MEMOS_DIR / "TTMI-2026-12-15.json")
    ingest_memo(conn, MEMOS_DIR / "CLS-2026-12-15.json")
    result = run_daily(conn, as_of=date(2026, 12, 15), fetch=False, publish_github=False)
    assert {r["ticker"] for r in result["tickers"]} == {"TTMI", "CLS"}
    ttmi = next(r for r in result["tickers"] if r["ticker"] == "TTMI")
    assert abs(ttmi["metrics"]["current_price"] - 59.95) < 1e-9
    assert ttmi["metrics"]["needs_refresh"] is False
    cls = next(r for r in result["tickers"] if r["ticker"] == "CLS")
    assert abs(cls["metrics"]["current_price"] - 201.17) < 1e-9
    row = conn.execute(
        "SELECT implied_upside_to_ev FROM daily_metrics WHERE ticker='TTMI'"
    ).fetchone()
    assert row is not None
    assert row["implied_upside_to_ev"] > 0.2
    out = tmp_path / "site"
    build_dashboard(conn, out)
    assert (out / "index.html").exists()
    html = (out / "t" / "TTMI.html").read_text(encoding="utf-8")
    assert "THE INVESTMENT EDGE" in html
    assert 'href="../index.html"' in html
    assert 'href="../catalysts.html"' in html
    index = (out / "index.html").read_text(encoding="utf-8")
    assert 'dir="rtl"' in index
    assert "t/TTMI.html" in index
    assert "t/CLS.html" in index
    assert (out / "catalysts.html").exists()
    assert (out / "alerts.html").exists()
    assert (out / "settings.html").exists()
    assert (out / "research.html").exists()
    assert (out / "data" / "universe.json").exists()
    assert "יומן ראיות" in html
    assert "H1" in html
    assert "localStorage" in (out / "settings.html").read_text(encoding="utf-8")
    assert "workflow" in (out / "research.html").read_text(encoding="utf-8")
