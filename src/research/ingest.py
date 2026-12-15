"""Ingest memo JSON into the versioned SQLite database."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from research.qualitative import persist_qualitative
from research.validate import load_and_validate


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_version(conn: sqlite3.Connection, ticker: str, research_date: str) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(version), 0) AS v
        FROM memos WHERE ticker = ? AND research_date = ?
        """,
        (ticker, research_date),
    ).fetchone()
    return int(row["v"]) + 1


def ingest_memo(
    conn: sqlite3.Connection,
    path: Path | str,
    page_url: str | None = None,
) -> int:
    """Validate and insert a memo. Returns the new memo id."""
    doc = load_and_validate(path)
    if page_url:
        doc["page_url"] = page_url
    return insert_memo(conn, doc)


def insert_memo(conn: sqlite3.Connection, doc: dict[str, Any]) -> int:
    ticker = doc["ticker"].upper()
    research_date = doc["research_date"]
    version = next_version(conn, ticker, research_date)
    now = _now()

    conn.execute(
        """
        INSERT INTO companies(ticker, name, sector, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker) DO UPDATE SET
            name = excluded.name,
            sector = COALESCE(excluded.sector, companies.sector),
            updated_at = excluded.updated_at
        """,
        (
            ticker,
            doc["company"],
            doc.get("sector"),
            None,
            now,
            now,
        ),
    )

    conn.execute(
        "UPDATE memos SET is_current = 0 WHERE ticker = ?",
        (ticker,),
    )

    probs = doc.get("probabilities") or {}
    edge = doc["edge"]
    cur = conn.execute(
        """
        INSERT INTO memos(
            ticker, research_date, version, ingested_at, page_url,
            stance, classification, classification_note, alpha_potential,
            confidence, price_at_research, price_date, expected_value,
            expected_cagr, p_permanent_loss, p_gt15, p_gt25, horizon_months,
            summary, raw_json, is_current
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
        """,
        (
            ticker,
            research_date,
            version,
            now,
            doc.get("page_url"),
            doc["stance"],
            doc["classification"],
            doc.get("classification_note"),
            int(doc["alpha_potential"]),
            doc["confidence"],
            doc.get("price"),
            doc.get("price_date"),
            doc.get("expected_value"),
            doc.get("expected_cagr"),
            probs.get("permanent_loss"),
            probs.get("gt15pct"),
            probs.get("gt25pct"),
            doc.get("horizon_months") or edge.get("horizon"),
            doc.get("summary"),
            json.dumps(doc, ensure_ascii=False),
        ),
    )
    memo_id = int(cur.lastrowid)

    conn.execute(
        """
        INSERT INTO investment_edges(
            memo_id, market_believes, i_believe, why_json, probability,
            expected_financial_impact, expected_valuation_impact, expected_return,
            horizon, catalyst, invalidation
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            memo_id,
            edge["market_believes"],
            edge["i_believe"],
            json.dumps(edge["why"], ensure_ascii=False),
            edge.get("probability"),
            edge.get("expected_financial_impact"),
            edge.get("expected_valuation_impact"),
            edge.get("expected_return"),
            edge.get("horizon"),
            edge.get("catalyst"),
            edge.get("invalidation"),
        ),
    )

    for i, sc in enumerate(doc.get("scenarios") or []):
        extra = {k: sc[k] for k in ("notes", "yearly") if k in sc}
        conn.execute(
            """
            INSERT INTO scenarios(
                memo_id, name, probability, eps_2029, multiple, cagr, price,
                sort_order, extra_json
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                memo_id,
                sc["name"],
                float(sc["probability"]),
                sc.get("eps_2029"),
                sc.get("multiple"),
                sc.get("cagr"),
                float(sc["price"]),
                i,
                json.dumps(extra, ensure_ascii=False) if extra else None,
            ),
        )

    rd = doc.get("reverse_dcf")
    if rd:
        conn.execute(
            """
            INSERT INTO reverse_dcf(memo_id, wacc, terminal_growth, notes, assumptions_json)
            VALUES (?,?,?,?,?)
            """,
            (
                memo_id,
                rd.get("wacc"),
                rd.get("terminal_growth"),
                rd.get("notes"),
                json.dumps(rd, ensure_ascii=False),
            ),
        )

    for i, row in enumerate(doc.get("market_implied") or []):
        conn.execute(
            """
            INSERT INTO market_implied(memo_id, metric, market_implied, my_forecast, delta, sort_order)
            VALUES (?,?,?,?,?,?)
            """,
            (
                memo_id,
                row["metric"],
                row.get("market_implied"),
                row.get("my_forecast"),
                row.get("delta"),
                i,
            ),
        )

    for cat in doc.get("catalysts") or []:
        conn.execute(
            """
            INSERT INTO catalysts(
                memo_id, ticker, title, event_date, date_label, date_precision,
                expected_impact, priced_in, status, notes
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                memo_id,
                ticker,
                cat["title"],
                cat.get("event_date"),
                cat.get("date_label"),
                cat.get("date_precision"),
                cat.get("expected_impact"),
                cat.get("priced_in"),
                cat.get("status") or "upcoming",
                cat.get("notes"),
            ),
        )

    for tr in doc.get("triggers") or []:
        conn.execute(
            """
            INSERT INTO triggers(
                memo_id, ticker, kind, metric, threshold, direction, status, notes
            ) VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                memo_id,
                ticker,
                tr["kind"],
                tr["metric"],
                tr.get("threshold"),
                tr.get("direction"),
                tr.get("status") or "watch",
                tr.get("notes"),
            ),
        )

    for i, li in enumerate(doc.get("leading_indicators") or []):
        conn.execute(
            """
            INSERT INTO leading_indicators(
                memo_id, name, measures, current_state, history, signal, sort_order
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                memo_id,
                li["name"],
                li.get("measures"),
                li.get("current_state"),
                li.get("history"),
                li.get("signal"),
                i,
            ),
        )

    for px in doc.get("price_history") or []:
        conn.execute(
            """
            INSERT INTO price_snapshots(ticker, as_of, close, source)
            VALUES (?,?,?,?)
            ON CONFLICT(ticker, as_of, source) DO UPDATE SET close = excluded.close
            """,
            (
                ticker,
                px["as_of"],
                float(px["close"]),
                px.get("source") or "memo",
            ),
        )

    if doc.get("price") is not None and doc.get("price_date"):
        conn.execute(
            """
            INSERT INTO price_snapshots(ticker, as_of, close, source)
            VALUES (?,?,?,?)
            ON CONFLICT(ticker, as_of, source) DO UPDATE SET close = excluded.close
            """,
            (ticker, doc["price_date"], float(doc["price"]), "memo-close"),
        )

    conn.execute(
        """
        INSERT INTO events_log(ticker, event_type, severity, message, payload_json)
        VALUES (?,?,?,?,?)
        """,
        (
            ticker,
            "memo_ingested",
            "info",
            f"Ingested {ticker} {research_date} v{version}",
            json.dumps({"memo_id": memo_id, "version": version}),
        ),
    )
    persist_qualitative(conn, ticker=ticker, memo_id=memo_id, doc=doc)
    conn.commit()
    return memo_id


def set_status(
    conn: sqlite3.Connection,
    table: str,
    row_id: int,
    status: str,
    note: str | None = None,
) -> None:
    allowed = {
        "catalyst": (
            "catalysts",
            {"upcoming", "occurred", "missed", "cancelled", "watch"},
        ),
        "trigger": (
            "triggers",
            {"watch", "triggered", "invalidated", "retired"},
        ),
    }
    if table not in allowed:
        raise ValueError(f"Unknown table alias {table!r}; use catalyst or trigger")
    sql_table, statuses = allowed[table]
    if status not in statuses:
        raise ValueError(f"Invalid status {status!r} for {table}; allowed {sorted(statuses)}")
    row = conn.execute(f"SELECT * FROM {sql_table} WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        raise KeyError(f"{table} id={row_id} not found")
    if note:
        existing = row["notes"] or ""
        stamp = _now()
        merged = (existing + "\n" if existing else "") + f"[{stamp} {status}] {note}"
        conn.execute(
            f"UPDATE {sql_table} SET status = ?, notes = ? WHERE id = ?",
            (status, merged, row_id),
        )
    else:
        conn.execute(
            f"UPDATE {sql_table} SET status = ? WHERE id = ?",
            (status, row_id),
        )
    ticker = row["ticker"] if "ticker" in row.keys() else None
    conn.execute(
        """
        INSERT INTO events_log(ticker, event_type, severity, message, payload_json)
        VALUES (?,?,?,?,?)
        """,
        (
            ticker,
            f"{table}_status",
            "info",
            f"{table} #{row_id} -> {status}",
            json.dumps({"id": row_id, "status": status, "note": note}),
        ),
    )
    conn.commit()
