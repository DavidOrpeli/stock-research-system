-- Buy-side research system — initial schema
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS companies (
  ticker TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  sector TEXT,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS memos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL REFERENCES companies(ticker),
  research_date TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  ingested_at TEXT NOT NULL DEFAULT (datetime('now')),
  page_url TEXT,
  stance TEXT NOT NULL,
  classification TEXT NOT NULL,
  classification_note TEXT,
  alpha_potential INTEGER NOT NULL CHECK (alpha_potential BETWEEN 0 AND 100),
  confidence TEXT NOT NULL,
  price_at_research REAL,
  price_date TEXT,
  expected_value REAL,
  expected_cagr REAL,
  p_permanent_loss REAL,
  p_gt15 REAL,
  p_gt25 REAL,
  horizon_months TEXT,
  summary TEXT,
  raw_json TEXT NOT NULL,
  is_current INTEGER NOT NULL DEFAULT 1,
  UNIQUE (ticker, research_date, version)
);

CREATE TABLE IF NOT EXISTS investment_edges (
  memo_id INTEGER PRIMARY KEY REFERENCES memos(id) ON DELETE CASCADE,
  market_believes TEXT NOT NULL,
  i_believe TEXT NOT NULL,
  why_json TEXT NOT NULL,
  probability TEXT,
  expected_financial_impact TEXT,
  expected_valuation_impact TEXT,
  expected_return TEXT,
  horizon TEXT,
  catalyst TEXT,
  invalidation TEXT
);

CREATE TABLE IF NOT EXISTS scenarios (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memo_id INTEGER NOT NULL REFERENCES memos(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  probability REAL NOT NULL,
  eps_2029 REAL,
  multiple REAL,
  cagr REAL,
  price REAL NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  extra_json TEXT
);

CREATE TABLE IF NOT EXISTS reverse_dcf (
  memo_id INTEGER PRIMARY KEY REFERENCES memos(id) ON DELETE CASCADE,
  wacc REAL,
  terminal_growth REAL,
  notes TEXT,
  assumptions_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS market_implied (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memo_id INTEGER NOT NULL REFERENCES memos(id) ON DELETE CASCADE,
  metric TEXT NOT NULL,
  market_implied TEXT,
  my_forecast TEXT,
  delta TEXT,
  sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS catalysts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memo_id INTEGER NOT NULL REFERENCES memos(id) ON DELETE CASCADE,
  ticker TEXT NOT NULL,
  title TEXT NOT NULL,
  event_date TEXT,
  date_label TEXT,
  date_precision TEXT,
  expected_impact TEXT,
  priced_in TEXT,
  status TEXT NOT NULL DEFAULT 'upcoming'
    CHECK (status IN ('upcoming','occurred','missed','cancelled','watch')),
  notes TEXT
);

CREATE TABLE IF NOT EXISTS triggers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memo_id INTEGER NOT NULL REFERENCES memos(id) ON DELETE CASCADE,
  ticker TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('bull_confirm','bear_confirm','kill')),
  metric TEXT NOT NULL,
  threshold TEXT,
  direction TEXT,
  status TEXT NOT NULL DEFAULT 'watch'
    CHECK (status IN ('watch','triggered','invalidated','retired')),
  notes TEXT
);

CREATE TABLE IF NOT EXISTS leading_indicators (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  memo_id INTEGER NOT NULL REFERENCES memos(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  measures TEXT,
  current_state TEXT,
  history TEXT,
  signal TEXT,
  sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS price_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL REFERENCES companies(ticker),
  as_of TEXT NOT NULL,
  close REAL NOT NULL,
  open REAL,
  high REAL,
  low REAL,
  volume REAL,
  source TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (ticker, as_of, source)
);

CREATE TABLE IF NOT EXISTS daily_metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL REFERENCES companies(ticker),
  as_of TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id),
  current_price REAL NOT NULL,
  expected_value REAL,
  implied_upside_to_ev REAL,
  implied_cagr_to_2029 REAL,
  dist_to_bear REAL,
  dist_to_base REAL,
  dist_to_bull REAL,
  bear_price REAL,
  base_price REAL,
  bull_price REAL,
  days_to_next_catalyst INTEGER,
  next_catalyst_title TEXT,
  staleness_days INTEGER,
  needs_refresh INTEGER NOT NULL DEFAULT 0,
  refresh_reason TEXT,
  details_json TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (ticker, as_of)
);

CREATE TABLE IF NOT EXISTS events_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT,
  event_type TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'info',
  message TEXT NOT NULL,
  payload_json TEXT,
  github_issue_number INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_memos_ticker_current ON memos(ticker, is_current);
CREATE INDEX IF NOT EXISTS idx_catalysts_date ON catalysts(event_date);
CREATE INDEX IF NOT EXISTS idx_catalysts_ticker ON catalysts(ticker, status);
CREATE INDEX IF NOT EXISTS idx_triggers_ticker ON triggers(ticker, status);
CREATE INDEX IF NOT EXISTS idx_snapshots_ticker_date ON price_snapshots(ticker, as_of);
CREATE INDEX IF NOT EXISTS idx_events_type ON events_log(event_type, created_at);
