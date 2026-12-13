"""SQLite schema. Odds rows are append-only; paper_bets are insert-once (never updated except settlement/CLV columns)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, started_utc TEXT, finished_utc TEXT, status TEXT,
  reason TEXT, http_status INTEGER, n_events INTEGER, n_books INTEGER,
  sharp_present INTEGER, credits_remaining INTEGER, credits_used INTEGER,
  raw_path TEXT, raw_sha256 TEXT, code_version TEXT);
CREATE TABLE IF NOT EXISTS odds (
  run_id TEXT, fetched_utc TEXT, event_id TEXT, commence_utc TEXT,
  home TEXT, away TEXT, book TEXT, book_last_update TEXT, market TEXT,
  outcome TEXT, point REAL, price INTEGER,
  PRIMARY KEY (run_id, event_id, book, market, outcome));
CREATE INDEX IF NOT EXISTS odds_lookup ON odds(event_id, market, book, fetched_utc);
CREATE TABLE IF NOT EXISTS paper_bets (
  bet_id TEXT PRIMARY KEY, rules_version TEXT, decided_utc TEXT, decision_run_id TEXT,
  event_id TEXT, commence_utc TEXT, home TEXT, away TEXT, market TEXT, outcome TEXT,
  point REAL, book TEXT, price INTEGER, fair_prob REAL, ev REAL, sharp_age_min REAL,
  stake_units REAL,
  close_run_id TEXT, close_gap_min REAL, close_point REAL, close_fair_prob REAL, clv_ev REAL, clv_status TEXT,
  home_score INTEGER, away_score INTEGER, result TEXT, pnl_units REAL, settled_utc TEXT);
CREATE TABLE IF NOT EXISTS strategy_runs (
  decided_utc TEXT, rules_version TEXT, data_run_id TEXT, status TEXT, reason TEXT,
  n_events_checked INTEGER, n_new_bets INTEGER);
"""

def connect(path):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con
