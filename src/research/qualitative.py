"""Persist and read the qualitative layer (evidence, hypotheses, thesis history)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def persist_qualitative(
    conn: sqlite3.Connection,
    *,
    ticker: str,
    memo_id: int,
    doc: dict[str, Any],
    claims: list[dict[str, Any]] | None = None,
) -> None:
    ticker = ticker.upper()
    markdown = doc.get("markdown_he") or ""
    log = doc.get("research_log")
    conn.execute(
        """
        INSERT INTO memo_texts(memo_id, markdown_he, research_log_json)
        VALUES (?,?,?)
        ON CONFLICT(memo_id) DO UPDATE SET
            markdown_he = excluded.markdown_he,
            research_log_json = excluded.research_log_json
        """,
        (memo_id, markdown, json.dumps(log, ensure_ascii=False) if log else None),
    )

    evidence = list(doc.get("evidence") or [])
    if claims:
        evidence.extend(claims)
    for ev in evidence:
        claim = (ev.get("claim") or "").strip()
        if not claim:
            continue
        label = ev.get("label") or "Hypothesis"
        if label not in {"Fact", "Inference", "Hypothesis"}:
            label = "Hypothesis"
        impact = ev.get("impact") or "neutral"
        if impact not in {"strengthens", "weakens", "neutral"}:
            impact = "neutral"
        conn.execute(
            """
            INSERT INTO evidence_log(
                ticker, memo_id, claim, source, source_url, source_date,
                tier, label, confidence, impact, stage
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                ticker,
                memo_id,
                claim,
                ev.get("source"),
                ev.get("source_url"),
                ev.get("source_date") or ev.get("date"),
                ev.get("tier"),
                label,
                ev.get("confidence"),
                impact,
                ev.get("stage"),
            ),
        )

    conn.execute(
        """
        INSERT INTO thesis_status_history(
            ticker, memo_id, status, stance, classification, alpha_potential, note
        ) VALUES (?,?,?,?,?,?,?)
        """,
        (
            ticker,
            memo_id,
            "memo",
            doc.get("stance"),
            doc.get("classification"),
            doc.get("alpha_potential"),
            doc.get("summary") or doc.get("thesis_note"),
        ),
    )

    for hyp in doc.get("hypotheses") or []:
        statement = hyp.get("statement") or hyp.get("text") or ""
        if not statement:
            continue
        status = hyp.get("status") or "open"
        if status not in {"open", "supported", "weakened", "rejected", "retired"}:
            status = "open"
        conn.execute(
            """
            INSERT INTO hypotheses(
                ticker, memo_id, code, statement, status, probability,
                evidence_for, evidence_against, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                ticker,
                memo_id,
                hyp.get("code"),
                statement,
                status,
                hyp.get("probability"),
                hyp.get("evidence_for"),
                hyp.get("evidence_against"),
                _now(),
                _now(),
            ),
        )

    for c in doc.get("contradictions") or []:
        title = c.get("title") if isinstance(c, dict) else str(c)
        detail = c.get("detail") if isinstance(c, dict) else None
        resolution = c.get("resolution") if isinstance(c, dict) else None
        if not title:
            continue
        conn.execute(
            """
            INSERT INTO contradictions(ticker, memo_id, title, detail, resolution)
            VALUES (?,?,?,?,?)
            """,
            (ticker, memo_id, title, detail, resolution),
        )

    for q in doc.get("open_questions") or []:
        question = q if isinstance(q, str) else (q.get("question") or "")
        if not question:
            continue
        conn.execute(
            """
            INSERT INTO open_questions(ticker, memo_id, question, status, answer)
            VALUES (?,?,?,?,?)
            """,
            (
                ticker,
                memo_id,
                question,
                (q.get("status") if isinstance(q, dict) else None) or "open",
                q.get("answer") if isinstance(q, dict) else None,
            ),
        )
    conn.commit()


def load_qualitative(conn: sqlite3.Connection, ticker: str, memo_id: int | None = None) -> dict[str, Any]:
    ticker = ticker.upper()
    text_row = None
    if memo_id is not None:
        text_row = conn.execute(
            "SELECT * FROM memo_texts WHERE memo_id = ?", (memo_id,)
        ).fetchone()
    evidence = conn.execute(
        """
        SELECT * FROM evidence_log WHERE ticker = ?
        ORDER BY datetime(created_at) DESC, id DESC LIMIT 200
        """,
        (ticker,),
    ).fetchall()
    thesis = conn.execute(
        """
        SELECT * FROM thesis_status_history WHERE ticker = ?
        ORDER BY created_at DESC, id DESC LIMIT 40
        """,
        (ticker,),
    ).fetchall()
    hyps = conn.execute(
        """
        SELECT * FROM hypotheses WHERE ticker = ?
        ORDER BY code IS NULL, code, id LIMIT 40
        """,
        (ticker,),
    ).fetchall()
    cons = conn.execute(
        "SELECT * FROM contradictions WHERE ticker = ? ORDER BY id DESC LIMIT 40",
        (ticker,),
    ).fetchall()
    qs = conn.execute(
        "SELECT * FROM open_questions WHERE ticker = ? ORDER BY id DESC LIMIT 40",
        (ticker,),
    ).fetchall()
    log = None
    markdown = ""
    if text_row:
        markdown = text_row["markdown_he"] or ""
        if text_row["research_log_json"]:
            log = json.loads(text_row["research_log_json"])
    return {
        "markdown_he": markdown,
        "research_log": log,
        "evidence": [dict(r) for r in evidence],
        "thesis_history": [dict(r) for r in thesis],
        "hypotheses": [dict(r) for r in hyps],
        "contradictions": [dict(r) for r in cons],
        "open_questions": [dict(r) for r in qs],
    }


def record_run(
    conn: sqlite3.Connection,
    *,
    ticker: str,
    mode: str,
    dry_run: bool,
    status: str,
    model: str | None,
    steps: int | None,
    tokens_in: int | None,
    tokens_out: int | None,
    error: str | None,
    memo_id: int | None,
    started_at: str,
    finished_at: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO research_runs(
            ticker, mode, dry_run, status, model, steps, tokens_in, tokens_out,
            error, memo_id, started_at, finished_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            ticker.upper(),
            mode,
            1 if dry_run else 0,
            status,
            model,
            steps,
            tokens_in,
            tokens_out,
            error,
            memo_id,
            started_at,
            finished_at,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def append_thesis_note(
    conn: sqlite3.Connection,
    ticker: str,
    *,
    status: str,
    note: str,
    stance: str | None = None,
    classification: str | None = None,
    alpha: int | None = None,
    memo_id: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO thesis_status_history(
            ticker, memo_id, status, stance, classification, alpha_potential, note
        ) VALUES (?,?,?,?,?,?,?)
        """,
        (ticker.upper(), memo_id, status, stance, classification, alpha, note),
    )
    conn.commit()
