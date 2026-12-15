from __future__ import annotations

from pathlib import Path

from research import MEMOS_DIR
from research.db import init_db
from research.ingest import ingest_memo
from research.refresh import run_refresh


def test_refresh_without_llm_stores_filings(tmp_path: Path, monkeypatch):
    conn = init_db(tmp_path / "t.db")
    ingest_memo(conn, MEMOS_DIR / "TTMI-2026-12-15.json")

    filing = {
        "form": "8-K",
        "accession": "0001116942-26-999999",
        "filing_date": "2026-12-16",
        "report_date": "2026-12-16",
        "primary_doc": "d8k.htm",
        "description": "Item 2.02 Results of operations",
        "url": "https://www.sec.gov/example",
    }

    monkeypatch.setattr("research.refresh.new_filings_for", lambda *a, **k: [filing])
    monkeypatch.setattr("research.refresh.web_search", lambda *a, **k: [])
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = run_refresh(
        conn,
        dry_run=True,
        fetch_filing_bodies=False,
        search_news=False,
        auto_full=False,
    )
    assert result["llm"] is False
    row = next(r for r in result["tickers"] if r["ticker"] == "TTMI")
    assert row["new_filings"] == 1
    assert row.get("full_refresh") is not True
    stored = conn.execute("SELECT accession, form FROM filings_seen WHERE ticker='TTMI'").fetchone()
    assert stored["accession"] == filing["accession"]
    notes = conn.execute(
        "SELECT status FROM thesis_status_history WHERE ticker='TTMI' ORDER BY id DESC"
    ).fetchall()
    assert any("skipped_llm" in (n["status"] or "") or n["status"] == "memo" for n in notes)
