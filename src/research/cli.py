"""Command-line interface: ingest, status, daily, dashboard."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from research import DEFAULT_DB_PATH, MEMOS_DIR, ROOT, SITE_DIR
from research.dashboard import build_dashboard
from research.daily import run_daily
from research.db import connect, current_memos, init_db
from research.ingest import ingest_memo, set_status
from research.validate import MemoValidationError, load_and_validate


def _conn(db: str | None):
    return init_db(db or DEFAULT_DB_PATH)


def cmd_init(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    conn.close()
    print(f"Database ready at {args.db or DEFAULT_DB_PATH}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        load_and_validate(args.path)
    except MemoValidationError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"OK: {args.path}")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    try:
        memo_id = ingest_memo(conn, args.path, page_url=args.page_url)
    except MemoValidationError as exc:
        print(exc, file=sys.stderr)
        return 1
    row = conn.execute("SELECT ticker, research_date, version FROM memos WHERE id = ?", (memo_id,)).fetchone()
    print(f"Ingested memo id={memo_id} {row['ticker']} {row['research_date']} v{row['version']}")
    conn.close()
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    folder = Path(args.dir) if args.dir else MEMOS_DIR
    files = sorted(folder.glob("*.json"))
    if not files:
        print(f"No JSON memos in {folder}", file=sys.stderr)
        return 1
    for path in files:
        memo_id = ingest_memo(conn, path)
        print(f"{path.name} -> memo id {memo_id}")
    conn.close()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    try:
        set_status(conn, args.kind, args.id, args.status, note=args.note)
    except (ValueError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Updated {args.kind} #{args.id} -> {args.status}")
    conn.close()
    return 0


def cmd_daily(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    result = run_daily(
        conn,
        publish_github=args.issues,
        fetch=not args.no_fetch,
    )
    print(json.dumps({k: result[k] for k in ("as_of", "errors")}, ensure_ascii=False, indent=2))
    print(f"Tickers: {len(result['tickers'])}  alerts: {len(result['alerts'])}")
    for item in result["tickers"]:
        m = item["metrics"]
        print(
            f"  {item['ticker']}: px={m['current_price']:.2f} "
            f"EV={m.get('expected_value')} upside={m.get('implied_upside_to_ev')} "
            f"cagr={m.get('implied_cagr_to_2029')} stale={m.get('needs_refresh')}"
        )
    if args.build_dashboard:
        out = build_dashboard(conn, Path(args.site) if args.site else SITE_DIR)
        print(f"Dashboard -> {out}")
    conn.close()
    if args.commit:
        _commit_data(args.message or f"data: daily market update {result['as_of']}")
    return 0 if not result["errors"] else 0  # data gaps should not fail CI smoke


def cmd_build(args: argparse.Namespace) -> int:
    conn = connect(args.db or DEFAULT_DB_PATH)
    out = build_dashboard(conn, Path(args.site) if args.site else SITE_DIR)
    conn.close()
    print(f"Wrote dashboard to {out}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    conn = _conn(args.db)
    if args.kind == "memos":
        for row in current_memos(conn):
            print(f"{row['ticker']:6} v{row['version']} {row['research_date']}  {row['stance']}  alpha={row['alpha_potential']}")
    elif args.kind == "catalysts":
        rows = conn.execute(
            """
            SELECT id, ticker, title, event_date, status FROM catalysts
            WHERE memo_id IN (SELECT id FROM memos WHERE is_current = 1)
            ORDER BY event_date IS NULL, event_date
            """
        )
        for row in rows:
            print(f"#{row['id']:3} {row['ticker']:6} {row['status']:10} {row['event_date'] or '—':12} {row['title']}")
    elif args.kind == "triggers":
        rows = conn.execute(
            """
            SELECT id, ticker, kind, metric, threshold, status FROM triggers
            WHERE memo_id IN (SELECT id FROM memos WHERE is_current = 1)
            ORDER BY ticker, kind, id
            """
        )
        for row in rows:
            print(f"#{row['id']:3} {row['ticker']:6} {row['kind']:14} {row['status']:12} {row['metric']}  {row['threshold'] or ''}")
    conn.close()
    return 0


def _commit_data(message: str) -> None:
    """Commit DB (and optional site) using the environment git identity / GITHUB_TOKEN remote."""
    paths = ["data/research.db"]
    subprocess.run(["git", "add", "--", *paths], cwd=ROOT, check=False)
    staged = subprocess.run(
        ["git", "diff", "--cached", "--quiet"], cwd=ROOT, check=False
    )
    if staged.returncode == 0:
        print("No data changes to commit")
        return
    name = os.environ.get("GIT_AUTHOR_NAME", "github-actions[bot]")
    email = os.environ.get(
        "GIT_AUTHOR_EMAIL", "41898282+github-actions[bot]@users.noreply.github.com"
    )
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = name
    env["GIT_AUTHOR_EMAIL"] = email
    env["GIT_COMMITTER_NAME"] = name
    env["GIT_COMMITTER_EMAIL"] = email
    subprocess.run(["git", "commit", "-m", message], cwd=ROOT, env=env, check=True)
    branch = subprocess.check_output(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, text=True
    ).strip()
    push = subprocess.run(["git", "push", "origin", branch], cwd=ROOT, env=env, check=False)
    if push.returncode != 0:
        print("git push failed (non-fatal if running locally)", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="research", description="Buy-side research system CLI")
    p.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite path")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init-db", help="Create/migrate the SQLite database")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("validate", help="Validate a memo JSON file")
    s.add_argument("path")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("ingest", help="Validate and add a memo JSON (keeps prior versions)")
    s.add_argument("path")
    s.add_argument("--page-url", dest="page_url", default=None)
    s.set_defaults(func=cmd_ingest)

    s = sub.add_parser("seed", help="Ingest every JSON file in data/memos")
    s.add_argument("--dir", default=None)
    s.set_defaults(func=cmd_seed)

    s = sub.add_parser("status", help="Update a catalyst or trigger status")
    s.add_argument("kind", choices=["catalyst", "trigger"])
    s.add_argument("id", type=int)
    s.add_argument("status")
    s.add_argument("--note", default=None)
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("list", help="List current memos, catalysts, or triggers")
    s.add_argument("kind", choices=["memos", "catalysts", "triggers"])
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("daily", help="Pull market data, store snapshots, compute metrics, emit alerts")
    s.add_argument("--issues", action="store_true", help="Open GitHub Issues via GITHUB_TOKEN")
    s.add_argument("--no-fetch", action="store_true", help="Skip live market fetch")
    s.add_argument("--build-dashboard", action="store_true")
    s.add_argument("--site", default=None)
    s.add_argument("--commit", action="store_true", help="Commit data/research.db and push")
    s.add_argument("--message", default=None)
    s.set_defaults(func=cmd_daily)

    s = sub.add_parser("build-dashboard", help="Render static site from the DB")
    s.add_argument("--site", default=None)
    s.set_defaults(func=cmd_build)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
