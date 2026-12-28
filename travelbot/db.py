"""SQLite persistence. One file, no server. Schema is created on first use."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS fares (
  id INTEGER PRIMARY KEY,
  observed_at TEXT NOT NULL,
  origin TEXT NOT NULL,
  destination TEXT NOT NULL,
  depart_date TEXT NOT NULL,
  cabin TEXT NOT NULL,
  price REAL NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD',
  airline TEXT,
  stops INTEGER,
  duration_min INTEGER,
  source TEXT NOT NULL,
  offer_id TEXT,
  booking_url TEXT
);
CREATE INDEX IF NOT EXISTS idx_fares_route ON fares(origin, destination, cabin, observed_at);

CREATE TABLE IF NOT EXISTS awards (
  id INTEGER PRIMARY KEY,
  observed_at TEXT NOT NULL,
  origin TEXT NOT NULL,
  destination TEXT NOT NULL,
  depart_date TEXT NOT NULL,
  cabin TEXT NOT NULL,
  program TEXT NOT NULL,
  miles INTEGER NOT NULL,
  taxes_usd REAL DEFAULT 0,
  seats INTEGER,
  direct INTEGER DEFAULT 0,
  airlines TEXT,
  source TEXT NOT NULL DEFAULT 'seats.aero',
  cash_equiv REAL,
  cpp REAL
);
CREATE INDEX IF NOT EXISTS idx_awards_route ON awards(origin, destination, cabin, observed_at);

CREATE TABLE IF NOT EXISTS deals (
  id INTEGER PRIMARY KEY,
  found_at TEXT NOT NULL,
  kind TEXT NOT NULL,            -- fare | award | rakuten
  tier TEXT NOT NULL,            -- deal | steal | mistake | great_redemption | rate_spike
  origin TEXT, destination TEXT, depart_date TEXT, cabin TEXT,
  price REAL, baseline REAL, ratio REAL, z REAL,
  score REAL,
  summary TEXT NOT NULL,
  details TEXT,                  -- JSON
  dedupe_key TEXT NOT NULL,
  notified_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_deals_dedupe ON deals(dedupe_key, found_at);

CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | skipped | expired | booked | failed | held
  deal_id INTEGER,
  origin TEXT, destination TEXT, depart_date TEXT, cabin TEXT,
  price REAL, currency TEXT,
  offer_id TEXT,
  offer_expires_at TEXT,
  summary TEXT,
  result TEXT,                   -- JSON (order id, PNR, error)
  decided_at TEXT
);

CREATE TABLE IF NOT EXISTS rakuten_rates (
  id INTEGER PRIMARY KEY,
  observed_at TEXT NOT NULL,
  store TEXT NOT NULL,
  label TEXT,
  rate_pct REAL,
  rate_text TEXT,
  ok INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_rak_store ON rakuten_rates(store, observed_at);

CREATE TABLE IF NOT EXISTS rakuten_balance (
  id INTEGER PRIMARY KEY,
  observed_at TEXT NOT NULL,
  pending_usd REAL,
  lifetime_usd REAL,
  last_payment_usd REAL,
  last_payment_date TEXT,
  raw TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  fares_seen INTEGER DEFAULT 0,
  awards_seen INTEGER DEFAULT 0,
  deals_found INTEGER DEFAULT 0,
  errors TEXT
);

CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        try:  # booking refs, emails and phone numbers live here — owner-only
            import os
            os.chmod(self.path, 0o600)
        except Exception:
            pass
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ── generic helpers ──────────────────────────────────────────────────────
    def insert(self, table: str, row: dict[str, Any]) -> int:
        cols = ", ".join(row.keys())
        qs = ", ".join("?" for _ in row)
        with self.tx() as c:
            cur = c.execute(f"INSERT INTO {table} ({cols}) VALUES ({qs})", list(row.values()))
            return int(cur.lastrowid)

    def rows(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        r = self.conn.execute(sql, params).fetchone()
        return dict(r) if r else None

    def exec(self, sql: str, params: tuple | list = ()) -> None:
        with self.tx() as c:
            c.execute(sql, params)

    def kv_get(self, k: str, default: Any = None) -> Any:
        r = self.one("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r["v"]) if r else default

    def kv_set(self, k: str, v: Any) -> None:
        self.exec("INSERT INTO kv(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))

    # ── fares ────────────────────────────────────────────────────────────────
    def record_fare(self, **row: Any) -> int:
        row.setdefault("observed_at", utcnow())
        return self.insert("fares", row)

    def fare_history(self, origin: str, destination: str, cabin: str, days: int) -> list[float]:
        """Cheapest observed price per (depart_date, observed day) for the route — the baseline population."""
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        rs = self.rows(
            """SELECT MIN(price) AS p FROM fares
               WHERE origin=? AND destination=? AND cabin=? AND observed_at>=?
               GROUP BY depart_date, substr(observed_at,1,10)""",
            (origin, destination, cabin, since),
        )
        return [float(r["p"]) for r in rs]

    def latest_fares(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.rows(
            """SELECT f.* FROM fares f
               JOIN (SELECT MAX(id) m FROM fares GROUP BY origin,destination,cabin,depart_date) l
               ON f.id=l.m
               ORDER BY f.price ASC LIMIT ?""",
            (limit,),
        )

    def route_series(self, origin: str, destination: str, cabin: str, days: int = 60) -> list[dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        return self.rows(
            """SELECT substr(observed_at,1,10) d, MIN(price) p FROM fares
               WHERE origin=? AND destination=? AND cabin=? AND observed_at>=?
               GROUP BY d ORDER BY d""",
            (origin, destination, cabin, since),
        )

    # ── awards ───────────────────────────────────────────────────────────────
    def record_award(self, **row: Any) -> int:
        row.setdefault("observed_at", utcnow())
        return self.insert("awards", row)

    def best_awards(self, limit: int = 100) -> list[dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
        return self.rows(
            "SELECT * FROM awards WHERE observed_at>=? ORDER BY cpp DESC NULLS LAST, miles ASC LIMIT ?",
            (since, limit),
        )

    # ── deals ────────────────────────────────────────────────────────────────
    def recent_deal(self, dedupe_key: str, hours: int) -> dict[str, Any] | None:
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
        return self.one("SELECT * FROM deals WHERE dedupe_key=? AND found_at>=? ORDER BY found_at DESC", (dedupe_key, since))

    def record_deal(self, **row: Any) -> int:
        row.setdefault("found_at", utcnow())
        if isinstance(row.get("details"), (dict, list)):
            row["details"] = json.dumps(row["details"])
        return self.insert("deals", row)

    def deals(self, limit: int = 100, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM deals" + (" WHERE kind=?" if kind else "") + " ORDER BY found_at DESC LIMIT ?"
        params = (kind, limit) if kind else (limit,)
        out = self.rows(sql, params)
        for d in out:
            try:
                d["details"] = json.loads(d["details"]) if d.get("details") else {}
            except Exception:
                d["details"] = {}
        return out

    def mark_notified(self, deal_id: int) -> None:
        self.exec("UPDATE deals SET notified_at=? WHERE id=?", (utcnow(), deal_id))

    # ── approvals ────────────────────────────────────────────────────────────
    def create_approval(self, ttl_minutes: int, **row: Any) -> int:
        now = datetime.now(timezone.utc)
        row.setdefault("created_at", now.isoformat(timespec="seconds"))
        row.setdefault("expires_at", (now + timedelta(minutes=ttl_minutes)).isoformat(timespec="seconds"))
        return self.insert("approvals", row)

    def approval(self, approval_id: int) -> dict[str, Any] | None:
        a = self.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if a and a.get("result"):
            try:
                a["result"] = json.loads(a["result"])
            except Exception:
                pass
        return a

    def approvals(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT * FROM approvals" + (" WHERE status=?" if status else "") + " ORDER BY created_at DESC LIMIT ?"
        return self.rows(sql, (status, limit) if status else (limit,))

    def set_approval(self, approval_id: int, status: str, result: Any = None) -> None:
        self.exec(
            "UPDATE approvals SET status=?, result=COALESCE(?, result), decided_at=? WHERE id=?",
            (status, json.dumps(result) if result is not None else None, utcnow(), approval_id),
        )

    def expire_approvals(self) -> int:
        with self.tx() as c:
            cur = c.execute("UPDATE approvals SET status='expired' WHERE status='pending' AND expires_at<?", (utcnow(),))
            return cur.rowcount

    def pending_for_offer(self, origin: str, destination: str, depart_date: str, cabin: str) -> dict[str, Any] | None:
        return self.one(
            "SELECT * FROM approvals WHERE status IN ('pending','approved','held') AND origin=? AND destination=? AND depart_date=? AND cabin=?",
            (origin, destination, depart_date, cabin),
        )

    # ── rakuten ──────────────────────────────────────────────────────────────
    def record_rakuten_rate(self, **row: Any) -> int:
        row.setdefault("observed_at", utcnow())
        return self.insert("rakuten_rates", row)

    def rakuten_history(self, store: str, days: int = 30) -> list[float]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        return [float(r["rate_pct"]) for r in self.rows(
            "SELECT rate_pct FROM rakuten_rates WHERE store=? AND ok=1 AND rate_pct IS NOT NULL AND observed_at>=?",
            (store, since))]

    def rakuten_latest(self) -> list[dict[str, Any]]:
        return self.rows(
            """SELECT r.* FROM rakuten_rates r
               JOIN (SELECT store, MAX(id) m FROM rakuten_rates GROUP BY store) l
               ON r.id=l.m ORDER BY r.rate_pct DESC NULLS LAST"""
        )

    def rakuten_balance_latest(self) -> dict[str, Any] | None:
        return self.one("SELECT * FROM rakuten_balance ORDER BY observed_at DESC LIMIT 1")

    # ── runs ─────────────────────────────────────────────────────────────────
    def start_run(self) -> int:
        return self.insert("runs", {"started_at": utcnow()})

    def finish_run(self, run_id: int, **fields: Any) -> None:
        sets = ", ".join(f"{k}=?" for k in fields)
        self.exec(f"UPDATE runs SET finished_at=?, {sets} WHERE id=?", [utcnow(), *fields.values(), run_id])

    def last_runs(self, n: int = 10) -> list[dict[str, Any]]:
        return self.rows("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (n,))

    def stats(self) -> dict[str, Any]:
        return {
            "fares": self.one("SELECT COUNT(*) n FROM fares")["n"],
            "awards": self.one("SELECT COUNT(*) n FROM awards")["n"],
            "deals": self.one("SELECT COUNT(*) n FROM deals")["n"],
            "pending_approvals": self.one("SELECT COUNT(*) n FROM approvals WHERE status='pending'")["n"],
            "routes_tracked": self.one("SELECT COUNT(*) n FROM (SELECT DISTINCT origin,destination,cabin FROM fares)")["n"],
        }
