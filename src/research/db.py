"""SQLite connection, migrations, and helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from research import DEFAULT_DB_PATH, MIGRATIONS_DIR


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _applied_versions(conn: sqlite3.Connection) -> set[int]:
    try:
        rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    except sqlite3.OperationalError:
        return set()
    return {int(r["version"]) for r in rows}


def migrate(conn: sqlite3.Connection) -> list[int]:
    applied: list[int] = []
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"No migrations in {MIGRATIONS_DIR}")
    done = _applied_versions(conn)
    for sql_file in files:
        version = int(sql_file.name.split("_", 1)[0])
        if version in done:
            continue
        script = sql_file.read_text(encoding="utf-8")
        conn.executescript(script)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version) VALUES (?)",
            (version,),
        )
        applied.append(version)
    conn.commit()
    return applied


def init_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    conn = connect(db_path)
    migrate(conn)
    return conn


def current_memos(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT m.*, c.name AS company_name, c.sector
        FROM memos m
        JOIN companies c ON c.ticker = m.ticker
        WHERE m.is_current = 1
        ORDER BY m.ticker
        """
    ).fetchall()


def memo_by_id(conn: sqlite3.Connection, memo_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM memos WHERE id = ?", (memo_id,)).fetchone()


def latest_price(conn: sqlite3.Connection, ticker: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT * FROM price_snapshots
        WHERE ticker = ?
        ORDER BY as_of DESC, id DESC
        LIMIT 1
        """,
        (ticker,),
    ).fetchone()
