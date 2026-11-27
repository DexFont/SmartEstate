"""SQLite access layer. SQLite = zero-install, single file -> the app always opens (no MySQL server needed).
All queries in the project use '?' placeholders (parameterised) -> no SQL injection."""
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS houses(
  house_id INTEGER PRIMARY KEY, code TEXT NOT NULL, zone TEXT, grid_r INTEGER, grid_c INTEGER,
  start_ts INTEGER, end_ts INTEGER, split_val_ts INTEGER, split_test_ts INTEGER,
  persona INTEGER, coverage REAL);
CREATE TABLE IF NOT EXISTS appliances(
  house_id INTEGER, ch INTEGER, name TEXT, category TEXT, on_w REAL, duty REAL, mean_w REAL,
  PRIMARY KEY(house_id, ch)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS readings_10m(
  house_id INTEGER, ts INTEGER, agg_w REAL,
  a1 REAL,a2 REAL,a3 REAL,a4 REAL,a5 REAL,a6 REAL,a7 REAL,a8 REAL,a9 REAL,
  PRIMARY KEY(house_id, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS hourly(
  house_id INTEGER, ts INTEGER, kw REAL, kw_max REAL, slots INTEGER, quality TEXT,
  p10 REAL, p50 REAL, p90 REAL, score REAL, is_anom INTEGER DEFAULT 0,
  PRIMARY KEY(house_id, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS nilm_hourly(
  house_id INTEGER, ts INTEGER,
  e1 REAL,e2 REAL,e3 REAL,e4 REAL,e5 REAL,e6 REAL,e7 REAL,e8 REAL,e9 REAL,
  PRIMARY KEY(house_id, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS daily(
  house_id INTEGER, day TEXT, kwh REAL, kw_max REAL, hours INTEGER, night_kw REAL, persona INTEGER,
  PRIMARY KEY(house_id, day)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS estate_hourly(ts INTEGER PRIMARY KEY, kw REAL, p50 REAL, p90 REAL, houses INTEGER);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, house_id INTEGER, ts_start INTEGER, ts_end INTEGER,
  type TEXT, severity TEXT, score REAL, excess_kwh REAL, detector TEXT,
  explanation TEXT, recommendation TEXT, status TEXT DEFAULT 'open', assignee TEXT, note TEXT,
  updated_by TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS idx_alerts_house ON alerts(house_id, ts_start);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE TABLE IF NOT EXISTS legacy_alerts(house_id INTEGER, ts INTEGER, power_kw REAL, severity TEXT);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','technician','resident')), house_id INTEGER,
  display TEXT, failed INTEGER DEFAULT 0, locked_until REAL DEFAULT 0, must_change INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT DEFAULT (datetime('now')), username TEXT, role TEXT,
  ip TEXT, action TEXT, target TEXT, ok INTEGER);
"""


def connect(readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    else:
        con = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def session():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_schema(con):
    con.executescript(SCHEMA)
