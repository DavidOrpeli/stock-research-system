"""Buy-side research memo database, monitoring, and dashboard."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "schema"
MIGRATIONS_DIR = SCHEMA_DIR / "migrations"
MEMO_SCHEMA_PATH = SCHEMA_DIR / "memo.schema.json"
DEFAULT_DB_PATH = ROOT / "data" / "research.db"
MEMOS_DIR = ROOT / "data" / "memos"
SITE_DIR = ROOT / "site"
HORIZON_YEAR = 2029
STALE_AFTER_DAYS = 90
CATALYST_SOON_DAYS = 14

CLASSIFICATIONS = (
    "Mispriced growth",
    "Mispriced cyclicality",
    "Hidden earnings inflection",
    "Temporary FCF distortion",
    "Multiple compression opportunity",
    "Turnaround",
    "Quality compounder",
    "Value trap",
    "Narrative-driven",
    "No identifiable edge",
)

__all__ = [
    "ROOT",
    "DEFAULT_DB_PATH",
    "HORIZON_YEAR",
    "STALE_AFTER_DAYS",
]
