from __future__ import annotations

import json
from pathlib import Path

from research import MEMOS_DIR
from research.db import init_db
from research.ingest import ingest_memo, set_status


def test_ingest_versions_kept(tmp_path: Path):
    db = tmp_path / "t.db"
    conn = init_db(db)
    first = ingest_memo(conn, MEMOS_DIR / "TTMI-2026-12-15.json")
    second = ingest_memo(conn, MEMOS_DIR / "TTMI-2026-12-15.json")
    assert second != first
    rows = conn.execute(
        "SELECT id, version, is_current FROM memos WHERE ticker = 'TTMI' ORDER BY version"
    ).fetchall()
    assert [r["version"] for r in rows] == [1, 2]
    assert rows[0]["is_current"] == 0
    assert rows[1]["is_current"] == 1
    n_edge = conn.execute("SELECT COUNT(*) AS n FROM investment_edges").fetchone()["n"]
    assert n_edge == 2
    n_scen = conn.execute(
        "SELECT COUNT(*) AS n FROM scenarios WHERE memo_id = ?", (second,)
    ).fetchone()["n"]
    assert n_scen == 5


def test_ingest_both_seeds(tmp_path: Path):
    conn = init_db(tmp_path / "t.db")
    ingest_memo(conn, MEMOS_DIR / "TTMI-2026-12-15.json")
    ingest_memo(conn, MEMOS_DIR / "CLS-2026-12-15.json")
    tickers = [r["ticker"] for r in conn.execute("SELECT ticker FROM companies ORDER BY ticker")]
    assert tickers == ["CLS", "TTMI"]
    cls = json.loads(
        conn.execute("SELECT raw_json FROM memos WHERE ticker='CLS'").fetchone()["raw_json"]
    )
    assert cls["expected_value"] == 268
    assert conn.execute("SELECT COUNT(*) AS n FROM catalysts").fetchone()["n"] >= 3
    assert conn.execute("SELECT COUNT(*) AS n FROM triggers").fetchone()["n"] >= 6
    assert conn.execute(
        "SELECT COUNT(*) AS n FROM price_snapshots WHERE ticker='TTMI'"
    ).fetchone()["n"] >= 20
    n_h = conn.execute("SELECT COUNT(*) AS n FROM hypotheses WHERE ticker='TTMI'").fetchone()["n"]
    assert n_h >= 3
    md = conn.execute(
        "SELECT markdown_he FROM memo_texts WHERE memo_id = (SELECT id FROM memos WHERE ticker='TTMI' AND is_current=1)"
    ).fetchone()
    assert md and "INVESTMENT EDGE" in md["markdown_he"]


def test_status_update(tmp_path: Path):
    conn = init_db(tmp_path / "t.db")
    ingest_memo(conn, MEMOS_DIR / "CLS-2026-12-15.json")
    cat = conn.execute("SELECT id FROM catalysts LIMIT 1").fetchone()
    set_status(conn, "catalyst", cat["id"], "occurred", note="printed")
    row = conn.execute("SELECT status, notes FROM catalysts WHERE id = ?", (cat["id"],)).fetchone()
    assert row["status"] == "occurred"
    assert "printed" in (row["notes"] or "")
    trig = conn.execute("SELECT id FROM triggers LIMIT 1").fetchone()
    set_status(conn, "trigger", trig["id"], "triggered")
    assert (
        conn.execute("SELECT status FROM triggers WHERE id = ?", (trig["id"],)).fetchone()["status"]
        == "triggered"
    )
