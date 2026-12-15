"""Persist alerts and optionally open/close GitHub Issues via GITHUB_TOKEN."""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.request
from typing import Any


ISSUE_MARKER = "srs-alert-key"


def log_event(
    conn: sqlite3.Connection,
    *,
    ticker: str | None,
    event_type: str,
    message: str,
    severity: str = "info",
    payload: dict[str, Any] | None = None,
    issue_number: int | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO events_log(
            ticker, event_type, severity, message, payload_json, github_issue_number
        ) VALUES (?,?,?,?,?,?)
        """,
        (
            ticker,
            event_type,
            severity,
            message,
            json.dumps(payload, ensure_ascii=False) if payload else None,
            issue_number,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def open_alert_keys(conn: sqlite3.Connection) -> set[str]:
    """Keys of alerts that already have an open GitHub issue recorded."""
    rows = conn.execute(
        """
        SELECT payload_json FROM events_log
        WHERE event_type LIKE 'alert_%'
          AND github_issue_number IS NOT NULL
        """
    ).fetchall()
    keys: set[str] = set()
    for row in rows:
        if not row["payload_json"]:
            continue
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            continue
        key = payload.get("key")
        if key:
            keys.add(key)
    return keys


def github_enabled() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY"))


def _github_request(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    token = os.environ["GITHUB_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    url = f"https://api.github.com/repos/{repo}{path}"
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "stock-research-system",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API {method} {path} -> {exc.code}: {detail}") from exc


def ensure_labels() -> None:
    if not github_enabled():
        return
    for name, color, desc in (
        ("alert", "b60205", "Price or research alert from the daily job"),
        ("needs-refresh", "d93f0b", "Research memo is stale"),
        ("catalyst", "0e8a16", "Upcoming catalyst window"),
        ("price", "1d76db", "Price vs scenario / EV"),
    ):
        try:
            _github_request(
                "POST",
                "/labels",
                {"name": name, "color": color, "description": desc},
            )
        except RuntimeError as exc:
            if "already_exists" not in str(exc) and "422" not in str(exc):
                # Labels are best-effort; do not fail the daily job.
                return


def find_open_issue(key: str) -> int | None:
    if not github_enabled():
        return None
    q = f'repo:{os.environ["GITHUB_REPOSITORY"]} is:issue is:open "{ISSUE_MARKER}: {key}"'
    try:
        result = _github_request(
            "GET",
            f"/issues?state=open&per_page=50",
        )
    except RuntimeError:
        return None
    # The list endpoint cannot search body text reliably; scan recent open issues.
    if isinstance(result, list):
        issues = result
    else:
        issues = result.get("items") or []
    for issue in issues:
        body = issue.get("body") or ""
        if f"{ISSUE_MARKER}: {key}" in body:
            return int(issue["number"])
    # Fallback search API (still GITHUB_TOKEN, no extra secret)
    try:
        encoded = urllib.request.quote(q)
        search = _github_request_absolute(
            "GET",
            f"https://api.github.com/search/issues?q={encoded}",
        )
        items = search.get("items") or []
        if items:
            return int(items[0]["number"])
    except RuntimeError:
        return None
    return None


def _github_request_absolute(method: str, url: str) -> dict[str, Any]:
    token = os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "stock-research-system",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def create_issue(alert: dict[str, Any]) -> int | None:
    if not github_enabled():
        return None
    labels = ["alert"]
    if alert["event_type"] == "needs_refresh":
        labels.append("needs-refresh")
    elif alert["event_type"] == "catalyst_soon":
        labels.append("catalyst")
    else:
        labels.append("price")
    body = (
        f"{alert['message']}\n\n"
        f"`{ISSUE_MARKER}: {alert['key']}`\n\n"
        "נוצר אוטומטית על ידי ה-workflow היומי (GITHUB_TOKEN בלבד). "
        "סגירת ה-Issue מסמנת שההתראה טופלה."
    )
    issue = _github_request(
        "POST",
        "/issues",
        {
            "title": f"[{alert['severity']}] {alert['event_type']}: {alert['key'].split(':')[0]}",
            "body": body,
            "labels": labels,
        },
    )
    return int(issue["number"])


def publish_alerts(conn: sqlite3.Connection, alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Write alerts to the event log and open GitHub issues when possible."""
    if not alerts:
        return []
    if github_enabled():
        ensure_labels()
    known = open_alert_keys(conn)
    published: list[dict[str, Any]] = []
    for alert in alerts:
        key = alert["key"]
        ticker = key.split(":")[0]
        issue_no = None
        if github_enabled() and key not in known:
            existing = find_open_issue(key)
            if existing:
                issue_no = existing
            else:
                try:
                    issue_no = create_issue(alert)
                except RuntimeError as exc:
                    log_event(
                        conn,
                        ticker=ticker,
                        event_type="alert_issue_failed",
                        severity="warning",
                        message=str(exc),
                        payload=alert,
                    )
                    issue_no = None
        log_event(
            conn,
            ticker=ticker,
            event_type=f"alert_{alert['event_type']}",
            severity=alert.get("severity") or "info",
            message=alert["message"],
            payload=alert,
            issue_number=issue_no,
        )
        published.append({**alert, "github_issue_number": issue_no})
    return published
