"""Build a static Hebrew RTL dashboard from the SQLite database."""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import os

from research import SITE_DIR
from research.db import current_memos
from research.qualitative import load_qualitative

CHART_JS = "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"
MARKED_JS = "https://cdn.jsdelivr.net/npm/marked@15.0.6/marked.min.js"
DEFAULT_REPO = os.environ.get("GITHUB_REPOSITORY") or "DavidOrpeli/stock-research-system"


def _esc(value: Any) -> str:
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.{digits}f}%"


def _px(value: float | None) -> str:
    if value is None:
        return "—"
    return f"${value:,.2f}"


def _num(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}"


def _load_ticker_bundle(conn: sqlite3.Connection, memo: sqlite3.Row) -> dict[str, Any]:
    memo_id = memo["id"]
    ticker = memo["ticker"]
    edge = conn.execute(
        "SELECT * FROM investment_edges WHERE memo_id = ?", (memo_id,)
    ).fetchone()
    scenarios = conn.execute(
        "SELECT * FROM scenarios WHERE memo_id = ? ORDER BY sort_order", (memo_id,)
    ).fetchall()
    reverse = conn.execute(
        "SELECT * FROM reverse_dcf WHERE memo_id = ?", (memo_id,)
    ).fetchone()
    implied = conn.execute(
        "SELECT * FROM market_implied WHERE memo_id = ? ORDER BY sort_order",
        (memo_id,),
    ).fetchall()
    catalysts = conn.execute(
        "SELECT * FROM catalysts WHERE memo_id = ? ORDER BY event_date IS NULL, event_date",
        (memo_id,),
    ).fetchall()
    triggers = conn.execute(
        "SELECT * FROM triggers WHERE memo_id = ? ORDER BY kind, id",
        (memo_id,),
    ).fetchall()
    indicators = conn.execute(
        "SELECT * FROM leading_indicators WHERE memo_id = ? ORDER BY sort_order",
        (memo_id,),
    ).fetchall()
    history = conn.execute(
        """
        SELECT as_of, close, source FROM price_snapshots
        WHERE ticker = ?
        ORDER BY as_of
        """,
        (ticker,),
    ).fetchall()
    metrics = conn.execute(
        """
        SELECT * FROM daily_metrics
        WHERE ticker = ?
        ORDER BY as_of DESC LIMIT 1
        """,
        (ticker,),
    ).fetchone()
    revisions = conn.execute(
        """
        SELECT id, research_date, version, ingested_at, stance, alpha_potential, is_current
        FROM memos WHERE ticker = ?
        ORDER BY research_date DESC, version DESC
        """,
        (ticker,),
    ).fetchall()
    why = json.loads(edge["why_json"]) if edge else []
    rd_json = json.loads(reverse["assumptions_json"]) if reverse else None
    try:
        qualitative = load_qualitative(conn, ticker, memo_id)
    except sqlite3.OperationalError:
        qualitative = {
            "markdown_he": "",
            "research_log": None,
            "evidence": [],
            "thesis_history": [],
            "hypotheses": [],
            "contradictions": [],
            "open_questions": [],
        }
    return {
        "memo": dict(memo),
        "edge": dict(edge) if edge else {},
        "why": why,
        "scenarios": [dict(s) for s in scenarios],
        "reverse_dcf": rd_json,
        "market_implied": [dict(r) for r in implied],
        "catalysts": [dict(c) for c in catalysts],
        "triggers": [dict(t) for t in triggers],
        "indicators": [dict(i) for i in indicators],
        "history": [dict(h) for h in history],
        "metrics": dict(metrics) if metrics else None,
        "revisions": [dict(r) for r in revisions],
        **qualitative,
    }


def export_universe(conn: sqlite3.Connection) -> dict[str, Any]:
    tickers = []
    for memo in current_memos(conn):
        bundle = _load_ticker_bundle(conn, memo)
        tickers.append(bundle)
    events = [
        dict(r)
        for r in conn.execute(
            """
            SELECT * FROM events_log
            WHERE event_type LIKE 'alert_%' OR event_type IN ('daily_run','memo_ingested')
            ORDER BY id DESC LIMIT 80
            """
        ).fetchall()
    ]
    return {
        "generated_at": date.today().isoformat(),
        "tickers": tickers,
        "events": events,
    }


def _rank_key(bundle: dict[str, Any]) -> tuple[float, float]:
    memo = bundle["memo"]
    metrics = bundle.get("metrics") or {}
    alpha = float(memo.get("alpha_potential") or 0)
    upside = metrics.get("implied_upside_to_ev")
    if upside is None:
        upside = -999
    return (alpha, float(upside))


def _css() -> str:
    return """
:root {
  --bg: #071018;
  --bg-elev: #0e1a24;
  --bg-card: #12202c;
  --line: #243546;
  --text: #e8eef4;
  --muted: #93a4b3;
  --gold: #e3b56a;
  --gold-dim: #8a6a32;
  --teal: #5ec8c5;
  --rose: #e07a7a;
  --ok: #7dcf9a;
  --warn: #e0b25a;
  --shadow: 0 18px 50px rgba(0,0,0,.35);
  --radius: 18px;
  --font: "Segoe UI", "Arial Hebrew", "David", "Tahoma", sans-serif;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--font); }
body { min-height: 100vh; }
a { color: var(--gold); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 1180px; margin: 0 auto; padding: 24px 18px 64px; }
header.site {
  display: flex; justify-content: space-between; gap: 16px; align-items: flex-end;
  border-bottom: 1px solid var(--line); padding-bottom: 18px; margin-bottom: 28px; flex-wrap: wrap;
}
.brand { font-size: 13px; letter-spacing: .14em; color: var(--gold); text-transform: uppercase; }
h1 { margin: 6px 0 0; font-size: clamp(1.6rem, 3vw, 2.2rem); font-weight: 650; }
.sub { color: var(--muted); margin-top: 6px; max-width: 62ch; line-height: 1.55; }
nav a {
  display: inline-block; margin-inline-start: 10px; padding: 8px 12px;
  border: 1px solid var(--line); border-radius: 999px; color: var(--text); font-size: 14px;
}
nav a.active, nav a:hover { border-color: var(--gold); color: var(--gold); text-decoration: none; }
.grid { display: grid; gap: 16px; }
.cards-4 { grid-template-columns: repeat(4, 1fr); }
.card {
  background: linear-gradient(180deg, var(--bg-card), var(--bg-elev));
  border: 1px solid var(--line); border-radius: var(--radius); padding: 18px 18px 16px;
  box-shadow: var(--shadow);
}
.card h2, .card h3 { margin: 0 0 12px; font-size: 1.05rem; }
.kpi { font-size: 1.55rem; font-weight: 700; color: var(--gold); }
.kpi-label { color: var(--muted); font-size: 13px; margin-top: 4px; }
.num { direction: ltr; unicode-bidi: isolate; font-variant-numeric: tabular-nums; }
.badge {
  display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px;
  border: 1px solid var(--line); color: var(--muted);
}
.badge.hold { color: var(--warn); border-color: var(--gold-dim); }
.badge.alert { color: var(--rose); border-color: var(--rose); }
.badge.ok { color: var(--ok); border-color: var(--ok); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 14.5px; }
th, td { padding: 11px 10px; border-bottom: 1px solid var(--line); text-align: start; vertical-align: top; }
th { color: var(--muted); font-weight: 600; font-size: 12px; }
tr:hover td { background: rgba(227,181,106,.04); }
.edge-box {
  border: 1px solid var(--gold-dim); background: rgba(227,181,106,.06);
  border-radius: var(--radius); padding: 8px 4px;
}
.edge-box table { font-size: 14px; }
.timeline { position: relative; padding-inline-start: 18px; }
.timeline::before {
  content: ""; position: absolute; inset-inline-start: 4px; top: 6px; bottom: 6px;
  width: 2px; background: var(--line);
}
.tl-item { position: relative; margin: 0 0 16px; padding: 10px 12px; background: var(--bg-elev); border-radius: 12px; }
.tl-item::before {
  content: ""; position: absolute; inset-inline-start: -16px; top: 16px; width: 10px; height: 10px;
  border-radius: 50%; background: var(--gold);
}
.muted { color: var(--muted); }
.footer { margin-top: 40px; color: var(--muted); font-size: 13px; }
.chart-box { height: 280px; }
.memo-body { line-height: 1.7; max-width: 78ch; }
.memo-body h1, .memo-body h2, .memo-body h3 { color: var(--gold); }
.memo-body table { font-size: 14px; }
.memo-body del { text-decoration: none; }
.pill-fact { color: var(--ok); }
.pill-inf { color: var(--teal); }
.pill-hyp { color: var(--warn); }
.impact-weakens { color: var(--rose); }
.impact-strengthens { color: var(--ok); }
.warn-box {
  border: 1px solid var(--rose); background: rgba(224,122,122,.08);
  border-radius: 12px; padding: 12px 14px; margin: 12px 0; color: var(--text);
}
label.field { display: block; margin: 12px 0 6px; color: var(--muted); font-size: 13px; }
input[type=text], input[type=password], textarea {
  width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--line);
  border-radius: 10px; padding: 10px 12px; font-size: 15px;
}
button.btn {
  background: var(--gold); color: #1a1206; border: 0; border-radius: 999px;
  padding: 10px 18px; font-weight: 700; cursor: pointer; margin: 6px 6px 0 0;
}
button.btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--line); }
pre.cmd { direction: ltr; text-align: left; background: var(--bg); padding: 12px; border-radius: 10px; overflow-x: auto; }
@media (max-width: 900px) {
  .cards-4 { grid-template-columns: 1fr 1fr; }
  header.site { align-items: flex-start; }
  nav a { margin: 6px 6px 0 0; }
}
@media (max-width: 560px) {
  .cards-4 { grid-template-columns: 1fr; }
  .wrap { padding: 16px 12px 48px; }
}
"""


def _layout(title: str, body: str, active: str, extra_head: str = "", root: str = "") -> str:
    nav = [
        (f"{root}index.html", "דירוג", "index"),
        (f"{root}catalysts.html", "זרזים", "catalysts"),
        (f"{root}alerts.html", "התראות", "alerts"),
        (f"{root}research.html", "מחקר חדש", "research"),
        (f"{root}settings.html", "הגדרות", "settings"),
    ]
    links = "".join(
        f'<a href="{href}" class="{"active" if key == active else ""}">{label}</a>'
        for href, label, key in nav
    )
    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{_esc(title)}</title>
  <link rel="preconnect" href="https://cdn.jsdelivr.net"/>
  <style>{_css()}</style>
  {extra_head}
</head>
<body>
  <div class="wrap">
    <header class="site">
      <div>
        <div class="brand">Buy-side research</div>
        <h1>מערכת מחקר מניות</h1>
        <div class="sub">מחקר כמותי ואיכותי לפי המתודולוגיה: EDGAR + Yahoo בלי מפתח; LLM רק עם מפתח שהמשתמש מספק בעצמו — אף פעם לא בריפו.</div>
      </div>
      <nav>{links}</nav>
    </header>
    {body}
    <div class="footer">דשבורד סטטי שנוצר מ-SQLite · GitHub Pages · אין סודות במאגר</div>
  </div>
</body>
</html>
"""


def _index_body(universe: dict[str, Any]) -> str:
    rows_html = []
    bundles = sorted(universe["tickers"], key=_rank_key, reverse=True)
    kpis = []
    for b in bundles:
        m = b["memo"]
        met = b.get("metrics") or {}
        stale = met.get("needs_refresh")
        rows_html.append(
            f"""
            <tr>
              <td><a href="t/{_esc(m['ticker'])}.html"><strong>{_esc(m['ticker'])}</strong></a><div class="muted">{_esc(m.get('company_name'))}</div></td>
              <td class="num">{_esc(m.get('alpha_potential'))}</td>
              <td><span class="badge hold">{_esc(m.get('stance'))}</span><div class="muted">{_esc(m.get('classification'))}</div></td>
              <td class="num">{_px(met.get('current_price') or m.get('price_at_research'))}</td>
              <td class="num">{_px(met.get('expected_value') or m.get('expected_value'))}</td>
              <td class="num">{_pct(met.get('implied_upside_to_ev'))}</td>
              <td class="num">{_pct(met.get('implied_cagr_to_2029'))}</td>
              <td class="num">{_pct(met.get('dist_to_bear'))} / {_pct(met.get('dist_to_base'))} / {_pct(met.get('dist_to_bull'))}</td>
              <td>{(str(met.get('days_to_next_catalyst')) + ' ימים') if met.get('days_to_next_catalyst') is not None else '—'}<div class="muted">{_esc(met.get('next_catalyst_title') or '')}</div></td>
              <td>{'<span class="badge alert">רענון</span>' if stale else '<span class="badge ok">עדכני</span>'}<div class="muted">{_esc(met.get('staleness_days'))} ימים</div></td>
            </tr>
            """
        )
        kpis.append(m)
    n = len(bundles)
    avg_alpha = sum(int(b["memo"]["alpha_potential"]) for b in bundles) / n if n else 0
    max_up = max(
        (
            (b.get("metrics") or {}).get("implied_upside_to_ev")
            for b in bundles
            if (b.get("metrics") or {}).get("implied_upside_to_ev") is not None
        ),
        default=None,
    )
    stale_n = sum(1 for b in bundles if (b.get("metrics") or {}).get("needs_refresh"))
    return f"""
    <div class="grid cards-4">
      <div class="card"><div class="kpi num">{n}</div><div class="kpi-label">טיקרים במעקב</div></div>
      <div class="card"><div class="kpi num">{avg_alpha:.0f}</div><div class="kpi-label">Alpha Potential ממוצע</div></div>
      <div class="card"><div class="kpi num">{_pct(max_up)}</div><div class="kpi-label">מקסימום upside ל-EV</div></div>
      <div class="card"><div class="kpi num">{stale_n}</div><div class="kpi-label">דורשים רענון מחקר</div></div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>דירוג לפי Alpha Potential ו-upside לערך הצפוי</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>טיקר</th><th>Alpha</th><th>עמדה / סיווג</th><th>מחיר</th><th>EV 2029</th>
              <th>Upside ל-EV</th><th>CAGR ל-2029</th><th>Bear / Base / Bull</th><th>זרז הבא</th><th>רעננות</th>
            </tr>
          </thead>
          <tbody>
            {''.join(rows_html) or '<tr><td colspan="10">אין מזכרים</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
    """


def _ticker_page(bundle: dict[str, Any]) -> str:
    m = bundle["memo"]
    e = bundle["edge"]
    met = bundle.get("metrics") or {}
    why_items = "".join(f"<li>{_esc(w)}</li>" for w in bundle.get("why") or [])
    edge_rows = [
        ("השוק מאמין", e.get("market_believes")),
        ("אני מאמין", e.get("i_believe")),
        ("למה", f"<ul>{why_items}</ul>" if why_items else None),
        ("הסתברות", e.get("probability")),
        ("השפעה פיננסית צפויה", e.get("expected_financial_impact")),
        ("השפעה צפויה על השווי", e.get("expected_valuation_impact")),
        ("תשואה צפויה", e.get("expected_return")),
        ("אופק", e.get("horizon")),
        ("זרז", e.get("catalyst")),
        ("מה יפריך", e.get("invalidation")),
        ("Alpha Potential", str(m.get("alpha_potential"))),
        ("סיווג / עמדה / ביטחון", f"{m.get('classification')} · {m.get('stance')} · {m.get('confidence')}"),
    ]
    edge_html = "".join(
        f"<tr><th>{_esc(k)}</th><td>{v if k == 'למה' else _esc(v)}</td></tr>"
        for k, v in edge_rows
        if v
    )
    sc_rows = "".join(
        f"""<tr>
          <td>{_esc(s['name'])}</td>
          <td class="num">{_pct(s.get('probability'))}</td>
          <td class="num">{_num(s.get('eps_2029'))}</td>
          <td class="num">{_num(s.get('multiple'))}x</td>
          <td class="num">{_px(s.get('price'))}</td>
          <td class="num">{_esc(s.get('cagr'))}%</td>
        </tr>"""
        for s in bundle["scenarios"]
    )
    cat_html = "".join(
        f"""<div class="tl-item">
          <strong>{_esc(c['title'])}</strong>
          <div class="muted">{_esc(c.get('date_label') or c.get('event_date') or 'תאריך לא ידוע')} · {_esc(c.get('status'))}</div>
          <div>{_esc(c.get('expected_impact') or '')}</div>
        </div>"""
        for c in bundle["catalysts"]
    )
    kind_he = {"bull_confirm": "אישור שורי", "bear_confirm": "אישור דובי", "kill": "Kill"}
    tr_rows = "".join(
        f"""<tr>
          <td>{_esc(kind_he.get(t['kind'], t['kind']))}</td>
          <td>{_esc(t['metric'])}</td>
          <td class="num">{_esc(t.get('threshold'))}</td>
          <td>{_esc(t.get('direction'))}</td>
          <td><span class="badge {'ok' if t.get('status')=='watch' else 'alert'}">{_esc(t.get('status'))}</span></td>
          <td class="muted">{_esc(t.get('notes'))}</td>
        </tr>"""
        for t in bundle["triggers"]
    )
    li_rows = "".join(
        f"""<tr>
          <td>{_esc(i['name'])}</td>
          <td>{_esc(i.get('measures'))}</td>
          <td>{_esc(i.get('current_state'))}</td>
          <td>{_esc(i.get('history'))}</td>
          <td>{_esc(i.get('signal'))}</td>
        </tr>"""
        for i in bundle["indicators"]
    )
    mi_rows = "".join(
        f"""<tr>
          <td>{_esc(r['metric'])}</td>
          <td>{_esc(r.get('market_implied'))}</td>
          <td>{_esc(r.get('my_forecast'))}</td>
          <td>{_esc(r.get('delta'))}</td>
        </tr>"""
        for r in bundle["market_implied"]
    )
    rd = bundle.get("reverse_dcf") or {}
    rd_cases = "".join(
        f"<tr><td>{_esc(c.get('assumption'))}</td><td>{_esc(c.get('implied'))}</td></tr>"
        for c in rd.get("cases") or []
    )
    rd_wacc = "".join(
        f"""<tr>
          <td class="num">{_pct(c.get('wacc'), 1)}</td>
          <td class="num">{_esc(c.get('gA'))}</td>
          <td class="num">{_esc(c.get('gB'))}</td>
          <td class="num">{_esc(c.get('mC'))}</td>
          <td class="num">{_esc(c.get('rD'))}</td>
          <td class="num">{_esc(c.get('pxE'))}</td>
          <td class="num">{_esc(c.get('pxF'))}</td>
        </tr>"""
        for c in rd.get("by_wacc") or []
    )
    rev_rows = "".join(
        f"""<tr>
          <td class="num">{_esc(r['research_date'])}</td>
          <td class="num">v{r['version']}</td>
          <td>{_esc(r['stance'])}</td>
          <td class="num">{_esc(r['alpha_potential'])}</td>
          <td>{'נוכחי' if r['is_current'] else ''}</td>
        </tr>"""
        for r in bundle["revisions"]
    )
    page_url = m.get("page_url")
    link = (
        f'<p><a href="{_esc(page_url)}" rel="noopener" target="_blank">מזכר מלא ↗</a></p>'
        if page_url
        else ""
    )
    labels = json.dumps([s["name"] for s in bundle["scenarios"]], ensure_ascii=False)
    prices = json.dumps([s["price"] for s in bundle["scenarios"]])
    probs = json.dumps([float(s["probability"]) * 100 for s in bundle["scenarios"]])
    hist_labels = json.dumps([h["as_of"] for h in bundle["history"]])
    hist_close = json.dumps([h["close"] for h in bundle["history"]])
    bear = met.get("bear_price")
    base = met.get("base_price")
    bull = met.get("bull_price")
    ev = met.get("expected_value") or m.get("expected_value")
    extra = f'<script src="{CHART_JS}"></script><script src="{MARKED_JS}"></script>'
    md_json = json.dumps(bundle.get("markdown_he") or "", ensure_ascii=False)
    ev_html = "".join(
        f"""<div class="tl-item">
          <span class="badge pill-{(e.get('label') or 'hyp')[:3].lower()}">{_esc(e.get('label'))}</span>
          <span class="badge { 'alert' if e.get('impact')=='weakens' else 'ok' if e.get('impact')=='strengthens' else ''}">{_esc(e.get('impact'))}</span>
          <div>{_esc(e.get('claim'))}</div>
          <div class="muted num">{_esc(e.get('source'))} · {_esc(e.get('source_date') or e.get('created_at') or '')} · tier {_esc(e.get('tier'))} · {_esc(e.get('confidence'))}</div>
        </div>"""
        for e in bundle.get("evidence") or []
    )
    hyp_rows = "".join(
        f"""<tr>
          <td class="num">{_esc(h.get('code'))}</td>
          <td>{_esc(h.get('statement'))}</td>
          <td>{_esc(h.get('status'))}</td>
          <td class="num">{_esc(h.get('probability'))}</td>
          <td class="muted num">{_esc(h.get('evidence_for'))}</td>
          <td class="muted num">{_esc(h.get('evidence_against'))}</td>
        </tr>"""
        for h in bundle.get("hypotheses") or []
    )
    th_rows = "".join(
        f"""<tr>
          <td class="num">{_esc((t.get('created_at') or '')[:19])}</td>
          <td>{_esc(t.get('status'))}</td>
          <td>{_esc(t.get('stance'))}</td>
          <td>{_esc(t.get('classification'))}</td>
          <td class="num">{_esc(t.get('alpha_potential'))}</td>
          <td>{_esc(t.get('note'))}</td>
        </tr>"""
        for t in bundle.get("thesis_history") or []
    )
    contra_html = "".join(
        f"""<div class="tl-item"><strong>{_esc(c.get('title'))}</strong>
          <div>{_esc(c.get('detail'))}</div>
          <div class="muted">{_esc(c.get('resolution'))}</div></div>"""
        for c in bundle.get("contradictions") or []
    )
    q_html = "".join(
        f"<li>{_esc(q.get('question') if isinstance(q, dict) else q)}</li>"
        for q in bundle.get("open_questions") or []
    )
    body = f"""
    {link}
    <div class="grid cards-4">
      <div class="card"><div class="kpi num">{_px(met.get('current_price') or m.get('price_at_research'))}</div><div class="kpi-label">מחיר נוכחי</div></div>
      <div class="card"><div class="kpi num">{_px(ev)}</div><div class="kpi-label">ערך צפוי סוף 2029</div></div>
      <div class="card"><div class="kpi num">{_pct(met.get('implied_upside_to_ev'))}</div><div class="kpi-label">Upside ל-EV</div></div>
      <div class="card"><div class="kpi num">{_esc(m.get('alpha_potential'))}/100</div><div class="kpi-label">Alpha Potential · {_esc(m.get('classification'))}</div></div>
    </div>
    <div class="card edge-box" style="margin-top:18px">
      <h2>THE INVESTMENT EDGE</h2>
      <table>{edge_html}</table>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>תרחישים לסוף 2029</h2>
      <div class="chart-box"><canvas id="scenChart"></canvas></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>תרחיש</th><th>הסתברות</th><th>EPS 2029</th><th>מכפיל</th><th>מחיר</th><th>CAGR %</th></tr></thead>
          <tbody>{sc_rows}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>היסטוריית מחיר מול קווי תרחיש</h2>
      <div class="chart-box"><canvas id="pxChart"></canvas></div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>Reverse DCF — הנחות משתמעות</h2>
      <p class="muted">{_esc(rd.get('notes'))}</p>
      {"<p>WACC במודל: <span class='num'>" + _pct(rd.get('wacc'), 1) + "</span></p>" if rd.get("wacc") is not None else ""}
      {f'<div class="table-wrap"><table><thead><tr><th>הנחה</th><th>משתמע</th></tr></thead><tbody>{rd_cases}</tbody></table></div>' if rd_cases else ""}
      {f'''<div class="table-wrap"><table>
        <thead><tr><th>WACC</th><th>gA</th><th>gB</th><th>mC</th><th>rD</th><th>pxE</th><th>pxF</th></tr></thead>
        <tbody>{rd_wacc}</tbody></table>
        <p class="muted">שמות השדות נשמרו כפי שיצאו מהמודל המקורי.</p></div>''' if rd_wacc else ""}
    </div>
    <div class="card" style="margin-top:18px">
      <h2>Market-implied מול התחזית שלי</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>מדד</th><th>השוק מגלם</th><th>התחזית שלי</th><th>פער</th></tr></thead>
          <tbody>{mi_rows or '<tr><td colspan="4">אין טבלה</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>ציר זרזים</h2>
      <div class="timeline">{cat_html or '<p class="muted">אין זרזים</p>'}</div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>טריגרים וקריטריוני הריגה</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>סוג</th><th>מדד</th><th>סף</th><th>כיוון</th><th>סטטוס</th><th>הערה</th></tr></thead>
          <tbody>{tr_rows}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>אינדיקטורים מובילים</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>אינדיקטור</th><th>מה מודד</th><th>מצב נוכחי</th><th>היסטוריה</th><th>אות</th></tr></thead>
          <tbody>{li_rows}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>מזכר מלא (עברית)</h2>
      <div id="memoBody" class="memo-body muted">אין טקסט מזכר</div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>יומן ראיות</h2>
      <div class="timeline">{ev_html or '<p class="muted">אין ראיות עדיין</p>'}</div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>השערות</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>קוד</th><th>השערה</th><th>סטטוס</th><th>p</th><th>בעד</th><th>נגד</th></tr></thead>
          <tbody>{hyp_rows or '<tr><td colspan="6">אין השערות</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>היסטוריית סטטוס תזה</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>זמן</th><th>סטטוס</th><th>עמדה</th><th>סיווג</th><th>Alpha</th><th>הערה</th></tr></thead>
          <tbody>{th_rows or '<tr><td colspan="6">אין היסטוריה</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>סתירות ושאלות פתוחות</h2>
      <div class="timeline">{contra_html or '<p class="muted">אין סתירות מתועדות</p>'}</div>
      <ul>{q_html}</ul>
    </div>
    <div class="card" style="margin-top:18px">
      <h2>היסטוריית מחקר / גרסאות</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>תאריך</th><th>גרסה</th><th>עמדה</th><th>Alpha</th><th></th></tr></thead>
          <tbody>{rev_rows}</tbody>
        </table>
      </div>
    </div>
    <script>
    const labels = {labels};
    const prices = {prices};
    const probs = {probs};
    const histLabels = {hist_labels};
    const histClose = {hist_close};
    const bear = {json.dumps(bear)};
    const base = {json.dumps(base)};
    const bull = {json.dumps(bull)};
    const ev = {json.dumps(ev)};
    const gold = '#e3b56a', teal = '#5ec8c5', rose = '#e07a7a', muted = '#93a4b3';
    Chart.defaults.color = muted;
    Chart.defaults.borderColor = '#243546';
    new Chart(document.getElementById('scenChart'), {{
      type: 'bar',
      data: {{
        labels,
        datasets: [
          {{ label: 'מחיר תרחיש $', data: prices, yAxisID: 'y', backgroundColor: gold }},
          {{ label: 'הסתברות %', data: probs, yAxisID: 'y1', backgroundColor: teal }}
        ]
      }},
      options: {{
        responsive: true, maintainAspectRatio: false,
        scales: {{
          y: {{ position: 'left' }},
          y1: {{ position: 'right', grid: {{ drawOnChartArea: false }}, max: 100 }}
        }}
      }}
    }});
    const n = histClose.length;
    const line = (v) => v == null ? [] : Array(n).fill(v);
    new Chart(document.getElementById('pxChart'), {{
      type: 'line',
      data: {{
        labels: histLabels,
        datasets: [
          {{ label: 'מחיר', data: histClose, borderColor: gold, tension: .15, pointRadius: 0 }},
          {{ label: 'EV', data: line(ev), borderColor: teal, borderDash: [6,4], pointRadius: 0 }},
          {{ label: 'Bear', data: line(bear), borderColor: rose, borderDash: [4,4], pointRadius: 0 }},
          {{ label: 'Base', data: line(base), borderColor: muted, borderDash: [4,4], pointRadius: 0 }},
          {{ label: 'Bull', data: line(bull), borderColor: '#7dcf9a', borderDash: [4,4], pointRadius: 0 }}
        ]
      }},
      options: {{ responsive: true, maintainAspectRatio: false, plugins: {{ legend: {{ display: true }} }} }}
    }});
    const md = {md_json};
    if (md && window.marked) {{
      // Investment memos use ~ for "approximately"; GFM treats ~…~ as strikethrough.
      if (marked.use) {{
        marked.use({{
          breaks: true,
          tokenizer: {{ del() {{ return undefined; }} }},
        }});
      }}
      const safe = String(md).replace(/~/g, {json.dumps("\u223c")});
      document.getElementById('memoBody').innerHTML = marked.parse(safe);
      document.getElementById('memoBody').classList.remove('muted');
    }}
    </script>
    """
    return _layout(
        f"{m['ticker']} — מזכר השקעה",
        body,
        "index",
        extra_head=extra,
        root="../",
    )


def _catalysts_page(universe: dict[str, Any]) -> str:
    items = []
    for b in universe["tickers"]:
        for c in b["catalysts"]:
            items.append({**c, "ticker": b["memo"]["ticker"]})
    items.sort(key=lambda c: (c.get("event_date") is None, c.get("event_date") or "9999"))
    rows = "".join(
        f"""<tr>
          <td><a href="t/{_esc(c['ticker'])}.html">{_esc(c['ticker'])}</a></td>
          <td>{_esc(c['title'])}</td>
          <td class="num">{_esc(c.get('date_label') or c.get('event_date') or '—')}</td>
          <td>{_esc(c.get('status'))}</td>
          <td>{_esc(c.get('expected_impact'))}</td>
        </tr>"""
        for c in items
    )
    body = f"""
    <div class="card">
      <h2>זרזים קרובים</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>טיקר</th><th>זרז</th><th>מתי</th><th>סטטוס</th><th>השפעה צפויה</th></tr></thead>
          <tbody>{rows or '<tr><td colspan="5">אין זרזים</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    """
    return _layout("זרזים", body, "catalysts")


def _alerts_page(universe: dict[str, Any]) -> str:
    alerts = [
        e
        for e in universe["events"]
        if str(e.get("event_type") or "").startswith("alert_")
    ]
    rows = "".join(
        f"""<tr>
          <td class="num">{_esc((e.get('created_at') or '')[:19])}</td>
          <td>{_esc(e.get('ticker'))}</td>
          <td><span class="badge alert">{_esc(e.get('severity'))}</span></td>
          <td>{_esc(e.get('message'))}</td>
          <td class="num">{_esc(e.get('github_issue_number') or '')}</td>
        </tr>"""
        for e in alerts
    )
    body = f"""
    <div class="card">
      <h2>יומן התראות</h2>
      <p class="muted">התראות מחיר ורעננות נרשמות במסד ומועלות כ-GitHub Issues ב-workflow היומי.</p>
      <div class="table-wrap">
        <table>
          <thead><tr><th>זמן</th><th>טיקר</th><th>חומרה</th><th>הודעה</th><th>Issue</th></tr></thead>
          <tbody>{rows or '<tr><td colspan="5">אין התראות עדיין</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    """
    return _layout("התראות", body, "alerts")


def _settings_page() -> str:
    repo = json.dumps(DEFAULT_REPO)
    body = f"""
    <div class="card">
      <h2>מפתח LLM בדפדפן בלבד</h2>
      <div class="warn-box">
        המפתח נשמר רק ב-<span class="num">localStorage</span> של הדפדפן הזה.
        הוא <strong>לא</strong> נשלח לשרת שלנו, לא ל-GitHub, ולא נכתב לריפו.
        דפי GitHub Pages לא יכולים לקרוא ל-SEC EDGAR או ל-API של הספק בגלל CORS —
        לכן הרצת מחקר מהדשבורד מפעילה workflow ב-GitHub (רק טיקר; המפתח של ה-LLM נשאר ב-Actions secret).
      </div>
      <label class="field">מפתח LLM (OpenAI-compatible)</label>
      <input id="llmKey" type="password" autocomplete="off" placeholder="sk-… או מפתח הספק"/>
      <label class="field">Base URL</label>
      <input id="llmBase" type="text" placeholder="https://api.openai.com/v1"/>
      <label class="field">Model ID (חייב להתאים לספק; ברירת מחדל gpt-6-luna)</label>
      <input id="llmModel" type="text" placeholder="gpt-6-luna"/>
      <p>
        <button class="btn" id="saveKey" type="button">שמור במכשיר</button>
        <button class="btn ghost" id="clearKey" type="button">מחק מפתח</button>
      </p>
      <p class="muted" id="keyStatus"></p>
      <h3>PAT של GitHub (רשות, להפעלת workflow מהדפדפן)</h3>
      <p class="muted">נדרש scope <span class="num">actions:write</span>. לא שולחים את מפתח ה-LLM. אם אין PAT — הריצו מ-Actions או מה-CLI.</p>
      <input id="ghPat" type="password" autocomplete="off" placeholder="ghp_… (רשות)"/>
      <p>
        <button class="btn" id="savePat" type="button">שמור PAT במכשיר</button>
        <button class="btn ghost" id="clearPat" type="button">מחק PAT</button>
      </p>
      <p class="muted">ריפו: <span class="num">{_esc(DEFAULT_REPO)}</span></p>
    </div>
    <script>
    const repo = {repo};
    const $ = (id) => document.getElementById(id);
    const KEYS = {{ llm: 'srs_llm_api_key', base: 'srs_llm_base_url', model: 'srs_llm_model', pat: 'srs_github_pat' }};
    function load() {{
      $('llmKey').value = localStorage.getItem(KEYS.llm) || '';
      $('llmBase').value = localStorage.getItem(KEYS.base) || 'https://api.openai.com/v1';
      $('llmModel').value = localStorage.getItem(KEYS.model) || 'gpt-6-luna';
      $('ghPat').value = localStorage.getItem(KEYS.pat) || '';
      $('keyStatus').textContent = localStorage.getItem(KEYS.llm) ? 'מפתח שמור במכשיר זה' : 'אין מפתח שמור';
    }}
    $('saveKey').onclick = () => {{
      localStorage.setItem(KEYS.llm, $('llmKey').value.trim());
      localStorage.setItem(KEYS.base, $('llmBase').value.trim());
      localStorage.setItem(KEYS.model, $('llmModel').value.trim());
      load();
    }};
    $('clearKey').onclick = () => {{
      localStorage.removeItem(KEYS.llm);
      $('llmKey').value = '';
      load();
    }};
    $('savePat').onclick = () => {{
      localStorage.setItem(KEYS.pat, $('ghPat').value.trim());
    }};
    $('clearPat').onclick = () => {{
      localStorage.removeItem(KEYS.pat);
      $('ghPat').value = '';
    }};
    load();
    </script>
    """
    return _layout("הגדרות מפתח", body, "settings")


def _research_page() -> str:
    repo = json.dumps(DEFAULT_REPO)
    body = f"""
    <div class="card">
      <h2>הרצת מחקר חדש</h2>
      <p class="muted">
        הצינור המלא (עובדות → עסק → דוחות → תעשייה → צמיחה → סיכונים → reverse DCF → תרחישים →
        ראיות מפריכות → שכבת Alpha → Investment Edge → מזכר עברי) רץ ב-GitHub Actions או ב-CLI מקומי.
        הדפדפן <strong>לא</strong> קורא ל-EDGAR/LLM ישירות (CORS, והמפתח לא יוצא מהמכשיר לשרת ביניים).
      </p>
      <label class="field">טיקר</label>
      <input id="ticker" type="text" placeholder="TTMI"/>
      <p>
        <button class="btn" id="runBtn" type="button">הפעל workflow ב-GitHub</button>
      </p>
      <p class="muted" id="runMsg"></p>
      <h3>CLI מקומי</h3>
      <pre class="cmd">export LLM_API_KEY=…   # לא בקומיט
export LLM_BASE_URL=https://api.openai.com/v1   # או הספק שלכם
export LLM_MODEL=gpt-6-luna   # חייב להתאים למזהה אצל הספק
python -m research run TICKER
# בלי מפתח / בדיקה:
python -m research run TICKER --dry-run</pre>
      <p><a href="https://github.com/{_esc(DEFAULT_REPO)}/actions/workflows/research.yml">Actions → Run research</a></p>
    </div>
    <script>
    const repo = {repo};
    document.getElementById('runBtn').onclick = async () => {{
      const ticker = (document.getElementById('ticker').value || '').trim().toUpperCase();
      const msg = document.getElementById('runMsg');
      const pat = localStorage.getItem('srs_github_pat') || '';
      if (!ticker) {{ msg.textContent = 'חסר טיקר'; return; }}
      if (!pat) {{
        msg.textContent = 'אין PAT שמור. פתחו Actions → Run research, או הריצו את ה-CLI. מפתח ה-LLM לא נשלח מכאן.';
        return;
      }}
      msg.textContent = 'שולח…';
      try {{
        const res = await fetch('https://api.github.com/repos/' + repo + '/actions/workflows/research.yml/dispatches', {{
          method: 'POST',
          headers: {{
            'Authorization': 'Bearer ' + pat,
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28'
          }},
          body: JSON.stringify({{ ref: 'main', inputs: {{ ticker }} }})
        }});
        if (res.status === 204) msg.textContent = 'ה-workflow הופעל עבור ' + ticker + '. המפתח של ה-LLM לא נשלח — הוא נקרא מ-Actions secret.';
        else msg.textContent = 'GitHub החזיר ' + res.status + ' ' + await res.text();
      }} catch (err) {{
        msg.textContent = 'כשל CORS/רשת. השתמשו ב-Actions או ב-CLI. ' + err;
      }}
    }};
    </script>
    """
    return _layout("מחקר חדש", body, "research")


def build_dashboard(conn: sqlite3.Connection, out_dir: Path | None = None) -> Path:
    out = Path(out_dir) if out_dir else SITE_DIR
    (out / "t").mkdir(parents=True, exist_ok=True)
    (out / "data").mkdir(parents=True, exist_ok=True)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    universe = export_universe(conn)
    (out / "data" / "universe.json").write_text(
        json.dumps(universe, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    (out / "index.html").write_text(_layout("דירוג טיקרים", _index_body(universe), "index"), encoding="utf-8")
    (out / "catalysts.html").write_text(_catalysts_page(universe), encoding="utf-8")
    (out / "alerts.html").write_text(_alerts_page(universe), encoding="utf-8")
    (out / "settings.html").write_text(_settings_page(), encoding="utf-8")
    (out / "research.html").write_text(_research_page(), encoding="utf-8")
    for bundle in universe["tickers"]:
        ticker = bundle["memo"]["ticker"]
        (out / "t" / f"{ticker}.html").write_text(_ticker_page(bundle), encoding="utf-8")
        (out / "data" / f"{ticker}.json").write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    return out
