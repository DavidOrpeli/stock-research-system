-- Qualitative layer: full memo text, evidence, hypotheses, thesis history
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS memo_texts (
  memo_id INTEGER PRIMARY KEY REFERENCES memos(id) ON DELETE CASCADE,
  markdown_he TEXT NOT NULL,
  research_log_json TEXT
);

CREATE TABLE IF NOT EXISTS evidence_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  claim TEXT NOT NULL,
  source TEXT,
  source_url TEXT,
  source_date TEXT,
  tier INTEGER,
  label TEXT NOT NULL CHECK (label IN ('Fact','Inference','Hypothesis')),
  confidence TEXT,
  impact TEXT CHECK (impact IN ('strengthens','weakens','neutral')),
  stage TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS thesis_status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  status TEXT NOT NULL,
  stance TEXT,
  classification TEXT,
  alpha_potential INTEGER,
  note TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS hypotheses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  code TEXT,
  statement TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','supported','weakened','rejected','retired')),
  probability REAL,
  evidence_for TEXT,
  evidence_against TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS contradictions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  title TEXT NOT NULL,
  detail TEXT,
  resolution TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS open_questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  question TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','dropped')),
  answer TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS research_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'full',
  dry_run INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  model TEXT,
  steps INTEGER,
  tokens_in INTEGER,
  tokens_out INTEGER,
  error TEXT,
  memo_id INTEGER REFERENCES memos(id) ON DELETE SET NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS filings_seen (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker TEXT NOT NULL,
  accession TEXT NOT NULL,
  form TEXT,
  filing_date TEXT,
  report_date TEXT,
  primary_doc TEXT,
  url TEXT,
  assessed INTEGER NOT NULL DEFAULT 0,
  assessment TEXT,
  UNIQUE (ticker, accession)
);

CREATE INDEX IF NOT EXISTS idx_evidence_ticker ON evidence_log(ticker, created_at);
CREATE INDEX IF NOT EXISTS idx_hypotheses_ticker ON hypotheses(ticker, status);
CREATE INDEX IF NOT EXISTS idx_filings_ticker_date ON filings_seen(ticker, filing_date);
CREATE INDEX IF NOT EXISTS idx_thesis_ticker ON thesis_status_history(ticker, created_at);
